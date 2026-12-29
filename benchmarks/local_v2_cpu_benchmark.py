from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import math
import os
import platform
import re
import subprocess
import sys
import tarfile
import time
import unicodedata
import urllib.request
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import modal

APP_NAME = "pinyinstream-v2-cpu-bench"
VOLUME_NAME = "pinyinstream-asr-bench"
RUN_ID = "cjk_asr_v2_cpu"
VOL_PATH = Path("/vol")

REPO_ROOT = Path(__file__).resolve().parent.parent
V1_RESULTS_GZ = REPO_ROOT / "docs" / "benchmarks" / "results" / "asr_results.jsonl.gz"
ENV_JSON_PATH = REPO_ROOT / "docs" / "benchmarks" / "environment.json"

OUT_VAD_GZ = REPO_ROOT / "docs" / "benchmarks" / "results" / "v2_vad_retest.jsonl.gz"
OUT_PARAFORMER_GZ = REPO_ROOT / "docs" / "benchmarks" / "results" / "v2_paraformer_zh.jsonl.gz"
OUT_VOCAL_GZ = REPO_ROOT / "docs" / "benchmarks" / "results" / "v2_vocal_music.jsonl.gz"
OUT_SUMMARY_JSON = REPO_ROOT / "docs" / "benchmarks" / "results" / "v2_local_summary.json"
OUT_TELEM_CACHE = Path(__file__).resolve().parent / ".cache" / "v2_modal_telemetry.json"
OUT_VAD_PNG = REPO_ROOT / "docs" / "benchmarks" / "assets" / "v2_vad_recovery.png"
OUT_VOCAL_PNG = REPO_ROOT / "docs" / "benchmarks" / "assets" / "v2_vocal_vs_instrumental.png"

DATASET_SEED = 20261229
TARGET_SR = 16_000
ACTIVE_SPEECH_THRESHOLD_DB = -35.0
NUM_THREADS = 4
CPU_CORE_HOURLY_USD_ESTIMATE = 0.0472

SENSEVOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
PARAFORMER_ARCHIVE_NAME = "sherpa-onnx-paraformer-zh-int8-2025-10-07.tar.bz2"
PARAFORMER_DIR_NAME = "sherpa-onnx-paraformer-zh-int8-2025-10-07"
PARAFORMER_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    f"{PARAFORMER_ARCHIVE_NAME}"
)

MUSAN_MIRROR_URLS: tuple[str, ...] = (
    "https://openslr.trmal.net/resources/17/musan.tar.gz",
    "https://openslr.elda.org/resources/17/musan.tar.gz",
)

LANG_ORDER: tuple[str, ...] = ("zh", "ja", "ko")
V2A_SNRS: tuple[int | None, ...] = (None, 5, 0)
V2B_SNRS: tuple[int | None, ...] = (None, 20, 10, 5, 0, -5)
V2C_SNRS: tuple[int, ...] = (10, 5, 0)

SNR_LABELS: dict[int | None, str] = {
    None: "Clean",
    20: "+20 dB",
    10: "+10 dB",
    5: "+5 dB",
    0: "0 dB",
    -5: "-5 dB",
}

SENSEVOICE_TAG_RE = re.compile(r"<\|[^|]+\|>")

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=False)

cpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "libsndfile1")
    .pip_install(
        "numpy>=2.1.0",
        "requests>=2.32.0",
        "soundfile>=0.12.1",
        "sherpa-onnx>=1.10.30",
    )
    .env({"PYTHONUNBUFFERED": "1"})
)


def _clean_sensevoice_text(raw: str) -> str:
    return SENSEVOICE_TAG_RE.sub("", raw).strip()


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _snr_tag(snr_db: int | None) -> str:
    if snr_db is None:
        return "clean"
    return f"snr_{snr_db:+d}db".replace("+", "p").replace("-", "m")


def _estimate_cpu_usd(cpu_count: float, wall_sec: float) -> float:
    return round((wall_sec / 3600.0) * cpu_count * CPU_CORE_HOURLY_USD_ESTIMATE, 6)


def _resample_to_16k_mono(samples: Any, sr: int) -> Any:
    import numpy as np

    arr = np.asarray(samples, dtype=np.float32)
    if arr.ndim == 2:
        arr = arr.mean(axis=1, dtype=np.float32)
    if sr == TARGET_SR:
        return arr
    target_len = max(1, int(round(arr.shape[0] * TARGET_SR / sr)))
    src_pos = np.linspace(0.0, float(arr.shape[0] - 1), num=target_len, dtype=np.float64)
    return np.interp(src_pos, np.arange(arr.shape[0], dtype=np.float64), arr.astype(np.float64)).astype(
        np.float32
    )


def _active_speech_mask(speech: Any, sr: int = TARGET_SR, threshold_db: float = ACTIVE_SPEECH_THRESHOLD_DB) -> Any:
    import numpy as np

    n = speech.shape[0]
    frame_len = int(0.020 * sr)
    hop_len = int(0.010 * sr)
    if n < frame_len:
        return np.ones(n, dtype=bool)
    num_frames = 1 + (n - frame_len) // hop_len
    frame_rms = np.empty(num_frames, dtype=np.float64)
    for i in range(num_frames):
        seg = speech[i * hop_len : i * hop_len + frame_len]
        frame_rms[i] = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
    peak_rms = float(np.max(frame_rms))
    if peak_rms <= 1e-12:
        return np.ones(n, dtype=bool)
    thresh = peak_rms * (10.0 ** (threshold_db / 20.0))
    mask = np.zeros(n, dtype=bool)
    for i in range(num_frames):
        if frame_rms[i] >= thresh:
            mask[i * hop_len : i * hop_len + frame_len] = True
    if not np.any(mask):
        return np.ones(n, dtype=bool)
    return mask


def _extract_music_excerpt(music: Any, length: int, start_sample: int) -> Any:
    import numpy as np

    m_len = music.shape[0]
    if m_len == 0:
        raise ValueError("Empty music track")
    if length <= m_len:
        start = start_sample % m_len
        if start + length <= m_len:
            return music[start : start + length].copy()
        first = music[start:]
        rem = length - first.shape[0]
        return np.concatenate([first, music[:rem]])
    repeats = math.ceil((start_sample + length) / m_len) + 1
    tiled = np.tile(music, repeats)
    start = start_sample % m_len
    return tiled[start : start + length].copy()


def _mix_speech_and_music(
    speech: Any,
    music_track: Any,
    music_start_sample: int,
    target_snr_db: int | None,
) -> tuple[Any, float | None, float | None, float]:
    import numpy as np

    s = speech.astype(np.float64)
    if target_snr_db is None:
        peak = float(np.max(np.abs(s))) if s.size else 0.0
        gain = 0.99 / peak if peak > 0.99 else 1.0
        return (s * gain).astype(np.float32), None, None, round(gain, 6)

    mask = _active_speech_mask(s)
    p_s = float(np.mean(s[mask] ** 2))
    if p_s <= 1e-12:
        p_s = float(np.mean(s**2))
    excerpt = _extract_music_excerpt(music_track, s.shape[0], music_start_sample).astype(np.float64)
    p_m = float(np.mean(excerpt**2))
    if p_m <= 1e-10:
        excerpt = _extract_music_excerpt(music_track, s.shape[0], 0).astype(np.float64)
        p_m = float(np.mean(excerpt**2))
    alpha = math.sqrt(p_s / (p_m * (10.0 ** (target_snr_db / 10.0))))
    m_scaled = alpha * excerpt
    mixed = s + m_scaled
    peak = float(np.max(np.abs(mixed))) if mixed.size else 0.0
    gain = 0.99 / peak if peak > 0.99 else 1.0
    mixed_out = mixed * gain
    s_out = s * gain
    m_out = m_scaled * gain
    p_s_out = float(np.mean(s_out[mask] ** 2))
    p_m_out_global = float(np.mean(m_out**2))
    p_m_out_active = float(np.mean(m_out[mask] ** 2))
    achieved_snr = 10.0 * math.log10(p_s_out / max(p_m_out_global, 1e-15))
    achieved_active_snr = 10.0 * math.log10(p_s_out / max(p_m_out_active, 1e-15))
    return (
        mixed_out.astype(np.float32),
        round(achieved_snr, 4),
        round(achieved_active_snr, 4),
        round(gain, 6),
    )


def _apply_ffmpeg_decode_none(samples: Any) -> tuple[Any, float, str]:
    import numpy as np
    import soundfile as sf

    wav_buf = io.BytesIO()
    sf.write(wav_buf, samples, TARGET_SR, subtype="PCM_16", format="WAV")
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-f",
        "wav",
        "-i",
        "pipe:0",
        "-vn",
        "-ac",
        "1",
        "-ar",
        str(TARGET_SR),
        "-f",
        "s16le",
        "pipe:1",
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, input=wav_buf.getvalue(), capture_output=True, timeout=60, check=False)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        return np.empty(0, dtype=np.float32), elapsed_ms, err or f"ffmpeg rc={proc.returncode}"
    usable = (len(proc.stdout) // 2) * 2
    decoded = np.frombuffer(proc.stdout[:usable], dtype=np.int16).astype(np.float32) / 32768.0
    return decoded, elapsed_ms, ""


def _parse_musan_annotations(text: str) -> dict[str, dict[str, str]]:
    parsed: dict[str, dict[str, str]] = {}
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        if len(parts) < 3:
            continue
        parsed[parts[0]] = {
            "genre": parts[1],
            "vocals": parts[2].upper(),
            "artist": " ".join(parts[3:]) if len(parts) > 3 else "",
        }
    return parsed


@app.function(
    image=cpu_image,
    cpu=4.0,
    memory=8192,
    timeout=900,
    volumes={str(VOL_PATH): vol},
)
def prepare_v2_assets() -> dict[str, Any]:
    import numpy as np
    import requests
    import soundfile as sf

    t0 = time.perf_counter()
    vol.reload()

    models_root = VOL_PATH / "models"
    para_dir = models_root / PARAFORMER_DIR_NAME
    para_meta_path = models_root / f"{PARAFORMER_DIR_NAME}.meta.json"

    # 1. Ensure Paraformer-zh int8 model is cached on volume.
    if para_meta_path.exists() and para_dir.exists():
        para_meta = json.loads(para_meta_path.read_text(encoding="utf-8"))
        print(f"[prep-v2] Reusing cached Paraformer: {para_meta['model_filename']}", flush=True)
    else:
        archive_path = models_root / PARAFORMER_ARCHIVE_NAME
        if not archive_path.exists():
            print(f"[prep-v2] Downloading {PARAFORMER_URL}", flush=True)
            tmp = archive_path.with_suffix(".part")
            urllib.request.urlretrieve(PARAFORMER_URL, tmp)
            tmp.replace(archive_path)
        archive_sha = _sha256_file(archive_path)
        archive_size = archive_path.stat().st_size
        print(f"[prep-v2] Extracting {PARAFORMER_ARCHIVE_NAME} ({archive_size/1e6:.1f} MB)", flush=True)
        with tarfile.open(archive_path, "r:bz2") as tar:
            tar.extractall(path=models_root, filter="data")
        archive_path.unlink(missing_ok=True)
        model_cands = sorted(para_dir.glob("*model*.onnx"))
        int8_cands = [p for p in model_cands if "int8" in p.name]
        model_path = int8_cands[0] if int8_cands else model_cands[0]
        tokens_path = para_dir / "tokens.txt"
        para_meta = {
            "model_key": "paraformer_zh_int8",
            "archive_name": PARAFORMER_ARCHIVE_NAME,
            "source_url": PARAFORMER_URL,
            "archive_size_bytes": archive_size,
            "archive_sha256": archive_sha,
            "model_filename": model_path.name,
            "model_rel_path": f"models/{PARAFORMER_DIR_NAME}/{model_path.name}",
            "model_sha256": _sha256_file(model_path),
            "tokens_rel_path": f"models/{PARAFORMER_DIR_NAME}/tokens.txt",
            "tokens_sha256": _sha256_file(tokens_path),
        }
        para_meta_path.write_text(json.dumps(para_meta, indent=2), encoding="utf-8")

    # 2. Ensure 8 MUSAN vocals=Y tracks are extracted and paired deterministically.
    datasets_root = VOL_PATH / "datasets"
    vocal_manifest_path = datasets_root / "v2_vocal_manifest.json"
    if vocal_manifest_path.exists():
        vocal_manifest = json.loads(vocal_manifest_path.read_text(encoding="utf-8"))
        if len(vocal_manifest.get("vocal_tracks", [])) == 8:
            print("[prep-v2] Reusing cached v2_vocal_manifest.json (8 vocals=Y tracks)", flush=True)
            vol.commit()
            wall_sec = round(time.perf_counter() - t0, 3)
            return {
                "paraformer_meta": para_meta,
                "vocal_tracks": vocal_manifest["vocal_tracks"],
                "wall_sec": wall_sec,
                "estimated_usd": _estimate_cpu_usd(4.0, wall_sec),
                "reused_vocal": True,
            }

    v1_manifest = json.loads((datasets_root / "benchmark_manifest.json").read_text(encoding="utf-8"))
    vocal_dir = datasets_root / "music_vocal_8"
    vocal_dir.mkdir(parents=True, exist_ok=True)
    tmp_dir = Path("/tmp/musan_vocal_cands")
    tmp_dir.mkdir(parents=True, exist_ok=True)

    fma_ann: dict[str, dict[str, str]] = {}
    candidates: list[dict[str, Any]] = []
    used_url = ""

    for url in MUSAN_MIRROR_URLS:
        print(f"[prep-v2] Streaming MUSAN music/fma/ vocals=Y from {url}", flush=True)
        try:
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                r.raw.decode_content = False
                used_url = url
                with tarfile.open(fileobj=r.raw, mode="r|gz") as tf:
                    for member in tf:
                        name = member.name.lstrip("./")
                        if (
                            name.startswith("musan/music/fma-western-art")
                            or name.startswith("musan/music/hd-classical")
                            or name.startswith("musan/music/jamendo")
                            or name.startswith("musan/noise")
                            or name.startswith("musan/speech")
                        ):
                            print(f"[prep-v2] Reached {name}; stopping MUSAN stream.", flush=True)
                            break
                        if not name.startswith("musan/music/fma/") or not member.isfile():
                            continue
                        fname = name.split("/")[-1]
                        if fname == "ANNOTATIONS":
                            fobj = tf.extractfile(member)
                            if fobj is not None:
                                fma_ann = _parse_musan_annotations(fobj.read().decode("utf-8", errors="replace"))
                                total_y = sum(1 for v in fma_ann.values() if v["vocals"] == "Y")
                                print(f"[prep-v2] Parsed {len(fma_ann)} FMA annotations (vocals=Y={total_y})", flush=True)
                        elif fname.endswith(".wav") and fma_ann and member.size >= 32_000 * 30:
                            track_id = Path(fname).stem
                            meta = fma_ann.get(track_id)
                            if not meta or meta.get("vocals") != "Y":
                                continue
                            fobj = tf.extractfile(member)
                            if fobj is None:
                                continue
                            raw_wav = fobj.read()
                            out_path = tmp_dir / fname
                            out_path.write_bytes(raw_wav)
                            candidates.append(
                                {
                                    "track_id": track_id,
                                    "musan_rel_path": name,
                                    "tmp_path": out_path,
                                    "raw_sha256": _sha256_bytes(raw_wav),
                                    "genre": meta.get("genre", "fma"),
                                    "artist": meta.get("artist", ""),
                                    "vocals": "Y",
                                }
                            )
                            if len(candidates) >= 24:
                                print(f"[prep-v2] Collected {len(candidates)} vocals=Y candidates.", flush=True)
                                break
            if len(candidates) >= 8:
                break
        except Exception as exc:
            print(f"[prep-v2] Mirror {url} failed: {exc}", flush=True)

    vocal_pool: list[dict[str, Any]] = []
    for item in candidates:
        try:
            arr, sr = sf.read(str(item["tmp_path"]), dtype="float32")
        except Exception:
            continue
        mono_16k = _resample_to_16k_mono(arr, int(sr))
        if mono_16k.size < 30 * TARGET_SR or not np.all(np.isfinite(mono_16k)):
            continue
        n_win = mono_16k.shape[0] // TARGET_SR
        win_rms = np.array(
            [
                float(np.sqrt(np.mean(mono_16k[i * TARGET_SR : (i + 1) * TARGET_SR].astype(np.float64) ** 2)))
                for i in range(n_win)
            ],
            dtype=np.float64,
        )
        if float(np.median(win_rms)) < 1e-3:
            continue
        spec_len = min(mono_16k.size, 30 * TARGET_SR)
        spec = np.abs(np.fft.rfft(mono_16k[:spec_len])) ** 2
        freqs = np.fft.rfftfreq(spec_len, d=1.0 / TARGET_SR)
        mid_ratio = float(np.sum(spec[(freqs >= 300) & (freqs <= 3400)])) / (float(np.sum(spec)) + 1e-12)
        dynamic_cv = float(np.std(win_rms) / (np.mean(win_rms) + 1e-12))
        vocal_pool.append(
            {
                **item,
                "duration_sec": round(float(mono_16k.shape[0]) / TARGET_SR, 3),
                "mid_band_ratio": round(mid_ratio, 4),
                "dynamic_cv": round(dynamic_cv, 4),
                "samples": mono_16k,
            }
        )

    if len(vocal_pool) < 8:
        raise RuntimeError(f"Expected >= 8 valid vocals=Y tracks, got {len(vocal_pool)}")

    selected: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    by_genre: dict[str, list[dict[str, Any]]] = {}
    for tr in vocal_pool:
        by_genre.setdefault(tr["genre"], []).append(tr)
    for g in sorted(by_genre.keys()):
        by_genre[g].sort(key=lambda x: (x["dynamic_cv"], x["mid_band_ratio"], x["track_id"]))

    round_idx = 0
    while len(selected) < 8:
        added = False
        for g in sorted(by_genre.keys()):
            grp = by_genre[g]
            if round_idx < len(grp):
                cand = grp[round_idx // 2] if round_idx % 2 == 0 else grp[-(1 + round_idx // 2)]
                if cand["track_id"] not in used_ids:
                    used_ids.add(cand["track_id"])
                    selected.append(cand)
                    added = True
                    if len(selected) >= 8:
                        break
        if not added:
            break
        round_idx += 1

    vocal_tracks_meta: list[dict[str, Any]] = []
    vocal_samples: list[Any] = []
    for idx, tr in enumerate(selected):
        wav_rel = f"music_vocal_8/musan_vocal_{idx:02d}_{tr['track_id']}.wav"
        wav_abs = datasets_root / wav_rel
        sf.write(str(wav_abs), tr["samples"], TARGET_SR, subtype="PCM_16")
        vocal_samples.append(tr["samples"])
        vocal_tracks_meta.append(
            {
                "track_index": idx,
                "track_id": tr["track_id"],
                "musan_rel_path": tr["musan_rel_path"],
                "subdir": "fma",
                "genre": tr["genre"],
                "vocals": "Y",
                "artist": tr["artist"],
                "duration_sec": tr["duration_sec"],
                "mid_band_ratio": tr["mid_band_ratio"],
                "dynamic_cv": tr["dynamic_cv"],
                "wav_rel_path": wav_rel,
                "wav_sha256": _sha256_file(wav_abs),
                "source_raw_sha256": tr["raw_sha256"],
            }
        )

    rng_vocal = np.random.default_rng(DATASET_SEED + 101)
    assignments: dict[str, dict[str, Any]] = {}
    for u_idx, utt in enumerate(v1_manifest["utterances"]):
        vt_idx = u_idx % len(vocal_tracks_meta)
        vm_arr = vocal_samples[vt_idx]
        u_samples = int(round(utt["audio_sec"] * TARGET_SR))
        max_start = max(1, vm_arr.shape[0] - u_samples - TARGET_SR)
        chosen_start = 0
        for _ in range(20):
            cand_start = int(rng_vocal.integers(0, max_start))
            excerpt = _extract_music_excerpt(vm_arr, u_samples, cand_start)
            if float(np.sqrt(np.mean(excerpt.astype(np.float64) ** 2))) >= 5e-3:
                chosen_start = cand_start
                break
        assignments[utt["utterance_id"]] = {
            "vocal_track_index": vt_idx,
            "vocal_track_id": vocal_tracks_meta[vt_idx]["track_id"],
            "vocal_start_sample": chosen_start,
        }

    vocal_manifest = {
        "schema_version": "2.0",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "musan_source_url": used_url,
        "vocal_tracks": vocal_tracks_meta,
        "utterance_assignments": assignments,
    }
    vocal_manifest_path.write_text(json.dumps(vocal_manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    vol.commit()

    wall_sec = round(time.perf_counter() - t0, 3)
    return {
        "paraformer_meta": para_meta,
        "vocal_tracks": vocal_tracks_meta,
        "wall_sec": wall_sec,
        "estimated_usd": _estimate_cpu_usd(4.0, wall_sec),
        "reused_vocal": False,
    }


def _run_v330_vad_and_transcribe(
    samples: Any,
    recognizer: Any,
    silero_vad_path: Path,
    language: str,
) -> tuple[str, float, float, int, float]:
    import numpy as np
    import sherpa_onnx

    window_size = 512
    if samples.size < window_size:
        return "", 0.0, 0.0, 0, 0.0

    t_vad0 = time.perf_counter()
    vad_cfg = sherpa_onnx.VadModelConfig()
    vad_cfg.silero_vad.model = str(silero_vad_path)
    vad_cfg.silero_vad.threshold = 0.30
    vad_cfg.silero_vad.min_silence_duration = 0.35
    vad_cfg.silero_vad.min_speech_duration = 0.20
    vad_cfg.silero_vad.max_speech_duration = 12.0
    vad_cfg.silero_vad.window_size = window_size
    vad_cfg.sample_rate = TARGET_SR
    vad_cfg.num_threads = 1
    vad = sherpa_onnx.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=60.0)

    offset = 0
    while offset + window_size <= samples.size:
        vad.accept_waveform(samples[offset : offset + window_size].tolist())
        offset += window_size
    vad.flush()

    segments: list[Any] = []
    while not vad.empty():
        seg = np.asarray(vad.front.samples, dtype=np.float32)
        vad.pop()
        if seg.size >= int(0.18 * TARGET_SR):
            segments.append(seg)
    vad_ms = (time.perf_counter() - t_vad0) * 1000.0

    retained_sec = sum(float(s.size) / TARGET_SR for s in segments)
    if not segments:
        return "", vad_ms, 0.0, 0, 0.0

    t_asr0 = time.perf_counter()
    parts: list[str] = []
    for seg in segments:
        stream = recognizer.create_stream()
        stream.accept_waveform(TARGET_SR, seg.tolist())
        recognizer.decode_stream(stream)
        txt = _clean_sensevoice_text(str(stream.result.text))
        if txt:
            parts.append(txt)
    transcribe_ms = (time.perf_counter() - t_asr0) * 1000.0
    sep = " " if language == "ko" else ""
    return sep.join(parts).strip(), vad_ms, transcribe_ms, len(segments), round(retained_sec, 4)


@app.function(
    image=cpu_image,
    cpu=4.0,
    memory=8192,
    timeout=900,
    max_containers=8,
    retries=2,
    volumes={str(VOL_PATH): vol},
)
def run_v2_shard(spec: dict[str, Any]) -> dict[str, Any]:
    import sherpa_onnx
    import soundfile as sf

    t_wall0 = time.perf_counter()
    vol.reload()

    shard_id = spec["shard_id"]
    experiment = spec["experiment"]
    language = spec["language"]
    snr_db = spec["snr_db"]
    model_key = spec["model"]
    vad_mode = spec["vad_mode"]
    music_type = spec["music_type"]

    datasets_root = VOL_PATH / "datasets"
    models_root = VOL_PATH / "models"
    manifest = json.loads((datasets_root / "benchmark_manifest.json").read_text(encoding="utf-8"))

    if model_key == "paraformer_zh_int8":
        para_meta = json.loads((models_root / f"{PARAFORMER_DIR_NAME}.meta.json").read_text(encoding="utf-8"))
        recognizer = sherpa_onnx.OfflineRecognizer.from_paraformer(
            paraformer=str(VOL_PATH / para_meta["model_rel_path"]),
            tokens=str(VOL_PATH / para_meta["tokens_rel_path"]),
            num_threads=NUM_THREADS,
            sample_rate=TARGET_SR,
            provider="cpu",
        )
    else:
        sv_dir = models_root / SENSEVOICE_DIR_NAME
        recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
            model=str(sv_dir / "model.int8.onnx"),
            tokens=str(sv_dir / "tokens.txt"),
            num_threads=NUM_THREADS,
            sample_rate=TARGET_SR,
            provider="cpu",
            language=language,
            use_itn=True,
        )

    silero_vad_path = models_root / "silero_vad.onnx"

    vocal_assignments: dict[str, dict[str, Any]] = {}
    music_cache: dict[int, Any] = {}
    if music_type == "vocal":
        v_manifest = json.loads((datasets_root / "v2_vocal_manifest.json").read_text(encoding="utf-8"))
        vocal_assignments = v_manifest["utterance_assignments"]
        for tr in v_manifest["vocal_tracks"]:
            arr, _ = sf.read(str(datasets_root / tr["wav_rel_path"]), dtype="float32")
            music_cache[int(tr["track_index"])] = arr
    else:
        for tr in manifest["music_tracks"]:
            arr, _ = sf.read(str(datasets_root / tr["wav_rel_path"]), dtype="float32")
            music_cache[int(tr["track_index"])] = arr

    target_utts = [u for u in manifest["utterances"] if u["language"] == language]

    # Warmup
    if target_utts:
        w_arr, _ = sf.read(str(datasets_root / target_utts[0]["wav_rel_path"]), dtype="float32")
        ws = recognizer.create_stream()
        ws.accept_waveform(TARGET_SR, w_arr[: min(w_arr.size, TARGET_SR)].tolist())
        recognizer.decode_stream(ws)

    rows: list[dict[str, Any]] = []
    total_audio_sec = 0.0
    for idx, utt in enumerate(target_utts):
        speech_arr, _ = sf.read(str(datasets_root / utt["wav_rel_path"]), dtype="float32")
        audio_sec = float(speech_arr.shape[0]) / TARGET_SR
        total_audio_sec += audio_sec

        if music_type == "vocal":
            asg = vocal_assignments[utt["utterance_id"]]
            m_idx = int(asg["vocal_track_index"])
            m_start = int(asg["vocal_start_sample"])
            m_tid = asg["vocal_track_id"]
        else:
            m_idx = int(utt["music_track_index"])
            m_start = int(utt["music_start_sample"])
            m_tid = utt["music_track_id"]

        mixed, ach_snr, ach_act_snr, norm_gain = _mix_speech_and_music(
            speech_arr,
            music_cache[m_idx],
            m_start,
            snr_db,
        )
        decoded, decode_ms, decode_err = _apply_ffmpeg_decode_none(mixed)
        if decode_err or decoded.size == 0:
            rows.append(
                {
                    "experiment": experiment,
                    "utterance_id": utt["utterance_id"],
                    "fleurs_id": utt["fleurs_id"],
                    "language": language,
                    "model": model_key,
                    "snr_db": snr_db,
                    "snr_label": _snr_tag(snr_db),
                    "audio_filter": "none",
                    "vad_mode": vad_mode,
                    "music_type": music_type if snr_db is not None else "none",
                    "music_track_id": m_tid if snr_db is not None else None,
                    "achieved_snr_db": ach_snr,
                    "achieved_active_frame_snr_db": ach_act_snr,
                    "peak_norm_gain": norm_gain,
                    "audio_sec": round(audio_sec, 4),
                    "reference_text": utt["reference_text"],
                    "hypothesis_text": "",
                    "status": "decode_failed",
                    "error_message": decode_err,
                    "decode_filter_ms": round(decode_ms, 3),
                    "vad_ms": 0.0,
                    "transcribe_ms": 0.0,
                    "pipeline_ms": round(decode_ms, 3),
                    "vad_segment_count": 0,
                    "vad_retained_audio_sec": 0.0,
                }
            )
            continue

        vad_ms = 0.0
        vad_seg_count = 1
        vad_retained_sec = round(float(decoded.size) / TARGET_SR, 4)

        if vad_mode == "v330_12s_vad":
            hyp_text, vad_ms, transcribe_ms, vad_seg_count, vad_retained_sec = (
                _run_v330_vad_and_transcribe(decoded, recognizer, silero_vad_path, language)
            )
        else:
            t0 = time.perf_counter()
            stream = recognizer.create_stream()
            stream.accept_waveform(TARGET_SR, decoded.tolist())
            recognizer.decode_stream(stream)
            transcribe_ms = (time.perf_counter() - t0) * 1000.0
            hyp_text = _clean_sensevoice_text(str(stream.result.text))

        rows.append(
            {
                "experiment": experiment,
                "utterance_id": utt["utterance_id"],
                "fleurs_id": utt["fleurs_id"],
                "language": language,
                "model": model_key,
                "snr_db": snr_db,
                "snr_label": _snr_tag(snr_db),
                "audio_filter": "none",
                "vad_mode": vad_mode,
                "music_type": music_type if snr_db is not None else "none",
                "music_track_id": m_tid if snr_db is not None else None,
                "achieved_snr_db": ach_snr,
                "achieved_active_frame_snr_db": ach_act_snr,
                "peak_norm_gain": norm_gain,
                "audio_sec": round(audio_sec, 4),
                "reference_text": utt["reference_text"],
                "hypothesis_text": hyp_text,
                "status": "ok",
                "error_message": "",
                "decode_filter_ms": round(decode_ms, 3),
                "vad_ms": round(vad_ms, 3),
                "transcribe_ms": round(transcribe_ms, 3),
                "pipeline_ms": round(decode_ms + vad_ms + transcribe_ms, 3),
                "vad_segment_count": vad_seg_count,
                "vad_retained_audio_sec": vad_retained_sec,
            }
        )
        if (idx + 1) % 60 == 0:
            print(f"[{shard_id}] {idx+1}/{len(target_utts)}", flush=True)

    wall_sec = round(time.perf_counter() - t_wall0, 3)
    return {
        "shard_id": shard_id,
        "experiment": experiment,
        "rows": rows,
        "telemetry": {
            "shard_id": shard_id,
            "experiment": experiment,
            "model": model_key,
            "language": language,
            "snr_db": snr_db,
            "cpu_count": 4,
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "sherpa_onnx_version": getattr(sherpa_onnx, "__version__", "unknown"),
            "row_count": len(rows),
            "wall_sec": wall_sec,
            "total_audio_sec": round(total_audio_sec, 3),
            "estimated_usd": _estimate_cpu_usd(4.0, wall_sec),
        },
    }


def _save_jsonl_gz(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with gzip.open(tmp, "wt", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp.replace(path)


@app.local_entrypoint()
def run_modal() -> None:
    print("[v2-modal] Preparing Paraformer-zh int8 & MUSAN vocals=Y tracks on Modal Volume ...", flush=True)
    prep_info = prepare_v2_assets.remote()
    print(
        f"[v2-modal] Prep done in {prep_info['wall_sec']}s "
        f"(est. ${prep_info['estimated_usd']:.4f}, reused_vocal={prep_info['reused_vocal']})",
        flush=True,
    )

    specs: list[dict[str, Any]] = []
    # V2-A: 9 shards = 1,080 runs
    for lang in LANG_ORDER:
        for snr in V2A_SNRS:
            specs.append(
                {
                    "shard_id": f"v2a_vad330_{lang}_{_snr_tag(snr)}",
                    "experiment": "v2a_vad_v330",
                    "language": lang,
                    "snr_db": snr,
                    "model": "sensevoice_small_int8",
                    "vad_mode": "v330_12s_vad",
                    "music_type": "instrumental",
                }
            )
    # V2-B: 6 shards = 720 runs
    for snr in V2B_SNRS:
        specs.append(
            {
                "shard_id": f"v2b_paraformer_zh_{_snr_tag(snr)}",
                "experiment": "v2b_paraformer_zh",
                "language": "zh",
                "snr_db": snr,
                "model": "paraformer_zh_int8",
                "vad_mode": "reference",
                "music_type": "instrumental",
            }
        )
    # V2-C: 9 shards = 1,080 runs
    for lang in LANG_ORDER:
        for snr in V2C_SNRS:
            specs.append(
                {
                    "shard_id": f"v2c_vocal_{lang}_{_snr_tag(snr)}",
                    "experiment": "v2c_vocal_music",
                    "language": lang,
                    "snr_db": snr,
                    "model": "sensevoice_small_int8",
                    "vad_mode": "reference",
                    "music_type": "vocal",
                }
            )

    print(f"[v2-modal] Launching {len(specs)} parallel 4-vCPU shards (max_containers=8) ...", flush=True)
    v2a_rows: list[dict[str, Any]] = []
    v2b_rows: list[dict[str, Any]] = []
    v2c_rows: list[dict[str, Any]] = []
    shard_telemetry: list[dict[str, Any]] = []

    for res in run_v2_shard.map(specs, order_outputs=False):
        telem = res["telemetry"]
        shard_telemetry.append(telem)
        print(
            f"[v2-modal] Done {telem['shard_id']}: {telem['row_count']} rows, "
            f"{telem['wall_sec']:.1f}s, ${telem['estimated_usd']:.4f}",
            flush=True,
        )
        if res["experiment"] == "v2a_vad_v330":
            v2a_rows.extend(res["rows"])
        elif res["experiment"] == "v2b_paraformer_zh":
            v2b_rows.extend(res["rows"])
        else:
            v2c_rows.extend(res["rows"])

    _save_jsonl_gz(OUT_VAD_GZ, v2a_rows)
    _save_jsonl_gz(OUT_PARAFORMER_GZ, v2b_rows)
    _save_jsonl_gz(OUT_VOCAL_GZ, v2c_rows)

    total_usd = round(prep_info["estimated_usd"] + sum(t["estimated_usd"] for t in shard_telemetry), 6)
    total_wall = round(prep_info["wall_sec"] + sum(t["wall_sec"] for t in shard_telemetry), 3)
    telem_bundle = {
        "modal_app": APP_NAME,
        "modal_volume": VOLUME_NAME,
        "total_wall_sec_sum": total_wall,
        "total_estimated_usd": total_usd,
        "prep_wall_sec": prep_info["wall_sec"],
        "prep_estimated_usd": prep_info["estimated_usd"],
        "paraformer_model_meta": prep_info["paraformer_meta"],
        "vocal_music_tracks": prep_info["vocal_tracks"],
        "shards": sorted(shard_telemetry, key=lambda x: x["shard_id"]),
    }
    OUT_TELEM_CACHE.parent.mkdir(parents=True, exist_ok=True)
    OUT_TELEM_CACHE.write_text(json.dumps(telem_bundle, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[v2-modal] ALL COMPLETE! v2a={len(v2a_rows)}, v2b={len(v2b_rows)}, v2c={len(v2c_rows)} "
        f"| sum_wall={total_wall:.1f}s | est_usd=${total_usd:.4f}",
        flush=True,
    )


# ---------------------------------------------------------------------------
# Local Analysis & 300-DPI Plotting (run via `python local_v2_cpu_benchmark.py analyze`)
# ---------------------------------------------------------------------------

def _load_jsonl_gz(path: Path) -> list[dict[str, Any]]:
    opener = gzip.open if path.suffix == ".gz" else open
    rows: list[dict[str, Any]] = []
    with opener(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                rows.append(json.loads(line))
    return rows


def _make_zh_normalizer() -> Any:
    try:
        import opencc  # type: ignore[import-untyped]

        return opencc.OpenCC("t2s")
    except ImportError:
        return None


def _normalize_for_cer(text: str, language: str, zh_t2s: Any) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    if language == "zh" and zh_t2s is not None:
        normalized = zh_t2s.convert(normalized)
    out: list[str] = []
    for ch in normalized:
        if ch.isspace():
            continue
        cat = unicodedata.category(ch)
        if cat[0] in ("P", "S", "C"):
            continue
        out.append(ch.lower())
    return "".join(out)


def _levenshtein_ops(ref: str, hyp: str) -> tuple[int, int, int, int]:
    m, n = len(ref), len(hyp)
    if m == 0:
        return n, 0, 0, n
    if n == 0:
        return m, 0, m, 0
    dp = [[0] * (n + 1) for _ in range(m + 1)]
    for i in range(1, m + 1):
        dp[i][0] = i
    for j in range(1, n + 1):
        dp[0][j] = j
    for i in range(1, m + 1):
        r_ch = ref[i - 1]
        row = dp[i]
        prev = dp[i - 1]
        for j in range(1, n + 1):
            cost = 0 if r_ch == hyp[j - 1] else 1
            sub_c = prev[j - 1] + cost
            del_c = prev[j] + 1
            ins_c = row[j - 1] + 1
            row[j] = sub_c if (sub_c <= del_c and sub_c <= ins_c) else (del_c if del_c <= ins_c else ins_c)
    subs = dels = ins = 0
    i, j = m, n
    while i > 0 or j > 0:
        if i > 0 and j > 0 and ref[i - 1] == hyp[j - 1] and dp[i][j] == dp[i - 1][j - 1]:
            i -= 1
            j -= 1
        elif i > 0 and j > 0 and dp[i][j] == dp[i - 1][j - 1] + 1:
            subs += 1
            i -= 1
            j -= 1
        elif i > 0 and dp[i][j] == dp[i - 1][j] + 1:
            dels += 1
            i -= 1
        else:
            ins += 1
            j -= 1
    return dp[m][n], subs, dels, ins


def _enrich_rows(rows: list[dict[str, Any]], zh_t2s: Any) -> list[dict[str, Any]]:
    enriched: list[dict[str, Any]] = []
    for raw in rows:
        row = dict(raw)
        lang = str(row.get("language", ""))
        ref_norm = _normalize_for_cer(str(row.get("reference_text", "")), lang, zh_t2s)
        hyp_norm = _normalize_for_cer(str(row.get("hypothesis_text", "")), lang, zh_t2s)
        ref_len = len(ref_norm)
        if row.get("status") == "ok":
            dist, subs, dels, ins = _levenshtein_ops(ref_norm, hyp_norm)
            audio_sec = float(row.get("audio_sec", 0.0))
            inf_rtf = (float(row.get("transcribe_ms", 0.0)) / 1000.0) / audio_sec if audio_sec > 0 else None
            pipe_rtf = (float(row.get("pipeline_ms", 0.0)) / 1000.0) / audio_sec if audio_sec > 0 else None
            row.update(
                {
                    "ref_chars": ref_len,
                    "hyp_chars": len(hyp_norm),
                    "edit_distance": dist,
                    "substitutions": subs,
                    "deletions": dels,
                    "insertions": ins,
                    "cer": dist / ref_len if ref_len > 0 else (0.0 if not hyp_norm else 1.0),
                    "is_empty_hyp": len(hyp_norm) == 0,
                    "inference_rtf": inf_rtf,
                    "pipeline_rtf": pipe_rtf,
                }
            )
        else:
            row.update(
                {
                    "ref_chars": ref_len,
                    "hyp_chars": 0,
                    "edit_distance": None,
                    "substitutions": None,
                    "deletions": None,
                    "insertions": None,
                    "cer": None,
                    "is_empty_hyp": True,
                    "inference_rtf": None,
                    "pipeline_rtf": None,
                }
            )
        enriched.append(row)
    return enriched


def _bootstrap_ratio_ci(
    numer: Sequence[int],
    denom: Sequence[int],
    n_resamples: int = 10_000,
    seed: int = 42,
) -> tuple[float, float, float]:
    import numpy as np

    n_arr = np.asarray(numer, dtype=np.float64)
    d_arr = np.asarray(denom, dtype=np.float64)
    k = n_arr.shape[0]
    if k == 0 or float(np.sum(d_arr)) == 0.0:
        return 0.0, 0.0, 0.0
    obs = float(np.sum(n_arr) / np.sum(d_arr))
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, k, size=(n_resamples, k))
    boot = np.sum(n_arr[idx], axis=1) / np.sum(d_arr[idx], axis=1)
    return round(obs, 6), round(float(np.quantile(boot, 0.025)), 6), round(float(np.quantile(boot, 0.975)), 6)


def _paired_bootstrap_metric_delta(
    rows_a: list[dict[str, Any]],
    rows_b: list[dict[str, Any]],
    field: str = "edit_distance",
    n_resamples: int = 10_000,
    seed: int = 42,
) -> dict[str, Any]:
    import numpy as np

    map_a = {r["utterance_id"]: r for r in rows_a if r["status"] == "ok"}
    map_b = {r["utterance_id"]: r for r in rows_b if r["status"] == "ok"}
    paired_ids = sorted(set(map_a.keys()) & set(map_b.keys()))
    if not paired_ids:
        return {"n_paired": 0}
    va = np.array([map_a[u][field] for u in paired_ids], dtype=np.float64)
    vb = np.array([map_b[u][field] for u in paired_ids], dtype=np.float64)
    rn = np.array([map_a[u]["ref_chars"] for u in paired_ids], dtype=np.float64)
    n = len(paired_ids)
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_resamples, n))
    boot = (np.sum(vb[idx], axis=1) - np.sum(va[idx], axis=1)) / np.sum(rn[idx], axis=1)
    obs_a = float(np.sum(va) / np.sum(rn))
    obs_b = float(np.sum(vb) / np.sum(rn))
    delta = obs_b - obs_a
    lo = float(np.quantile(boot, 0.025))
    hi = float(np.quantile(boot, 0.975))
    p_two = min(1.0, 2.0 * min(float(np.mean(boot >= 0.0)), float(np.mean(boot <= 0.0))))
    return {
        "n_paired": n,
        "rate_a": round(obs_a, 6),
        "rate_b": round(obs_b, 6),
        "delta": round(delta, 6),
        "delta_ci95": [round(lo, 6), round(hi, 6)],
        "delta_pp": round(delta * 100.0, 3),
        "delta_pp_ci95": [round(lo * 100.0, 3), round(hi * 100.0, 3)],
        "bootstrap_p_two_sided": round(p_two, 5),
        "significant_95": bool(lo > 0.0 or hi < 0.0),
    }


def _summarize_group(rows: list[dict[str, Any]], seed: int = 42) -> dict[str, Any]:
    import numpy as np

    valid = [r for r in rows if r["status"] == "ok"]
    if not valid:
        return {"total_count": len(rows), "valid_count": 0}
    edits = [r["edit_distance"] for r in valid]
    refs = [r["ref_chars"] for r in valid]
    dels = [r["deletions"] for r in valid]
    ins = [r["insertions"] for r in valid]
    subs = [r["substitutions"] for r in valid]
    cer, cer_lo, cer_hi = _bootstrap_ratio_ci(edits, refs, seed=seed)
    dr, dr_lo, dr_hi = _bootstrap_ratio_ci(dels, refs, seed=seed)
    ir, ir_lo, ir_hi = _bootstrap_ratio_ci(ins, refs, seed=seed)
    sr, sr_lo, sr_hi = _bootstrap_ratio_ci(subs, refs, seed=seed)
    inf_rtfs = np.array([r["inference_rtf"] for r in valid if r["inference_rtf"] is not None], dtype=np.float64)
    pipe_rtfs = np.array([r["pipeline_rtf"] for r in valid if r["pipeline_rtf"] is not None], dtype=np.float64)
    vad_ratios = [
        r["vad_retained_audio_sec"] / r["audio_sec"]
        for r in valid
        if r.get("audio_sec", 0.0) > 0 and r.get("vad_retained_audio_sec") is not None
    ]
    ach_act_snrs = [r["achieved_active_frame_snr_db"] for r in valid if r.get("achieved_active_frame_snr_db") is not None]
    return {
        "total_count": len(rows),
        "valid_count": len(valid),
        "empty_hyp_count": sum(1 for r in valid if r["is_empty_hyp"]),
        "total_ref_chars": int(sum(refs)),
        "total_edits": int(sum(edits)),
        "corpus_cer": cer,
        "corpus_cer_ci95": [cer_lo, cer_hi],
        "substitution_rate": sr,
        "substitution_rate_ci95": [sr_lo, sr_hi],
        "deletion_rate": dr,
        "deletion_rate_ci95": [dr_lo, dr_hi],
        "insertion_rate": ir,
        "insertion_rate_ci95": [ir_lo, ir_hi],
        "mean_inference_rtf": round(float(np.mean(inf_rtfs)), 5) if inf_rtfs.size else None,
        "p50_inference_rtf": round(float(np.percentile(inf_rtfs, 50)), 5) if inf_rtfs.size else None,
        "p95_inference_rtf": round(float(np.percentile(inf_rtfs, 95)), 5) if inf_rtfs.size else None,
        "mean_pipeline_rtf": round(float(np.mean(pipe_rtfs)), 5) if pipe_rtfs.size else None,
        "mean_vad_retained_ratio": round(float(np.mean(vad_ratios)), 4) if vad_ratios else None,
        "mean_vad_segments": round(float(np.mean([r.get("vad_segment_count", 1) for r in valid])), 3),
        "mean_achieved_active_frame_snr_db": round(float(np.mean(ach_act_snrs)), 4) if ach_act_snrs else None,
    }


def _configure_matplotlib() -> Any:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update(
        {
            "figure.facecolor": "#FFFFFF",
            "axes.facecolor": "#FFFFFF",
            "axes.edgecolor": "#CBD5E1",
            "axes.linewidth": 0.9,
            "axes.grid": True,
            "grid.color": "#E2E8F0",
            "grid.linewidth": 0.7,
            "grid.alpha": 0.85,
            "font.family": "DejaVu Sans",
            "font.size": 9.8,
            "axes.titlesize": 11.2,
            "axes.titleweight": "bold",
            "axes.labelsize": 9.8,
            "xtick.labelsize": 8.8,
            "ytick.labelsize": 8.8,
            "legend.fontsize": 9.0,
            "legend.frameon": True,
            "legend.facecolor": "#FFFFFF",
            "legend.edgecolor": "#CBD5E1",
            "savefig.dpi": 300,
            "savefig.bbox": "tight",
        }
    )
    return plt


def _plot_v2_vad_recovery(vad_summary: dict[str, dict[str, Any]], out_path: Path) -> None:
    import numpy as np

    plt = _configure_matplotlib()
    snrs = (None, 5, 0)
    langs_plot = ("zh", "ja", "ko", "pooled")
    modes = (
        ("reference", "Reference Boundaries (Oracle)", "#0072B2"),
        ("v330_12s_vad", "v3.3.0 VAD (12s, θ=0.30)", "#009E73"),
        ("production_4s_vad", "v3.2.1 VAD (4s, θ=0.45)", "#D55E00"),
    )

    fig, axes = plt.subplots(1, 3, figsize=(14.2, 5.0), sharey=True)
    x = np.arange(len(langs_plot))
    width = 0.26

    max_y = 0.0
    for ax, snr in zip(axes, snrs, strict=True):
        ax.axvline(2.5, color="#CBD5E1", linestyle=":", linewidth=1.1, zorder=1)
        for m_idx, (mode_key, mode_label, color) in enumerate(modes):
            vals: list[float] = []
            lo_err: list[float] = []
            hi_err: list[float] = []
            for lang in langs_plot:
                s = vad_summary[f"{lang}|{snr}|{mode_key}"]
                v = s["corpus_cer"] * 100.0
                lo, hi = s["corpus_cer_ci95"]
                vals.append(v)
                lo_err.append(max(0.0, v - lo * 100.0))
                hi_err.append(max(0.0, hi * 100.0 - v))
                max_y = max(max_y, hi * 100.0)
            offset = (m_idx - 1) * width
            bars = ax.bar(
                x + offset,
                vals,
                width=width,
                color=color,
                label=mode_label,
                edgecolor="#FFFFFF",
                linewidth=0.6,
                zorder=3,
            )
            ax.errorbar(
                x + offset,
                vals,
                yerr=[lo_err, hi_err],
                fmt="none",
                ecolor="#1E293B",
                elinewidth=1.0,
                capsize=2.5,
                zorder=4,
            )
            for b, v, hi_e in zip(bars, vals, hi_err, strict=True):
                ax.text(
                    b.get_x() + b.get_width() / 2.0,
                    v + hi_e + 0.65,
                    f"{v:.1f}",
                    ha="center",
                    va="bottom",
                    fontsize=6.9,
                    color="#0F172A",
                )

        ax.set_title(f"SNR: {SNR_LABELS[snr]} (Instrumental MUSAN)", pad=10, color="#0F172A")
        ax.set_xticks(x)
        ax.set_xticklabels(["ZH\n(120)", "JA\n(120)", "KO\n(120)", "Pooled\n(360)"])
        ax.spines["top"].set_visible(False)
        ax.spines["right"].set_visible(False)
        ax.grid(axis="x", visible=False)

    axes[0].set_ylabel("Corpus CER (%, lower is better)", color="#334155")
    axes[0].set_ylim(0, max(35.0, max_y * 1.18))

    handles, labels = axes[0].get_legend_handles_labels()
    fig.legend(
        handles,
        labels,
        loc="upper center",
        bbox_to_anchor=(0.5, 1.03),
        ncol=3,
        framealpha=0.96,
    )
    fig.suptitle(
        "SenseVoiceSmall-int8 Silero VAD Recovery: v3.2.1 (4s, θ=0.45) vs v3.3.0 (12s, θ=0.30)",
        y=1.11,
        fontsize=12.4,
        fontweight="bold",
        color="#0F172A",
    )
    fig.text(
        0.5,
        -0.03,
        "Utterance-paired Google FLEURS (n=360) + OpenSLR-17 MUSAN (vocals=N), CPU 4 threads, raw PCM; error bars = 95% bootstrap CIs (10,000 resamples).",
        ha="center",
        fontsize=8.3,
        color="#64748B",
    )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def _plot_v2_vocal_and_paraformer(
    vocal_summary: dict[str, dict[str, Any]],
    para_summary: dict[str, dict[str, Any]],
    out_path: Path,
) -> None:
    import numpy as np

    plt = _configure_matplotlib()
    fig, axes = plt.subplots(1, 3, figsize=(15.4, 5.1))

    # Panel A: Vocal vs Instrumental Corpus CER
    ax0 = axes[0]
    snrs = (10, 5, 0)
    x = np.arange(len(snrs))
    x_lbls = [SNR_LABELS[s] for s in snrs]
    for lang, color, marker, ls_lbl in (
        ("pooled", "#0F172A", "o", "Pooled"),
        ("zh", "#0072B2", "s", "ZH"),
        ("ja", "#009E73", "^", "JA"),
        ("ko", "#CC79A7", "D", "KO"),
    ):
        inst_y = [vocal_summary[f"{lang}|{s}|instrumental"]["corpus_cer"] * 100.0 for s in snrs]
        voc_y = [vocal_summary[f"{lang}|{s}|vocal"]["corpus_cer"] * 100.0 for s in snrs]
        lw = 2.4 if lang == "pooled" else 1.5
        alpha = 1.0 if lang == "pooled" else 0.78
        ax0.plot(x, inst_y, color=color, marker=marker, linestyle="-", linewidth=lw, alpha=alpha, label=f"{ls_lbl} (Inst.)")
        ax0.plot(x, voc_y, color=color, marker=marker, linestyle="--", linewidth=lw, alpha=alpha, label=f"{ls_lbl} (Vocal)")
    ax0.set_title("A. Vocal vs Instrumental CER\n(Solid = vocals=N, Dashed = vocals=Y)", pad=8, color="#0F172A")
    ax0.set_xticks(x)
    ax0.set_xticklabels(x_lbls)
    ax0.set_xlabel("Active-Speech Signal-to-Music Ratio")
    ax0.set_ylabel("Corpus CER (%, lower is better)")
    ax0.spines["top"].set_visible(False)
    ax0.spines["right"].set_visible(False)
    ax0.legend(fontsize=6.8, ncol=2, loc="upper left")

    # Panel B: Pooled Insertion Rate
    ax1 = axes[1]
    width = 0.34
    inst_ins = [vocal_summary[f"pooled|{s}|instrumental"]["insertion_rate"] * 100.0 for s in snrs]
    voc_ins = [vocal_summary[f"pooled|{s}|vocal"]["insertion_rate"] * 100.0 for s in snrs]
    inst_ins_lo = [
        max(0.0, (vocal_summary[f"pooled|{s}|instrumental"]["insertion_rate"] - vocal_summary[f"pooled|{s}|instrumental"]["insertion_rate_ci95"][0]) * 100.0)
        for s in snrs
    ]
    inst_ins_hi = [
        max(0.0, (vocal_summary[f"pooled|{s}|instrumental"]["insertion_rate_ci95"][1] - vocal_summary[f"pooled|{s}|instrumental"]["insertion_rate"]) * 100.0)
        for s in snrs
    ]
    voc_ins_lo = [
        max(0.0, (vocal_summary[f"pooled|{s}|vocal"]["insertion_rate"] - vocal_summary[f"pooled|{s}|vocal"]["insertion_rate_ci95"][0]) * 100.0)
        for s in snrs
    ]
    voc_ins_hi = [
        max(0.0, (vocal_summary[f"pooled|{s}|vocal"]["insertion_rate_ci95"][1] - vocal_summary[f"pooled|{s}|vocal"]["insertion_rate"]) * 100.0)
        for s in snrs
    ]
    b1 = ax1.bar(x - width / 2, inst_ins, width=width, color="#0072B2", label="Instrumental (vocals=N)", zorder=3)
    b2 = ax1.bar(x + width / 2, voc_ins, width=width, color="#D55E00", label="Vocal Music (vocals=Y)", zorder=3)
    ax1.errorbar(x - width / 2, inst_ins, yerr=[inst_ins_lo, inst_ins_hi], fmt="none", ecolor="#1E293B", capsize=3, zorder=4)
    ax1.errorbar(x + width / 2, voc_ins, yerr=[voc_ins_lo, voc_ins_hi], fmt="none", ecolor="#1E293B", capsize=3, zorder=4)
    max_ins = max(max(v + h for v, h in zip(inst_ins, inst_ins_hi, strict=True)), max(v + h for v, h in zip(voc_ins, voc_ins_hi, strict=True)))
    for b, v, hi in zip(b1, inst_ins, inst_ins_hi, strict=True):
        ax1.text(b.get_x() + b.get_width() / 2, v + hi + 0.12, f"{v:.2f}%", ha="center", va="bottom", fontsize=7.5)
    for b, v, hi in zip(b2, voc_ins, voc_ins_hi, strict=True):
        ax1.text(b.get_x() + b.get_width() / 2, v + hi + 0.12, f"{v:.2f}%", ha="center", va="bottom", fontsize=7.5)
    ax1.set_ylim(0, max(5.0, max_ins * 1.28))
    ax1.set_title("B. Pooled Insertion Rate\n(Lyric / Singing Hallucination Proxy)", pad=8, color="#0F172A")
    ax1.set_xticks(x)
    ax1.set_xticklabels(x_lbls)
    ax1.set_xlabel("Active-Speech Signal-to-Music Ratio")
    ax1.set_ylabel("Insertion Rate (% of ref chars)")
    ax1.spines["top"].set_visible(False)
    ax1.spines["right"].set_visible(False)
    ax1.grid(axis="x", visible=False)
    ax1.legend(fontsize=8.0, loc="upper left")

    # Panel C: Mandarin ZH 6-SNR Model Comparison
    ax2 = axes[2]
    px = np.arange(len(V2B_SNRS))
    plbls = [SNR_LABELS[s] for s in V2B_SNRS]
    for model_key, lbl, color, marker in (
        ("paraformer_zh_int8", "Paraformer-zh int8 (CPU 4T)", "#D55E00", "D"),
        ("sensevoice_small_int8", "SenseVoiceSmall-int8 (CPU 4T)", "#0072B2", "o"),
        ("faster_whisper_small", "Whisper small (A10G)", "#E69F00", "s"),
        ("faster_whisper_large_v3_turbo", "Whisper large-v3-turbo (A10G)", "#009E73", "^"),
    ):
        ys = [para_summary[f"{model_key}|{s}"]["corpus_cer"] * 100.0 for s in V2B_SNRS]
        lo_y = [para_summary[f"{model_key}|{s}"]["corpus_cer_ci95"][0] * 100.0 for s in V2B_SNRS]
        hi_y = [para_summary[f"{model_key}|{s}"]["corpus_cer_ci95"][1] * 100.0 for s in V2B_SNRS]
        ax2.plot(px, ys, color=color, marker=marker, linewidth=2.0, markersize=5.5, label=lbl)
        ax2.fill_between(px, lo_y, hi_y, color=color, alpha=0.12, linewidth=0)
    ax2.set_title("C. Mandarin (ZH) 6-SNR Benchmark\n(Paraformer-zh vs v1 Models, vocals=N)", pad=8, color="#0F172A")
    ax2.set_xticks(px)
    ax2.set_xticklabels(plbls, rotation=18, ha="right")
    ax2.set_xlabel("Active-Speech Signal-to-Music Ratio")
    ax2.set_ylabel("Corpus CER (%, lower is better)")
    ax2.spines["top"].set_visible(False)
    ax2.spines["right"].set_visible(False)
    ax2.legend(fontsize=7.3, loc="upper left")

    fig.suptitle(
        "PinyinStream Benchmark v2: Vocal-Music Stress Slice & Mandarin Paraformer-zh Evaluation",
        y=1.04,
        fontsize=12.6,
        fontweight="bold",
        color="#0F172A",
    )
    fig.text(
        0.5,
        -0.03,
        "Modal CPU (4 vCPU, sherpa-onnx 2.0.4) paired on identical FLEURS utterances (n=120/lang); 95% bootstrap CIs (10,000 resamples).",
        ha="center",
        fontsize=8.3,
        color="#64748B",
    )
    fig.tight_layout()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out_path)
    plt.close(fig)


def analyze_local() -> None:
    zh_t2s = _make_zh_normalizer()
    if zh_t2s is None:
        raise RuntimeError("opencc is required for ZH t2s normalization parity with v1!")

    print("[analyze] Loading v1 + v2 JSONL.GZ files ...", flush=True)
    v1_rows = _enrich_rows(_load_jsonl_gz(V1_RESULTS_GZ), zh_t2s)
    v2a_rows = _enrich_rows(_load_jsonl_gz(OUT_VAD_GZ), zh_t2s)
    v2b_rows = _enrich_rows(_load_jsonl_gz(OUT_PARAFORMER_GZ), zh_t2s)
    v2c_rows = _enrich_rows(_load_jsonl_gz(OUT_VOCAL_GZ), zh_t2s)

    telem = json.loads(OUT_TELEM_CACHE.read_text(encoding="utf-8")) if OUT_TELEM_CACHE.exists() else {}

    v1_idx: dict[tuple[str, str, int | None, str, str], list[dict[str, Any]]] = {}
    for r in v1_rows:
        for lg in (r["language"], "pooled"):
            v1_idx.setdefault((lg, r["model"], r["snr_db"], r["audio_filter"], r["vad_mode"]), []).append(r)

    v2a_idx: dict[tuple[str, int | None], list[dict[str, Any]]] = {}
    for r in v2a_rows:
        for lg in (r["language"], "pooled"):
            v2a_idx.setdefault((lg, r["snr_db"]), []).append(r)

    v2b_idx: dict[int | None, list[dict[str, Any]]] = {}
    for r in v2b_rows:
        v2b_idx.setdefault(r["snr_db"], []).append(r)

    v2c_idx: dict[tuple[str, int], list[dict[str, Any]]] = {}
    for r in v2c_rows:
        for lg in (r["language"], "pooled"):
            v2c_idx.setdefault((lg, r["snr_db"]), []).append(r)

    # V2-A
    vad_summary: dict[str, dict[str, Any]] = {}
    vad_deltas_v330_vs_v321: list[dict[str, Any]] = []
    vad_deltas_v330_vs_ref: list[dict[str, Any]] = []
    for lang in (*LANG_ORDER, "pooled"):
        for snr in V2A_SNRS:
            ref_r = v1_idx[(lang, "sensevoice_small_int8", snr, "none", "reference")]
            v321_r = v1_idx[(lang, "sensevoice_small_int8", snr, "none", "production_4s_vad")]
            v330_r = v2a_idx[(lang, snr)]
            vad_summary[f"{lang}|{snr}|reference"] = _summarize_group(ref_r)
            vad_summary[f"{lang}|{snr}|production_4s_vad"] = _summarize_group(v321_r)
            vad_summary[f"{lang}|{snr}|v330_12s_vad"] = _summarize_group(v330_r)
            vad_deltas_v330_vs_v321.append(
                {
                    "language": lang,
                    "snr_db": snr,
                    "snr_label": SNR_LABELS[snr],
                    "cer_delta": _paired_bootstrap_metric_delta(v321_r, v330_r, "edit_distance"),
                    "deletion_rate_delta": _paired_bootstrap_metric_delta(v321_r, v330_r, "deletions"),
                    "insertion_rate_delta": _paired_bootstrap_metric_delta(v321_r, v330_r, "insertions"),
                    "retention_v321": vad_summary[f"{lang}|{snr}|production_4s_vad"]["mean_vad_retained_ratio"],
                    "retention_v330": vad_summary[f"{lang}|{snr}|v330_12s_vad"]["mean_vad_retained_ratio"],
                    "empty_v321": vad_summary[f"{lang}|{snr}|production_4s_vad"]["empty_hyp_count"],
                    "empty_v330": vad_summary[f"{lang}|{snr}|v330_12s_vad"]["empty_hyp_count"],
                }
            )
            vad_deltas_v330_vs_ref.append(
                {
                    "language": lang,
                    "snr_db": snr,
                    "snr_label": SNR_LABELS[snr],
                    "cer_delta": _paired_bootstrap_metric_delta(ref_r, v330_r, "edit_distance"),
                    "deletion_rate_delta": _paired_bootstrap_metric_delta(ref_r, v330_r, "deletions"),
                    "insertion_rate_delta": _paired_bootstrap_metric_delta(ref_r, v330_r, "insertions"),
                }
            )

    # V2-B
    para_summary: dict[str, dict[str, Any]] = {}
    para_deltas: list[dict[str, Any]] = []
    for snr in V2B_SNRS:
        p_rows = v2b_idx[snr]
        para_summary[f"paraformer_zh_int8|{snr}"] = _summarize_group(p_rows)
        for comp_model in ("sensevoice_small_int8", "faster_whisper_small", "faster_whisper_large_v3_turbo"):
            c_rows = v1_idx[("zh", comp_model, snr, "none", "reference")]
            para_summary[f"{comp_model}|{snr}"] = _summarize_group(c_rows)
            para_deltas.append(
                {
                    "comparison": f"paraformer_zh_int8_vs_{comp_model}",
                    "snr_db": snr,
                    "snr_label": SNR_LABELS[snr],
                    "cer_delta": _paired_bootstrap_metric_delta(c_rows, p_rows, "edit_distance"),
                    "deletion_rate_delta": _paired_bootstrap_metric_delta(c_rows, p_rows, "deletions"),
                    "insertion_rate_delta": _paired_bootstrap_metric_delta(c_rows, p_rows, "insertions"),
                }
            )

    # V2-C
    vocal_summary: dict[str, dict[str, Any]] = {}
    vocal_deltas: list[dict[str, Any]] = []
    for lang in (*LANG_ORDER, "pooled"):
        for snr in V2C_SNRS:
            inst_r = v1_idx[(lang, "sensevoice_small_int8", snr, "none", "reference")]
            voc_r = v2c_idx[(lang, snr)]
            vocal_summary[f"{lang}|{snr}|instrumental"] = _summarize_group(inst_r)
            vocal_summary[f"{lang}|{snr}|vocal"] = _summarize_group(voc_r)
            vocal_deltas.append(
                {
                    "language": lang,
                    "snr_db": snr,
                    "snr_label": SNR_LABELS[snr],
                    "cer_delta": _paired_bootstrap_metric_delta(inst_r, voc_r, "edit_distance"),
                    "insertion_rate_delta": _paired_bootstrap_metric_delta(inst_r, voc_r, "insertions"),
                    "deletion_rate_delta": _paired_bootstrap_metric_delta(inst_r, voc_r, "deletions"),
                    "substitution_rate_delta": _paired_bootstrap_metric_delta(inst_r, voc_r, "substitutions"),
                }
            )

    summary = {
        "schema_version": "2.0",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "execution_backend": "modal_cpu_4vcpu",
        "modal_app": telem.get("modal_app", APP_NAME),
        "modal_volume": telem.get("modal_volume", VOLUME_NAME),
        "modal_total_wall_sec_sum": telem.get("total_wall_sec_sum"),
        "modal_total_estimated_usd": telem.get("total_estimated_usd"),
        "normalization_protocol": {
            "unicode_form": "NFKC",
            "zh_script_normalization": "opencc_t2s",
            "bootstrap_resamples": 10_000,
            "bootstrap_seed": 42,
        },
        "paraformer_model_meta": telem.get("paraformer_model_meta"),
        "vocal_music_tracks": telem.get("vocal_music_tracks"),
        "shard_telemetry": telem.get("shards"),
        "v2a_vad_v330": {
            "params": {
                "threshold": 0.30,
                "max_speech_duration": 12.0,
                "min_silence_duration": 0.35,
                "min_speech_duration": 0.20,
                "window_size": 512,
                "min_post_segment_sec": 0.18,
            },
            "row_count": len(v2a_rows),
            "summary": vad_summary,
            "paired_v330_vs_v321": vad_deltas_v330_vs_v321,
            "paired_v330_vs_reference": vad_deltas_v330_vs_ref,
        },
        "v2b_paraformer_zh": {
            "row_count": len(v2b_rows),
            "summary": para_summary,
            "paired_deltas": para_deltas,
        },
        "v2c_vocal_music": {
            "row_count": len(v2c_rows),
            "summary": vocal_summary,
            "paired_vocal_vs_instrumental": vocal_deltas,
        },
    }

    OUT_SUMMARY_JSON.parent.mkdir(parents=True, exist_ok=True)
    OUT_SUMMARY_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    _plot_v2_vad_recovery(vad_summary, OUT_VAD_PNG)
    _plot_v2_vocal_and_paraformer(vocal_summary, para_summary, OUT_VOCAL_PNG)
    print(f"[analyze] Wrote {OUT_SUMMARY_JSON}, {OUT_VAD_PNG}, {OUT_VOCAL_PNG}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("cmd", choices=("analyze",))
    args = parser.parse_args()
    if args.cmd == "analyze":
        analyze_local()
