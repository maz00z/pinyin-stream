from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import numpy as np
import sherpa_onnx  # type: ignore[import-untyped]
from numpy.typing import NDArray

from .audio import TARGET_SAMPLE_RATE, pcm16_bytes_to_mono_16k
from .languages import LanguageCode, contains_target_script
from .models import ModelPaths, ensure_models
from .protocol import CaptionEvent, StatusEvent, clean_sensevoice_text
from .transcriber import SenseVoiceTranscriber

_sherpa: Any = sherpa_onnx

VAD_WINDOW_SIZE = 512
PARTIAL_INTERVAL_SEC = 0.85
MIN_PARTIAL_AUDIO_SEC = 0.75
MAX_PARTIAL_AUDIO_SEC = 8.0

TabAudioDecoder = Callable[[NDArray[np.float32], LanguageCode], str]


class TabAudioPipeline:
    def __init__(
        self,
        models_root: Path,
        on_caption: Callable[[CaptionEvent], None],
        on_status: Callable[[StatusEvent], None] | None = None,
        decoder: TabAudioDecoder | None = None,
        num_threads: int = 4,
        window_sec: float = 1.5,
        min_audio_sec: float = 0.4,
        max_buffer_sec: float = 8.0,
        energy_threshold: float = 0.004,
    ) -> None:
        self._models_root = models_root
        self._on_caption = on_caption
        self._on_status = on_status
        self._decoder = decoder
        self._num_threads = num_threads
        self._window_sec = max(0.25, window_sec)
        self._min_audio_sec = max(0.15, min_audio_sec)
        self._max_buffer_sec = max(self._window_sec, max_buffer_sec)
        self._energy_threshold = energy_threshold

        self._lock = threading.Lock()
        self._active = False
        self._language: LanguageCode = "zh"
        self._sample_rate: int = TARGET_SAMPLE_RATE
        self._stop_event = threading.Event()
        self._audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=240)
        self._worker: threading.Thread | None = None
        self._model_paths: ModelPaths | None = None
        self._transcriber: SenseVoiceTranscriber | None = None

    @property
    def is_active(self) -> bool:
        with self._lock:
            return self._active

    @property
    def language(self) -> LanguageCode:
        with self._lock:
            return self._language

    @property
    def sample_rate(self) -> int:
        with self._lock:
            return self._sample_rate

    def set_language(self, language: LanguageCode) -> None:
        with self._lock:
            self._language = language

    def start(
        self,
        language: LanguageCode = "zh",
        sample_rate: int = TARGET_SAMPLE_RATE,
    ) -> None:
        clamped_rate = max(8_000, min(48_000, int(sample_rate)))
        with self._lock:
            self._language = language
            self._sample_rate = clamped_rate
            if self._active and self._worker is not None and self._worker.is_alive():
                return
            self._active = True
            self._stop_event.clear()
            self._drain_queue_unlocked()
            self._worker = threading.Thread(
                target=self._run_loop,
                name="tab-audio-worker",
                daemon=True,
            )
            worker = self._worker
        worker.start()

    def stop(self) -> None:
        with self._lock:
            was_active = self._active
            self._active = False
            self._stop_event.set()
            worker = self._worker
            self._worker = None
            self._drain_queue_unlocked()
        if worker is not None:
            worker.join(timeout=3.0)
        if was_active and self._on_status is not None:
            self._on_status(
                StatusEvent(
                    state="ready",
                    device_name="lookahead-only",
                    model_name=self._model_name(),
                    detail="Browser tab audio stopped",
                )
            )

    def feed_pcm16(self, raw_bytes: bytes) -> bool:
        if not raw_bytes:
            return False
        with self._lock:
            if not self._active:
                return False
        try:
            self._audio_queue.put_nowait(raw_bytes)
        except queue.Full:
            try:
                self._audio_queue.get_nowait()
                self._audio_queue.put_nowait(raw_bytes)
            except queue.Empty:
                pass
        return True

    def _drain_queue_unlocked(self) -> None:
        while True:
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

    def _model_name(self) -> str:
        if self._decoder is not None:
            return "tab-audio-decoder"
        if self._model_paths is not None:
            return self._model_paths.model_name
        return "SenseVoiceSmall-int8"

    def _build_vad(self, paths: ModelPaths) -> Any:
        vad_cfg: Any = _sherpa.VadModelConfig()
        vad_cfg.silero_vad.model = str(paths.silero_vad)
        vad_cfg.silero_vad.threshold = 0.45
        vad_cfg.silero_vad.min_silence_duration = 0.35
        vad_cfg.silero_vad.min_speech_duration = 0.25
        vad_cfg.silero_vad.max_speech_duration = 7.0
        vad_cfg.silero_vad.window_size = VAD_WINDOW_SIZE
        vad_cfg.sample_rate = TARGET_SAMPLE_RATE
        vad_cfg.num_threads = 1
        return _sherpa.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=30.0)

    def _ensure_sensevoice(self) -> tuple[ModelPaths, SenseVoiceTranscriber]:
        if self._model_paths is None or self._transcriber is None:
            paths = ensure_models(self._models_root)
            self._model_paths = paths
            self._transcriber = SenseVoiceTranscriber(
                model_paths=paths,
                num_threads=self._num_threads,
                language=self.language,
            )
        return self._model_paths, self._transcriber

    def _emit_if_valid(
        self,
        raw_text: str,
        language: LanguageCode,
        is_final: bool,
        latency_ms: int,
    ) -> str | None:
        cleaned = clean_sensevoice_text(raw_text)
        if not cleaned or not contains_target_script(cleaned, language):
            return None
        if not self.is_active:
            return None
        event = CaptionEvent(
            text=cleaned,
            is_final=is_final,
            latency_ms=max(0, latency_ms),
            timestamp_ms=int(time.time() * 1000),
        )
        self._on_caption(event)
        return cleaned

    def _run_custom_decoder_loop(self, decoder: TabAudioDecoder) -> None:
        speech_buf = np.empty(0, dtype=np.float32)
        silence_samples = 0
        last_audio_at = 0.0
        window_samples = int(self._window_sec * TARGET_SAMPLE_RATE)
        min_samples = int(self._min_audio_sec * TARGET_SAMPLE_RATE)
        max_samples = int(self._max_buffer_sec * TARGET_SAMPLE_RATE)
        silence_flush_samples = int(0.3 * TARGET_SAMPLE_RATE)

        if self._on_status is not None:
            self._on_status(
                StatusEvent(
                    state="listening",
                    device_name="browser-tab-audio",
                    model_name=self._model_name(),
                    detail=f"Browser tab audio ({self.sample_rate}Hz, lang={self.language})",
                )
            )

        def _flush_segment(segment: NDArray[np.float32]) -> None:
            if segment.size < min_samples or not self.is_active:
                return
            lang = self.language
            t0 = time.perf_counter()
            raw_text = decoder(segment, lang)
            latency_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
            self._emit_if_valid(raw_text, lang, is_final=True, latency_ms=latency_ms)

        while not self._stop_event.is_set():
            try:
                raw_chunk = self._audio_queue.get(timeout=0.05)
            except queue.Empty:
                if (
                    speech_buf.size >= min_samples
                    and last_audio_at > 0.0
                    and (time.monotonic() - last_audio_at) >= 0.25
                ):
                    _flush_segment(speech_buf)
                    speech_buf = np.empty(0, dtype=np.float32)
                    silence_samples = 0
                continue

            mono_16k = pcm16_bytes_to_mono_16k(
                raw_chunk,
                channels=1,
                source_sample_rate=self.sample_rate,
            )
            if mono_16k.size == 0:
                continue

            rms = float(np.sqrt(np.mean(np.square(mono_16k))))
            if rms >= self._energy_threshold:
                speech_buf = (
                    np.concatenate((speech_buf, mono_16k))
                    if speech_buf.size > 0
                    else mono_16k.copy()
                )
                if speech_buf.size > max_samples:
                    speech_buf = speech_buf[-max_samples:]
                silence_samples = 0
                last_audio_at = time.monotonic()
            elif speech_buf.size > 0:
                silence_samples += mono_16k.size

            if speech_buf.size >= window_samples or (
                speech_buf.size >= min_samples and silence_samples >= silence_flush_samples
            ):
                _flush_segment(speech_buf)
                speech_buf = np.empty(0, dtype=np.float32)
                silence_samples = 0

    def _run_sensevoice_loop(self) -> None:
        paths, transcriber = self._ensure_sensevoice()
        vad = self._build_vad(paths)

        if self._on_status is not None:
            self._on_status(
                StatusEvent(
                    state="listening",
                    device_name="browser-tab-audio",
                    model_name=transcriber.name,
                    detail=f"Browser tab audio ({self.sample_rate}Hz, lang={self.language})",
                )
            )

        vad_remainder = np.empty(0, dtype=np.float32)
        active_speech = np.empty(0, dtype=np.float32)
        last_partial_emit_at = 0.0
        last_emitted_text = ""

        while not self._stop_event.is_set():
            try:
                raw_chunk = self._audio_queue.get(timeout=0.1)
            except queue.Empty:
                continue

            mono_16k = pcm16_bytes_to_mono_16k(
                raw_chunk,
                channels=1,
                source_sample_rate=self.sample_rate,
            )
            if mono_16k.size == 0:
                continue

            combined = (
                np.concatenate((vad_remainder, mono_16k))
                if vad_remainder.size > 0
                else mono_16k
            )
            offset = 0
            while offset + VAD_WINDOW_SIZE <= combined.size:
                window = combined[offset : offset + VAD_WINDOW_SIZE]
                vad.accept_waveform(window.tolist())
                offset += VAD_WINDOW_SIZE

                if vad.is_speech_detected():
                    active_speech = (
                        np.concatenate((active_speech, window))
                        if active_speech.size > 0
                        else window.copy()
                    )
                    max_samples = int(MAX_PARTIAL_AUDIO_SEC * TARGET_SAMPLE_RATE)
                    if active_speech.size > max_samples:
                        active_speech = active_speech[-max_samples:]
                elif active_speech.size > 0 and vad.empty():
                    active_speech = np.empty(0, dtype=np.float32)

            vad_remainder = combined[offset:]

            while not vad.empty():
                segment = np.asarray(vad.front.samples, dtype=np.float32)
                vad.pop()
                active_speech = np.empty(0, dtype=np.float32)
                last_partial_emit_at = time.monotonic()

                if segment.size < int(0.2 * TARGET_SAMPLE_RATE):
                    continue

                lang = self.language
                t0 = time.perf_counter()
                result = transcriber.transcribe(segment, language=lang)
                latency_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
                emitted = self._emit_if_valid(
                    result.text,
                    lang,
                    is_final=True,
                    latency_ms=latency_ms,
                )
                if emitted:
                    last_emitted_text = emitted

            now_mono = time.monotonic()
            if (
                active_speech.size >= int(MIN_PARTIAL_AUDIO_SEC * TARGET_SAMPLE_RATE)
                and now_mono - last_partial_emit_at >= PARTIAL_INTERVAL_SEC
            ):
                last_partial_emit_at = now_mono
                lang = self.language
                t0 = time.perf_counter()
                result = transcriber.transcribe(active_speech, language=lang)
                latency_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))
                cleaned = clean_sensevoice_text(result.text)
                if cleaned and cleaned != last_emitted_text:
                    emitted = self._emit_if_valid(
                        cleaned,
                        lang,
                        is_final=False,
                        latency_ms=latency_ms,
                    )
                    if emitted:
                        last_emitted_text = emitted

    def _run_loop(self) -> None:
        try:
            if self._decoder is not None:
                self._run_custom_decoder_loop(self._decoder)
            else:
                self._run_sensevoice_loop()
        except Exception as exc:
            if self._on_status is not None:
                self._on_status(
                    StatusEvent(
                        state="error",
                        device_name="browser-tab-audio",
                        model_name=self._model_name(),
                        detail=str(exc),
                    )
                )
            print(f"[tab-audio] Pipeline error: {exc}", flush=True)
