"""VST metadata, errors and settings without audio or host dependencies."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import re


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


@dataclass(frozen=True)
class RenderContext:
    plugin: dict[str, str]
    baseline_sha256: str
    initial_preset: dict[str, str] | None
    plugin_name: str | None
    dual_mono: bool


@dataclass(frozen=True)
class PresetSettings:
    raw_parameters: dict[str, float]
    render_context: RenderContext | None = None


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


def _is_sha256(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[0-9a-f]{64}", value) is not None


def _read_context(value: object) -> RenderContext:
    if not isinstance(value, dict) or value.keys() != {
        "plugin", "baseline_sha256", "initial_preset", "plugin_name", "dual_mono",
    }:
        raise VstError("invalid_preset", "Expected complete render_context in the match preset.")
    plugin = value["plugin"]
    native = value["initial_preset"]
    if (
        not isinstance(plugin, dict)
        or plugin.keys() != {"identifier", "version", "pedalboard_version"}
        or not all(isinstance(item, str) for item in plugin.values())
        or not _is_sha256(value["baseline_sha256"])
        or (value["plugin_name"] is not None and not isinstance(value["plugin_name"], str))
        or type(value["dual_mono"]) is not bool
    ):
        raise VstError("invalid_preset", "Invalid plugin identity or VST state in render_context.")
    if native is not None and (
        not isinstance(native, dict)
        or native.keys() != {"path", "sha256"}
        or not isinstance(native["path"], str)
        or not Path(native["path"]).is_absolute()
        or not _is_sha256(native["sha256"])
    ):
        raise VstError("invalid_preset", "Invalid initial .vstpreset path or SHA-256 in render_context.")
    return RenderContext(
        plugin, value["baseline_sha256"], native, value["plugin_name"], value["dual_mono"],
    )


def read_preset_settings(path: Path) -> PresetSettings:
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_keys)
    except (OSError, ValueError) as exc:
        raise VstError("invalid_preset", f"Cannot read preset {path}: {exc}") from exc
    if (
        not isinstance(data, dict)
        or type(data.get("schema_version")) is not int
    ):
        raise VstError("invalid_preset", "Expected a preset with an integer schema_version.")
    if data["schema_version"] == 1 and data.keys() == {"schema_version", "raw_parameters"}:
        return PresetSettings(validate_raw_parameters(data["raw_parameters"]))
    if data["schema_version"] == 2 and data.keys() == {
        "schema_version", "raw_parameters", "render_context", "applied_parameters",
    } and isinstance(data["applied_parameters"], dict):
        return PresetSettings(
            validate_raw_parameters(data["raw_parameters"]), _read_context(data["render_context"]),
        )
    raise VstError("invalid_preset", "Expected a schema 1 raw preset or a schema 2 match preset.")


def read_preset(path: Path) -> dict[str, float]:
    return read_preset_settings(path).raw_parameters
