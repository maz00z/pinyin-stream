from __future__ import annotations

import ctypes
import json
import os
import platform
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.request
import wave
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from numpy.typing import NDArray

REPO_ROOT = Path(__file__).resolve().parent.parent
SIDECAR_ROOT = REPO_ROOT / "asr-sidecar"
if str(SIDECAR_ROOT) not in sys.path:
    sys.path.insert(0, str(SIDECAR_ROOT))

from asr_sidecar.audio import TARGET_SAMPLE_RATE  # noqa: E402
from asr_sidecar.evals import collect_environment_provenance  # noqa: E402
from asr_sidecar.lookahead import (  # noqa: E402
    BOUNDARY_OVERLAP_SEC,
    INITIAL_CHUNK_SEC,
    MIN_VERIFIED_DECODE_SEC,
    STEADY_CHUNK_SEC,
    covered_until,
    merge_intervals,
    merge_timed_cues,
    plan_next_chunk,
    transcribe_pcm_to_cues,
)
from asr_sidecar.media import resolve_ffmpeg_binary  # noqa: E402
from asr_sidecar.protocol import TimedCue  # noqa: E402
from asr_sidecar.transcriber import Transcriber, create_transcriber  # noqa: E402

MODELS_ROOT = SIDECAR_ROOT / "models"
OUTPUT_PATH = REPO_ROOT / "docs" / "benchmarks" / "results" / "lookahead_results.json"

FLEURS_TEST_TAR_URL = (
    "https://huggingface.co/datasets/google/fleurs/resolve/main/data/cmn_hans_cn/audio/test.tar.gz"
)
FLEURS_TEST_TSV_URL = (
    "https://huggingface.co/datasets/google/fleurs/resolve/main/data/cmn_hans_cn/test.tsv"
)

HORIZONS_SEC: tuple[float, ...] = (15.0, 30.0, 60.0, 120.0)
CONTINUOUS_DURATION_SEC = 300.0
TARGET_TIMELINE_SEC = 605.0
SYNC_HEARTBEAT_SEC = 5.0
NUM_THREADS = 4
TIMELINE_SEED = 42


class _ProcessMemoryCounters(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_ulong),
        ("PageFaultCount", ctypes.c_ulong),
        ("PeakWorkingSetSize", ctypes.c_size_t),
        ("WorkingSetSize", ctypes.c_size_t),
        ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPagedPoolUsage", ctypes.c_size_t),
        ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
        ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
        ("PagefileUsage", ctypes.c_size_t),
        ("PeakPagefileUsage", ctypes.c_size_t),
    ]


def _get_process_rss_mb() -> tuple[float, float]:
    if sys.platform == "win32":
        from ctypes import wintypes

        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(_ProcessMemoryCounters)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        psapi = ctypes.WinDLL("psapi", use_last_error=True)
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(_ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        ok = psapi.GetProcessMemoryInfo(
            k32.GetCurrentProcess(), ctypes.byref(counters), counters.cb
        )
        if ok:
            current_mb = counters.WorkingSetSize / (1024.0 * 1024.0)
            peak_mb = counters.PeakWorkingSetSize / (1024.0 * 1024.0)
            return round(current_mb, 2), round(peak_mb, 2)
    try:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF)
        rss_mb = (
            usage.ru_maxrss / (1024.0 * 1024.0)
            if sys.platform == "darwin"
            else usage.ru_maxrss / 1024.0
        )
        return round(rss_mb, 2), round(rss_mb, 2)
    except Exception:
        return 0.0, 0.0


def _get_cpu_brand_string() -> str:
    if sys.platform == "win32":
        try:
            proc = subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    (
                        "(Get-CimInstance Win32_Processor "
                        "| Select-Object -First 1 -ExpandProperty Name)"
                    ),
                ],
                capture_output=True,
                text=True,
                timeout=8,
                check=False,
            )
            name = proc.stdout.strip()
            if name:
                return name
        except Exception:
            pass
    return platform.processor() or "unknown"


def _read_wav_f32(raw: bytes) -> tuple[int, NDArray[np.float32]]:
    if len(raw) < 44 or raw[:4] != b"RIFF" or raw[8:12] != b"WAVE":
        raise ValueError("Invalid RIFF/WAVE bytes")
    pos = 12
    sr = TARGET_SAMPLE_RATE
    audio_fmt = 1
    channels = 1
    bits_per_sample = 16
    data = b""
    while pos + 8 <= len(raw):
        chunk_id = raw[pos : pos + 4]
        chunk_size = struct.unpack_from("<I", raw, pos + 4)[0]
        body = raw[pos + 8 : pos + 8 + chunk_size]
        if chunk_id == b"fmt " and len(body) >= 16:
            audio_fmt, channels, sr, _, _, bits_per_sample = struct.unpack_from("<HHIIHH", body, 0)
        elif chunk_id == b"data":
            data = body
        pos += 8 + chunk_size + (chunk_size & 1)

    if audio_fmt == 3 and bits_per_sample == 32:
        usable = (len(data) // 4) * 4
        arr = np.frombuffer(data[:usable], dtype="<f4").copy()
    elif audio_fmt == 1 and bits_per_sample == 16:
        usable = (len(data) // 2) * 2
        arr = np.frombuffer(data[:usable], dtype="<i2").astype(np.float32) / 32768.0
    else:
        raise ValueError(f"Unsupported WAV format={audio_fmt}, bps={bits_per_sample}")

    if channels > 1:
        arr = arr.reshape(-1, channels).mean(axis=1)
    return sr, np.clip(arr.astype(np.float32), -1.0, 1.0)


def _fetch_fleurs_metadata() -> dict[str, str]:
    req = urllib.request.Request(
        FLEURS_TEST_TSV_URL,
        headers={"User-Agent": "pinyinstream-bench/1.0"},
    )
    mapping: dict[str, str] = {}
    with urllib.request.urlopen(req, timeout=20) as resp:
        for line in resp.read().decode("utf-8", errors="replace").splitlines():
            parts = line.split("\t")
            if len(parts) >= 3:
                mapping[parts[1].strip()] = parts[2].strip()
    return mapping


def ensure_fleurs_stitched_timeline() -> tuple[Path, dict[str, Any]]:
    cache_dir = Path(tempfile.gettempdir()) / "pinyinstream_bench_fleurs_cmn_v1"
    cache_dir.mkdir(parents=True, exist_ok=True)
    wav_path = cache_dir / "fleurs_cmn_test_605s.wav"
    meta_path = cache_dir / "fleurs_cmn_test_605s.json"

    if wav_path.is_file() and meta_path.is_file():
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        if float(meta.get("total_duration_sec", 0.0)) >= TARGET_TIMELINE_SEC:
            print(
                f"[lookahead-bench] Using cached FLEURS timeline: {wav_path} "
                f"({meta['total_duration_sec']:.2f}s, {meta['utterance_count']} utterances)",
                flush=True,
            )
            return wav_path, meta

    print(
        "[lookahead-bench] Streaming open-license google/fleurs cmn_hans_cn test WAVs "
        "from Hugging Face...",
        flush=True,
    )
    transcripts = _fetch_fleurs_metadata()
    rng = np.random.default_rng(TIMELINE_SEED)

    chunks: list[NDArray[np.float32]] = []
    utterances_meta: list[dict[str, Any]] = []
    intro_pause = 1.5
    chunks.append(np.zeros(int(intro_pause * TARGET_SAMPLE_RATE), dtype=np.float32))
    cursor_sec = intro_pause

    req = urllib.request.Request(
        FLEURS_TEST_TAR_URL,
        headers={"User-Agent": "pinyinstream-bench/1.0"},
    )
    with (
        urllib.request.urlopen(req, timeout=30) as resp,
        tarfile.open(fileobj=resp, mode="r|gz") as tf,
    ):
        for member in tf:
            if not (member.isfile() and member.name.endswith(".wav")):
                continue
            extracted = tf.extractfile(member)
            if extracted is None:
                continue
            raw = extracted.read()
            sr, pcm = _read_wav_f32(raw)
            if sr != TARGET_SAMPLE_RATE or pcm.size < TARGET_SAMPLE_RATE:
                continue

            clip_name = Path(member.name).name
            clip_dur = float(pcm.size) / float(TARGET_SAMPLE_RATE)
            start_sec = cursor_sec
            end_sec = start_sec + clip_dur
            chunks.append(pcm)
            cursor_sec = end_sec

            pause_sec = round(float(rng.uniform(0.8, 2.0)), 3)
            pause_samples = int(round(pause_sec * TARGET_SAMPLE_RATE))
            chunks.append(np.zeros(pause_samples, dtype=np.float32))
            cursor_sec += pause_sec

            utterances_meta.append(
                {
                    "clip_filename": clip_name,
                    "start_sec": round(start_sec, 3),
                    "end_sec": round(end_sec, 3),
                    "duration_sec": round(clip_dur, 3),
                    "trailing_pause_sec": pause_sec,
                    "reference_text": transcripts.get(clip_name, ""),
                }
            )
            if cursor_sec >= TARGET_TIMELINE_SEC:
                break

    full_audio = np.concatenate(chunks)
    pcm16 = np.clip(np.round(full_audio * 32767.0), -32768, 32767).astype("<i2")
    with wave.open(str(wav_path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(TARGET_SAMPLE_RATE)
        wf.writeframes(pcm16.tobytes())

    total_speech_sec = sum(u["duration_sec"] for u in utterances_meta)
    total_dur_sec = float(full_audio.size) / float(TARGET_SAMPLE_RATE)
    meta = {
        "dataset": "google/fleurs",
        "config": "cmn_hans_cn",
        "split": "test",
        "license": "CC-BY-4.0",
        "sample_rate_hz": TARGET_SAMPLE_RATE,
        "pause_distribution_sec": [0.8, 2.0],
        "rng_seed": TIMELINE_SEED,
        "intro_silence_sec": intro_pause,
        "utterance_count": len(utterances_meta),
        "total_speech_sec": round(total_speech_sec, 3),
        "total_duration_sec": round(total_dur_sec, 3),
        "speech_ratio": round(total_speech_sec / total_dur_sec, 4),
        "first_10_clips": [u["clip_filename"] for u in utterances_meta[:10]],
    }
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[lookahead-bench] Built stitched FLEURS timeline: {total_dur_sec:.2f}s "
        f"({len(utterances_meta)} real Mandarin utterances, "
        f"speech_ratio={meta['speech_ratio']:.2f})",
        flush=True,
    )
    return wav_path, meta


def _extract_local_slice_ffmpeg(
    ffmpeg_bin: str,
    wav_path: Path,
    start_sec: float,
    duration_sec: float,
) -> NDArray[np.float32]:
    cmd = [
        ffmpeg_bin,
        "-hide_banner",
        "-loglevel",
        "error",
        "-ss",
        f"{max(0.0, start_sec):.3f}",
        "-t",
        f"{max(1.0, duration_sec):.3f}",
        "-i",
        str(wav_path),
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(TARGET_SAMPLE_RATE),
        "-f",
        "s16le",
        "pipe:1",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=30, check=True)
    usable = (len(proc.stdout) // 2) * 2
    if usable == 0:
        return np.empty(0, dtype=np.float32)
    return np.frombuffer(proc.stdout[:usable], dtype=np.int16).astype(np.float32) / 32768.0


@dataclass
class ChunkExecution:
    start_sec: float
    end_sec: float
    fetch_start: float
    fetch_dur: float
    decoded_sec: float
    verified_end_sec: float
    decode_ms: float
    vad_asr_seg_ms: float
    total_ms: float
    cues: list[TimedCue]


def _execute_real_chunk(
    ffmpeg_bin: str,
    wav_path: Path,
    start_sec: float,
    end_sec: float,
    transcriber: Transcriber,
    silero_vad_path: Path,
) -> ChunkExecution:
    fetch_start = max(0.0, start_sec - BOUNDARY_OVERLAP_SEC) if start_sec > 0.0 else 0.0
    fetch_dur = max(2.0, end_sec - fetch_start)

    t0 = time.perf_counter()
    samples = _extract_local_slice_ffmpeg(ffmpeg_bin, wav_path, fetch_start, fetch_dur)
    t1 = time.perf_counter()
    decoded_sec = float(samples.size) / float(TARGET_SAMPLE_RATE)
    new_cues = (
        transcribe_pcm_to_cues(
            samples=samples,
            chunk_start_sec=fetch_start,
            transcriber=transcriber,
            silero_vad_path=silero_vad_path,
            language="zh",
        )
        if decoded_sec >= MIN_VERIFIED_DECODE_SEC
        else []
    )
    t2 = time.perf_counter()

    decode_ms = (t1 - t0) * 1000.0
    vad_asr_seg_ms = (t2 - t1) * 1000.0
    total_ms = (t2 - t0) * 1000.0
    verified_end_sec = min(end_sec, fetch_start + decoded_sec)
    return ChunkExecution(
        start_sec=start_sec,
        end_sec=end_sec,
        fetch_start=fetch_start,
        fetch_dur=fetch_dur,
        decoded_sec=decoded_sec,
        verified_end_sec=verified_end_sec,
        decode_ms=decode_ms,
        vad_asr_seg_ms=vad_asr_seg_ms,
        total_ms=total_ms,
        cues=new_cues,
    )


def _merge_cues_with_arrival(
    existing: list[tuple[TimedCue, float]],
    incoming: list[TimedCue],
    available_wall_sec: float,
    max_start_sec: float,
) -> list[tuple[TimedCue, float]]:
    combined = list(existing)
    for cue in incoming:
        if cue.start_sec < 0.0 or cue.start_sec >= max_start_sec:
            continue
        combined.append((cue, available_wall_sec))
    combined.sort(key=lambda item: (item[0].start_sec, item[0].end_sec))

    deduped: list[tuple[TimedCue, float]] = []
    for cue, avail in combined:
        if not deduped:
            deduped.append((cue, avail))
            continue
        prev_cue, prev_avail = deduped[-1]
        prev_mid = (prev_cue.start_sec + prev_cue.end_sec) * 0.5
        cue_mid = (cue.start_sec + cue.end_sec) * 0.5
        overlaps = cue.start_sec < prev_cue.end_sec - 0.25 and abs(cue_mid - prev_mid) < 1.25
        if overlaps:
            earliest_avail = min(prev_avail, avail)
            chosen_cue = cue if len(cue.text) > len(prev_cue.text) else prev_cue
            deduped[-1] = (chosen_cue, earliest_avail)
        else:
            deduped.append((cue, avail))
    return deduped


def _interval_length(intervals: list[tuple[float, float]]) -> float:
    merged = merge_intervals(intervals)
    return sum(max(0.0, b - a) for a, b in merged)


def _interval_intersection_length(
    a_intervals: list[tuple[float, float]],
    b_intervals: list[tuple[float, float]],
) -> float:
    a_merged = merge_intervals(a_intervals)
    b_merged = merge_intervals(b_intervals)
    total = 0.0
    for a0, a1 in a_merged:
        for b0, b1 in b_merged:
            lo = max(a0, b0)
            hi = min(a1, b1)
            if hi > lo:
                total += hi - lo
    return total


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    return round(float(np.percentile(np.asarray(values, dtype=np.float64), pct)), 4)


def run_continuous_playback_horizon(
    horizon_sec: float,
    ffmpeg_bin: str,
    wav_path: Path,
    transcriber: Transcriber,
    silero_vad_path: Path,
) -> dict[str, Any]:
    duration = CONTINUOUS_DURATION_SEC
    intervals: list[tuple[float, float]] = []
    tracked_cues: list[tuple[TimedCue, float]] = []

    worker_wall_sec = 0.0
    synced_playhead = 0.0
    chunk_count = 0
    total_decode_ms = 0.0
    total_vad_asr_ms = 0.0
    total_decoded_audio_sec = 0.0
    time_to_first_usable_sec: float | None = None
    peak_rss_this_run_mb = 0.0

    while True:
        job = plan_next_chunk(
            intervals=intervals,
            current_time=synced_playhead,
            duration=duration,
            horizon_sec=horizon_sec,
        )
        if job is None:
            if synced_playhead >= duration:
                break
            next_sync = (int(worker_wall_sec // SYNC_HEARTBEAT_SEC) + 1) * SYNC_HEARTBEAT_SEC
            if next_sync > duration:
                if synced_playhead < duration:
                    worker_wall_sec = duration
                    synced_playhead = duration
                    continue
                break
            worker_wall_sec = float(next_sync)
            synced_playhead = float(next_sync)
            continue

        start_sec, end_sec = job
        exec_res = _execute_real_chunk(
            ffmpeg_bin=ffmpeg_bin,
            wav_path=wav_path,
            start_sec=start_sec,
            end_sec=end_sec,
            transcriber=transcriber,
            silero_vad_path=silero_vad_path,
        )
        cur_rss, _ = _get_process_rss_mb()
        peak_rss_this_run_mb = max(peak_rss_this_run_mb, cur_rss)

        chunk_count += 1
        total_decode_ms += exec_res.decode_ms
        total_vad_asr_ms += exec_res.vad_asr_seg_ms
        total_decoded_audio_sec += exec_res.decoded_sec
        worker_wall_sec += exec_res.total_ms / 1000.0

        if exec_res.verified_end_sec > start_sec + MIN_VERIFIED_DECODE_SEC:
            intervals = merge_intervals([*intervals, (start_sec, exec_res.verified_end_sec)])
            tracked_cues = _merge_cues_with_arrival(
                tracked_cues,
                exec_res.cues,
                available_wall_sec=worker_wall_sec,
                max_start_sec=duration,
            )
            if time_to_first_usable_sec is None and tracked_cues:
                time_to_first_usable_sec = worker_wall_sec
        else:
            break

        latest_heartbeat = min(
            duration,
            float(int(worker_wall_sec // SYNC_HEARTBEAT_SEC) * SYNC_HEARTBEAT_SEC),
        )
        synced_playhead = max(synced_playhead, latest_heartbeat)

    total_cues = len(tracked_cues)
    missed_lateness: list[float] = []
    deadline_hits = 0
    for cue, avail_sec in tracked_cues:
        if avail_sec <= cue.start_sec:
            deadline_hits += 1
        else:
            missed_lateness.append(avail_sec - cue.start_sec)

    hit_rate = (deadline_hits / total_cues) if total_cues > 0 else 0.0
    total_pipeline_wall_sec = (total_decode_ms + total_vad_asr_ms) / 1000.0
    _, os_peak_rss_mb = _get_process_rss_mb()

    return {
        "horizon_sec": horizon_sec,
        "playback_duration_sec": duration,
        "chunk_count": chunk_count,
        "mean_chunk_decoded_sec": round(total_decoded_audio_sec / max(1, chunk_count), 2),
        "total_decoded_audio_sec": round(total_decoded_audio_sec, 2),
        "overlap_amplification_ratio": round(total_decoded_audio_sec / duration, 4),
        "total_cues": total_cues,
        "time_to_first_usable_caption_sec": round(time_to_first_usable_sec or 0.0, 4),
        "deadline_hit_count": deadline_hits,
        "deadline_miss_count": len(missed_lateness),
        "caption_deadline_hit_rate": round(hit_rate, 6),
        "caption_deadline_hit_rate_pct": round(hit_rate * 100.0, 2),
        "missed_cue_lateness_p50_sec": _percentile(missed_lateness, 50.0),
        "missed_cue_lateness_p95_sec": _percentile(missed_lateness, 95.0),
        "missed_cue_lateness_max_sec": round(max(missed_lateness), 4) if missed_lateness else 0.0,
        "total_decode_wall_sec": round(total_decode_ms / 1000.0, 4),
        "total_vad_asr_seg_wall_sec": round(total_vad_asr_ms / 1000.0, 4),
        "total_pipeline_wall_sec": round(total_pipeline_wall_sec, 4),
        "end_to_end_pipeline_rtf": round(total_pipeline_wall_sec / duration, 4),
        "raw_decoded_audio_rtf": round(
            total_pipeline_wall_sec / max(0.001, total_decoded_audio_sec), 4
        ),
        "working_set_peak_mb": round(peak_rss_this_run_mb, 2),
        "process_peak_rss_mb": os_peak_rss_mb,
    }


def _find_active_cue_linear(cues: list[TimedCue], target_sec: float) -> TimedCue | None:
    for cue in cues:
        if cue.start_sec <= target_sec <= cue.end_sec:
            return cue
        if cue.start_sec > target_sec:
            return cue
    return None


def _run_dwell_segment(
    start_playhead: float,
    dwell_sec: float,
    timeline_duration: float,
    horizon_sec: float,
    intervals: list[tuple[float, float]],
    cues: list[TimedCue],
    ffmpeg_bin: str,
    wav_path: Path,
    transcriber: Transcriber,
    silero_vad_path: Path,
) -> tuple[list[tuple[float, float]], list[TimedCue], float, float, int]:
    worker_elapsed = 0.0
    synced_offset = 0.0
    first_chunk_recovery_sec: float | None = None
    decoded_audio_sec = 0.0
    chunks_run = 0

    while True:
        cur_playhead = min(timeline_duration, start_playhead + synced_offset)
        job = plan_next_chunk(
            intervals=intervals,
            current_time=cur_playhead,
            duration=timeline_duration,
            horizon_sec=horizon_sec,
        )
        if job is None:
            next_offset = (int(worker_elapsed // SYNC_HEARTBEAT_SEC) + 1) * SYNC_HEARTBEAT_SEC
            if next_offset > dwell_sec:
                break
            worker_elapsed = float(next_offset)
            synced_offset = float(next_offset)
            continue

        start_sec, end_sec = job
        exec_res = _execute_real_chunk(
            ffmpeg_bin=ffmpeg_bin,
            wav_path=wav_path,
            start_sec=start_sec,
            end_sec=end_sec,
            transcriber=transcriber,
            silero_vad_path=silero_vad_path,
        )
        chunks_run += 1
        decoded_audio_sec += exec_res.decoded_sec
        worker_elapsed += exec_res.total_ms / 1000.0

        if exec_res.verified_end_sec > start_sec + MIN_VERIFIED_DECODE_SEC:
            intervals = merge_intervals([*intervals, (start_sec, exec_res.verified_end_sec)])
            cues = merge_timed_cues(cues, exec_res.cues)
            if first_chunk_recovery_sec is None:
                first_chunk_recovery_sec = worker_elapsed

        if worker_elapsed > dwell_sec:
            break
        synced_offset = max(
            synced_offset,
            float(int(worker_elapsed // SYNC_HEARTBEAT_SEC) * SYNC_HEARTBEAT_SEC),
        )

    return intervals, cues, (first_chunk_recovery_sec or 0.0), decoded_audio_sec, chunks_run


def run_seek_stress_horizon(
    horizon_sec: float,
    timeline_duration: float,
    ffmpeg_bin: str,
    wav_path: Path,
    transcriber: Transcriber,
    silero_vad_path: Path,
) -> dict[str, Any]:
    dwell_sec = 15.0
    sessions = [
        {
            "session_id": "episode_A",
            "initial_start_sec": 0.0,
            "uncached_jumps": [455.0, 300.0, 150.0],
            "warm_jumps": [460.0, 305.0],
        },
        {
            "session_id": "episode_B",
            "initial_start_sec": 20.0,
            "uncached_jumps": [410.0, 210.0],
            "warm_jumps": [],
        },
    ]

    cold_recovery_secs: list[float] = []
    warm_latency_ms: list[float] = []
    jump_records: list[dict[str, Any]] = []

    total_unique_transcribed_sec = 0.0
    total_watched_covered_sec = 0.0
    total_decoded_with_overlap_sec = 0.0
    total_seek_chunks = 0

    for session in sessions:
        intervals: list[tuple[float, float]] = []
        cues: list[TimedCue] = []
        watched: list[tuple[float, float]] = []

        init_t = float(session["initial_start_sec"])
        watched.append((init_t, init_t + dwell_sec))
        intervals, cues, _, dec_sec, n_chunks = _run_dwell_segment(
            start_playhead=init_t,
            dwell_sec=dwell_sec,
            timeline_duration=timeline_duration,
            horizon_sec=horizon_sec,
            intervals=intervals,
            cues=cues,
            ffmpeg_bin=ffmpeg_bin,
            wav_path=wav_path,
            transcriber=transcriber,
            silero_vad_path=silero_vad_path,
        )
        total_decoded_with_overlap_sec += dec_sec
        total_seek_chunks += n_chunks

        for target_sec in session["uncached_jumps"]:
            target = float(target_sec)
            cov_before = covered_until(intervals, target)
            assert cov_before <= target + 0.01, (
                f"Expected uncached jump at {target}s for H={horizon_sec}s, "
                f"but already covered until {cov_before}s!"
            )
            watched.append((target, target + dwell_sec))
            intervals, cues, recovery_sec, dec_sec, n_chunks = _run_dwell_segment(
                start_playhead=target,
                dwell_sec=dwell_sec,
                timeline_duration=timeline_duration,
                horizon_sec=horizon_sec,
                intervals=intervals,
                cues=cues,
                ffmpeg_bin=ffmpeg_bin,
                wav_path=wav_path,
                transcriber=transcriber,
                silero_vad_path=silero_vad_path,
            )
            cold_recovery_secs.append(recovery_sec)
            total_decoded_with_overlap_sec += dec_sec
            total_seek_chunks += n_chunks
            jump_records.append(
                {
                    "session_id": session["session_id"],
                    "jump_type": "cold_uncached",
                    "target_sec": target,
                    "recovery_sec": round(recovery_sec, 4),
                    "chunks_executed_during_dwell": n_chunks,
                }
            )

        for target_sec in session["warm_jumps"]:
            target = float(target_sec)
            cov_before = covered_until(intervals, target)
            assert cov_before >= target + 5.0, (
                f"Expected warm-cached jump at {target}s for H={horizon_sec}s, "
                f"but covered_until={cov_before}s!"
            )
            watched.append((target, target + 5.0))
            reps = 200
            t0 = time.perf_counter()
            found_cue: TimedCue | None = None
            for _ in range(reps):
                _ = covered_until(intervals, target)
                found_cue = _find_active_cue_linear(cues, target)
            avg_ms = ((time.perf_counter() - t0) * 1000.0) / reps
            warm_latency_ms.append(avg_ms)
            jump_records.append(
                {
                    "session_id": session["session_id"],
                    "jump_type": "warm_cache",
                    "target_sec": target,
                    "warm_lookup_ms": round(avg_ms, 5),
                    "cue_available_immediately": found_cue is not None,
                }
            )

        sess_unique = _interval_length(intervals)
        sess_watched_cov = _interval_intersection_length(intervals, watched)
        total_unique_transcribed_sec += sess_unique
        total_watched_covered_sec += sess_watched_cov

    wasted_sec = max(0.0, total_unique_transcribed_sec - total_watched_covered_sec)
    wasted_ratio = (
        wasted_sec / total_unique_transcribed_sec if total_unique_transcribed_sec > 0.0 else 0.0
    )

    return {
        "horizon_sec": horizon_sec,
        "uncached_jump_count": len(cold_recovery_secs),
        "warm_cache_jump_count": len(warm_latency_ms),
        "dwell_sec_per_stop": dwell_sec,
        "cold_seek_recovery_p50_sec": _percentile(cold_recovery_secs, 50.0),
        "cold_seek_recovery_p95_sec": _percentile(cold_recovery_secs, 95.0),
        "cold_seek_recovery_mean_sec": round(float(np.mean(cold_recovery_secs)), 4),
        "warm_cache_seek_latency_p50_ms": round(float(np.percentile(warm_latency_ms, 50.0)), 5),
        "warm_cache_seek_latency_mean_ms": round(float(np.mean(warm_latency_ms)), 5),
        "unique_transcribed_audio_sec": round(total_unique_transcribed_sec, 2),
        "watched_covered_audio_sec": round(total_watched_covered_sec, 2),
        "wasted_speculative_audio_sec": round(wasted_sec, 2),
        "wasted_speculative_audio_ratio": round(wasted_ratio, 4),
        "wasted_speculative_audio_pct": round(wasted_ratio * 100.0, 2),
        "total_decoded_with_overlap_sec": round(total_decoded_with_overlap_sec, 2),
        "total_chunks_executed": total_seek_chunks,
        "jumps": jump_records,
    }


def main() -> None:
    wav_path, timeline_meta = ensure_fleurs_stitched_timeline()
    ffmpeg_bin = resolve_ffmpeg_binary()

    print(
        f"[lookahead-bench] Initializing SenseVoiceSmall-int8 "
        f"(threads={NUM_THREADS}) + Silero VAD...",
        flush=True,
    )
    model_paths, transcriber = create_transcriber(
        engine="sensevoice",
        models_root=MODELS_ROOT,
        num_threads=NUM_THREADS,
        language="zh",
    )

    warm_samples = _extract_local_slice_ffmpeg(ffmpeg_bin, wav_path, 1.5, 4.0)
    _ = transcribe_pcm_to_cues(
        samples=warm_samples,
        chunk_start_sec=1.5,
        transcriber=transcriber,
        silero_vad_path=model_paths.silero_vad,
        language="zh",
    )

    horizon_results: dict[str, Any] = {}
    timeline_dur = float(timeline_meta["total_duration_sec"])

    for horizon_sec in HORIZONS_SEC:
        label = f"{int(horizon_sec)}s"
        print(f"[lookahead-bench] === Horizon {label} ===", flush=True)
        cont = run_continuous_playback_horizon(
            horizon_sec=horizon_sec,
            ffmpeg_bin=ffmpeg_bin,
            wav_path=wav_path,
            transcriber=transcriber,
            silero_vad_path=model_paths.silero_vad,
        )
        print(
            f"  [continuous 0->300s] chunks={cont['chunk_count']}, "
            f"TTFC={cont['time_to_first_usable_caption_sec']:.3f}s, "
            f"deadline_hit={cont['caption_deadline_hit_rate_pct']:.2f}% "
            f"({cont['deadline_hit_count']}/{cont['total_cues']}), "
            f"missed_p50/p95={cont['missed_cue_lateness_p50_sec']:.3f}s/"
            f"{cont['missed_cue_lateness_p95_sec']:.3f}s, "
            f"pipe_RTF={cont['end_to_end_pipeline_rtf']:.4f}, "
            f"overlap_amp={cont['overlap_amplification_ratio']:.2f}x, "
            f"RSS={cont['process_peak_rss_mb']:.1f}MB",
            flush=True,
        )

        seek = run_seek_stress_horizon(
            horizon_sec=horizon_sec,
            timeline_duration=timeline_dur,
            ffmpeg_bin=ffmpeg_bin,
            wav_path=wav_path,
            transcriber=transcriber,
            silero_vad_path=model_paths.silero_vad,
        )
        print(
            f"  [seek stress] cold_p50/p95={seek['cold_seek_recovery_p50_sec']:.3f}s/"
            f"{seek['cold_seek_recovery_p95_sec']:.3f}s, "
            f"warm_p50={seek['warm_cache_seek_latency_p50_ms']:.4f}ms, "
            f"wasted={seek['wasted_speculative_audio_pct']:.1f}% "
            f"({seek['wasted_speculative_audio_sec']:.1f}s/{seek['unique_transcribed_audio_sec']:.1f}s)",
            flush=True,
        )

        horizon_results[label] = {
            "horizon_sec": horizon_sec,
            "continuous_cold_start": cont,
            "mid_video_seek_stress": seek,
        }

    _, final_peak_rss_mb = _get_process_rss_mb()
    provenance = collect_environment_provenance(models_root=MODELS_ROOT, repo_root=REPO_ROOT)

    report = {
        "benchmark": "local_hardware_lookahead_deadline_and_seek",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "hardware_and_config": {
            "cpu_model": _get_cpu_brand_string(),
            "logical_cpus": os.cpu_count() or 0,
            "asr_num_threads": NUM_THREADS,
            "asr_model": model_paths.model_name,
            "vad_model": "silero_vad.onnx",
            "initial_chunk_sec": INITIAL_CHUNK_SEC,
            "steady_chunk_sec": STEADY_CHUNK_SEC,
            "boundary_overlap_sec": BOUNDARY_OVERLAP_SEC,
            "sync_heartbeat_sec": SYNC_HEARTBEAT_SEC,
            "continuous_playback_duration_sec": CONTINUOUS_DURATION_SEC,
            "peak_process_rss_mb": final_peak_rss_mb,
        },
        "audio_timeline": timeline_meta,
        "provenance": provenance.model_dump(),
        "horizons": horizon_results,
    }

    OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"[lookahead-bench] Wrote {OUTPUT_PATH}", flush=True)


if __name__ == "__main__":
    main()
