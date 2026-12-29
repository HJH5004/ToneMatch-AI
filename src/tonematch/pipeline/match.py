"""Run and record a seeded tone-matching experiment."""
from __future__ import annotations

import csv
from dataclasses import asdict, dataclass
from hashlib import file_digest
from importlib.metadata import version
import json
from math import isfinite
from pathlib import Path
import platform
from shutil import copyfile
from tempfile import TemporaryDirectory
from time import perf_counter
from typing import TextIO

import optuna

from .. import __version__
from ..analysis.features import FeatureSet, extract_features
from ..audio.io import read_wav
from ..optimizer.search import read_search
from ..similarity.loss import LossResult, compare_features
from ..vst.host import DEFAULT_TIMEOUT, inspect_vst, render_vst, validate_initial_preset, validate_vst_path
from ..vst.model import VstError

TRIAL_FIELDS = (
    "index", "kind", "status", "raw_parameters", "applied_parameters", "loss",
    "tone_loss", "level_delta_db", "duration_seconds", "error_code", "error",
)


def _write_json(path: Path, value: dict) -> None:
    stage = path.with_suffix(".tmp")
    stage.write_text(json.dumps(value, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    stage.replace(path)


def _preset(parameters: dict[str, float]) -> dict:
    return {"schema_version": 1, "raw_parameters": parameters}


def _sha256(path: Path) -> str:
    with path.open("rb") as file:
        return file_digest(file, "sha256").hexdigest()


@dataclass(frozen=True)
class Evaluation:
    index: int
    raw_parameters: dict[str, float]
    comparison: LossResult
    features: FeatureSet
    render: dict

    def report(self) -> dict:
        return {
            "index": self.index,
            "raw_parameters": self.raw_parameters,
            "comparison": asdict(self.comparison),
            "features": asdict(self.features),
            "render": self.render,
        }


class TrialLog:
    def __init__(self, stream: TextIO, output: Path, report: dict) -> None:
        self.stream = stream
        self.writer = csv.DictWriter(stream, TRIAL_FIELDS)
        self.writer.writeheader()
        self.output = output
        self.report = report

    def record(
        self, index: int, raw: dict[str, float], started: float,
        result: Evaluation | None = None, error: BaseException | None = None,
    ) -> None:
        status = "complete" if result else "cancelled" if isinstance(error, KeyboardInterrupt) else "failed"
        row = {
            "index": index, "kind": "baseline" if index == 0 else "search", "status": status,
            "raw_parameters": json.dumps(raw, allow_nan=False),
            "duration_seconds": perf_counter() - started,
        }
        if result is not None:
            row.update(
                applied_parameters=json.dumps(result.render["applied_parameters"], allow_nan=False),
                loss=result.comparison.loss, tone_loss=result.comparison.tone_loss,
                level_delta_db=result.comparison.level_delta_db,
            )
        elif error is not None:
            row.update(error_code=getattr(error, "code", type(error).__name__), error=str(error))
        self.writer.writerow(row)
        self.stream.flush()
        self.report["trial_counts"][status] += 1
        _write_json(self.output / "run.json", self.report)


def match_tone(
    reference: Path, input_path: Path, vst: Path, search: Path, output: Path, *,
    trials: int = 100, seed: int = 42, timeout: float = DEFAULT_TIMEOUT,
    plugin_name: str | None = None, initial_preset: Path | None = None, dual_mono: bool = False,
) -> dict:
    if trials < 2:
        raise ValueError("Provide at least two trials, including the baseline.")
    if not 0 <= seed < 2**32:
        raise ValueError("Seed must be an unsigned 32-bit integer.")
    if not isfinite(timeout) or timeout <= 0:
        raise ValueError("Timeout must be a finite positive number of seconds.")
    config = read_search(search)
    vst = validate_vst_path(vst)
    if output.resolve().is_relative_to(vst):
        raise ValueError("Choose a match output directory outside the VST3 bundle.")
    if initial_preset is not None:
        initial_preset = validate_initial_preset(initial_preset)
    output.mkdir(parents=True, exist_ok=False)
    started = perf_counter()
    report = {
        "schema_version": 1, "status": "running", "tonematch": __version__,
        "versions": {name: version(name) for name in ("optuna", "numpy", "scipy", "librosa", "soundfile")},
        "environment": {"python": platform.python_version(), "os": platform.system(),
                        "architecture": platform.machine()},
        "seed": seed, "sampler": "TPESampler", "trial_budget": trials,
        "trial_counts": {"complete": 0, "failed": 0, "cancelled": 0},
        "search": config.manifest, "worker_timeout_seconds": timeout,
        "plugin_name": plugin_name, "dual_mono": dual_mono,
        "reference": {"path": str(reference.absolute())},
        "input": {"path": str(input_path.absolute())},
    }
    _write_json(output / "run.json", report)

    baseline = best = None
    reference_features = None
    successful_searches = 0
    with TemporaryDirectory(prefix=".scratch-", dir=output) as directory, (
        output / "trials.csv"
    ).open("x", newline="", encoding="utf-8") as stream:
        scratch = Path(directory)
        log = TrialLog(stream, output, report)
        try:
            source = scratch / "input.wav"
            reference_copy = scratch / "reference.wav"
            copyfile(input_path, source)
            copyfile(reference, reference_copy)
            report["input"]["sha256"] = _sha256(source)
            report["reference"]["sha256"] = _sha256(reference_copy)
            native_preset = None
            if initial_preset is not None:
                native_preset = scratch / "initial.vstpreset"
                copyfile(initial_preset, native_preset)
                report["initial_preset"] = {"path": str(initial_preset), "sha256": _sha256(native_preset)}
            reference_features = extract_features(read_wav(reference_copy))
            inspection = inspect_vst(
                vst, timeout=timeout, plugin_name=plugin_name, initial_preset=native_preset,
            )
            report["plugin"] = inspection["plugin"]
            config.validate_plugin(inspection["parameters"])
            distributions = {parameter.name: parameter.distribution for parameter in config.parameters}
            sampler = optuna.samplers.TPESampler(seed=seed)
            study = optuna.create_study(direction="minimize", sampler=sampler)

            candidate = scratch / "candidate.wav"
            for index in range(trials):
                trial_started = perf_counter()
                trial = study.ask(fixed_distributions=distributions) if index else None
                values = config.baseline.copy()
                if trial is not None:
                    values.update(
                        {parameter.name: parameter.to_raw(trial.params[parameter.name])
                         for parameter in config.parameters}
                    )
                _write_json(scratch / "preset.json", _preset(values))
                candidate.unlink(missing_ok=True)
                try:
                    render = render_vst(
                        vst, source, scratch / "preset.json", candidate,
                        timeout=timeout, plugin_name=plugin_name,
                        initial_preset=native_preset, dual_mono=dual_mono,
                    )
                    render["input"]["path"] = report["input"]["path"]
                    render.pop("output", None)
                    render["initial_preset"] = str(initial_preset) if initial_preset is not None else None
                    if render["plugin"] != inspection["plugin"]:
                        raise VstError("plugin_changed", "Plugin identity changed during the run.")
                    if baseline is not None and render["baseline_sha256"] != baseline.render["baseline_sha256"]:
                        raise VstError("baseline_changed", "Initial plugin state changed during the run.")
                    if render["over_full_scale_fraction"] > 0:
                        raise VstError("clipping", "The render reached or exceeded full scale.")
                    features = extract_features(read_wav(candidate), reference_features.config)
                    loss = compare_features(reference_features, features)
                    result = Evaluation(index, values, loss, features, render)
                except KeyboardInterrupt as exc:
                    log.record(index, values, trial_started, error=exc)
                    raise
                except (VstError, ValueError) as exc:
                    log.record(index, values, trial_started, error=exc)
                    if trial is None:
                        raise
                    study.tell(trial, state=optuna.trial.TrialState.FAIL)
                    continue

                if trial is None:
                    baseline = result
                    copyfile(candidate, output / "baseline.wav")
                    report["baseline_loss"] = result.comparison.loss
                else:
                    successful_searches += 1
                    study.tell(trial, result.comparison.loss)
                if best is None or result.comparison.loss < best.comparison.loss:
                    candidate.replace(scratch / "best.wav")
                    best = result
                    report["best_loss"] = result.comparison.loss
                log.record(index, values, trial_started, result=result)

            if not successful_searches:
                report["status"] = "failed"
                report["error"] = {"code": "all_search_trials_failed", "message": "Every search trial failed."}
                report.pop("best_loss", None)
                best = None
            else:
                report["status"] = (
                    "completed_with_failures" if report["trial_counts"]["failed"] else "completed"
                )
        except KeyboardInterrupt:
            report["status"] = "cancelled"
        except (VstError, ValueError, OSError) as exc:
            report["status"] = "failed"
            report["error"] = {"code": getattr(exc, "code", type(exc).__name__), "message": str(exc)}
        except Exception as exc:
            report["status"] = "failed"
            report["error"] = {"code": type(exc).__name__, "message": str(exc)}
            raise
        finally:
            try:
                if best is not None:
                    (scratch / "best.wav").replace(output / "best_tone.wav")
                    _write_json(output / "best_preset.json", {
                        "schema_version": 2,
                        "raw_parameters": best.raw_parameters,
                        "applied_parameters": best.render["applied_parameters"],
                        "render_context": {
                            "plugin": {key: best.render["plugin"][key] for key in (
                                "identifier", "version", "pedalboard_version",
                            )},
                            "baseline_sha256": best.render["baseline_sha256"],
                            "initial_preset": report.get("initial_preset"),
                            "plugin_name": plugin_name,
                            "dual_mono": dual_mono,
                        },
                    })
                    report["best_trial"] = best.index
                _write_json(output / "analysis.json", {
                    "schema_version": 1,
                    "reference": asdict(reference_features) if reference_features else None,
                    "baseline": baseline.report() if baseline else None,
                    "best": best.report() if best else None,
                })
            except OSError as exc:
                report["status"] = "failed"
                report["error"] = {"code": "artifact_failed", "message": str(exc)}
            finally:
                report["elapsed_seconds"] = perf_counter() - started
                _write_json(output / "run.json", report)
    return report
