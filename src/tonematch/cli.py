"""Command-line entry point. Commands are added only when implemented."""
from __future__ import annotations

import argparse
from dataclasses import asdict
import json
from pathlib import Path
import sys

from . import __version__
from .doctor import environment_report
from .fixtures import make_fixtures
from .vst.host import DEFAULT_TIMEOUT, inspect_vst, render_vst
from .vst.model import VstError


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="tonematch",
        description="ToneMatch AI: local reference tone matching development workspace.",
    )
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command", required=True)

    doctor = commands.add_parser("doctor", help="Report the environment and optional packages.")
    doctor.add_argument("--json", action="store_true", help="Print a JSON report.")

    fixtures = commands.add_parser("make-fixtures", help="Generate synthetic DSP measurement WAVs.")
    fixtures.add_argument("--output", type=Path, required=True)

    analyze = commands.add_parser("analyze", help="Analyze one mono or stereo WAV.")
    analyze.add_argument("--audio", type=Path, required=True)
    analyze.add_argument("--output", type=Path, required=True)

    compare = commands.add_parser("compare", help="Compare the timbre of two WAVs.")
    compare.add_argument("--reference", type=Path, required=True)
    compare.add_argument("--candidate", type=Path, required=True)
    compare.add_argument("--output", type=Path, required=True)

    listening = commands.add_parser("prepare-listening", help="Export level-matched files for a blind comparison.")
    listening.add_argument("--reference", type=Path, required=True)
    listening.add_argument("--run", type=Path, required=True, help="Existing match output directory.")
    listening.add_argument("--output", type=Path, required=True, help="New directory for listening files.")
    listening.add_argument("--seed", type=int, default=42, help="Seed used to assign the A and B labels.")
    judgment = commands.add_parser("record-listening", help="Save a listener's blind comparison judgment.")
    judgment.add_argument("--listening", type=Path, required=True)
    judgment.add_argument("--choice", choices=("A", "B", "indistinguishable"), required=True)
    judgment.add_argument("--notes", default="")
    judgment.add_argument("--output", type=Path, required=True)

    inspect = commands.add_parser("inspect-vst", help="List an installed VST3 effect's parameters.")
    render = commands.add_parser("render", help="Render a WAV through one installed VST3 effect.")
    match = commands.add_parser("match", help="Search for a VST3 setting that matches a reference WAV.")
    probe = commands.add_parser("probe-vst", help="Measure the effect of selected VST3 controls.")
    for command in (inspect, render, match, probe):
        command.add_argument("--vst", type=Path, required=True)
        command.add_argument("--plugin-name", help="Select one effect in a multi-plugin bundle.")
        command.add_argument("--initial-preset", type=Path, help="Read a baseline .vstpreset file.")
        command.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT,
                             help="Maximum worker runtime in seconds (default: %(default)g).")
    render.add_argument("--input", type=Path, required=True)
    render.add_argument("--preset", type=Path, required=True)
    render.add_argument("--output", type=Path, required=True)
    render.add_argument("--dry-run", action="store_true", help="Validate paths, WAV and preset JSON.")
    match.add_argument("--reference", type=Path, required=True)
    match.add_argument("--input", type=Path, required=True)
    match.add_argument("--search", type=Path, required=True)
    match.add_argument("--trials", type=int, default=100, help="Total attempts, including the baseline.")
    match.add_argument("--seed", type=int, default=42)
    match.add_argument("--output", type=Path, required=True, help="New directory for run artifacts.")
    probe.add_argument("--input", type=Path, required=True)
    probe.add_argument("--search", type=Path, required=True)
    probe.add_argument("--output", type=Path, required=True, help="Path for the JSON probe report.")
    for command in (render, match, probe):
        command.add_argument("--dual-mono", action="store_true",
                             help="Copy mono input to stereo without changing its level.")
    return parser


def _run_analysis(args: argparse.Namespace) -> None:
    from .analysis.features import FULL_SCALE_THRESHOLD, extract_features
    from .audio.io import read_wav
    from .similarity.loss import compare_features

    paths = (
        {"audio": args.audio} if args.command == "analyze"
        else {"reference": args.reference, "candidate": args.candidate}
    )
    features = {}
    for role, path in paths.items():
        try:
            features[role] = extract_features(read_wav(path))
        except ValueError as exc:
            raise ValueError(f"{role} ({path}): {exc}") from exc

    report = {
        "schema_version": 1,
        "tonematch": __version__,
        "near_full_scale_threshold": FULL_SCALE_THRESHOLD,
        "inputs": {
            role: {"path": str(path), "features": asdict(features[role])}
            for role, path in paths.items()
        },
    }
    if args.command == "compare":
        loss = compare_features(features["reference"], features["candidate"])
        report["comparison"] = asdict(loss)

    payload = json.dumps(report, indent=2, allow_nan=False) + "\n"
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        output.write(payload)


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "doctor":
        report = environment_report()
        if args.json:
            print(json.dumps(report, indent=2, allow_nan=False))
        else:
            print(f"ToneMatch AI {report['tonematch']}")
            print(f"Python {report['python']} | {report['os']} | {report['architecture']}")
            print(f"Supported Python range: {report['python_supported']}")
            for package, installed_version in report["dependencies"].items():
                print(f"  {package}: {installed_version or 'not installed'}")
            print(report["note"])
        return 0 if report["python_supported"] else 1
    if args.command == "make-fixtures":
        try:
            paths = make_fixtures(args.output)
        except (OSError, ValueError) as exc:
            print(f"Fixture generation failed: {exc}", file=sys.stderr)
            return 1
        for path in paths:
            print(path)
        return 0
    if args.command in {"analyze", "compare"}:
        try:
            _run_analysis(args)
        except ImportError as exc:
            print(
                f'Analysis dependencies could not be imported. Install ".[analysis]": {exc}',
                file=sys.stderr,
            )
            return 1
        except (OSError, ValueError) as exc:
            print(f"{args.command.capitalize()} failed: {exc}", file=sys.stderr)
            return 1
        print(args.output)
        return 0
    if args.command in {"inspect-vst", "render"}:
        try:
            options = {"plugin_name": args.plugin_name, "timeout": args.timeout,
                       "initial_preset": args.initial_preset}
            if args.command == "inspect-vst":
                report = inspect_vst(args.vst, **options)
            else:
                report = render_vst(
                    args.vst, args.input, args.preset, args.output, dry_run=args.dry_run,
                    dual_mono=args.dual_mono, **options,
                )
            print(json.dumps(report, indent=2, allow_nan=False))
        except VstError as exc:
            print(json.dumps({"error": {"code": exc.code, "message": str(exc)}}), file=sys.stderr)
            return 1
        except (OSError, RuntimeError, ValueError) as exc:
            print(json.dumps({"error": {"code": "host_io", "message": str(exc)}}), file=sys.stderr)
            return 1
        return 0
    if args.command == "match":
        try:
            from .pipeline.match import match_tone

            report = match_tone(
                args.reference, args.input, args.vst, args.search, args.output,
                trials=args.trials, seed=args.seed, timeout=args.timeout, plugin_name=args.plugin_name,
                initial_preset=args.initial_preset, dual_mono=args.dual_mono,
            )
        except ImportError as exc:
            print(f'Match dependencies could not be imported. Install ".[analysis,vst,optimizer]": {exc}',
                  file=sys.stderr)
            return 1
        except (OSError, ValueError, VstError) as exc:
            print(f"Match failed: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "status": report["status"], "output": str(args.output.absolute()),
            "trial_counts": report["trial_counts"], "baseline_loss": report.get("baseline_loss"),
            "best_loss": report.get("best_loss"), "error": report.get("error"),
        }, indent=2, allow_nan=False))
        if report["status"] == "cancelled":
            return 130
        return int(report["status"] == "failed")
    if args.command == "probe-vst":
        try:
            from .pipeline.probe import probe_vst

            report = probe_vst(
                args.vst, args.input, args.search, args.output, plugin_name=args.plugin_name,
                timeout=args.timeout, initial_preset=args.initial_preset, dual_mono=args.dual_mono,
            )
        except ImportError as exc:
            print(f'Probe dependencies could not be imported. Install ".[analysis,vst,optimizer]": {exc}',
                  file=sys.stderr)
            return 1
        except (OSError, ValueError, VstError) as exc:
            print(f"Probe failed: {exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "output": str(args.output.absolute()),
            "effects": {item["key"]: item["effect"] for item in report["parameters"]},
        }, indent=2, allow_nan=False))
        return 0
    if args.command in {"prepare-listening", "record-listening"}:
        try:
            from .pipeline.listening import prepare_listening, record_listening

            if args.command == "prepare-listening":
                prepare_listening(args.reference, args.run, args.output, seed=args.seed)
            else:
                record_listening(args.listening, args.output, choice=args.choice, notes=args.notes)
        except ImportError as exc:
            print(f'Listening dependencies could not be imported. Install ".[analysis]": {exc}',
                  file=sys.stderr)
            return 1
        except (OSError, ValueError) as exc:
            print(f"Listening command failed: {exc}", file=sys.stderr)
            return 1
        print(args.output.absolute())
        return 0
    raise AssertionError(f"Unexpected command: {args.command}")
