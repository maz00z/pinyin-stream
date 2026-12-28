from __future__ import annotations

import numpy as np
from numpy.typing import NDArray

TARGET_SAMPLE_RATE = 16_000


def pcm16_bytes_to_mono_16k(
    raw_bytes: bytes,
    channels: int,
    source_sample_rate: int,
) -> NDArray[np.float32]:
    if not raw_bytes or channels <= 0 or source_sample_rate <= 0:
        return np.empty(0, dtype=np.float32)

    pcm = np.frombuffer(raw_bytes, dtype=np.int16).astype(np.float32) / 32768.0
    usable = (pcm.size // channels) * channels
    if usable == 0:
        return np.empty(0, dtype=np.float32)

    mono = pcm[:usable].reshape(-1, channels).mean(axis=1, dtype=np.float32)
    if source_sample_rate == TARGET_SAMPLE_RATE:
        return mono

    target_len = max(1, int(round(mono.shape[0] * TARGET_SAMPLE_RATE / source_sample_rate)))
    src_positions = np.linspace(0.0, float(mono.shape[0] - 1), num=target_len, dtype=np.float64)
    resampled = np.interp(
        src_positions,
        np.arange(mono.shape[0], dtype=np.float64),
        mono.astype(np.float64),
    )
    return resampled.astype(np.float32)
