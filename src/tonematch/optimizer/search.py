"""Validate the search manifest and map sampler values to VST3 raw values."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path

from optuna.distributions import BaseDistribution, CategoricalDistribution, FloatDistribution, IntDistribution

from ..vst.model import VstError, validate_raw_parameters


@dataclass(frozen=True)
class SearchParameter:
    name: str
    distribution: BaseDistribution
    raw_values: tuple[float, ...] = ()

    def to_raw(self, suggestion: int | float) -> float:
        if isinstance(self.distribution, IntDistribution):
            return self.raw_values[int(suggestion) - self.distribution.low]
        return float(suggestion)


@dataclass(frozen=True)
class SearchConfig:
    parameters: tuple[SearchParameter, ...]
    baseline: dict[str, float]
    manifest: dict

    def validate_plugin(self, metadata: list[dict]) -> None:
        exposed = {item["key"]: item["display_type"] for item in metadata}
        unknown = (self.baseline.keys() | {parameter.name for parameter in self.parameters}) - exposed.keys()
        if unknown:
            raise ValueError(f"Unknown search or baseline keys: {', '.join(sorted(unknown))}.")
        for parameter in self.parameters:
            if (
                not isinstance(parameter.distribution, CategoricalDistribution)
                and exposed[parameter.name] != "number"
            ):
                raise ValueError(f"{parameter.name!r} needs a numeric control or an explicit choice list.")


def _raw(value: object, name: str) -> float:
    try:
        return validate_raw_parameters({name: value})[name]
    except VstError as exc:
        raise ValueError(str(exc)) from exc


def _raw_values(values: object, name: str) -> tuple[float, ...]:
    if not isinstance(values, list) or len(values) < 2:
        raise ValueError(f"{name!r} requires at least two raw values.")
    result = tuple(_raw(value, name) for value in values)
    if len(set(result)) != len(result):
        raise ValueError(f"{name!r} raw values must be distinct.")
    return result


def _parameter(item: object) -> SearchParameter:
    if not isinstance(item, dict):
        raise ValueError("Every search parameter must be an object.")
    name = item.get("name")
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Every search parameter needs a nonempty name.")
    kind = item.get("type")
    if kind == "float" and item.keys() == {"name", "type", "low", "high"}:
        low, high = _raw(item["low"], name), _raw(item["high"], name)
        if low >= high:
            raise ValueError(f"{name!r} requires low < high.")
        return SearchParameter(name, FloatDistribution(low, high))
    if kind == "int" and item.keys() == {"name", "type", "low", "high", "raw_values"}:
        low, high = item["low"], item["high"]
        values = _raw_values(item["raw_values"], name)
        if type(low) is not int or type(high) is not int or high - low + 1 != len(values):
            raise ValueError(f"{name!r} requires one raw value for each integer from low through high.")
        # Optuna represents distribution bounds as double-precision numbers internally.
        if max(abs(low), abs(high)) >= 2**53:
            raise ValueError(f"{name!r} integer bounds exceed exact sampler precision.")
        return SearchParameter(name, IntDistribution(low, high), values)
    if kind == "choice" and item.keys() == {"name", "type", "choices"}:
        return SearchParameter(name, CategoricalDistribution(_raw_values(item["choices"], name)))
    raise ValueError(f"{name!r} has an invalid type or fields for its search distribution.")


def read_search(path: Path) -> SearchConfig:
    def unique_keys(pairs: list[tuple[str, object]]) -> dict:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"Duplicate search field {key!r}.")
            result[key] = value
        return result

    manifest = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_keys)
    if (
        not isinstance(manifest, dict)
        or not {"schema_version", "parameters"} <= manifest.keys()
        or manifest.keys() - {"schema_version", "parameters", "baseline_raw_parameters"}
        or type(manifest["schema_version"]) is not int
        or manifest["schema_version"] != 1
    ):
        raise ValueError("Expected a version 1 search manifest with parameters.")
    entries = manifest["parameters"]
    if not isinstance(entries, list) or not 3 <= len(entries) <= 5:
        raise ValueError("Select 3 to 5 distinct search parameters.")
    parameters = tuple(_parameter(item) for item in entries)
    if len({parameter.name for parameter in parameters}) != len(parameters):
        raise ValueError("Search parameter names must be unique.")
    try:
        baseline = validate_raw_parameters(manifest.get("baseline_raw_parameters", {}))
    except VstError as exc:
        raise ValueError(str(exc)) from exc
    return SearchConfig(parameters, baseline, manifest)
