"""VST metadata, errors and settings without audio or host dependencies."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path


class VstError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PluginInfo:
    path: str
    identifier: str
    name: str
    version: str
    manufacturer: str
    pedalboard_version: str


@dataclass(frozen=True)
class ParameterValue:
    raw: float
    display: str


@dataclass(frozen=True)
class ParameterInfo:
    key: str
    name: str
    value: ParameterValue
    raw_range: tuple[float, float]
    display_type: str
    units: str | None
    display_range: tuple[float | bool | None, ...]
    display_values: tuple[str | bool, ...]


def validate_raw_parameters(values: object) -> dict[str, float]:
    if not isinstance(values, dict):
        raise VstError("invalid_preset", "raw_parameters must be an object.")
    validated = {}
    for key, value in values.items():
        if not isinstance(key, str) or not key.strip():
            raise VstError("invalid_preset", "Parameter keys must be nonempty strings.")
        if type(value) not in (int, float) or not 0 <= value <= 1:
            raise VstError("invalid_preset", f"{key!r} must be a finite raw number in [0, 1].")
        validated[key] = float(value)
    return validated


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = {}
    for key, value in pairs:
        if key in result:
            raise VstError("invalid_preset", f"Duplicate JSON key {key!r}.")
        result[key] = value
    return result


def read_preset(path: Path) -> dict[str, float]:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_keys)
    except (OSError, ValueError) as exc:
        raise VstError("invalid_preset", f"Cannot read preset {path}: {exc}") from exc
    if (
        not isinstance(data, dict)
        or data.keys() != {"schema_version", "raw_parameters"}
        or type(data["schema_version"]) is not int
        or data["schema_version"] != 1
    ):
        raise VstError("invalid_preset", "Expected schema_version 1 and raw_parameters.")
    return validate_raw_parameters(data["raw_parameters"])
