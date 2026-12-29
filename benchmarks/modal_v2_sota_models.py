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
import tempfile
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import modal

APP_NAME = "pinyinstream-cjk-asr-v2-sota"
VOLUME_NAME = "pinyinstream-asr-bench"
VOL_PATH = Path("/vol")
DEFAULT_RUN_ID = "cjk_asr_v2_sota"

TARGET_SR = 16_000
ACTIVE_SPEECH_THRESHOLD_DB = -35.0
ALL_SNRS: tuple[int | None, ...] = (None, 20, 10, 5, 0, -5)

GPU_HOURLY_USD: dict[str, float] = {
    "T4": 0.59,
    "L4": 0.80,
    "A10G": 1.10,
    "L40S": 1.95,
}

SPECIAL_TAG_RE = re.compile(r"<\|[^|]+\|>")

QWEN_LANG_NAMES: dict[str, str] = {
    "zh": "Chinese",
    "ja": "Japanese",
    "ko": "Korean",
}
NEMOTRON_PROMPT_LOCALES: dict[str, str] = {
    "zh": "zh-CN",
    "ja": "ja-JP",
    "ko": "ko-KR",
}

MODEL_CONFIGS: dict[str, dict[str, Any]] = {
    "qwen3_asr_0.6b": {
        "repo_id": "Qwen/Qwen3-ASR-0.6B",
        "sha": "5eb144179a02acc5e5ba31e748d22b0cf3e303b0",
        "license": "apache-2.0",
        "langs": ("zh", "ja", "ko"),
        "backend": "qwen_asr",
    },
    "qwen3_asr_1.7b": {
        "repo_id": "Qwen/Qwen3-ASR-1.7B",
        "sha": "7278e1e70fe206f11671096ffdd38061171dd6e5",
        "license": "apache-2.0",
        "langs": ("zh", "ja", "ko"),
        "backend": "qwen_asr",
    },
    "nemotron_streaming_cjk": {
        "repo_id": "nvidia/nemotron-3.5-asr-streaming-0.6b",
        "sha": "ea30d66debe3740a08b573244286791d423d6b3e",
        "license": "nvidia-open-model",
        "langs": ("zh", "ja", "ko"),
        "backend": "nemo_nemotron",
    },
    "firered_asr_aed_l": {
        "repo_id": "FireRedTeam/FireRedASR-AED-L",
        "sha": "e57f5960d03cff1071ff7acbb409314d1e70ed3d",
        "license": "apache-2.0",
        "langs": ("zh",),
        "backend": "firered_aed",
    },
    "parakeet_tdt_ctc_0.6b_ja": {
        "repo_id": "nvidia/parakeet-tdt_ctc-0.6b-ja",
        "sha": "44edb27eea9317daf89333e75eb830db4b1cc298",
        "license": "cc-by-4.0",
        "langs": ("ja",),
        "backend": "nemo_parakeet_ja",
    },
}

app = modal.App(APP_NAME)
vol = modal.Volume.from_name(VOLUME_NAME, create_if_missing=False)

qwen_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04",
        add_python="3.12",
    )
    .apt_install("ffmpeg", "libsndfile1")
    .pip_install(
        "torch>=2.5.0",
        "qwen-asr",
        "soundfile>=0.12.1",
        "numpy>=2.0.0",
        "huggingface-hub>=0.27.0",
    )
    .env({"PYTHONUNBUFFERED": "1", "HF_HOME": "/tmp/hf_cache", "HF_HUB_DISABLE_XET": "1"})
)

nemo_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04",
        add_python="3.12",
    )
    .apt_install("ffmpeg", "libsndfile1", "git", "sox", "gcc", "g++")
    .pip_install(
        "Cython",
        "packaging",
        "torch>=2.5.0,<2.9.0",
        "soundfile>=0.12.1",
        "numpy>=2.0.0,<2.3.0",
        "huggingface-hub>=0.27.0",
        "nemo_toolkit[asr]>=2.2.0",
    )
    .env({"PYTHONUNBUFFERED": "1", "HF_HOME": "/tmp/hf_cache", "HF_HUB_DISABLE_XET": "1"})
)

firered_image = (
    modal.Image.from_registry(
        "nvidia/cuda:12.4.1-cudnn-runtime-ubuntu22.04",
        add_python="3.12",
    )
    .apt_install("ffmpeg", "libsndfile1", "git")
    .pip_install(
        "torch>=2.5.0,<2.9.0",
        "torchaudio>=2.5.0,<2.9.0",
        "transformers>=4.46.0",
        "kaldiio",
        "sentencepiece",
        "soundfile>=0.12.1",
        "numpy>=2.0.0",
        "pyyaml",
        "einops",
        "huggingface-hub>=0.27.0",
        "kaldi_native_fbank",
    )
    .run_commands("git clone --depth 1 https://github.com/FireRedTeam/FireRedASR.git /opt/FireRedASR")
    .env(
        {
            "PYTHONUNBUFFERED": "1",
            "HF_HOME": "/vol/models/hf_cache",
            "PYTHONPATH": "/opt/FireRedASR",
        }
    )
)


def _clean_text(raw: str) -> str:
    return SPECIAL_TAG_RE.sub("", raw).strip()


def _snr_tag(snr_db: int | None) -> str:
    if snr_db is None:
        return "clean"
    return f"snr_{snr_db:+d}db".replace("+", "p").replace("-", "m")


def _parse_snr_token(token: str) -> int | None:
    s = token.strip().lower()
    return None if s in ("clean", "none") else int(s)


def _detect_gpu_sku(gpu_name: str) -> str:
    upper = gpu_name.upper()
    for sku in ("L40S", "A10G", "L4", "T4"):
        if sku in upper:
            return sku
    if "A10" in upper:
        return "A10G"
    return gpu_name or "unknown"


def _estimate_usd(gpu_sku: str, wall_sec: float) -> float:
    return round((wall_sec / 3600.0) * GPU_HOURLY_USD.get(gpu_sku, 1.10), 6)


def _active_speech_mask(speech: Any, sr: int = TARGET_SR) -> Any:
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
    thresh = peak_rms * (10.0 ** (ACTIVE_SPEECH_THRESHOLD_DB / 20.0))
    mask = np.zeros(n, dtype=bool)
    for i in range(num_frames):
        if frame_rms[i] >= thresh:
            mask[i * hop_len : i * hop_len + frame_len] = True
    return mask if np.any(mask) else np.ones(n, dtype=bool)


def _extract_music_excerpt(music: Any, length: int, start_sample: int) -> Any:
    import numpy as np

    m_len = music.shape[0]
    if length <= m_len:
        start = start_sample % m_len
        if start + length <= m_len:
            return music[start : start + length].copy()
        return np.concatenate([music[start:], music[: length - (m_len - start)]])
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
    ach_snr = 10.0 * math.log10(p_s_out / max(float(np.mean(m_out**2)), 1e-15))
    ach_act_snr = 10.0 * math.log10(p_s_out / max(float(np.mean(m_out[mask] ** 2)), 1e-15))
    return mixed_out.astype(np.float32), round(ach_snr, 4), round(ach_act_snr, 4), round(gain, 6)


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


def _assert_cuda() -> dict[str, Any]:
    import torch

    if not torch.cuda.is_available():
        raise RuntimeError("FAIL-CLOSED CUDA ASSERTION: torch.cuda.is_available() == False")
    props = torch.cuda.get_device_properties(0)
    gpu_name = props.name
    gpu_sku = _detect_gpu_sku(gpu_name)
    dtype_name = "bfloat16" if props.major >= 8 else "float16"
    return {
        "gpu_name": gpu_name,
        "gpu_sku": gpu_sku,
        "compute_capability": f"{props.major}.{props.minor}",
        "vram_gib": round(props.total_memory / (1024**3), 2),
        "compute_dtype": dtype_name,
        "torch_version": str(torch.__version__),
    }


def _run_shard_common(
    run_id: str,
    shard_id: str,
    model_key: str,
    language: str,
    snrs: list[int | None],
    max_utts: int | None,
    force: bool,
    transcribe_fn: Any,
    cuda_info: dict[str, Any],
) -> dict[str, Any]:
    import soundfile as sf

    t_wall0 = time.perf_counter()
    shard_dir = VOL_PATH / "runs" / run_id / "shards"
    telem_dir = VOL_PATH / "runs" / run_id / "telemetry"
    shard_dir.mkdir(parents=True, exist_ok=True)
    telem_dir.mkdir(parents=True, exist_ok=True)
    shard_path = shard_dir / f"{shard_id}.jsonl"
    telem_path = telem_dir / f"{shard_id}.json"

    if shard_path.exists() and telem_path.exists() and not force:
        cached = json.loads(telem_path.read_text(encoding="utf-8"))
        print(f"[{shard_id}] Reusing completed shard ({cached.get('row_count')} rows)", flush=True)
        return cached

    datasets_root = VOL_PATH / "datasets"
    manifest = json.loads((datasets_root / "benchmark_manifest.json").read_text(encoding="utf-8"))
    music_cache: dict[int, Any] = {}
    for tr in manifest["music_tracks"]:
        arr, _ = sf.read(str(datasets_root / tr["wav_rel_path"]), dtype="float32")
        music_cache[int(tr["track_index"])] = arr

    utts = [u for u in manifest["utterances"] if u["language"] == language]
    if max_utts is not None:
        utts = utts[:max_utts]

    with tempfile.TemporaryDirectory(prefix=f"{model_key}_") as tmp_dir:
        if utts:
            w_arr, _ = sf.read(str(datasets_root / utts[0]["wav_rel_path"]), dtype="float32")
            w_path = Path(tmp_dir) / "warmup.wav"
            sf.write(str(w_path), w_arr[: min(w_arr.size, TARGET_SR)], TARGET_SR, subtype="PCM_16")
            _ = transcribe_fn(w_path, language, "warmup")

        rows: list[dict[str, Any]] = []
        total_audio_sec = 0.0
        total_infer_ms = 0.0

        for snr in snrs:
            for idx, utt in enumerate(utts):
                speech_arr, _ = sf.read(str(datasets_root / utt["wav_rel_path"]), dtype="float32")
                audio_sec = float(speech_arr.shape[0]) / TARGET_SR
                total_audio_sec += audio_sec
                mixed, ach_snr, ach_act_snr, norm_gain = _mix_speech_and_music(
                    speech_arr,
                    music_cache[int(utt["music_track_index"])],
                    int(utt["music_start_sample"]),
                    snr,
                )
                decoded, dec_ms, dec_err = _apply_ffmpeg_decode_none(mixed)
                if dec_err or decoded.size == 0:
                    rows.append(
                        {
                            "experiment": "exp1_model_snr",
                            "utterance_id": utt["utterance_id"],
                            "fleurs_id": utt["fleurs_id"],
                            "language": language,
                            "model": model_key,
                            "snr_db": snr,
                            "snr_label": _snr_tag(snr),
                            "audio_filter": "none",
                            "vad_mode": "reference",
                            "music_track_id": utt["music_track_id"] if snr is not None else None,
                            "achieved_snr_db": ach_snr,
                            "achieved_active_frame_snr_db": ach_act_snr,
                            "peak_norm_gain": norm_gain,
                            "audio_sec": round(audio_sec, 4),
                            "reference_text": utt["reference_text"],
                            "hypothesis_text": "",
                            "status": "decode_failed",
                            "error_message": dec_err or "empty decoded audio",
                            "decode_filter_ms": round(dec_ms, 3),
                            "vad_ms": 0.0,
                            "transcribe_ms": 0.0,
                            "pipeline_ms": round(dec_ms, 3),
                            "vad_segment_count": 0,
                            "vad_retained_audio_sec": 0.0,
                        }
                    )
                    continue

                wav_path = Path(tmp_dir) / f"{utt['utterance_id']}_{_snr_tag(snr)}.wav"
                sf.write(str(wav_path), decoded, TARGET_SR, subtype="PCM_16", format="WAV")
                try:
                    t0 = time.perf_counter()
                    hyp_text = _clean_text(str(transcribe_fn(wav_path, language, utt["utterance_id"])))
                    transcribe_ms = (time.perf_counter() - t0) * 1000.0
                    total_infer_ms += transcribe_ms
                    rows.append(
                        {
                            "experiment": "exp1_model_snr",
                            "utterance_id": utt["utterance_id"],
                            "fleurs_id": utt["fleurs_id"],
                            "language": language,
                            "model": model_key,
                            "snr_db": snr,
                            "snr_label": _snr_tag(snr),
                            "audio_filter": "none",
                            "vad_mode": "reference",
                            "music_track_id": utt["music_track_id"] if snr is not None else None,
                            "achieved_snr_db": ach_snr,
                            "achieved_active_frame_snr_db": ach_act_snr,
                            "peak_norm_gain": norm_gain,
                            "audio_sec": round(audio_sec, 4),
                            "reference_text": utt["reference_text"],
                            "hypothesis_text": hyp_text,
                            "status": "ok",
                            "error_message": "",
                            "decode_filter_ms": round(dec_ms, 3),
                            "vad_ms": 0.0,
                            "transcribe_ms": round(transcribe_ms, 3),
                            "pipeline_ms": round(dec_ms + transcribe_ms, 3),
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
                            "snr_db": snr,
                            "snr_label": _snr_tag(snr),
                            "audio_filter": "none",
                            "vad_mode": "reference",
                            "music_track_id": utt["music_track_id"] if snr is not None else None,
                            "achieved_snr_db": ach_snr,
                            "achieved_active_frame_snr_db": ach_act_snr,
                            "peak_norm_gain": norm_gain,
                            "audio_sec": round(audio_sec, 4),
                            "reference_text": utt["reference_text"],
                            "hypothesis_text": "",
                            "status": "inference_failed",
                            "error_message": str(exc),
                            "decode_filter_ms": round(dec_ms, 3),
                            "vad_ms": 0.0,
                            "transcribe_ms": 0.0,
                            "pipeline_ms": round(dec_ms, 3),
                            "vad_segment_count": 0,
                            "vad_retained_audio_sec": 0.0,
                        }
                    )
                if (idx + 1) % 40 == 0 or (idx + 1) == len(utts):
                    print(f"[{shard_id} | {_snr_tag(snr)}] {idx + 1}/{len(utts)}", flush=True)

    tmp_shard = shard_path.with_suffix(".jsonl.tmp")
    with tmp_shard.open("w", encoding="utf-8") as fh:
        for row in rows:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    tmp_shard.replace(shard_path)

    wall_sec = round(time.perf_counter() - t_wall0, 3)
    sec_per_utt = round((total_infer_ms / 1000.0) / max(len(rows), 1), 4)
    est_usd = _estimate_usd(cuda_info["gpu_sku"], wall_sec)
    telemetry = {
        "shard_id": shard_id,
        "model": model_key,
        "repo_id": MODEL_CONFIGS[model_key]["repo_id"],
        "language": language,
        "snrs": snrs,
        **cuda_info,
        "platform": platform.platform(),
        "python_version": platform.python_version(),
        "row_count": len(rows),
        "ok_count": sum(1 for r in rows if r["status"] == "ok"),
        "wall_sec": wall_sec,
        "total_infer_sec": round(total_infer_ms / 1000.0, 3),
        "sec_per_utt": sec_per_utt,
        "total_audio_sec": round(total_audio_sec, 3),
        "estimated_usd": est_usd,
    }
    telem_path.write_text(json.dumps(telemetry, indent=2), encoding="utf-8")
    vol.commit()
    return telemetry


@app.function(
    image=qwen_image,
    gpu=["A10G", "L40S", "L4", "T4"],
    cpu=4.0,
    memory=24576,
    timeout=1800,
    max_containers=8,
    retries=2,
    volumes={str(VOL_PATH): vol},
)
def run_qwen_shard(
    run_id: str,
    shard_id: str,
    model_key: str,
    language: str,
    snrs: list[int | None],
    max_utts: int | None = None,
    force: bool = False,
) -> dict[str, Any]:
    import torch
    from qwen_asr import Qwen3ASRModel

    cuda_info = _assert_cuda()
    vol.reload()
    cfg = MODEL_CONFIGS[model_key]
    dtype = torch.bfloat16 if cuda_info["compute_dtype"] == "bfloat16" else torch.float16
    model = Qwen3ASRModel.from_pretrained(
        cfg["repo_id"],
        dtype=dtype,
        device_map="cuda:0",
        max_new_tokens=256,
    )

    def _tx(wav_path: Path, lang: str, _utt_id: str) -> str:
        res = model.transcribe(audio=str(wav_path), language=QWEN_LANG_NAMES[lang])
        return str(res[0].text) if res else ""

    return _run_shard_common(
        run_id, shard_id, model_key, language, snrs, max_utts, force, _tx, cuda_info
    )


@app.function(
    image=nemo_image,
    gpu=["A10G", "L40S", "L4", "T4"],
    cpu=4.0,
    memory=24576,
    timeout=1800,
    max_containers=8,
    retries=2,
    volumes={str(VOL_PATH): vol},
)
def run_nemo_shard(
    run_id: str,
    shard_id: str,
    model_key: str,
    language: str,
    snrs: list[int | None],
    max_utts: int | None = None,
    force: bool = False,
) -> dict[str, Any]:
    import nemo.collections.asr as nemo_asr
    import torch

    cuda_info = _assert_cuda()
    vol.reload()
    cfg = MODEL_CONFIGS[model_key]
    model = nemo_asr.models.ASRModel.from_pretrained(model_name=cfg["repo_id"])
    model.eval()
    model = model.to(torch.device("cuda:0"))

    if model_key == "nemotron_streaming_cjk":
        if hasattr(model, "set_inference_prompt"):
            model.set_inference_prompt(NEMOTRON_PROMPT_LOCALES[language])
        if hasattr(model, "encoder") and hasattr(model.encoder, "set_default_att_context_size"):
            model.encoder.set_default_att_context_size([56, 13])

    def _tx(wav_path: Path, _lang: str, _utt_id: str) -> str:
        out = model.transcribe([str(wav_path)], batch_size=1)
        if not out:
            return ""
        item = out[0]
        return str(getattr(item, "text", item))

    return _run_shard_common(
        run_id, shard_id, model_key, language, snrs, max_utts, force, _tx, cuda_info
    )


@app.function(
    image=firered_image,
    gpu=["A10G", "L40S", "L4", "T4"],
    cpu=4.0,
    memory=24576,
    timeout=1800,
    max_containers=8,
    retries=2,
    volumes={str(VOL_PATH): vol},
)
def run_firered_shard(
    run_id: str,
    shard_id: str,
    model_key: str,
    language: str,
    snrs: list[int | None],
    max_utts: int | None = None,
    force: bool = False,
) -> dict[str, Any]:
    import argparse
    import torch
    from huggingface_hub import snapshot_download

    torch.serialization.add_safe_globals([argparse.Namespace])
    cuda_info = _assert_cuda()
    vol.reload()
    cfg = MODEL_CONFIGS[model_key]
    model_dir = VOL_PATH / "models" / "FireRedASR-AED-L"
    if not (model_dir / "model.pth.tar").exists():
        snapshot_download(repo_id=cfg["repo_id"], revision=cfg["sha"], local_dir=str(model_dir))
    sys.path.insert(0, "/opt/FireRedASR")
    from fireredasr.models.fireredasr import FireRedAsr

    model = FireRedAsr.from_pretrained("aed", str(model_dir))

    def _tx(wav_path: Path, _lang: str, utt_id: str) -> str:
        res = model.transcribe([utt_id], [str(wav_path)], {"use_gpu": 1, "beam_size": 1})
        if res and isinstance(res[0], dict):
            return str(res[0].get("text", ""))
        return ""

    return _run_shard_common(
        run_id, shard_id, model_key, language, snrs, max_utts, force, _tx, cuda_info
    )


@app.function(
    image=qwen_image,
    cpu=2.0,
    memory=4096,
    timeout=600,
    volumes={str(VOL_PATH): vol},
)
def collect_run_jsonl(run_id: str) -> dict[str, Any]:
    vol.reload()
    run_root = VOL_PATH / "runs" / run_id
    shard_files = sorted((run_root / "shards").glob("*.jsonl"))
    telem_files = sorted((run_root / "telemetry").glob("*.json"))
    lines: list[str] = []
    for sf_path in shard_files:
        for line in sf_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                lines.append(line)
    telem = [json.loads(tf.read_text(encoding="utf-8")) for tf in telem_files]
    return {
        "shard_count": len(shard_files),
        "total_rows": len(lines),
        "total_estimated_usd": round(sum(float(t["estimated_usd"]) for t in telem), 6),
        "telemetry": telem,
        "jsonl": "\n".join(lines) + ("\n" if lines else ""),
    }


def _dispatch_handle(
    model_key: str,
    run_id: str,
    shard_id: str,
    language: str,
    snrs: list[int | None],
    max_utts: int | None,
    force: bool,
) -> Any:
    backend = MODEL_CONFIGS[model_key]["backend"]
    if backend == "qwen_asr":
        return run_qwen_shard.spawn(run_id, shard_id, model_key, language, snrs, max_utts, force)
    if backend in ("nemo_nemotron", "nemo_parakeet_ja"):
        return run_nemo_shard.spawn(run_id, shard_id, model_key, language, snrs, max_utts, force)
    if backend == "firered_aed":
        return run_firered_shard.spawn(run_id, shard_id, model_key, language, snrs, max_utts, force)
    raise ValueError(f"Unknown backend: {backend}")


@app.local_entrypoint()
def main(
    mode: str = "smoke",
    run_id: str = DEFAULT_RUN_ID,
    models: str = "qwen3_asr_0.6b,qwen3_asr_1.7b,nemotron_streaming_cjk,firered_asr_aed_l,parakeet_tdt_ctc_0.6b_ja",
    snrs: str = "clean,20,10,5,0,-5",
    out_path: str = "docs/benchmarks/results/v2_gpu_models.jsonl.gz",
    env_out: str = "docs/benchmarks/results/v2_gpu_environment.json",
    force: bool = False,
) -> None:
    import gzip

    model_keys = [m.strip() for m in models.split(",") if m.strip()]
    for mk in model_keys:
        if mk not in MODEL_CONFIGS:
            raise ValueError(f"Unknown model {mk!r}; valid={tuple(MODEL_CONFIGS.keys())}")

    snr_list = [_parse_snr_token(t) for t in snrs.split(",") if t.strip()]

    if mode == "smoke":
        smoke_id = f"{run_id}_smoke"
        handles: list[tuple[str, Any]] = []
        for mk in model_keys:
            lang = MODEL_CONFIGS[mk]["langs"][0]
            sid = f"smoke_{mk}_{lang}_p5"
            handles.append((mk, _dispatch_handle(mk, smoke_id, sid, lang, [5], 3, True)))

        total_smoke_usd = 0.0
        print("\n=== SMOKE TEST RESULTS (3 utts, +5 dB SNR) ===", flush=True)
        for mk, h in handles:
            try:
                res = h.get()
                total_smoke_usd += float(res["estimated_usd"])
                n_langs = len(MODEL_CONFIGS[mk]["langs"])
                full_utts = n_langs * 120 * len(snr_list)
                proj_infer_sec = res["sec_per_utt"] * full_utts
                proj_usd = _estimate_usd(res["gpu_sku"], proj_infer_sec + n_langs * 45.0)
                print(
                    f"  OK   {mk:26s} | sku={res['gpu_sku']:4s} | ok={res['ok_count']}/{res['row_count']} "
                    f"| sec/utt={res['sec_per_utt']:.3f} | smoke=${res['estimated_usd']:.4f} "
                    f"| proj_full({full_utts} utts)=${proj_usd:.3f}",
                    flush=True,
                )
            except Exception as exc:
                print(f"  FAIL {mk:26s} | {exc}", flush=True)
        print(f"Total smoke USD: ${total_smoke_usd:.4f}", flush=True)
        return

    if mode != "full":
        raise ValueError(f"Unsupported mode: {mode!r} (expected 'smoke' or 'full')")

    handles = []
    for mk in model_keys:
        for lang in MODEL_CONFIGS[mk]["langs"]:
            sid = f"v2_{mk}_{lang}"
            handles.append((sid, _dispatch_handle(mk, run_id, sid, lang, snr_list, None, force)))

    print(f"[local] Launching {len(handles)} Modal GPU shard(s) for run_id={run_id}", flush=True)
    completed: list[dict[str, Any]] = []
    failed: list[str] = []
    for sid, h in handles:
        try:
            res = h.get()
            completed.append(res)
            print(
                f"[done] {sid:36s} | sku={res['gpu_sku']:4s} | ok={res['ok_count']}/{res['row_count']} "
                f"| wall={res['wall_sec']:.1f}s | usd=${res['estimated_usd']:.4f}",
                flush=True,
            )
        except Exception as exc:
            failed.append(f"{sid}: {exc}")
            print(f"[FAIL] {sid:36s} | {exc}", flush=True)

    bundle = collect_run_jsonl.remote(run_id)
    out_file = Path(out_path)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(out_file, "wt", encoding="utf-8") as fh:
        fh.write(bundle["jsonl"])

    env_payload = {
        "schema_version": "2.0",
        "run_id": run_id,
        "collected_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "modal_app": APP_NAME,
        "modal_volume": VOLUME_NAME,
        "snrs": snr_list,
        "models": model_keys,
        "shard_count": bundle["shard_count"],
        "total_rows": bundle["total_rows"],
        "total_estimated_usd": bundle["total_estimated_usd"],
        "failed_shards": failed,
        "workloads": bundle["telemetry"],
    }
    env_file = Path(env_out)
    env_file.parent.mkdir(parents=True, exist_ok=True)
    env_file.write_text(json.dumps(env_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    print(
        f"[complete] Wrote {bundle['total_rows']} rows -> {out_file} "
        f"| total_usd=${bundle['total_estimated_usd']:.4f} | failed={len(failed)}",
        flush=True,
    )
