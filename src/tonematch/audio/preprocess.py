"""Explicit sample-rate conversion along the frame axis."""
from __future__ import annotations

from math import gcd

from scipy.signal import resample_poly

from .model import AudioBuffer


def resample(audio: AudioBuffer, sample_rate: int) -> AudioBuffer:
    if type(sample_rate) is not int or sample_rate <= 0:
        raise ValueError("Target sample rate must be a positive integer.")
    if audio.sample_rate == sample_rate:
        return audio
    divisor = gcd(audio.sample_rate, sample_rate)
    up, down = sample_rate // divisor, audio.sample_rate // divisor
    # The FIR size grows with the larger reduced factor.
    if max(up, down) > 100_000:
        raise ValueError(f"Unsupported resampling ratio: {audio.sample_rate} Hz to {sample_rate} Hz.")
    samples = resample_poly(
        audio.samples,
        up=up,
        down=down,
        axis=1,
        window=("kaiser", 5.0),
        padtype="constant",
    )
    return AudioBuffer(samples, sample_rate)
