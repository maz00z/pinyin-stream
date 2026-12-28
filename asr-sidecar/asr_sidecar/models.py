from __future__ import annotations

import tarfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path

SENSEVOICE_ARCHIVE_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17.tar.bz2"
)
SENSEVOICE_DIR_NAME = "sherpa-onnx-sense-voice-zh-en-ja-ko-yue-int8-2024-07-17"
SILERO_VAD_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
)
STREAMING_ZIPFORMER_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/"
    "sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20.tar.bz2"
)
STREAMING_ZIPFORMER_DIR_NAME = "sherpa-onnx-streaming-zipformer-bilingual-zh-en-2023-02-20"


@dataclass(frozen=True)
class ModelPaths:
    sensevoice_model: Path
    sensevoice_tokens: Path
    silero_vad: Path
    model_name: str


@dataclass(frozen=True)
class StreamingModelPaths:
    encoder: Path
    decoder: Path
    joiner: Path
    tokens: Path
    model_name: str


def _download_file(url: str, dest: Path) -> None:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = dest.with_suffix(dest.suffix + ".part")
    print(f"[asr-sidecar] Downloading {url} -> {dest.name} ...", flush=True)
    urllib.request.urlretrieve(url, tmp_path)
    tmp_path.replace(dest)


def _find_onnx_component(directory: Path, prefix: str) -> Path | None:
    int8_matches = sorted(directory.glob(f"{prefix}*.int8.onnx"))
    if int8_matches:
        return int8_matches[0]
    fp_matches = sorted(directory.glob(f"{prefix}*.onnx"))
    if fp_matches:
        return fp_matches[0]
    return None


def ensure_models(models_root: Path) -> ModelPaths:
    models_root.mkdir(parents=True, exist_ok=True)
    sv_dir = models_root / SENSEVOICE_DIR_NAME
    sv_model = sv_dir / "model.int8.onnx"
    sv_tokens = sv_dir / "tokens.txt"
    vad_file = models_root / "silero_vad.onnx"

    if not sv_model.exists() or not sv_tokens.exists():
        archive_path = models_root / f"{SENSEVOICE_DIR_NAME}.tar.bz2"
        if not archive_path.exists():
            _download_file(SENSEVOICE_ARCHIVE_URL, archive_path)
        print(f"[asr-sidecar] Extracting {archive_path.name} ...", flush=True)
        with tarfile.open(archive_path, "r:bz2") as tar:
            tar.extractall(path=models_root, filter="data")
        archive_path.unlink(missing_ok=True)

    if not vad_file.exists():
        _download_file(SILERO_VAD_URL, vad_file)

    return ModelPaths(
        sensevoice_model=sv_model,
        sensevoice_tokens=sv_tokens,
        silero_vad=vad_file,
        model_name="SenseVoiceSmall-int8",
    )


def ensure_streaming_models(models_root: Path) -> StreamingModelPaths:
    models_root.mkdir(parents=True, exist_ok=True)
    stream_dir = models_root / STREAMING_ZIPFORMER_DIR_NAME

    encoder = _find_onnx_component(stream_dir, "encoder")
    decoder = _find_onnx_component(stream_dir, "decoder")
    joiner = _find_onnx_component(stream_dir, "joiner")
    tokens = stream_dir / "tokens.txt"

    if encoder is None or decoder is None or joiner is None or not tokens.exists():
        archive_path = models_root / f"{STREAMING_ZIPFORMER_DIR_NAME}.tar.bz2"
        if not archive_path.exists():
            _download_file(STREAMING_ZIPFORMER_URL, archive_path)
        print(f"[asr-sidecar] Extracting {archive_path.name} ...", flush=True)
        with tarfile.open(archive_path, "r:bz2") as tar:
            tar.extractall(path=models_root, filter="data")
        archive_path.unlink(missing_ok=True)

        encoder = _find_onnx_component(stream_dir, "encoder")
        decoder = _find_onnx_component(stream_dir, "decoder")
        joiner = _find_onnx_component(stream_dir, "joiner")

    if encoder is None or decoder is None or joiner is None or not tokens.exists():
        raise FileNotFoundError(
            f"Streaming Zipformer artifacts missing in {stream_dir}"
        )

    return StreamingModelPaths(
        encoder=encoder,
        decoder=decoder,
        joiner=joiner,
        tokens=tokens,
        model_name="StreamingZipformer-zh-en",
    )
