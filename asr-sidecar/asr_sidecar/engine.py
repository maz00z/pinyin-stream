from __future__ import annotations

import importlib
import queue
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import numpy as np
import sherpa_onnx  # type: ignore[import-untyped]
from numpy.typing import NDArray

from .audio import TARGET_SAMPLE_RATE, pcm16_bytes_to_mono_16k
from .models import ModelPaths, StreamingModelPaths, ensure_models, ensure_streaming_models
from .protocol import CaptionEvent, StatusEvent, clean_sensevoice_text, contains_hanzi


def _load_pyaudio() -> Any | None:
    if sys.platform != "win32":
        return None
    try:
        return importlib.import_module("pyaudiowpatch")
    except ImportError:
        return None


_pyaudio: Any = _load_pyaudio()
_sherpa: Any = sherpa_onnx


def is_wasapi_available() -> bool:
    return sys.platform == "win32" and _pyaudio is not None

LiveModeChoice = Literal["sensevoice", "streaming"]

VAD_WINDOW_SIZE = 512
PARTIAL_INTERVAL_SEC = 0.85
MIN_PARTIAL_AUDIO_SEC = 0.75
MAX_PARTIAL_AUDIO_SEC = 8.0


@dataclass(frozen=True)
class EngineConfig:
    models_root: Path
    live_mode: LiveModeChoice = "sensevoice"
    num_threads: int = 4
    language: str = "zh"
    vad_threshold: float = 0.45
    min_silence_duration: float = 0.35
    min_speech_duration: float = 0.25
    max_speech_duration: float = 7.0


class LiveMandarinEngine:
    def __init__(
        self,
        config: EngineConfig,
        on_caption: Callable[[CaptionEvent], None],
        on_status: Callable[[StatusEvent], None],
    ) -> None:
        self._config = config
        self._on_caption = on_caption
        self._on_status = on_status
        self._stop_event = threading.Event()
        self._audio_queue: queue.Queue[bytes] = queue.Queue(maxsize=120)
        self._worker_thread: threading.Thread | None = None
        self._model_paths: ModelPaths | None = None
        self._streaming_paths: StreamingModelPaths | None = None
        self._device_name = "Unknown"

    @property
    def device_name(self) -> str:
        return self._device_name

    @property
    def live_mode(self) -> LiveModeChoice:
        return self._config.live_mode

    @property
    def model_name(self) -> str:
        if self._config.live_mode == "streaming":
            return (
                self._streaming_paths.model_name
                if self._streaming_paths
                else "StreamingZipformer-zh-en"
            )
        return self._model_paths.model_name if self._model_paths else "SenseVoiceSmall-int8"

    @property
    def is_available(self) -> bool:
        return is_wasapi_available()

    def _emit_unavailable_status(self) -> None:
        self._device_name = "unavailable"
        detail = (
            f"Live WASAPI loopback audio requires Windows with pyaudiowpatch "
            f"(platform={sys.platform}); VOD Lookahead remains active."
        )
        self._on_status(
            StatusEvent(
                state="error",
                device_name=self._device_name,
                model_name=self.model_name,
                detail=detail,
            )
        )
        print(f"[asr-sidecar] {detail}", flush=True)

    def prepare(self) -> ModelPaths:
        self._model_paths = ensure_models(self._config.models_root)
        if self._config.live_mode == "streaming":
            self._streaming_paths = ensure_streaming_models(self._config.models_root)
        return self._model_paths

    def start(self) -> None:
        if not self.is_available:
            self._emit_unavailable_status()
            return
        if self._worker_thread is not None and self._worker_thread.is_alive():
            return
        self._stop_event.clear()
        self._worker_thread = threading.Thread(
            target=self._run_loop,
            name="mandarin-asr-worker",
            daemon=True,
        )
        self._worker_thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._worker_thread is not None:
            self._worker_thread.join(timeout=3.0)
            self._worker_thread = None

    def _build_recognizer(self, paths: ModelPaths) -> Any:
        return _sherpa.OfflineRecognizer.from_sense_voice(
            model=str(paths.sensevoice_model),
            tokens=str(paths.sensevoice_tokens),
            num_threads=self._config.num_threads,
            sample_rate=TARGET_SAMPLE_RATE,
            provider="cpu",
            language=self._config.language,
            use_itn=True,
        )

    def _build_streaming_recognizer(self, paths: StreamingModelPaths) -> Any:
        return _sherpa.OnlineRecognizer.from_transducer(
            tokens=str(paths.tokens),
            encoder=str(paths.encoder),
            decoder=str(paths.decoder),
            joiner=str(paths.joiner),
            num_threads=self._config.num_threads,
            sample_rate=TARGET_SAMPLE_RATE,
            feature_dim=80,
            enable_endpoint_detection=True,
            rule1_min_trailing_silence=1.8,
            rule2_min_trailing_silence=0.9,
            rule3_min_utterance_length=15.0,
            decoding_method="greedy_search",
            provider="cpu",
        )

    def _build_vad(self, paths: ModelPaths) -> Any:
        vad_cfg: Any = _sherpa.VadModelConfig()
        vad_cfg.silero_vad.model = str(paths.silero_vad)
        vad_cfg.silero_vad.threshold = self._config.vad_threshold
        vad_cfg.silero_vad.min_silence_duration = self._config.min_silence_duration
        vad_cfg.silero_vad.min_speech_duration = self._config.min_speech_duration
        vad_cfg.silero_vad.max_speech_duration = self._config.max_speech_duration
        vad_cfg.silero_vad.window_size = VAD_WINDOW_SIZE
        vad_cfg.sample_rate = TARGET_SAMPLE_RATE
        vad_cfg.num_threads = 1
        return _sherpa.VoiceActivityDetector(vad_cfg, buffer_size_in_seconds=30.0)

    def _decode_samples(self, recognizer: Any, samples: NDArray[np.float32]) -> tuple[str, int]:
        started = time.perf_counter()
        stream = recognizer.create_stream()
        stream.accept_waveform(TARGET_SAMPLE_RATE, samples.tolist())
        recognizer.decode_stream(stream)
        raw_text = str(stream.result.text)
        latency_ms = max(0, int(round((time.perf_counter() - started) * 1000)))
        return clean_sensevoice_text(raw_text), latency_ms

    def _run_streaming_consumer(
        self,
        recognizer: Any,
        channels: int,
        source_rate: int,
    ) -> None:
        online_stream: Any = recognizer.create_stream()
        last_emitted_text = ""

        while not self._stop_event.is_set():
            try:
                raw_chunk = self._audio_queue.get(timeout=0.12)
            except queue.Empty:
                continue

            mono_16k = pcm16_bytes_to_mono_16k(raw_chunk, channels, source_rate)
            if mono_16k.size == 0:
                continue

            t0 = time.perf_counter()
            online_stream.accept_waveform(TARGET_SAMPLE_RATE, mono_16k.tolist())
            while recognizer.is_ready(online_stream):
                recognizer.decode_stream(online_stream)

            text = clean_sensevoice_text(str(recognizer.get_result(online_stream)))
            is_endpoint = bool(recognizer.is_endpoint(online_stream))
            latency_ms = max(0, int(round((time.perf_counter() - t0) * 1000)))

            if is_endpoint:
                if text and contains_hanzi(text):
                    event = CaptionEvent(
                        text=text,
                        is_final=True,
                        latency_ms=latency_ms,
                        timestamp_ms=int(time.time() * 1000),
                    )
                    print(f"[STREAM FINAL {latency_ms:3d}ms] {text}", flush=True)
                    self._on_caption(event)
                last_emitted_text = ""
                recognizer.reset(online_stream)
            elif text and contains_hanzi(text) and text != last_emitted_text:
                last_emitted_text = text
                event = CaptionEvent(
                    text=text,
                    is_final=False,
                    latency_ms=latency_ms,
                    timestamp_ms=int(time.time() * 1000),
                )
                print(f"[STREAM LIVE  {latency_ms:3d}ms] {text}", flush=True)
                self._on_caption(event)

    def _run_sensevoice_consumer(
        self,
        recognizer: Any,
        vad: Any,
        channels: int,
        source_rate: int,
    ) -> None:
        vad_remainder = np.empty(0, dtype=np.float32)
        active_speech = np.empty(0, dtype=np.float32)
        last_partial_emit_at = 0.0
        last_emitted_text = ""

        while not self._stop_event.is_set():
            try:
                raw_chunk = self._audio_queue.get(timeout=0.15)
            except queue.Empty:
                continue

            mono_16k = pcm16_bytes_to_mono_16k(raw_chunk, channels, source_rate)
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
                else:
                    if active_speech.size > 0 and vad.empty():
                        active_speech = np.empty(0, dtype=np.float32)

            vad_remainder = combined[offset:]

            while not vad.empty():
                segment = np.asarray(vad.front.samples, dtype=np.float32)
                vad.pop()
                active_speech = np.empty(0, dtype=np.float32)
                last_partial_emit_at = time.monotonic()

                if segment.size < int(0.2 * TARGET_SAMPLE_RATE):
                    continue

                text, latency_ms = self._decode_samples(recognizer, segment)
                if text and contains_hanzi(text):
                    last_emitted_text = text
                    event = CaptionEvent(
                        text=text,
                        is_final=True,
                        latency_ms=latency_ms,
                        timestamp_ms=int(time.time() * 1000),
                    )
                    print(f"[FINAL {latency_ms:3d}ms] {text}", flush=True)
                    self._on_caption(event)

            now_mono = time.monotonic()
            if (
                active_speech.size >= int(MIN_PARTIAL_AUDIO_SEC * TARGET_SAMPLE_RATE)
                and now_mono - last_partial_emit_at >= PARTIAL_INTERVAL_SEC
            ):
                last_partial_emit_at = now_mono
                text, latency_ms = self._decode_samples(recognizer, active_speech)
                if text and contains_hanzi(text) and text != last_emitted_text:
                    last_emitted_text = text
                    event = CaptionEvent(
                        text=text,
                        is_final=False,
                        latency_ms=latency_ms,
                        timestamp_ms=int(time.time() * 1000),
                    )
                    print(f"[LIVE  {latency_ms:3d}ms] {text}", flush=True)
                    self._on_caption(event)

    def _run_loop(self) -> None:
        if not self.is_available:
            self._emit_unavailable_status()
            return

        paths = self._model_paths or self.prepare()
        active_model_name = self.model_name

        streaming_recognizer: Any = None
        sensevoice_recognizer: Any = None
        vad: Any = None

        if self._config.live_mode == "streaming":
            stream_paths = self._streaming_paths or ensure_streaming_models(
                self._config.models_root
            )
            self._streaming_paths = stream_paths
            active_model_name = stream_paths.model_name
            streaming_recognizer = self._build_streaming_recognizer(stream_paths)
        else:
            sensevoice_recognizer = self._build_recognizer(paths)
            vad = self._build_vad(paths)

        pa_instance: Any = _pyaudio.PyAudio()
        stream: Any = None
        try:
            loopback: dict[str, Any] = pa_instance.get_default_wasapi_loopback()
            self._device_name = str(loopback["name"])
            channels = max(1, int(loopback["maxInputChannels"]))
            source_rate = int(round(float(loopback["defaultSampleRate"])))
            frames_per_buffer = max(512, int(source_rate * 0.08))

            def on_audio_chunk(
                in_data: bytes | None,
                _frame_count: int,
                _time_info: dict[str, float],
                _status_flags: int,
            ) -> tuple[None, int]:
                if in_data:
                    try:
                        self._audio_queue.put_nowait(in_data)
                    except queue.Full:
                        try:
                            self._audio_queue.get_nowait()
                            self._audio_queue.put_nowait(in_data)
                        except queue.Empty:
                            pass
                return (None, int(_pyaudio.paContinue))

            stream = pa_instance.open(
                format=_pyaudio.paInt16,
                channels=channels,
                rate=source_rate,
                input=True,
                input_device_index=int(loopback["index"]),
                frames_per_buffer=frames_per_buffer,
                stream_callback=on_audio_chunk,
            )
            stream.start_stream()

            self._on_status(
                StatusEvent(
                    state="listening",
                    device_name=self._device_name,
                    model_name=active_model_name,
                    detail=f"{source_rate}Hz {channels}ch loopback ({self._config.live_mode})",
                )
            )
            print(
                f"[asr-sidecar] Listening on WASAPI loopback: {self._device_name} "
                f"({source_rate}Hz, {channels}ch) using {active_model_name}",
                flush=True,
            )

            if self._config.live_mode == "streaming":
                self._run_streaming_consumer(streaming_recognizer, channels, source_rate)
            else:
                self._run_sensevoice_consumer(sensevoice_recognizer, vad, channels, source_rate)

        except Exception as exc:
            self._on_status(
                StatusEvent(
                    state="error",
                    device_name=self._device_name,
                    model_name=active_model_name,
                    detail=str(exc),
                )
            )
            print(f"[asr-sidecar] Engine error: {exc}", flush=True)
        finally:
            if stream is not None:
                try:
                    stream.stop_stream()
                    stream.close()
                except Exception:
                    pass
            pa_instance.terminate()
