from __future__ import annotations

import importlib
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np
import sherpa_onnx  # type: ignore[import-untyped]
from numpy.typing import NDArray

from .audio import TARGET_SAMPLE_RATE
from .languages import LanguageCode, get_language_pack
from .models import ModelPaths, ensure_models
from .protocol import clean_sensevoice_text

_sherpa: Any = sherpa_onnx

EngineChoice = Literal["sensevoice", "whisper-cuda"]


@dataclass(frozen=True)
class TranscribeResult:
    text: str
    tokens: list[str]
    timestamps: list[float]


class Transcriber(Protocol):
    @property
    def name(self) -> str: ...

    def transcribe(
        self,
        samples: NDArray[np.float32],
        initial_prompt: str = "",
        language: LanguageCode = "zh",
    ) -> TranscribeResult: ...


class SenseVoiceTranscriber:
    def __init__(
        self,
        model_paths: ModelPaths,
        num_threads: int = 4,
        language: LanguageCode = "zh",
    ) -> None:
        self._model_paths = model_paths
        self._num_threads = num_threads
        self._default_language: LanguageCode = language
        self._model_name = model_paths.model_name
        self._lock = threading.Lock()
        self._recognizers: dict[str, Any] = {}
        self._recognizer: Any = self._get_recognizer(language)

    def _get_recognizer(self, language: LanguageCode | None = None) -> Any:
        pack = get_language_pack(language or self._default_language)
        sv_code = pack.sensevoice_code
        with self._lock:
            recognizer = self._recognizers.get(sv_code)
            if recognizer is None:
                recognizer = _sherpa.OfflineRecognizer.from_sense_voice(
                    model=str(self._model_paths.sensevoice_model),
                    tokens=str(self._model_paths.sensevoice_tokens),
                    num_threads=self._num_threads,
                    sample_rate=TARGET_SAMPLE_RATE,
                    provider="cpu",
                    language=sv_code,
                    use_itn=True,
                )
                self._recognizers[sv_code] = recognizer
            return recognizer

    @property
    def name(self) -> str:
        return self._model_name

    def transcribe(
        self,
        samples: NDArray[np.float32],
        initial_prompt: str = "",
        language: LanguageCode | None = None,
    ) -> TranscribeResult:
        _ = initial_prompt
        if samples.size == 0:
            return TranscribeResult(text="", tokens=[], timestamps=[])
        recognizer = self._get_recognizer(language)
        stream: Any = recognizer.create_stream()
        stream.accept_waveform(TARGET_SAMPLE_RATE, samples.tolist())
        recognizer.decode_stream(stream)
        result: Any = stream.result
        text = clean_sensevoice_text(str(result.text))
        tokens = [str(tok) for tok in getattr(result, "tokens", [])]
        timestamps = [float(ts) for ts in getattr(result, "timestamps", [])]
        return TranscribeResult(text=text, tokens=tokens, timestamps=timestamps)

    def transcribe_chunk(
        self,
        samples: NDArray[np.float32],
        initial_prompt: str = "",
        language: LanguageCode = "zh",
    ) -> TranscribeResult:
        return self.transcribe(samples, initial_prompt=initial_prompt, language=language)


class WhisperCudaTranscriber:
    def __init__(
        self,
        model_size: str = "large-v3-turbo",
        device: str = "cuda",
        compute_type: str = "int8_float16",
        language: LanguageCode = "zh",
    ) -> None:
        try:
            faster_whisper: Any = importlib.import_module("faster_whisper")
        except ImportError as exc:
            raise RuntimeError(
                "faster-whisper is not installed. Run `uv sync --extra cuda` "
                "to enable whisper-cuda."
            ) from exc

        whisper_model_cls: Any = faster_whisper.WhisperModel
        self._model: Any = whisper_model_cls(
            model_size,
            device=device,
            compute_type=compute_type,
        )
        self._language: LanguageCode = language
        self._model_name = f"faster-whisper-{model_size}-{compute_type}"

    @property
    def name(self) -> str:
        return self._model_name

    def transcribe(
        self,
        samples: NDArray[np.float32],
        initial_prompt: str = "",
        language: LanguageCode | None = None,
    ) -> TranscribeResult:
        if samples.size == 0:
            return TranscribeResult(text="", tokens=[], timestamps=[])

        pack = get_language_pack(language or self._language)
        prompt = initial_prompt.strip() or None
        segments_iter, _info = self._model.transcribe(
            samples,
            language=pack.whisper_code,
            initial_prompt=prompt,
            word_timestamps=True,
            beam_size=3,
            vad_filter=False,
            condition_on_previous_text=False,
        )

        text_parts: list[str] = []
        tokens: list[str] = []
        timestamps: list[float] = []

        for segment in segments_iter:
            seg_text = clean_sensevoice_text(str(getattr(segment, "text", "")))
            if seg_text:
                text_parts.append(seg_text)
            raw_words: Any = getattr(segment, "words", None)
            words: list[Any] = list(raw_words) if raw_words else []
            for word in words:
                w_text = clean_sensevoice_text(str(getattr(word, "word", "")))
                if not w_text:
                    continue
                w_start = max(0.0, float(getattr(word, "start", 0.0)))
                w_end = max(w_start, float(getattr(word, "end", w_start)))
                chars = [ch for ch in w_text if not ch.isspace()]
                if not chars:
                    continue
                step = (w_end - w_start) / len(chars)
                for idx, ch in enumerate(chars):
                    tokens.append(ch)
                    timestamps.append(round(w_start + idx * step, 3))

        full_text = "".join(text_parts).strip()
        return TranscribeResult(text=full_text, tokens=tokens, timestamps=timestamps)

    def transcribe_chunk(
        self,
        samples: NDArray[np.float32],
        initial_prompt: str = "",
        language: LanguageCode = "zh",
    ) -> TranscribeResult:
        return self.transcribe(samples, initial_prompt=initial_prompt, language=language)


FasterWhisperTranscriber = WhisperCudaTranscriber


def create_transcriber(
    engine: EngineChoice,
    models_root: Path,
    whisper_model: str = "large-v3-turbo",
    num_threads: int = 4,
    language: LanguageCode = "zh",
) -> tuple[ModelPaths, Transcriber]:
    paths = ensure_models(models_root)
    if engine == "whisper-cuda":
        transcriber: Transcriber = WhisperCudaTranscriber(
            model_size=whisper_model,
            device="cuda",
            compute_type="int8_float16",
            language=language,
        )
        return paths, transcriber
    transcriber = SenseVoiceTranscriber(
        model_paths=paths,
        num_threads=num_threads,
        language=language,
    )
    return paths, transcriber
