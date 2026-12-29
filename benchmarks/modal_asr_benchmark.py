from __future__ import annotations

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
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import modal

APP_NAME = "pinyinstream-cjk-asr-benchmark"
VOLUME_NAME = "pinyinstream-asr-bench"
VOL_PATH = Path("/vol")

DATASET_SEED = 20261229
UTTERANCES_PER_LANG = 120
TARGET_SR = 16_000
ACTIVE_SPEECH_THRESHOLD_DB = -35.0

FLEURS_COMMIT_SHA = "70bb2e84b976b7e960aa89f1c648e09c59f894dd"
FLEURS_LANG_CONFIGS: dict[str, str] = {
    "zh": "cmn_hans_cn",
    "ja": "ja_jp",
    "ko": "ko_kr",
}
FLEURS_PARQUET_URLS: dict[str, str] = {
    lang: f"https://huggingface.co/api/datasets/google/fleurs/parquet/{cfg}/test/0.parquet"
    for lang, cfg in FLEURS_LANG_CONFIGS.items()
}

MUSAN_MIRROR_URLS: tuple[str, ...] = (
    "https://openslr.trmal.net/resources/17/musan.tar.gz",
    "https://openslr.elda.org/resources/17/musan.tar.gz",
)

SENSEVOICE_ARCHIVE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
)
SENSEVOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
SILERO_VAD_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
)

AUDIO_FILTER_SPECS: dict[str, list[str]] = {
    "none": [],
    "bandpass": ["-af", "highpass=f=80,lowpass=f=7600"],
    "dynaudnorm": ["-af", "dynaudnorm=f=150:g=15:p=0.9"],
    "speech": ["-af", "highpass=f=80,lowpass=f=7600,dynaudnorm=f=150:g=15:p=0.9"],
}

EXP1_SNRS: tuple[int | None, ...] = (None, 20, 10, 5, 0, -5)
EXP2_SNRS: tuple[int | None, ...] = (None, 10, 5, 0)
EXP2_NEW_FILTERS: tuple[str, ...] = ("bandpass", "dynaudnorm", "speech")
EXP3_SNRS: tuple[int | None, ...] = (None, 5, 0)

GPU_HOURLY_USD_ESTIMATE: dict[str, float] = {
    "T4": 0.59,
    "L4": 0.80,
    "A10G": 1.10,
    "L40S": 1.95,
}
CPU_CORE_HOURLY_USD_ESTIMATE = 0.0472

SENSEVOICE_TAG_RE = re.compile(r"<\|[^|]+\|>")

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=True)

cpu_image = (
    modal.Image.debian_slim(python_version="3.12")
    .apt_install("ffmpeg", "libsndfile1")
    .pip_install(
        "numpy>=2.1.0",
        "pyarrow>=18.0.0",
        "requests>=2.32.0",
        "soundfile>=0.12.1",
        "sherpa-onnx>=1.10.30",
    )
    .env({"PYTHONUNBUFFERED": "1"})
)

gpu_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04",
        add_python="3.12",
    )
    .apt_install("ffmpeg", "libsndfile1")
    .pip_install(
        "ctranslate2>=4.5.0",
        "faster-whisper>=1.1.0",
        "huggingface-hub>=0.27.0",
        "numpy>=2.1.0",
        "soundfile>=0.12.1",
    )
    .env({"PYTHONUNBUFFERED": "1", "HF_HOME": "/vol/models/hf_cache"})
)


def _clean_sensevoice_text(raw: str) -> str:
    return SENSEVOICE_TAG_RE.sub("", raw).strip()


def _normalize_for_cer(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", text)
    out: list[str] = []
    for ch in normalized:
        if ch.isspace():
            continue
        cat = unicodedata.category(ch)
        if cat[0] in ("P", "S", "C"):
            continue
        out.append(ch.lower())
    return "".join(out)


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


def _detect_gpu_sku(gpu_name: str) -> str:
    upper = gpu_name.upper()
    for sku in ("L40S", "A10G", "L4", "T4"):
        if sku in upper:
            return sku
    if "A10" in upper:
        return "A10G"
    return gpu_name or "unknown"


def _estimate_usd(gpu_sku: str | None, cpu_count: float, wall_sec: float) -> float:
    hours = wall_sec / 3600.0
    if gpu_sku:
        rate = GPU_HOURLY_USD_ESTIMATE.get(gpu_sku, 1.10)
        return round(hours * rate, 6)
    return round(hours * cpu_count * CPU_CORE_HOURLY_USD_ESTIMATE, 6)


def _ensure_sensevoice_and_vad(models_root: Path) -> dict[str, Path]:
    models_root.mkdir(parents=True, exist_ok=True)
    sv_dir = models_root / SENSEVOICE_DIR_NAME
    sv_model = sv_dir / "model.int8.onnx"
    sv_tokens = sv_dir / "tokens.txt"
    vad_file = models_root / "silero_vad.onnx"

    if not sv_model.exists() or not sv_tokens.exists():
        archive_path = models_root / f"{SENSEVOICE_DIR_NAME}.tar.bz2"
        if not archive_path.exists():
            print(f"[models] Downloading {SENSEVOICE_ARCHIVE_URL}", flush=True)
            tmp = archive_path.with_suffix(".part")
            urllib.request.urlretrieve(SENSEVOICE_ARCHIVE_URL, tmp)
            tmp.replace(archive_path)
        print(f"[models] Extracting {archive_path.name}", flush=True)
        with tarfile.open(archive_path, "r:bz2") as tar:
            tar.extractall(path=models_root, filter="data")
        archive_path.unlink(missing_ok=True)

    if not vad_file.exists():
        print(f"[models] Downloading {SILERO_VAD_URL}", flush=True)
        tmp = vad_file.with_suffix(".part")
        urllib.request.urlretrieve(SILERO_VAD_URL, tmp)
        tmp.replace(vad_file)

    return {
        "sensevoice_model": sv_model,
        "sensevoice_tokens": sv_tokens,
        "silero_vad": vad_file,
    }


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
        return (s * gain).astype(np.float32), None, None, gain

    mask = _active_speech_mask(s)
    p_s = float(np.mean(s[mask] ** 2))
    if p_s <= 1e-12:
        p_s = float(np.mean(s**2))
    if p_s <= 1e-12:
        raise ValueError("Speech utterance has near-zero energy")

    excerpt = _extract_music_excerpt(music_track, s.shape[0], music_start_sample).astype(np.float64)
    p_m = float(np.mean(excerpt**2))
    if p_m <= 1e-10:
        excerpt = _extract_music_excerpt(music_track, s.shape[0], 0).astype(np.float64)
        p_m = float(np.mean(excerpt**2))
    if p_m <= 1e-12:
        raise ValueError("Music excerpt has near-zero energy")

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


def _apply_ffmpeg_decode_and_filter(
    samples: Any,
    audio_filter: str,
) -> tuple[Any, float, str]:
    import numpy as np
    import soundfile as sf

    if audio_filter not in AUDIO_FILTER_SPECS:
        raise ValueError(f"Unknown audio_filter: {audio_filter}")

    wav_buf = io.BytesIO()
    sf.write(wav_buf, samples, TARGET_SR, subtype="PCM_16", format="WAV")
    wav_bytes = wav_buf.getvalue()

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
        *AUDIO_FILTER_SPECS[audio_filter],
        "-ac",
        "1",
        "-ar",
        str(TARGET_SR),
        "-f",
        "s16le",
        "pipe:1",
    ]
    t0 = time.perf_counter()
    proc = subprocess.run(cmd, input=wav_bytes, capture_output=True, timeout=60, check=False)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0
    if proc.returncode != 0 or not proc.stdout:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        return np.empty(0, dtype=np.float32), elapsed_ms, err or f"ffmpeg rc={proc.returncode}"
    usable = (len(proc.stdout) // 2) * 2
    if usable == 0:
        return np.empty(0, dtype=np.float32), elapsed_ms, "0 decoded bytes"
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
        track_id = parts[0]
        genre = parts[1]
        vocals = parts[2].upper()
        artist = " ".join(parts[3:]) if len(parts) > 3 else ""
        parsed[track_id] = {"genre": genre, "vocals": vocals, "artist": artist}
    return parsed


@app.function(
    image=cpu_image,
    cpu=4.0,
    memory=8192,
    timeout=1800,
    volumes={str(VOL_PATH): vol},
)
def prepare_datasets_and_models(force_rebuild: bool = False) -> dict[str, Any]:
    import numpy as np
    import pyarrow.parquet as pq
    import requests
    import soundfile as sf

    t_start = time.perf_counter()
    vol.reload()

    datasets_root = VOL_PATH / "datasets"
    fleurs_dir = datasets_root / "fleurs_360"
    music_dir = datasets_root / "music_8"
    manifest_path = datasets_root / "benchmark_manifest.json"
    models_root = VOL_PATH / "models"

    model_paths = _ensure_sensevoice_and_vad(models_root)

    if manifest_path.exists() and not force_rebuild:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if (
            len(manifest.get("utterances", [])) == UTTERANCES_PER_LANG * 3
            and len(manifest.get("music_tracks", [])) == 8
        ):
            print("[prep] Reusing cached manifest on volume.", flush=True)
            vol.commit()
            return {
                "reused": True,
                "utterance_count": len(manifest["utterances"]),
                "music_track_count": len(manifest["music_tracks"]),
                "wall_sec": round(time.perf_counter() - t_start, 3),
                "manifest_sha256": _sha256_file(manifest_path),
            }

    fleurs_dir.mkdir(parents=True, exist_ok=True)
    music_dir.mkdir(parents=True, exist_ok=True)

    # 1. Download & deterministically sample 120 held-out FLEURS test utterances per language.
    rng_fleurs = np.random.default_rng(DATASET_SEED)
    fleurs_parquet_hashes: dict[str, str] = {}
    utterances: list[dict[str, Any]] = []

    for lang, cfg in FLEURS_LANG_CONFIGS.items():
        url = FLEURS_PARQUET_URLS[lang]
        print(f"[prep] Downloading FLEURS {lang} ({cfg}) from {url}", flush=True)
        resp = requests.get(url, timeout=180)
        resp.raise_for_status()
        parquet_bytes = resp.content
        fleurs_parquet_hashes[cfg] = _sha256_bytes(parquet_bytes)
        tbl = pq.read_table(io.BytesIO(parquet_bytes))
        print(f"[prep] Loaded {cfg}: {tbl.num_rows} rows ({len(parquet_bytes)/1e6:.1f} MB)", flush=True)

        candidates: list[dict[str, Any]] = []
        seen_norm_refs: set[str] = set()
        ids_col = tbl["id"].to_pylist()
        raw_col = tbl["raw_transcription"].to_pylist()
        trn_col = tbl["transcription"].to_pylist()
        aud_col = tbl["audio"].to_pylist()

        order = sorted(range(len(ids_col)), key=lambda i: (int(ids_col[i]), str(raw_col[i] or "")))
        for row_idx in order:
            raw_text = str(raw_col[row_idx] or "").strip()
            trn_text = str(trn_col[row_idx] or "").strip()
            ref_text = raw_text or trn_text
            norm_ref = _normalize_for_cer(ref_text)
            if len(norm_ref) < 2 or norm_ref in seen_norm_refs:
                continue
            aud_obj = aud_col[row_idx]
            aud_bytes = aud_obj.get("bytes") if isinstance(aud_obj, dict) else None
            if not aud_bytes:
                continue
            try:
                audio_arr, sr = sf.read(io.BytesIO(aud_bytes), dtype="float32")
            except Exception:
                continue
            mono_16k = _resample_to_16k_mono(audio_arr, int(sr))
            if mono_16k.size < int(0.5 * TARGET_SR) or not np.all(np.isfinite(mono_16k)):
                continue
            rms = float(np.sqrt(np.mean(mono_16k.astype(np.float64) ** 2)))
            if rms < 1e-4:
                continue
            seen_norm_refs.add(norm_ref)
            candidates.append(
                {
                    "fleurs_id": int(ids_col[row_idx]),
                    "language": lang,
                    "fleurs_config": cfg,
                    "raw_transcription": raw_text,
                    "transcription": trn_text,
                    "reference_text": ref_text,
                    "norm_ref_chars": len(norm_ref),
                    "samples": mono_16k,
                }
            )

        if len(candidates) < UTTERANCES_PER_LANG:
            raise RuntimeError(
                f"Insufficient valid FLEURS candidates for {lang}: {len(candidates)} < {UTTERANCES_PER_LANG}"
            )

        chosen_indices = sorted(
            rng_fleurs.choice(len(candidates), size=UTTERANCES_PER_LANG, replace=False).tolist()
        )
        lang_dir = fleurs_dir / lang
        lang_dir.mkdir(parents=True, exist_ok=True)
        for sample_rank, c_idx in enumerate(chosen_indices):
            item = candidates[c_idx]
            utt_id = f"fleurs_{lang}_{item['fleurs_id']:05d}"
            wav_rel = f"fleurs_360/{lang}/{utt_id}.wav"
            wav_abs = datasets_root / wav_rel
            sf.write(str(wav_abs), item["samples"], TARGET_SR, subtype="PCM_16")
            audio_sec = round(float(item["samples"].shape[0]) / TARGET_SR, 4)
            utterances.append(
                {
                    "utterance_id": utt_id,
                    "fleurs_id": item["fleurs_id"],
                    "language": lang,
                    "fleurs_config": cfg,
                    "sample_rank": sample_rank,
                    "reference_text": item["reference_text"],
                    "raw_transcription": item["raw_transcription"],
                    "transcription": item["transcription"],
                    "norm_ref_chars": item["norm_ref_chars"],
                    "audio_sec": audio_sec,
                    "wav_rel_path": wav_rel,
                    "wav_sha256": _sha256_file(wav_abs),
                }
            )
        print(
            f"[prep] Sampled {UTTERANCES_PER_LANG}/{len(candidates)} unique valid utterances for {lang}",
            flush=True,
        )

    # 2. Stream OpenSLR-17 MUSAN `music/` subset and stop as soon as we have >= 20 verified
    # instrumental (`vocals == N`) tracks + ANNOTATIONS (takes ~30s from the start of musan.tar.gz).
    tmp_music_root = Path("/tmp/musan_candidates")
    tmp_music_root.mkdir(parents=True, exist_ok=True)
    annotations_by_subdir: dict[str, dict[str, dict[str, str]]] = {}
    candidate_files: dict[str, list[dict[str, Any]]] = {
        "fma": [],
        "fma-western-art": [],
        "hd-classical": [],
    }
    used_musan_url = ""

    def _count_verified_instrumental() -> int:
        cnt = 0
        for sd, items in candidate_files.items():
            ann = annotations_by_subdir.get(sd, {})
            if not ann:
                continue
            for it in items:
                meta = ann.get(it["track_id"], {})
                voc = meta.get("vocals", "N" if sd == "hd-classical" else "Y")
                if voc == "N":
                    cnt += 1
        return cnt

    for url in MUSAN_MIRROR_URLS:
        print(f"[prep] Streaming OpenSLR-17 MUSAN music/ from {url}", flush=True)
        try:
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                r.raw.decode_content = False
                used_musan_url = url
                with tarfile.open(fileobj=r.raw, mode="r|gz") as tf:
                    for member in tf:
                        name = member.name.lstrip("./")
                        if (
                            name.startswith("musan/music/jamendo")
                            or name.startswith("musan/noise")
                            or name.startswith("musan/speech")
                        ):
                            print(f"[prep] Reached {name}; stopping MUSAN stream early.", flush=True)
                            break
                        if not name.startswith("musan/music/") or not member.isfile():
                            continue
                        parts = name.split("/")
                        if len(parts) < 4:
                            continue
                        subdir = parts[2]
                        fname = parts[3]
                        if subdir not in candidate_files:
                            continue
                        if fname == "ANNOTATIONS":
                            fobj = tf.extractfile(member)
                            if fobj is not None:
                                ann_text = fobj.read().decode("utf-8", errors="replace")
                                annotations_by_subdir[subdir] = _parse_musan_annotations(ann_text)
                                print(
                                    f"[prep] Parsed {len(annotations_by_subdir[subdir])} annotations for {subdir} "
                                    f"(verified_instrumental={_count_verified_instrumental()})",
                                    flush=True,
                                )
                        elif fname.endswith(".wav"):
                            if member.size < 32_000 * 30:
                                continue
                            track_id = Path(fname).stem
                            ann = annotations_by_subdir.get(subdir)
                            # Once ANNOTATIONS is loaded, skip vocal tracks immediately without reading bytes.
                            if ann is not None:
                                meta = ann.get(track_id, {})
                                voc = meta.get("vocals", "N" if subdir == "hd-classical" else "Y")
                                if voc != "N":
                                    continue
                            fobj = tf.extractfile(member)
                            if fobj is None:
                                continue
                            raw_wav = fobj.read()
                            out_path = tmp_music_root / f"{subdir}__{fname}"
                            out_path.write_bytes(raw_wav)
                            candidate_files[subdir].append(
                                {
                                    "subdir": subdir,
                                    "track_id": track_id,
                                    "musan_rel_path": name,
                                    "tmp_path": out_path,
                                    "raw_sha256": _sha256_bytes(raw_wav),
                                }
                            )
                        if _count_verified_instrumental() >= 20:
                            print(
                                f"[prep] Collected {_count_verified_instrumental()} verified instrumental MUSAN tracks; stopping stream.",
                                flush=True,
                            )
                            break
            if _count_verified_instrumental() >= 8:
                break
        except Exception as exc:
            print(f"[prep] MUSAN mirror {url} failed: {exc}", flush=True)

    # Filter strictly to non-vocal / instrumental tracks (vocals == N) and compute acoustic texture stats.
    instrumental_pool: list[dict[str, Any]] = []
    for subdir, items in candidate_files.items():
        ann = annotations_by_subdir.get(subdir, {})
        for item in items:
            meta = ann.get(item["track_id"], {})
            vocals = meta.get("vocals", "N" if subdir == "hd-classical" else "Y")
            if vocals != "N":
                continue
            try:
                audio_arr, sr = sf.read(str(item["tmp_path"]), dtype="float32")
            except Exception:
                continue
            mono_16k = _resample_to_16k_mono(audio_arr, int(sr))
            if mono_16k.size < 30 * TARGET_SR or not np.all(np.isfinite(mono_16k)):
                continue
            frame_len = TARGET_SR
            n_win = mono_16k.shape[0] // frame_len
            win_rms = np.array(
                [
                    float(np.sqrt(np.mean(mono_16k[i * frame_len : (i + 1) * frame_len].astype(np.float64) ** 2)))
                    for i in range(n_win)
                ],
                dtype=np.float64,
            )
            median_rms = float(np.median(win_rms))
            if median_rms < 1e-3:
                continue
            spec = np.abs(np.fft.rfft(mono_16k[: min(mono_16k.size, 30 * TARGET_SR)])) ** 2
            freqs = np.fft.rfftfreq(min(mono_16k.size, 30 * TARGET_SR), d=1.0 / TARGET_SR)
            total_e = float(np.sum(spec)) + 1e-12
            mid_ratio = float(np.sum(spec[(freqs >= 300) & (freqs <= 3400)])) / total_e
            dynamic_cv = float(np.std(win_rms) / (np.mean(win_rms) + 1e-12))

            instrumental_pool.append(
                {
                    **item,
                    "genre": meta.get("genre", subdir),
                    "artist": meta.get("artist", ""),
                    "vocals": vocals,
                    "duration_sec": round(float(mono_16k.shape[0]) / TARGET_SR, 3),
                    "mid_band_ratio": round(mid_ratio, 4),
                    "dynamic_cv": round(dynamic_cv, 4),
                    "samples": mono_16k,
                }
            )

    print(f"[prep] Instrumental MUSAN pool size: {len(instrumental_pool)}", flush=True)
    if len(instrumental_pool) < 8:
        raise RuntimeError(f"Expected >= 8 instrumental MUSAN tracks, found {len(instrumental_pool)}")

    # Deterministically select 8 tracks maximizing genre diversity and spanning sparse/dynamic
    # to dense/steady and low-to-high mid-band (300-3400Hz) acoustic textures.
    selected_tracks: list[dict[str, Any]] = []
    used_ids: set[str] = set()
    by_genre: dict[str, list[dict[str, Any]]] = {}
    for tr in instrumental_pool:
        by_genre.setdefault(tr["genre"], []).append(tr)
    for g in sorted(by_genre.keys()):
        by_genre[g].sort(key=lambda x: (x["dynamic_cv"], x["mid_band_ratio"], x["track_id"]))

    # Round-robin across genres picking diverse dynamic_cv/mid_band_ratio tracks.
    round_idx = 0
    while len(selected_tracks) < 8:
        added_this_round = False
        for g in sorted(by_genre.keys()):
            group = by_genre[g]
            if round_idx < len(group):
                # Alternate low-dynamic and high-dynamic ends of each genre.
                cand = group[round_idx // 2] if round_idx % 2 == 0 else group[-(1 + round_idx // 2)]
                if cand["track_id"] not in used_ids:
                    used_ids.add(cand["track_id"])
                    selected_tracks.append(cand)
                    added_this_round = True
                    if len(selected_tracks) >= 8:
                        break
        if not added_this_round:
            break
        round_idx += 1

    texture_labels = {
        "hd-classical": "classical_acoustic_or_orchestral",
        "fma-western-art": "classical_chamber_or_solo",
        "fma": "fma_diverse_instrumental",
    }

    music_tracks_meta: list[dict[str, Any]] = []
    music_samples_by_idx: list[Any] = []
    for idx, tr in enumerate(selected_tracks):
        wav_rel = f"music_8/musan_music_{idx:02d}_{tr['track_id']}.wav"
        wav_abs = datasets_root / wav_rel
        sf.write(str(wav_abs), tr["samples"], TARGET_SR, subtype="PCM_16")
        music_samples_by_idx.append(tr["samples"])
        music_tracks_meta.append(
            {
                "track_index": idx,
                "track_id": tr["track_id"],
                "musan_rel_path": tr["musan_rel_path"],
                "subdir": tr["subdir"],
                "genre": tr["genre"],
                "vocals": tr["vocals"],
                "artist": tr["artist"],
                "texture_group": texture_labels.get(tr["subdir"], tr["subdir"]),
                "duration_sec": tr["duration_sec"],
                "mid_band_ratio": tr["mid_band_ratio"],
                "dynamic_cv": tr["dynamic_cv"],
                "wav_rel_path": wav_rel,
                "wav_sha256": _sha256_file(wav_abs),
                "source_raw_sha256": tr["raw_sha256"],
            }
        )

    # Deterministically assign each utterance to 1 music track & 1 active music start offset
    # so the EXACT same music segment is used across all 6 SNRs, all models, all filters, and VAD modes.
    rng_mix = np.random.default_rng(DATASET_SEED + 1)
    for u_idx, utt in enumerate(utterances):
        t_idx = u_idx % len(music_tracks_meta)
        m_arr = music_samples_by_idx[t_idx]
        u_samples = int(round(utt["audio_sec"] * TARGET_SR))
        max_start = max(1, m_arr.shape[0] - u_samples - TARGET_SR)
        chosen_start = 0
        for _attempt in range(20):
            cand_start = int(rng_mix.integers(0, max_start))
            excerpt = _extract_music_excerpt(m_arr, u_samples, cand_start)
            if float(np.sqrt(np.mean(excerpt.astype(np.float64) ** 2))) >= 5e-3:
                chosen_start = cand_start
                break
        utt["music_track_index"] = t_idx
        utt["music_track_id"] = music_tracks_meta[t_idx]["track_id"]
        utt["music_start_sample"] = chosen_start

    manifest = {
        "schema_version": "1.0",
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "dataset_seed": DATASET_SEED,
        "speech_corpus": {
            "name": "Google FLEURS",
            "repo": "google/fleurs",
            "license": "CC-BY-4.0",
            "commit_sha": FLEURS_COMMIT_SHA,
            "split": "test",
            "configs": FLEURS_LANG_CONFIGS,
            "parquet_urls": FLEURS_PARQUET_URLS,
            "parquet_sha256": fleurs_parquet_hashes,
            "utterances_per_language": UTTERANCES_PER_LANG,
            "total_utterances": len(utterances),
        },
        "music_corpus": {
            "name": "OpenSLR-17 MUSAN (music subset, vocals=N instrumental only)",
            "source_url": used_musan_url,
            "license": "CC-BY-4.0",
            "track_count": len(music_tracks_meta),
        },
        "mixing_protocol": {
            "sample_rate": TARGET_SR,
            "active_speech_frame_ms": 20,
            "active_speech_hop_ms": 10,
            "active_speech_threshold_db": ACTIVE_SPEECH_THRESHOLD_DB,
            "peak_normalization_ceiling": 0.99,
            "paired_music_excerpt_per_utterance": True,
        },
        "models_sha256": {
            "sensevoice_model_int8": _sha256_file(model_paths["sensevoice_model"]),
            "sensevoice_tokens": _sha256_file(model_paths["sensevoice_tokens"]),
            "silero_vad": _sha256_file(model_paths["silero_vad"]),
        },
        "music_tracks": music_tracks_meta,
        "utterances": utterances,
    }

    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    vol.commit()

    wall_sec = round(time.perf_counter() - t_start, 3)
    print(f"[prep] Done in {wall_sec}s: {len(utterances)} utterances, {len(music_tracks_meta)} music tracks.", flush=True)
    return {
        "reused": False,
        "utterance_count": len(utterances),
        "music_track_count": len(music_tracks_meta),
        "wall_sec": wall_sec,
        "manifest_sha256": _sha256_file(manifest_path),
    }


def _run_production_4s_vad_and_transcribe(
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
    vad_cfg.silero_vad.threshold = 0.45
    vad_cfg.silero_vad.min_silence_duration = 0.22
    vad_cfg.silero_vad.min_speech_duration = 0.20
    vad_cfg.silero_vad.max_speech_duration = 4.0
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
    timeout=1800,
    max_containers=8,
    retries=2,
    volumes={str(VOL_PATH): vol},
)
def run_sensevoice_shard(
    run_id: str,
    shard_id: str,
    language: str,
    snr_db: int | None,
    audio_filter: str,
    vad_mode: str,
    experiment: str,
    utterance_ids: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    import sherpa_onnx
    import soundfile as sf

    t_wall0 = time.perf_counter()
    vol.reload()

    shard_dir = VOL_PATH / "runs" / run_id / "shards"
    telem_dir = VOL_PATH / "runs" / run_id / "telemetry"
    shard_dir.mkdir(parents=True, exist_ok=True)
    telem_dir.mkdir(parents=True, exist_ok=True)

    shard_path = shard_dir / f"{shard_id}.jsonl"
    telem_path = telem_dir / f"{shard_id}.json"

    if shard_path.exists() and telem_path.exists() and not force:
        cached_telem = json.loads(telem_path.read_text(encoding="utf-8"))
        print(f"[sv:{shard_id}] Reusing completed shard ({cached_telem.get('row_count')} rows)", flush=True)
        return cached_telem

    datasets_root = VOL_PATH / "datasets"
    manifest = json.loads((datasets_root / "benchmark_manifest.json").read_text(encoding="utf-8"))
    models_root = VOL_PATH / "models"
    model_paths = _ensure_sensevoice_and_vad(models_root)

    recognizer = sherpa_onnx.OfflineRecognizer.from_sense_voice(
        model=str(model_paths["sensevoice_model"]),
        tokens=str(model_paths["sensevoice_tokens"]),
        num_threads=4,
        sample_rate=TARGET_SR,
        provider="cpu",
        language=language,
        use_itn=True,
    )

    music_cache: dict[int, Any] = {}
    for tr in manifest["music_tracks"]:
        arr, _sr = sf.read(str(datasets_root / tr["wav_rel_path"]), dtype="float32")
        music_cache[int(tr["track_index"])] = arr

    target_utts = [u for u in manifest["utterances"] if u["language"] == language]
    if utterance_ids is not None:
        allowed = set(utterance_ids)
        target_utts = [u for u in target_utts if u["utterance_id"] in allowed]

    # Warmup call so JIT/ONNX graph init isn't charged to the first measured utterance.
    if target_utts:
        warm_arr, _ = sf.read(str(datasets_root / target_utts[0]["wav_rel_path"]), dtype="float32")
        ws = recognizer.create_stream()
        ws.accept_waveform(TARGET_SR, warm_arr[: min(warm_arr.size, TARGET_SR)].tolist())
        recognizer.decode_stream(ws)

    rows: list[dict[str, Any]] = []
    total_audio_sec = 0.0
    for idx, utt in enumerate(target_utts):
        speech_arr, _ = sf.read(str(datasets_root / utt["wav_rel_path"]), dtype="float32")
        audio_sec = float(speech_arr.shape[0]) / TARGET_SR
        total_audio_sec += audio_sec

        mixed, achieved_snr, achieved_active_snr, norm_gain = _mix_speech_and_music(
            speech_arr,
            music_cache[int(utt["music_track_index"])],
            int(utt["music_start_sample"]),
            snr_db,
        )

        decoded, decode_filter_ms, decode_err = _apply_ffmpeg_decode_and_filter(mixed, audio_filter)
        if decode_err or decoded.size == 0:
            rows.append(
                {
                    "experiment": experiment,
                    "utterance_id": utt["utterance_id"],
                    "fleurs_id": utt["fleurs_id"],
                    "language": language,
                    "model": "sensevoice_small_int8",
                    "snr_db": snr_db,
                    "snr_label": _snr_tag(snr_db),
                    "audio_filter": audio_filter,
                    "vad_mode": vad_mode,
                    "music_track_id": utt["music_track_id"] if snr_db is not None else None,
                    "achieved_snr_db": achieved_snr,
                    "achieved_active_frame_snr_db": achieved_active_snr,
                    "peak_norm_gain": norm_gain,
                    "audio_sec": round(audio_sec, 4),
                    "reference_text": utt["reference_text"],
                    "hypothesis_text": "",
                    "status": "decode_failed",
                    "error_message": decode_err or "empty decoded audio",
                    "decode_filter_ms": round(decode_filter_ms, 3),
                    "vad_ms": 0.0,
                    "transcribe_ms": 0.0,
                    "pipeline_ms": round(decode_filter_ms, 3),
                    "vad_segment_count": 0,
                    "vad_retained_audio_sec": 0.0,
                }
            )
            continue

        vad_ms = 0.0
        vad_seg_count = 1
        vad_retained_sec = round(float(decoded.size) / TARGET_SR, 4)

        try:
            if vad_mode == "production_4s_vad":
                hyp_text, vad_ms, transcribe_ms, vad_seg_count, vad_retained_sec = (
                    _run_production_4s_vad_and_transcribe(
                        decoded,
                        recognizer,
                        model_paths["silero_vad"],
                        language,
                    )
                )
            else:
                t0 = time.perf_counter()
                stream = recognizer.create_stream()
                stream.accept_waveform(TARGET_SR, decoded.tolist())
                recognizer.decode_stream(stream)
                transcribe_ms = (time.perf_counter() - t0) * 1000.0
                hyp_text = _clean_sensevoice_text(str(stream.result.text))

            pipeline_ms = decode_filter_ms + vad_ms + transcribe_ms
            rows.append(
                {
                    "experiment": experiment,
                    "utterance_id": utt["utterance_id"],
                    "fleurs_id": utt["fleurs_id"],
                    "language": language,
                    "model": "sensevoice_small_int8",
                    "snr_db": snr_db,
                    "snr_label": _snr_tag(snr_db),
                    "audio_filter": audio_filter,
                    "vad_mode": vad_mode,
                    "music_track_id": utt["music_track_id"] if snr_db is not None else None,
                    "achieved_snr_db": achieved_snr,
                    "achieved_active_frame_snr_db": achieved_active_snr,
                    "peak_norm_gain": norm_gain,
                    "audio_sec": round(audio_sec, 4),
                    "reference_text": utt["reference_text"],
                    "hypothesis_text": hyp_text,
                    "status": "ok",
                    "error_message": "",
                    "decode_filter_ms": round(decode_filter_ms, 3),
                    "vad_ms": round(vad_ms, 3),
                    "transcribe_ms": round(transcribe_ms, 3),
                    "pipeline_ms": round(pipeline_ms, 3),
                    "vad_segment_count": vad_seg_count,
                    "vad_retained_audio_sec": vad_retained_sec,
                }
            )
        except Exception as exc:
            rows.append(
                {
                    "experiment": experiment,
                    "utterance_id": utt["utterance_id"],
                    "fleurs_id": utt["fleurs_id"],
                    "language": language,
                    "model": "sensevoice_small_int8",
                    "snr_db": snr_db,
                    "snr_label": _snr_tag(snr_db),
                    "audio_filter": audio_filter,
                    "vad_mode": vad_mode,
                    "music_track_id": utt["music_track_id"] if snr_db is not None else None,
                    "achieved_snr_db": achieved_snr,
                    "achieved_active_frame_snr_db": achieved_active_snr,
                    "peak_norm_gain": norm_gain,
                    "audio_sec": round(audio_sec, 4),
                    "reference_text": utt["reference_text"],
                    "hypothesis_text": "",
                    "status": "inference_failed",
                    "error_message": str(exc),
                    "decode_filter_ms": round(decode_filter_ms, 3),
                    "vad_ms": round(vad_ms, 3),
                    "transcribe_ms": 0.0,
                    "pipeline_ms": round(decode_filter_ms + vad_ms, 3),
                    "vad_segment_count": vad_seg_count,
                    "vad_retained_audio_sec": vad_retained_sec,
                }
            )

        if (idx + 1) % 40 == 0 or (idx + 1) == len(target_utts):
            print(f"[sv:{shard_id}] {idx + 1}/{len(target_utts)} done", flush=True)

    tmp_shard = shard_path.with_suffix(".jsonl.tmp")
    with tmp_shard.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp_shard.replace(shard_path)

    wall_sec = round(time.perf_counter() - t_wall0, 3)
    telemetry = {
        "shard_id": shard_id,
        "workload": f"sensevoice_small_int8/{experiment}/{language}/{_snr_tag(snr_db)}/{audio_filter}/{vad_mode}",
        "model": "sensevoice_small_int8",
        "gpu_sku": None,
        "gpu_name": None,
        "cpu_count": 4,
        "host_cpu_count": os.cpu_count() or 4,
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "sherpa_onnx_version": getattr(sherpa_onnx, "__version__", "unknown"),
        "row_count": len(rows),
        "wall_sec": wall_sec,
        "total_audio_sec": round(total_audio_sec, 3),
        "estimated_usd": _estimate_usd(None, 4.0, wall_sec),
    }
    telem_path.write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    vol.commit()
    return telemetry


@app.function(
    image=gpu_image,
    gpu=["A10G", "L40S", "L4", "T4"],
    cpu=4.0,
    memory=16384,
    timeout=1800,
    max_containers=8,
    retries=2,
    volumes={str(VOL_PATH): vol},
)
def run_whisper_gpu_shard(
    run_id: str,
    shard_id: str,
    model_key: str,
    whisper_model_name: str,
    language: str,
    snr_db: int | None,
    utterance_ids: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    import ctranslate2
    import faster_whisper
    import soundfile as sf

    t_wall0 = time.perf_counter()
    # FAIL-CLOSED GPU ASSERTION: never silently fall back to CPU.
    cuda_count = ctranslate2.get_cuda_device_count()
    if cuda_count <= 0:
        raise RuntimeError(
            f"FAIL-CLOSED GPU ASSERTION: ctranslate2.get_cuda_device_count() == {cuda_count} (expected > 0)"
        )

    smi_proc = subprocess.run(
        ["nvidia-smi", "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader"],
        capture_output=True,
        text=True,
        check=False,
        timeout=15,
    )
    gpu_info = smi_proc.stdout.strip().splitlines()[0] if smi_proc.stdout.strip() else "unknown"
    gpu_name = gpu_info.split(",")[0].strip()
    gpu_sku = _detect_gpu_sku(gpu_name)
    print(
        f"[gpu:{shard_id}] CUDA verified (count={cuda_count}, gpu='{gpu_info}', sku={gpu_sku})",
        flush=True,
    )

    vol.reload()
    shard_dir = VOL_PATH / "runs" / run_id / "shards"
    telem_dir = VOL_PATH / "runs" / run_id / "telemetry"
    shard_dir.mkdir(parents=True, exist_ok=True)
    telem_dir.mkdir(parents=True, exist_ok=True)

    shard_path = shard_dir / f"{shard_id}.jsonl"
    telem_path = telem_dir / f"{shard_id}.json"

    if shard_path.exists() and telem_path.exists() and not force:
        cached_telem = json.loads(telem_path.read_text(encoding="utf-8"))
        print(f"[gpu:{shard_id}] Reusing completed shard ({cached_telem.get('row_count')} rows)", flush=True)
        return cached_telem

    datasets_root = VOL_PATH / "datasets"
    manifest = json.loads((datasets_root / "benchmark_manifest.json").read_text(encoding="utf-8"))

    hf_cache_dir = VOL_PATH / "models" / "hf_cache"
    hf_cache_dir.mkdir(parents=True, exist_ok=True)

    model = faster_whisper.WhisperModel(
        whisper_model_name,
        device="cuda",
        compute_type="int8_float16",
        download_root=str(hf_cache_dir),
    )

    music_cache: dict[int, Any] = {}
    for tr in manifest["music_tracks"]:
        arr, _sr = sf.read(str(datasets_root / tr["wav_rel_path"]), dtype="float32")
        music_cache[int(tr["track_index"])] = arr

    target_utts = [u for u in manifest["utterances"] if u["language"] == language]
    if utterance_ids is not None:
        allowed = set(utterance_ids)
        target_utts = [u for u in target_utts if u["utterance_id"] in allowed]

    # Warmup GPU kernels so first-utterance CUDA init doesn't distort RTF.
    if target_utts:
        warm_arr, _ = sf.read(str(datasets_root / target_utts[0]["wav_rel_path"]), dtype="float32")
        w_iter, _ = model.transcribe(
            warm_arr[: min(warm_arr.size, TARGET_SR)],
            language=language,
            beam_size=1,
            vad_filter=False,
            condition_on_previous_text=False,
            word_timestamps=False,
        )
        list(w_iter)

    rows: list[dict[str, Any]] = []
    total_audio_sec = 0.0

    for idx, utt in enumerate(target_utts):
        speech_arr, _ = sf.read(str(datasets_root / utt["wav_rel_path"]), dtype="float32")
        audio_sec = float(speech_arr.shape[0]) / TARGET_SR
        total_audio_sec += audio_sec

        mixed, achieved_snr, achieved_active_snr, norm_gain = _mix_speech_and_music(
            speech_arr,
            music_cache[int(utt["music_track_index"])],
            int(utt["music_start_sample"]),
            snr_db,
        )

        decoded, decode_filter_ms, decode_err = _apply_ffmpeg_decode_and_filter(mixed, "none")
        if decode_err or decoded.size == 0:
            rows.append(
                {
                    "experiment": "exp1_model_snr",
                    "utterance_id": utt["utterance_id"],
                    "fleurs_id": utt["fleurs_id"],
                    "language": language,
                    "model": model_key,
                    "snr_db": snr_db,
                    "snr_label": _snr_tag(snr_db),
                    "audio_filter": "none",
                    "vad_mode": "reference",
                    "music_track_id": utt["music_track_id"] if snr_db is not None else None,
                    "achieved_snr_db": achieved_snr,
                    "achieved_active_frame_snr_db": achieved_active_snr,
                    "peak_norm_gain": norm_gain,
                    "audio_sec": round(audio_sec, 4),
                    "reference_text": utt["reference_text"],
                    "hypothesis_text": "",
                    "status": "decode_failed",
                    "error_message": decode_err or "empty decoded audio",
                    "decode_filter_ms": round(decode_filter_ms, 3),
                    "vad_ms": 0.0,
                    "transcribe_ms": 0.0,
                    "pipeline_ms": round(decode_filter_ms, 3),
                    "vad_segment_count": 0,
                    "vad_retained_audio_sec": 0.0,
                }
            )
            continue

        try:
            t0 = time.perf_counter()
            seg_iter, _info = model.transcribe(
                decoded,
                language=language,
                beam_size=1,
                vad_filter=False,
                condition_on_previous_text=False,
                word_timestamps=False,
            )
            text_parts = [_clean_sensevoice_text(str(seg.text)) for seg in seg_iter]
            transcribe_ms = (time.perf_counter() - t0) * 1000.0
            sep = " " if language == "ko" else ""
            hyp_text = sep.join(p for p in text_parts if p).strip()
            pipeline_ms = decode_filter_ms + transcribe_ms

            rows.append(
                {
                    "experiment": "exp1_model_snr",
                    "utterance_id": utt["utterance_id"],
                    "fleurs_id": utt["fleurs_id"],
                    "language": language,
                    "model": model_key,
                    "snr_db": snr_db,
                    "snr_label": _snr_tag(snr_db),
                    "audio_filter": "none",
                    "vad_mode": "reference",
                    "music_track_id": utt["music_track_id"] if snr_db is not None else None,
                    "achieved_snr_db": achieved_snr,
                    "achieved_active_frame_snr_db": achieved_active_snr,
                    "peak_norm_gain": norm_gain,
                    "audio_sec": round(audio_sec, 4),
                    "reference_text": utt["reference_text"],
                    "hypothesis_text": hyp_text,
                    "status": "ok",
                    "error_message": "",
                    "decode_filter_ms": round(decode_filter_ms, 3),
                    "vad_ms": 0.0,
                    "transcribe_ms": round(transcribe_ms, 3),
                    "pipeline_ms": round(pipeline_ms, 3),
                    "vad_segment_count": 1,
                    "vad_retained_audio_sec": round(float(decoded.size) / TARGET_SR, 4),
                }
            )
        except Exception as exc:
            rows.append(
                {
                    "experiment": "exp1_model_snr",
                    "utterance_id": utt["utterance_id"],
                    "fleurs_id": utt["fleurs_id"],
                    "language": language,
                    "model": model_key,
                    "snr_db": snr_db,
                    "snr_label": _snr_tag(snr_db),
                    "audio_filter": "none",
                    "vad_mode": "reference",
                    "music_track_id": utt["music_track_id"] if snr_db is not None else None,
                    "achieved_snr_db": achieved_snr,
                    "achieved_active_frame_snr_db": achieved_active_snr,
                    "peak_norm_gain": norm_gain,
                    "audio_sec": round(audio_sec, 4),
                    "reference_text": utt["reference_text"],
                    "hypothesis_text": "",
                    "status": "inference_failed",
                    "error_message": str(exc),
                    "decode_filter_ms": round(decode_filter_ms, 3),
                    "vad_ms": 0.0,
                    "transcribe_ms": 0.0,
                    "pipeline_ms": round(decode_filter_ms, 3),
                    "vad_segment_count": 0,
                    "vad_retained_audio_sec": 0.0,
                }
            )

        if (idx + 1) % 40 == 0 or (idx + 1) == len(target_utts):
            print(f"[gpu:{shard_id}] {idx + 1}/{len(target_utts)} done", flush=True)

    tmp_shard = shard_path.with_suffix(".jsonl.tmp")
    with tmp_shard.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp_shard.replace(shard_path)

    wall_sec = round(time.perf_counter() - t_wall0, 3)
    telemetry = {
        "shard_id": shard_id,
        "workload": f"{model_key}/exp1_model_snr/{language}/{_snr_tag(snr_db)}/none/reference",
        "model": model_key,
        "gpu_sku": gpu_sku,
        "gpu_name": gpu_info,
        "cuda_device_count": cuda_count,
        "cpu_count": 4,
        "host_cpu_count": os.cpu_count() or 4,
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "ctranslate2_version": getattr(ctranslate2, "__version__", "unknown"),
        "faster_whisper_version": getattr(faster_whisper, "__version__", "unknown"),
        "row_count": len(rows),
        "wall_sec": wall_sec,
        "total_audio_sec": round(total_audio_sec, 3),
        "estimated_usd": _estimate_usd(gpu_sku, 4.0, wall_sec),
    }
    telem_path.write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    vol.commit()
    return telemetry


@app.function(
    image=cpu_image,
    cpu=2.0,
    memory=4096,
    timeout=600,
    volumes={str(VOL_PATH): vol},
)
def merge_run_outputs(run_id: str) -> dict[str, Any]:
    vol.reload()
    run_root = VOL_PATH / "runs" / run_id
    shard_dir = run_root / "shards"
    telem_dir = run_root / "telemetry"

    shard_files = sorted(shard_dir.glob("*.jsonl"))
    telem_files = sorted(telem_dir.glob("*.json"))

    merged_path = run_root / "asr_results.jsonl"
    total_rows = 0
    with merged_path.open("w", encoding="utf-8") as out_fh:
        for sf_path in shard_files:
            with sf_path.open("r", encoding="utf-8") as in_fh:
                for line in in_fh:
                    if line.strip():
                        out_fh.write(line)
                        total_rows += 1

    telemetry_rows = [json.loads(tf.read_text(encoding="utf-8")) for tf in telem_files]
    manifest = json.loads((VOL_PATH / "datasets" / "benchmark_manifest.json").read_text(encoding="utf-8"))

    env_payload = {
        "schema_version": "1.0",
        "run_id": run_id,
        "merged_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "modal_app": APP_NAME,
        "modal_volume": VOLUME_NAME,
        "total_rows": total_rows,
        "shard_count": len(shard_files),
        "speech_corpus": manifest["speech_corpus"],
        "music_corpus": manifest["music_corpus"],
        "mixing_protocol": manifest["mixing_protocol"],
        "models_sha256": manifest["models_sha256"],
        "music_tracks": manifest["music_tracks"],
        "compute_summary": {
            "total_wall_sec_sum": round(sum(t["wall_sec"] for t in telemetry_rows), 3),
            "total_audio_sec_processed": round(sum(t["total_audio_sec"] for t in telemetry_rows), 3),
            "total_estimated_usd": round(sum(t["estimated_usd"] for t in telemetry_rows), 6),
            "gpu_skus_observed": sorted({t["gpu_sku"] for t in telemetry_rows if t.get("gpu_sku")}),
            "worker_count": len(telemetry_rows),
        },
        "workloads": telemetry_rows,
    }
    env_path = run_root / "environment.json"
    env_path.write_text(json.dumps(env_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    vol.commit()

    return {
        "run_id": run_id,
        "total_rows": total_rows,
        "shard_count": len(shard_files),
        "merged_bytes": merged_path.stat().st_size,
        "total_estimated_usd": env_payload["compute_summary"]["total_estimated_usd"],
        "gpu_skus_observed": env_payload["compute_summary"]["gpu_skus_observed"],
    }


@app.function(
    image=cpu_image,
    cpu=1.0,
    memory=2048,
    timeout=300,
    volumes={str(VOL_PATH): vol},
)
def read_manifest_smoke_ids() -> dict[str, list[str]]:
    vol.reload()
    manifest = json.loads((VOL_PATH / "datasets" / "benchmark_manifest.json").read_text(encoding="utf-8"))
    by_lang: dict[str, list[str]] = {"zh": [], "ja": [], "ko": []}
    for utt in manifest["utterances"]:
        lang = utt["language"]
        if len(by_lang[lang]) < 1:
            by_lang[lang].append(utt["utterance_id"])
    return by_lang


@app.function(
    image=cpu_image,
    cpu=1.0,
    memory=2048,
    timeout=300,
    volumes={str(VOL_PATH): vol},
)
def read_run_sample_rows(run_id: str, limit: int = 20) -> list[dict[str, Any]]:
    vol.reload()
    merged = VOL_PATH / "runs" / run_id / "asr_results.jsonl"
    out: list[dict[str, Any]] = []
    with merged.open("r", encoding="utf-8") as fh:
        for line in fh:
            if line.strip():
                out.append(json.loads(line))
                if len(out) >= limit:
                    break
    return out


@app.local_entrypoint()
def main(
    mode: str = "smoke",
    run_id: str = "cjk_asr_v1",
    force_prep: bool = False,
    force_shards: bool = False,
) -> None:
    print(f"[local] Starting mode={mode} run_id={run_id}", flush=True)
    prep_res = prepare_datasets_and_models.remote(force_rebuild=force_prep)
    print(f"[local] Prep result: {json.dumps(prep_res)}", flush=True)

    if mode == "prepare":
        return

    if mode == "smoke":
        smoke_run_id = f"{run_id}_smoke"
        smoke_ids = read_manifest_smoke_ids.remote()
        print(f"[local] Smoke utterance IDs (3 clips, 1 per lang): {smoke_ids}", flush=True)

        sv_jobs = [
            (smoke_run_id, f"smoke_sv_{lang}_p5_none", lang, 5, "none", "reference", "exp1_model_snr", smoke_ids[lang], True)
            for lang in ("zh", "ja", "ko")
        ] + [
            (smoke_run_id, "smoke_sv_zh_p5_speech", "zh", 5, "speech", "reference", "exp2_filter_ablation", smoke_ids["zh"], True),
            (smoke_run_id, "smoke_sv_zh_p5_vad4s", "zh", 5, "none", "production_4s_vad", "exp3_vad_ablation", smoke_ids["zh"], True),
        ]
        gpu_jobs = [
            (smoke_run_id, "smoke_ws_zh_p5", "faster_whisper_small", "small", "zh", 5, smoke_ids["zh"], True),
            (smoke_run_id, "smoke_wt_zh_p5", "faster_whisper_large_v3_turbo", "large-v3-turbo", "zh", 5, smoke_ids["zh"], True),
            (smoke_run_id, "smoke_wt_ja_p5", "faster_whisper_large_v3_turbo", "large-v3-turbo", "ja", 5, smoke_ids["ja"], True),
            (smoke_run_id, "smoke_wt_ko_p5", "faster_whisper_large_v3_turbo", "large-v3-turbo", "ko", 5, smoke_ids["ko"], True),
        ]

        sv_handles = [run_sensevoice_shard.spawn(*job) for job in sv_jobs]
        gpu_handles = [run_whisper_gpu_shard.spawn(*job) for job in gpu_jobs]

        sv_telem = [h.get() for h in sv_handles]
        gpu_telem = [h.get() for h in gpu_handles]

        merge_res = merge_run_outputs.remote(smoke_run_id)
        samples = read_run_sample_rows.remote(smoke_run_id, limit=20)
        print(f"[local] Smoke merge: {json.dumps(merge_res)}", flush=True)
        print("[local] Smoke GPU telemetry:", json.dumps(gpu_telem, indent=2), flush=True)
        print("[local] Smoke CPU telemetry:", json.dumps(sv_telem, indent=2), flush=True)
        for row in samples:
            print(
                f"  [{row['model']:29s} | {row['language']} | {row['snr_label']:8s} | {row['audio_filter']:10s} | {row['vad_mode']:17s}] "
                f"status={row['status']} snr={row['achieved_snr_db']} "
                f"ref={row['reference_text'][:24]!r} -> hyp={row['hypothesis_text'][:24]!r}",
                flush=True,
            )
        return

    if mode != "full":
        raise ValueError(f"Unsupported mode: {mode!r} (expected 'prepare', 'smoke', or 'full')")

    langs = ("zh", "ja", "ko")
    sv_jobs: list[tuple[Any, ...]] = []
    gpu_jobs: list[tuple[Any, ...]] = []

    # Experiment 1: 3 models x 6 SNRs x 3 languages (audio_filter='none', vad_mode='reference') = 6,480 runs.
    for lang in langs:
        for snr in EXP1_SNRS:
            tag = _snr_tag(snr)
            sv_jobs.append(
                (run_id, f"exp1_sv_{lang}_{tag}", lang, snr, "none", "reference", "exp1_model_snr", None, force_shards)
            )
            gpu_jobs.append(
                (run_id, f"exp1_wsmall_{lang}_{tag}", "faster_whisper_small", "small", lang, snr, None, force_shards)
            )
            gpu_jobs.append(
                (
                    run_id,
                    f"exp1_wturbo_{lang}_{tag}",
                    "faster_whisper_large_v3_turbo",
                    "large-v3-turbo",
                    lang,
                    snr,
                    None,
                    force_shards,
                )
            )

    # Experiment 2: 3 new filters (bandpass, dynaudnorm, speech) x 4 SNRs x 3 languages = 4,320 new runs.
    for lang in langs:
        for snr in EXP2_SNRS:
            tag = _snr_tag(snr)
            for af in EXP2_NEW_FILTERS:
                sv_jobs.append(
                    (
                        run_id,
                        f"exp2_sv_{lang}_{tag}_{af}",
                        lang,
                        snr,
                        af,
                        "reference",
                        "exp2_filter_ablation",
                        None,
                        force_shards,
                    )
                )

    # Experiment 3: production 4s Silero VAD ablation x 3 SNRs x 3 languages = 1,080 runs.
    for lang in langs:
        for snr in EXP3_SNRS:
            tag = _snr_tag(snr)
            sv_jobs.append(
                (
                    run_id,
                    f"exp3_sv_{lang}_{tag}_vad4s",
                    lang,
                    snr,
                    "none",
                    "production_4s_vad",
                    "exp3_vad_ablation",
                    None,
                    force_shards,
                )
            )

    print(
        f"[local] Launching full sweep: {len(sv_jobs)} CPU shards ({len(sv_jobs)*120} runs) + "
        f"{len(gpu_jobs)} GPU shards ({len(gpu_jobs)*120} runs) = {(len(sv_jobs)+len(gpu_jobs))*120} total runs.",
        flush=True,
    )

    t0 = time.perf_counter()
    sv_handles = [run_sensevoice_shard.spawn(*job) for job in sv_jobs]
    gpu_handles = [run_whisper_gpu_shard.spawn(*job) for job in gpu_jobs]

    gpu_done = 0
    for h in gpu_handles:
        res = h.get()
        gpu_done += 1
        print(
            f"[local] GPU {gpu_done}/{len(gpu_handles)} complete: {res['shard_id']} "
            f"sku={res['gpu_sku']} wall={res['wall_sec']}s usd=${res['estimated_usd']}",
            flush=True,
        )

    sv_done = 0
    for h in sv_handles:
        res = h.get()
        sv_done += 1
        if sv_done % 10 == 0 or sv_done == len(sv_handles):
            print(
                f"[local] CPU {sv_done}/{len(sv_handles)} complete: {res['shard_id']} "
                f"wall={res['wall_sec']}s usd=${res['estimated_usd']}",
                flush=True,
            )

    merge_res = merge_run_outputs.remote(run_id)
    wall_total = round(time.perf_counter() - t0, 2)
    print(f"[local] FULL SWEEP COMPLETE in {wall_total}s: {json.dumps(merge_res, indent=2)}", flush=True)
