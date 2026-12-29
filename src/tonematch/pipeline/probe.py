"""Measure whether selected VST controls affect the rendered signal."""
from __future__ import annotations

from dataclasses import asdict
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
from optuna.distributions import CategoricalDistribution

from ..analysis.features import extract_features
from ..audio.io import read_wav
from ..optimizer.search import SearchParameter, read_search
from ..similarity.loss import compare_features
from ..vst.host import DEFAULT_TIMEOUT, inspect_vst, render_vst, validate_vst_path
from ..vst.model import VstError

SAMPLE_TOLERANCE = 1e-6
TONE_TOLERANCE = 1e-5


def _raw_endpoints(parameter: SearchParameter) -> tuple[float, float]:
    distribution = parameter.distribution
    if isinstance(distribution, CategoricalDistribution):
        return min(distribution.choices), max(distribution.choices)
    return parameter.to_raw(distribution.low), parameter.to_raw(distribution.high)


def probe_vst(
    vst: Path, input_path: Path, search: Path, output: Path, *,
    plugin_name: str | None = None, timeout: float = DEFAULT_TIMEOUT,
    initial_preset: Path | None = None, dual_mono: bool = False,
) -> dict:
    plugin = validate_vst_path(vst)
    if output.suffix.lower() != ".json" or output.resolve().is_relative_to(plugin):
        raise ValueError("Choose a JSON probe output outside the VST3 bundle.")
    if output.exists() or output.is_symlink():
        raise FileExistsError(f"Probe output already exists: {output}")
    config = read_search(search)
    inspection_options = {
        "timeout": timeout, "plugin_name": plugin_name, "initial_preset": initial_preset,
    }
    inspection = inspect_vst(plugin, **inspection_options)
    config.validate_plugin(inspection["parameters"])

    with TemporaryDirectory(prefix="tonematch-probe-") as directory:
        scratch = Path(directory)

        def render(parameters: dict[str, float], name: str) -> tuple[Path, dict]:
            preset = scratch / "parameters.json"
            preset.write_text(
                json.dumps({"schema_version": 1, "raw_parameters": parameters}, allow_nan=False),
                encoding="utf-8",
            )
            path = scratch / f"{name}.wav"
            metadata = render_vst(
                plugin, input_path, preset, path, dual_mono=dual_mono, **inspection_options,
            )
            if metadata["plugin"] != inspection["plugin"]:
                raise VstError("plugin_changed", "Plugin identity changed during the probe.")
            if metadata["over_full_scale_fraction"] > 0:
                raise VstError("clipping", "The probe reached or exceeded full scale.")
            return path, metadata

        baseline_path, baseline = render(config.baseline, "baseline")
        baseline_audio = read_wav(baseline_path)
        baseline_features = extract_features(baseline_audio)
        results = []
        for index, parameter in enumerate(config.parameters):
            measurements = []
            for endpoint, raw in enumerate(_raw_endpoints(parameter)):
                parameters = {**config.baseline, parameter.name: raw}
                try:
                    path, metadata = render(parameters, f"probe-{index}-{endpoint}")
                    if metadata["baseline_sha256"] != baseline["baseline_sha256"]:
                        raise VstError("baseline_changed", "Initial plugin state changed during the probe.")
                    audio = read_wav(path)
                    delta = float(np.max(np.abs(
                        audio.samples.astype(np.float64) - baseline_audio.samples,
                    )))
                    comparison = compare_features(baseline_features, extract_features(audio))
                    measurements.append({
                        "raw": raw, "peak_sample_delta": delta, "comparison": asdict(comparison),
                        "value": metadata["applied_parameters"][parameter.name],
                    })
                except (VstError, ValueError) as exc:
                    measurements.append({
                        "raw": raw, "error": {"code": getattr(exc, "code", "invalid_audio"),
                                             "message": str(exc)},
                    })
            valid = [entry for entry in measurements if "comparison" in entry]
            if any(entry["comparison"]["tone_loss"] > TONE_TOLERANCE for entry in valid):
                effect = "tone_change"
            elif any(entry["peak_sample_delta"] > SAMPLE_TOLERANCE for entry in valid):
                effect = "signal_change"
            elif len(valid) == len(measurements):
                effect = "no_change"
            else:
                effect = "inconclusive"
            results.append({"key": parameter.name, "effect": effect, "measurements": measurements})

    report = {
        "schema_version": 1, "plugin": baseline["plugin"], "input": baseline["input"],
        "initial_preset": baseline["initial_preset"], "baseline_sha256": baseline["baseline_sha256"],
        "baseline_raw_parameters": config.baseline, "sample_tolerance": SAMPLE_TOLERANCE,
        "tone_tolerance": TONE_TOLERANCE, "parameters": results,
    }
    payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as file:
        file.write(payload)
    return report
