from __future__ import annotations

import hashlib
import json
import subprocess
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import sherpa_onnx  # type: ignore[import-untyped]
from numpy.typing import NDArray

from .audio import TARGET_SAMPLE_RATE
from .glossary import (
    GlossaryRules,
    apply_glossary_to_cue,
    build_whisper_prompt,
    parse_glossary,
)
from .languages import LanguageCode, contains_target_script
from .media import (
    AUDIO_FILTER_ARGS,
    DEFAULT_USER_AGENT,
    AudioFilterMode,
    build_ffmpeg_header_args,
    ffmpeg_source_label,
    invalidate_audio_stream_cache,
    resolve_audio_stream,
    resolve_ffmpeg_binary,
)
from .models import ModelPaths
from .protocol import (
    LookaheadCuesEvent,
    LookaheadStatusEvent,
    SyncPlaybackCommand,
    TimedCue,
)
from .security import is_hls_url, sanitize_page_origin, validate_media_url
from .segmenter import segment_utterance_to_learner_cues
from .transcriber import EngineChoice, Transcriber, create_transcriber

_sherpa: Any = sherpa_onnx

VAD_WINDOW_SIZE = 512
VAD_THRESHOLD = 0.30
VAD_MIN_SILENCE_DURATION_SEC = 0.35
VAD_MIN_SPEECH_DURATION_SEC = 0.20
VAD_MAX_SPEECH_DURATION_SEC = 12.0
INITIAL_CHUNK_SEC = 20.0
STEADY_CHUNK_SEC = 45.0
LOOKAHEAD_HORIZON_SEC = 60.0
BOUNDARY_OVERLAP_SEC = 1.5
MIN_VERIFIED_DECODE_SEC = 0.25
DEFAULT_MAX_EPISODES = 8
DEFAULT_MAX_CACHE_BYTES = 64 * 1024 * 1024
USER_AGENT = DEFAULT_USER_AGENT


def _compute_media_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def merge_intervals(intervals: list[tuple[float, float]]) -> list[tuple[float, float]]:
    if not intervals:
        return []
    ordered = sorted(intervals, key=lambda pair: pair[0])
    merged: list[tuple[float, float]] = [ordered[0]]
    for start, end in ordered[1:]:
        prev_start, prev_end = merged[-1]
        if start <= prev_end + 0.5:
            merged[-1] = (prev_start, max(prev_end, end))
        else:
            merged.append((start, end))
    return merged


def covered_until(intervals: list[tuple[float, float]], from_sec: float) -> float:
    merged = merge_intervals(intervals)
    for start, end in merged:
        if start <= from_sec + 1.0 and end >= from_sec:
            return end
    return from_sec


def plan_next_chunk(
    intervals: list[tuple[float, float]],
    current_time: float,
    duration: float,
    horizon_sec: float = LOOKAHEAD_HORIZON_SEC,
) -> tuple[float, float] | None:
    target_limit = current_time + horizon_sec
    if duration > 1.0:
        target_limit = min(duration, target_limit)
    if target_limit <= current_time + 1.0:
        return None

    sliver_lead_sec = min(20.0, horizon_sec * 0.5)
    min_sliver_sec = min(15.0, horizon_sec * 0.5)

    merged = merge_intervals(intervals)
    cursor = current_time
    for start, end in merged:
        if end <= cursor:
            continue
        if start >= target_limit:
            break
        if start > cursor + 0.5:
            chunk_len = INITIAL_CHUNK_SEC if abs(cursor - current_time) < 2.0 else STEADY_CHUNK_SEC
            chunk_end = min(start + BOUNDARY_OVERLAP_SEC, cursor + chunk_len, target_limit)
            is_sliver = (
                cursor > current_time + sliver_lead_sec
                and (chunk_end - cursor) < min_sliver_sec
                and (duration <= 1.0 or chunk_end < duration - 0.5)
            )
            if not is_sliver:
                return (cursor, chunk_end)
        cursor = max(cursor, end)
        if cursor >= target_limit - 0.5:
            return None

    if cursor < target_limit - 0.5:
        remaining = target_limit - cursor
        at_video_end = duration > 1.0 and target_limit >= duration - 0.5
        if (
            cursor > current_time + sliver_lead_sec
            and remaining < min_sliver_sec
            and not at_video_end
        ):
            return None
        chunk_len = INITIAL_CHUNK_SEC if abs(cursor - current_time) < 2.0 else STEADY_CHUNK_SEC
        return (cursor, min(cursor + chunk_len, target_limit))
    return None


def merge_timed_cues(existing: list[TimedCue], incoming: list[TimedCue]) -> list[TimedCue]:
    if not incoming:
        return list(existing)
    combined = sorted([*existing, *incoming], key=lambda c: (c.start_sec, c.end_sec))
    deduped: list[TimedCue] = []
    for cue in combined:
        if not deduped:
            deduped.append(cue)
            continue
        prev = deduped[-1]
        prev_mid = (prev.start_sec + prev.end_sec) * 0.5
        cue_mid = (cue.start_sec + cue.end_sec) * 0.5
        overlaps = cue.start_sec < prev.end_sec - 0.25 and abs(cue_mid - prev_mid) < 1.25
        if overlaps:
            if len(cue.text) > len(prev.text):
                deduped[-1] = cue
        else:
            deduped.append(cue)
    return deduped


def extract_audio_slice_ffmpeg(
    video_url: str,
    start_sec: float,
    duration_sec: float,
    page_origin: str,
    on_resolving: Callable[[], None] | None = None,
    audio_filter: AudioFilterMode = "none",
    allow_local_media: bool = False,
) -> NDArray[np.float32]:
    ffmpeg_bin = resolve_ffmpeg_binary()
    if ffmpeg_bin == "ffmpeg" and ffmpeg_source_label() == "missing":
        raise RuntimeError("ffmpeg not found on PATH or via imageio-ffmpeg")

    resolved = resolve_audio_stream(
        video_url,
        page_origin=page_origin,
        on_resolving=on_resolving,
        allow_private=allow_local_media,
        validate_redirects=True,
    )
    final_url = validate_media_url(resolved.audio_url, allow_private=allow_local_media)
    header_args = build_ffmpeg_header_args(resolved.http_headers)
    filter_args = AUDIO_FILTER_ARGS[audio_filter]
    hls_args = ["-max_reload", "0"] if is_hls_url(final_url) else []
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-protocol_whitelist",
        "http,https,tcp,tls,crypto",
        *hls_args,
        "-reconnect",
        "1",
        "-reconnect_streamed",
        "1",
        "-reconnect_delay_max",
        "2",
        *header_args,
        "-ss",
        f"{max(0.0, start_sec):.3f}",
        "-t",
        f"{max(1.0, duration_sec):.3f}",
        "-i",
        final_url,
        "-vn",
        *filter_args,
        "-ac",
        "1",
        "-ar",
        str(TARGET_SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]

    proc = subprocess.run(
        cmd,
        capture_output=True,
        timeout=35,
        check=False,
    )
    if proc.returncode != 0 and resolved.resolved_from_watch_url:
        invalidate_audio_stream_cache(video_url)
    if proc.returncode != 0 and not proc.stdout:
        err_text = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(err_text or f"ffmpeg exited with code {proc.returncode}")

    if not proc.stdout:
        return np.empty(0, dtype=np.float32)

    usable = (len(proc.stdout) // 2) * 2
    if usable == 0:
        return np.empty(0, dtype=np.float32)

    pcm = np.frombuffer(proc.stdout[:usable], dtype=np.int16).astype(np.float32) / 32768.0
    return pcm


def transcribe_pcm_to_cues(
    samples: NDArray[np.float32],
    chunk_start_sec: float,
    transcriber: Transcriber,
    silero_vad_path: Path,
    glossary_rules: GlossaryRules | None = None,
    language: LanguageCode = "zh",
) -> list[TimedCue]:
    if samples.size < VAD_WINDOW_SIZE:
        return []

    vad_cfg: Any = _sherpa.VadModelConfig()
    vad_cfg.silero_vad.model = str(silero_vad_path)
    vad_cfg.silero_vad.threshold = VAD_THRESHOLD
    vad_cfg.silero_vad.min_silence_duration = VAD_MIN_SILENCE_DURATION_SEC
    vad_cfg.silero_vad.min_speech_duration = VAD_MIN_SPEECH_DURATION_SEC
    vad_cfg.silero_vad.max_speech_duration = VAD_MAX_SPEECH_DURATION_SEC
    vad_cfg.silero_vad.window_size = VAD_WINDOW_SIZE
    vad_cfg.sample_rate = TARGET_SAMPLE_RATE
    vad_cfg.num_threads = 1
    vad: Any = _sherpa.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=60.0)

    offset = 0
    while offset + VAD_WINDOW_SIZE <= samples.size:
        vad.accept_waveform(samples[offset : offset + VAD_WINDOW_SIZE].tolist())
        offset += VAD_WINDOW_SIZE
    vad.flush()

    rules = glossary_rules or GlossaryRules()
    prompt = build_whisper_prompt(rules.terms)

    cues: list[TimedCue] = []
    while not vad.empty():
        front: Any = vad.front
        seg_samples = np.asarray(front.samples, dtype=np.float32)
        seg_start_sample = int(front.start)
        vad.pop()

        if seg_samples.size < int(0.18 * TARGET_SAMPLE_RATE):
            continue

        result = transcriber.transcribe(seg_samples, initial_prompt=prompt, language=language)
        if not result.text or not contains_target_script(result.text, language):
            continue

        seg_start_sec = chunk_start_sec + seg_start_sample / TARGET_SAMPLE_RATE
        seg_end_sec = seg_start_sec + seg_samples.size / TARGET_SAMPLE_RATE

        split_cues = segment_utterance_to_learner_cues(
            raw_tokens=result.tokens,
            raw_timestamps=result.timestamps,
            fallback_text=result.text,
            seg_start_sec=seg_start_sec,
            seg_end_sec=seg_end_sec,
            language=language,
        )
        if rules.replacements:
            split_cues = [apply_glossary_to_cue(cue, rules) for cue in split_cues]
        cues.extend(split_cues)

    return cues


def _empty_intervals() -> list[tuple[float, float]]:
    return []


def _empty_cues() -> list[TimedCue]:
    return []


@dataclass
class EpisodeLookaheadState:
    episode_key: str
    video_url: str
    media_hash: str
    page_origin: str
    duration: float
    current_time: float
    generation: int
    glossary: str = ""
    language: LanguageCode = "zh"
    intervals: list[tuple[float, float]] = field(default_factory=_empty_intervals)
    cues: list[TimedCue] = field(default_factory=_empty_cues)


class VodLookaheadEngine:
    def __init__(
        self,
        models_root: Path,
        cache_dir: Path,
        on_cues: Callable[[LookaheadCuesEvent], None],
        on_status: Callable[[LookaheadStatusEvent], None],
        engine_name: EngineChoice = "sensevoice",
        whisper_model: str = "large-v3-turbo",
        audio_filter: AudioFilterMode = "none",
        allow_local_media: bool = False,
        max_episodes: int = DEFAULT_MAX_EPISODES,
        max_cache_bytes: int = DEFAULT_MAX_CACHE_BYTES,
    ) -> None:
        self._models_root = models_root
        self._cache_dir = cache_dir
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        self._on_cues = on_cues
        self._on_status = on_status
        self._engine_name: EngineChoice = engine_name
        self._whisper_model = whisper_model
        self._audio_filter: AudioFilterMode = audio_filter
        self._allow_local_media = allow_local_media
        self._max_episodes = max(1, int(max_episodes))
        self._max_cache_bytes = max(1024, int(max_cache_bytes))

        self._lock = threading.Lock()
        self._wakeup = threading.Event()
        self._stop_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._active_key: str | None = None
        self._generation = 0
        self._episodes: OrderedDict[str, EpisodeLookaheadState] = OrderedDict()
        self._model_paths: ModelPaths | None = None
        self._transcriber: Transcriber | None = None

    @property
    def engine_name(self) -> EngineChoice:
        return self._engine_name

    @property
    def audio_filter(self) -> AudioFilterMode:
        return self._audio_filter

    @property
    def generation(self) -> int:
        with self._lock:
            return self._generation

    @property
    def loaded_episode_count(self) -> int:
        with self._lock:
            return len(self._episodes)

    def start(self) -> None:
        if self._worker is not None and self._worker.is_alive():
            return
        self._stop_event.clear()
        self._worker = threading.Thread(
            target=self._run_loop,
            name="vod-lookahead-worker",
            daemon=True,
        )
        self._worker.start()

    def stop(self) -> None:
        self._stop_event.set()
        self._wakeup.set()
        if self._worker is not None:
            self._worker.join(timeout=3.0)
            self._worker = None

    def get_snapshot(
        self, episode_key: str | None = None
    ) -> tuple[LookaheadStatusEvent, list[TimedCue]]:
        with self._lock:
            key = episode_key or self._active_key
            if key is None or key not in self._episodes:
                return (
                    LookaheadStatusEvent(
                        episode_key="",
                        state="idle",
                        covered_until_sec=0.0,
                        total_cues=0,
                        detail="Waiting for video URL",
                    ),
                    [],
                )
            ep = self._episodes[key]
            cov = covered_until(ep.intervals, ep.current_time)
            return (
                LookaheadStatusEvent(
                    episode_key=ep.episode_key,
                    state="ready" if ep.cues else "fetching",
                    covered_until_sec=round(cov, 1),
                    total_cues=len(ep.cues),
                    detail=f"Lookahead +{max(0.0, cov - ep.current_time):.0f}s ahead",
                ),
                list(ep.cues),
            )

    def _evict_lru_unlocked(self, keep_key: str) -> None:
        while len(self._episodes) > self._max_episodes:
            oldest_key = next(iter(self._episodes))
            if oldest_key == keep_key:
                self._episodes.move_to_end(oldest_key)
                if len(self._episodes) <= 1:
                    break
                oldest_key = next(iter(self._episodes))
            self._episodes.pop(oldest_key, None)

    def sync_playback(self, cmd: SyncPlaybackCommand) -> None:
        try:
            safe_url = validate_media_url(cmd.video_url, allow_private=self._allow_local_media)
        except ValueError:
            return
        safe_origin = sanitize_page_origin(cmd.page_origin)
        media_hash = _compute_media_hash(safe_url)
        rules = parse_glossary(cmd.glossary)

        needs_disk_load = False
        with self._lock:
            existing = self._episodes.get(cmd.episode_key)
            if (
                existing is None
                or existing.language != cmd.language
                or existing.media_hash != media_hash
            ):
                needs_disk_load = True

        loaded_intervals: list[tuple[float, float]] = []
        loaded_cues: list[TimedCue] = []
        if needs_disk_load:
            loaded_intervals, loaded_cues = self._load_disk_cache(
                cmd.episode_key,
                cmd.language,
                media_hash,
            )
            if rules.replacements and loaded_cues:
                loaded_cues = [apply_glossary_to_cue(cue, rules) for cue in loaded_cues]

        cues_to_send: list[TimedCue] | None = None
        cached_cov = 0.0
        cache_snapshot_to_save: EpisodeLookaheadState | None = None

        with self._lock:
            ep = self._episodes.get(cmd.episode_key)
            switched_active = self._active_key != cmd.episode_key
            if ep is None:
                self._generation += 1
                ep = EpisodeLookaheadState(
                    episode_key=cmd.episode_key,
                    video_url=safe_url,
                    media_hash=media_hash,
                    page_origin=safe_origin,
                    duration=cmd.duration,
                    current_time=cmd.current_time,
                    generation=self._generation,
                    glossary=cmd.glossary,
                    language=cmd.language,
                    intervals=loaded_intervals,
                    cues=loaded_cues,
                )
                self._episodes[cmd.episode_key] = ep
                self._episodes.move_to_end(cmd.episode_key)
                self._evict_lru_unlocked(cmd.episode_key)
                if loaded_cues:
                    cues_to_send = list(loaded_cues)
                    cached_cov = covered_until(loaded_intervals, cmd.current_time)
            else:
                glossary_changed = cmd.glossary != ep.glossary
                language_changed = cmd.language != ep.language
                media_changed = media_hash != ep.media_hash
                ep.video_url = safe_url
                ep.page_origin = safe_origin
                ep.current_time = cmd.current_time
                ep.glossary = cmd.glossary
                if media_changed or language_changed:
                    self._generation += 1
                    ep.generation = self._generation
                    ep.media_hash = media_hash
                    ep.language = cmd.language
                    ep.duration = cmd.duration if media_changed else max(ep.duration, cmd.duration)
                    ep.intervals = loaded_intervals
                    ep.cues = loaded_cues
                    if loaded_cues:
                        cues_to_send = list(loaded_cues)
                        cached_cov = covered_until(loaded_intervals, cmd.current_time)
                else:
                    if switched_active:
                        self._generation += 1
                        ep.generation = self._generation
                    ep.duration = max(ep.duration, cmd.duration)
                    if glossary_changed and rules.replacements and ep.cues:
                        ep.cues = [apply_glossary_to_cue(cue, rules) for cue in ep.cues]
                        cache_snapshot_to_save = EpisodeLookaheadState(
                            episode_key=ep.episode_key,
                            video_url=ep.video_url,
                            media_hash=ep.media_hash,
                            page_origin=ep.page_origin,
                            duration=ep.duration,
                            current_time=ep.current_time,
                            generation=ep.generation,
                            glossary=ep.glossary,
                            language=ep.language,
                            intervals=list(ep.intervals),
                            cues=list(ep.cues),
                        )
                        cues_to_send = list(ep.cues)
                        cached_cov = covered_until(ep.intervals, cmd.current_time)
                self._episodes.move_to_end(cmd.episode_key)
            self._active_key = cmd.episode_key

        if cache_snapshot_to_save is not None:
            self._save_disk_cache(cache_snapshot_to_save)

        if cues_to_send:
            self._on_cues(
                LookaheadCuesEvent(
                    episode_key=cmd.episode_key,
                    chunk_start_sec=0.0,
                    chunk_end_sec=round(cached_cov, 2),
                    covered_until_sec=round(cached_cov, 2),
                    cues=cues_to_send,
                    decode_ms=0,
                )
            )

        self._wakeup.set()

    def _cache_path(
        self,
        episode_key: str,
        language: LanguageCode = "zh",
        media_hash: str = "",
    ) -> Path:
        raw_key = (
            f"v4:{self._engine_name}:{episode_key}:{media_hash}:{language}:{self._audio_filter}"
        )
        digest = hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:24]
        return self._cache_dir / f"{digest}.json"

    def _load_disk_cache(
        self,
        episode_key: str,
        language: LanguageCode = "zh",
        media_hash: str = "",
    ) -> tuple[list[tuple[float, float]], list[TimedCue]]:
        path = self._cache_path(episode_key, language, media_hash)
        if not path.exists():
            return ([], [])
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            intervals = [(float(a), float(b)) for a, b in raw.get("intervals", [])]
            cues = [TimedCue.model_validate(item) for item in raw.get("cues", [])]
            return (merge_intervals(intervals), cues)
        except Exception:
            return ([], [])

    def _enforce_disk_cache_budget(self, protected_path: Path | None = None) -> None:
        entries: list[tuple[int, int, Path]] = []
        total_bytes = 0
        try:
            for item in self._cache_dir.glob("*.json"):
                try:
                    st = item.stat()
                except OSError:
                    continue
                entries.append((st.st_mtime_ns, st.st_size, item))
                total_bytes += st.st_size
        except OSError:
            return

        if total_bytes <= self._max_cache_bytes:
            return

        entries.sort(key=lambda row: row[0])
        for _mtime_ns, size, path in entries:
            if total_bytes <= self._max_cache_bytes:
                break
            if protected_path is not None and path == protected_path:
                continue
            try:
                path.unlink(missing_ok=True)
                total_bytes -= size
            except OSError:
                continue

    def _save_disk_cache(self, ep: EpisodeLookaheadState) -> None:
        path = self._cache_path(ep.episode_key, ep.language, ep.media_hash)
        payload = {
            "episode_key": ep.episode_key,
            "media_hash": ep.media_hash,
            "language": ep.language,
            "audio_filter": self._audio_filter,
            "intervals": [[round(a, 2), round(b, 2)] for a, b in merge_intervals(ep.intervals)],
            "cues": [c.model_dump() for c in ep.cues],
        }
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        tmp.replace(path)
        self._enforce_disk_cache_budget(protected_path=path)

    def _ensure_transcriber(self) -> tuple[ModelPaths, Transcriber]:
        if self._model_paths is None or self._transcriber is None:
            self._model_paths, self._transcriber = create_transcriber(
                engine=self._engine_name,
                models_root=self._models_root,
                whisper_model=self._whisper_model,
            )
        return (self._model_paths, self._transcriber)

    def _commit_chunk_result(
        self,
        *,
        ep_key: str,
        language: LanguageCode,
        media_hash: str,
        job_generation: int,
        start_sec: float,
        end_sec: float,
        fetch_start: float,
        decoded_sec: float,
        new_cues: list[TimedCue],
    ) -> tuple[float, float, int, float, EpisodeLookaheadState] | None:
        if decoded_sec < MIN_VERIFIED_DECODE_SEC:
            return None
        verified_end_sec = min(end_sec, fetch_start + decoded_sec)
        if verified_end_sec <= start_sec + MIN_VERIFIED_DECODE_SEC:
            return None

        with self._lock:
            ep = self._episodes.get(ep_key)
            if (
                ep is None
                or ep.language != language
                or ep.media_hash != media_hash
                or ep.generation != job_generation
            ):
                return None
            ep.intervals = merge_intervals([*ep.intervals, (start_sec, verified_end_sec)])
            ep.cues = merge_timed_cues(ep.cues, new_cues)
            cov = covered_until(ep.intervals, ep.current_time)
            total_cues = len(ep.cues)
            ahead_sec = max(0.0, cov - ep.current_time)
            snapshot = EpisodeLookaheadState(
                episode_key=ep.episode_key,
                video_url=ep.video_url,
                media_hash=ep.media_hash,
                page_origin=ep.page_origin,
                duration=ep.duration,
                current_time=ep.current_time,
                generation=ep.generation,
                glossary=ep.glossary,
                language=ep.language,
                intervals=list(ep.intervals),
                cues=list(ep.cues),
            )
            return verified_end_sec, cov, total_cues, ahead_sec, snapshot

    def _run_loop(self) -> None:
        while not self._stop_event.is_set():
            self._wakeup.wait(timeout=1.5)
            self._wakeup.clear()

            while not self._stop_event.is_set():
                job = self._pick_next_job()
                if job is None:
                    break
                (
                    ep_key,
                    video_url,
                    page_origin,
                    glossary_raw,
                    language,
                    media_hash,
                    job_generation,
                    start_sec,
                    end_sec,
                ) = job
                fetch_start = (
                    max(0.0, start_sec - BOUNDARY_OVERLAP_SEC) if start_sec > 0.0 else 0.0
                )
                fetch_dur = max(2.0, end_sec - fetch_start)

                self._on_status(
                    LookaheadStatusEvent(
                        episode_key=ep_key,
                        state="fetching",
                        covered_until_sec=round(start_sec, 1),
                        total_cues=self._cue_count(ep_key),
                        detail=f"Pre-transcribing {int(start_sec)}s..{int(end_sec)}s",
                    )
                )

                try:
                    t0 = time.perf_counter()
                    paths, transcriber = self._ensure_transcriber()

                    def _emit_resolving(
                        _ep_key: str = ep_key,
                        _start_sec: float = start_sec,
                    ) -> None:
                        self._on_status(
                            LookaheadStatusEvent(
                                episode_key=_ep_key,
                                state="fetching",
                                covered_until_sec=round(_start_sec, 1),
                                total_cues=self._cue_count(_ep_key),
                                detail="Resolving stream audio via yt-dlp...",
                            )
                        )

                    samples = extract_audio_slice_ffmpeg(
                        video_url=video_url,
                        start_sec=fetch_start,
                        duration_sec=fetch_dur,
                        page_origin=page_origin,
                        on_resolving=_emit_resolving,
                        audio_filter=self._audio_filter,
                        allow_local_media=self._allow_local_media,
                    )
                    decoded_sec = float(samples.size) / float(TARGET_SAMPLE_RATE)
                    if decoded_sec < MIN_VERIFIED_DECODE_SEC:
                        self._on_status(
                            LookaheadStatusEvent(
                                episode_key=ep_key,
                                state="error",
                                covered_until_sec=round(start_sec, 1),
                                total_cues=self._cue_count(ep_key),
                                detail="Empty or truncated audio slice from stream",
                            )
                        )
                        time.sleep(2.0)
                        break

                    rules = parse_glossary(glossary_raw)
                    new_cues = transcribe_pcm_to_cues(
                        samples=samples,
                        chunk_start_sec=fetch_start,
                        transcriber=transcriber,
                        silero_vad_path=paths.silero_vad,
                        glossary_rules=rules,
                        language=language,
                    )
                    decode_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))

                    committed = self._commit_chunk_result(
                        ep_key=ep_key,
                        language=language,
                        media_hash=media_hash,
                        job_generation=job_generation,
                        start_sec=start_sec,
                        end_sec=end_sec,
                        fetch_start=fetch_start,
                        decoded_sec=decoded_sec,
                        new_cues=new_cues,
                    )
                    if committed is None:
                        continue
                    verified_end_sec, cov, total_cues, ahead_sec, snapshot = committed
                    self._save_disk_cache(snapshot)

                    print(
                        f"[lookahead] {int(start_sec)}s..{int(verified_end_sec)}s -> "
                        f"{len(new_cues)} cues in {decode_ms}ms (+{ahead_sec:.0f}s ahead)",
                        flush=True,
                    )
                    self._on_cues(
                        LookaheadCuesEvent(
                            episode_key=ep_key,
                            chunk_start_sec=round(start_sec, 2),
                            chunk_end_sec=round(verified_end_sec, 2),
                            covered_until_sec=round(cov, 2),
                            cues=new_cues,
                            decode_ms=decode_ms,
                        )
                    )
                    self._on_status(
                        LookaheadStatusEvent(
                            episode_key=ep_key,
                            state="ready",
                            covered_until_sec=round(cov, 1),
                            total_cues=total_cues,
                            detail=f"0ms lag • +{ahead_sec:.0f}s ahead ({total_cues} cues)",
                        )
                    )
                except Exception as exc:
                    print(
                        f"[lookahead] Error on {int(start_sec)}s..{int(end_sec)}s: {exc}",
                        flush=True,
                    )
                    self._on_status(
                        LookaheadStatusEvent(
                            episode_key=ep_key,
                            state="error",
                            covered_until_sec=round(start_sec, 1),
                            total_cues=self._cue_count(ep_key),
                            detail=f"Fallback to live audio ({str(exc)[:90]})",
                        )
                    )
                    time.sleep(4.0)
                    break

    def _cue_count(self, ep_key: str) -> int:
        with self._lock:
            ep = self._episodes.get(ep_key)
            return len(ep.cues) if ep else 0

    def _pick_next_job(
        self,
    ) -> tuple[str, str, str, str, LanguageCode, str, int, float, float] | None:
        with self._lock:
            if self._active_key is None:
                return None
            ep = self._episodes.get(self._active_key)
            if ep is None:
                return None
            planned = plan_next_chunk(ep.intervals, ep.current_time, ep.duration)
            if planned is None:
                return None
            return (
                ep.episode_key,
                ep.video_url,
                ep.page_origin,
                ep.glossary,
                ep.language,
                ep.media_hash,
                ep.generation,
                planned[0],
                planned[1],
            )
