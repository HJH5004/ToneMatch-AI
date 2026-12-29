"""Pedalboard adapter, loaded only inside the VST worker."""
from __future__ import annotations

from dataclasses import asdict
from hashlib import sha256
from math import isclose, isfinite
from pathlib import Path

import numpy as np
import pedalboard

from ..audio.model import AudioBuffer
from .model import ParameterInfo, ParameterValue, PluginInfo, VstError, validate_raw_parameters

BUFFER_SIZE = 8192
RAW_TOLERANCE = 2 ** -23  # Allow one float32 epsilon for the normalized raw control.


def _value(parameter: pedalboard.AudioProcessorParameter) -> ParameterValue:
    raw = float(parameter.raw_value)
    if not 0 <= raw <= 1:
        raise VstError("invalid_parameter", f"{parameter.name!r} returned invalid raw value {raw}.")
    return ParameterValue(raw, parameter.string_value)


def _parameter_info(key: str, parameter: pedalboard.AudioProcessorParameter) -> ParameterInfo:
    display_type = {float: "number", bool: "boolean", str: "text"}[parameter.type]
    return ParameterInfo(
        key=key,
        name=parameter.name,
        value=_value(parameter),
        raw_range=(0.0, 1.0),
        display_type=display_type,
        units=parameter.units,
        display_range=tuple(
            value if value is not None and isfinite(value) else None for value in parameter.range
        ),
        display_values=tuple(parameter.valid_values) if display_type != "number" else (),
    )


class PedalboardHost:
    def __init__(self, plugin: pedalboard.VST3Plugin, info: PluginInfo) -> None:
        if not plugin.is_effect or plugin.is_instrument:
            raise VstError("unsupported_plugin", "The selected VST3 must be an audio effect.")
        self.plugin = plugin
        self.info = info
        try:
            self.baseline = bytes(plugin.raw_state)
        except (RuntimeError, ValueError, TypeError) as exc:
            raise VstError("state_failed", f"Cannot capture initial VST3 state: {exc}") from exc

    @classmethod
    def load(
        cls, path: Path, plugin_name: str | None = None, initial_preset: Path | None = None,
    ) -> PedalboardHost:
        try:
            plugin = pedalboard.load_plugin(str(path), plugin_name=plugin_name)
        except (ImportError, OSError, RuntimeError, ValueError) as exc:
            raise VstError("load_failed", f"Cannot load VST3 {path}: {exc}") from exc
        if not isinstance(plugin, pedalboard.VST3Plugin):
            raise VstError("unsupported_plugin", "Pedalboard did not load a VST3 plugin.")
        if initial_preset is not None:
            try:
                plugin.load_preset(str(initial_preset))
            except (OSError, RuntimeError, ValueError) as exc:
                raise VstError("preset_load_failed", f"Cannot load initial VST3 preset: {exc}") from exc
        info = PluginInfo(
            str(path), plugin.identifier, plugin.name, plugin.version,
            plugin.manufacturer_name, pedalboard.__version__,
        )
        return cls(plugin, info)

    def inspect(self) -> dict:
        return {
            "plugin": asdict(self.info),
            "parameters": [
                asdict(_parameter_info(key, parameter))
                for key, parameter in self.plugin.parameters.items()
            ],
        }

    def _apply_parameters(self, raw_parameters: dict[str, float]) -> dict[str, dict]:
        values = validate_raw_parameters(raw_parameters)
        parameters = self.plugin.parameters if values else {}
        unknown = values.keys() - parameters.keys()
        if unknown:
            raise VstError("invalid_preset", f"Unknown parameter keys: {', '.join(sorted(unknown))}.")
        try:
            for key, raw in values.items():
                parameters[key].raw_value = raw
            applied = {key: _value(parameters[key]) for key in values}
        except (AttributeError, RuntimeError, ValueError, TypeError) as exc:
            raise VstError("parameter_failed", f"Cannot set or read VST3 parameters: {exc}") from exc
        for key, value in applied.items():
            if not isclose(value.raw, values[key], abs_tol=RAW_TOLERANCE, rel_tol=0):
                raise VstError(
                    "parameter_failed",
                    f"{key!r} read back as {value.raw} after setting raw value {values[key]}.",
                )
        return {key: asdict(value) for key, value in applied.items()}

    def render(self, audio: AudioBuffer, raw_parameters: dict[str, float]) -> tuple[AudioBuffer, dict]:
        if audio.frames <= audio.channels:
            raise VstError("invalid_audio", "Frame count must exceed channel count for Pedalboard.")
        try:
            self.plugin.reset()
            self.plugin.raw_state = self.baseline
        except (RuntimeError, ValueError, TypeError) as exc:
            raise VstError("state_failed", f"Cannot restore initial VST3 state: {exc}") from exc
        applied = self._apply_parameters(raw_parameters)
        try:
            samples = self.plugin.process(
                audio.samples.copy(), audio.sample_rate, buffer_size=BUFFER_SIZE, reset=False,
            )
        except (RuntimeError, ValueError, TypeError) as exc:
            raise VstError("processing_failed", f"VST3 could not process the input: {exc}") from exc
        if not isinstance(samples, np.ndarray) or samples.shape != audio.samples.shape:
            raise VstError("invalid_output", "VST3 returned an unexpected channel or frame count.")
        if not np.issubdtype(samples.dtype, np.floating):
            raise VstError("invalid_output", "VST3 did not return floating-point audio.")
        try:
            output = AudioBuffer(samples, audio.sample_rate)
        except ValueError as exc:
            raise VstError("invalid_output", str(exc)) from exc
        if not np.any(output.samples):
            raise VstError("invalid_output", "VST3 returned silent audio.")
        peak = float(np.max(np.abs(output.samples)))
        return output, {
            "plugin": asdict(self.info),
            "baseline_sha256": sha256(self.baseline).hexdigest(),
            "applied_parameters": applied,
            "buffer_size": BUFFER_SIZE,
            "reported_latency_samples": self.plugin.reported_latency_samples,
            "peak_dbfs": 20 * np.log10(peak).item(),
            "over_full_scale_fraction": float(np.mean(np.abs(output.samples) >= 1.0)),
        }
