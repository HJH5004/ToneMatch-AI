"""Dimensionless tone distance with separate level and overload metrics."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from math import fsum, hypot, isfinite, sqrt

from ..analysis.features import FeatureSet, Summary


@dataclass(frozen=True)
class LossConfig:
    mfcc: float = 0.35
    log_mel: float = 0.30
    brightness: float = 0.20
    dynamics: float = 0.15

    def __post_init__(self) -> None:
        weights = asdict(self).values()
        if not all(isfinite(weight) and 0 <= weight <= 1 for weight in weights) or not any(weights):
            raise ValueError("Loss weights must be in [0, 1] with at least one positive weight.")


@dataclass(frozen=True)
class LossResult:
    loss: float
    tone_loss: float
    level_delta_db: float
    near_full_scale_penalty: float
    components: dict[str, float]
    weights: dict[str, float]
    scales: dict[str, float]


def _distance(reference: Summary, candidate: Summary, size: int, scale: float) -> float:
    if {len(reference.mean), len(reference.std), len(candidate.mean), len(candidate.std)} != {size}:
        raise ValueError("Feature summary dimensions do not match the analysis configuration.")
    differences = [
        a / scale - b / scale
        for a, b in zip(reference.mean + reference.std, candidate.mean + candidate.std)
    ]
    if not all(isfinite(value) for value in differences):
        raise ValueError("Feature summaries must contain finite values.")
    return hypot(*differences) / sqrt(len(differences))


def compare_features(
    reference: FeatureSet,
    candidate: FeatureSet,
    config: LossConfig = LossConfig(),
) -> LossResult:
    if reference.config != candidate.config:
        raise ValueError("Feature sets must use the same analysis configuration.")
    analysis = reference.config
    scales = {
        "mfcc": 10.0,
        "log_mel_db": 10.0,
        "centroid_hz": analysis.sample_rate / 2.0,
        "rolloff_hz": analysis.sample_rate / 2.0,
        "flatness_db": 10.0,
        "relative_rms_db": 10.0,
        "crest_db": 6.0,
    }

    groups = {
        "mfcc": (("mfcc", analysis.n_mfcc),),
        "log_mel": (("log_mel_db", analysis.n_mels),),
        "brightness": (("centroid_hz", 1), ("rolloff_hz", 1), ("flatness_db", 1)),
        "dynamics": (("relative_rms_db", 1), ("crest_db", 1)),
    }
    components = {
        group: sum(
            _distance(getattr(reference, name), getattr(candidate, name), size, scales[name])
            for name, size in features
        ) / len(features)
        for group, features in groups.items()
    }
    raw_weights = asdict(config)
    weight_sum = fsum(raw_weights.values())
    weights = {key: value / weight_sum for key, value in raw_weights.items()}
    tone_loss = sum(components[key] * weights[key] for key in weights)
    level_delta = candidate.rms_dbfs - reference.rms_dbfs
    if not isfinite(level_delta) or not all(
        0 <= result.near_full_scale_fraction <= 1 for result in (reference, candidate)
    ):
        raise ValueError("Invalid level measurements.")
    penalty = max(0.0, candidate.near_full_scale_fraction - reference.near_full_scale_fraction)
    loss = tone_loss + penalty
    if not isfinite(loss):
        raise ValueError("Loss must be finite.")
    return LossResult(loss, tone_loss, level_delta, penalty, components, weights, scales)
