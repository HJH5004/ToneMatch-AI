"""The level-preserving buffer shared by audio consumers."""
from __future__ import annotations

from dataclasses import dataclass
from numbers import Integral

import numpy as np
from numpy.typing import NDArray


def validate_samples(samples: NDArray[np.float32]) -> None:
    if samples.ndim != 2 or samples.shape[0] not in (1, 2):
        raise ValueError("Audio must have shape (channels, frames) with 1 or 2 channels.")
    if samples.shape[1] == 0:
        raise ValueError("Audio is empty.")
    if not np.isfinite(samples).all():
        raise ValueError("Audio contains NaN or infinity.")


@dataclass(frozen=True)
class AudioBuffer:
    samples: NDArray[np.float32]
    sample_rate: int

    def __post_init__(self) -> None:
        if (
            isinstance(self.sample_rate, bool)
            or not isinstance(self.sample_rate, Integral)
            or self.sample_rate <= 0
        ):
            raise ValueError("Sample rate must be a positive integer.")
        samples = np.ascontiguousarray(self.samples, dtype=np.float32)
        validate_samples(samples)
        object.__setattr__(self, "samples", samples)
        object.__setattr__(self, "sample_rate", int(self.sample_rate))

    @property
    def channels(self) -> int:
        return self.samples.shape[0]

    @property
    def frames(self) -> int:
        return self.samples.shape[1]
