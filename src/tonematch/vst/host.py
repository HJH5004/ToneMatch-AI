"""Validate paths and supervise offline VST subprocesses."""
from __future__ import annotations

import json
from math import isfinite
import os
from pathlib import Path
from shutil import copyfileobj
import subprocess
import sys
from tempfile import TemporaryDirectory

from .model import VstError, read_preset

DEFAULT_TIMEOUT = 60.0


def validate_vst_path(path: Path) -> Path:
    if path.suffix.lower() != ".vst3" or path.drive.startswith("\\\\"):
        raise VstError("invalid_vst_path", f"Expected a local .vst3 file or bundle: {path}")
    try:
        resolved = path.resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise VstError("invalid_vst_path", f"Cannot resolve VST3 path {path}: {exc}") from exc
    if (
        resolved.drive.startswith("\\\\")
        or resolved.suffix.lower() != ".vst3"
        or not (resolved.is_file() or resolved.is_dir())
    ):
        raise VstError("invalid_vst_path", f"Expected a local .vst3 file or bundle: {path}")
    return resolved


def validate_initial_preset(path: Path) -> Path:
    if path.suffix.lower() != ".vstpreset" or not path.is_file():
        raise VstError("invalid_initial_preset", f"Expected an existing .vstpreset file: {path}")
    return path.absolute()


def _run_worker(request: dict, workdir: Path, timeout: float) -> dict:
    if not isfinite(timeout) or timeout <= 0:
        raise VstError("invalid_timeout", "Timeout must be a finite positive number of seconds.")
    (workdir / "request.json").write_text(json.dumps(request), encoding="utf-8")
    env = os.environ.copy()
    if "PYTHONPATH" in env:
        env["PYTHONPATH"] = os.pathsep.join(
            str(Path(part).absolute()) for part in env["PYTHONPATH"].split(os.pathsep)
        )
    with (workdir / "stderr.log").open("w+b") as stderr:
        try:
            completed = subprocess.run(
                [sys.executable, "-m", "tonematch.vst.worker", str(workdir)],
                cwd=workdir, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=stderr, timeout=timeout, check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except subprocess.TimeoutExpired as exc:
            raise VstError("worker_timeout", f"VST worker exceeded {timeout:g} seconds.") from exc
        except OSError as exc:
            raise VstError("worker_start_failed", str(exc)) from exc
        if completed.returncode:
            end = stderr.seek(0, os.SEEK_END)
            stderr.seek(max(0, end - 4096))
            detail = stderr.read().decode("utf-8", errors="replace").strip()
            message = f"VST worker exited with status {completed.returncode}."
            raise VstError("worker_crash", f"{message} {detail}".rstrip())
    try:
        response = json.loads((workdir / "response.json").read_text(encoding="utf-8"))
        if isinstance(response, dict) and isinstance(response.get("result"), dict):
            return response["result"]
        if isinstance(response, dict) and isinstance(response.get("error"), dict):
            error = response["error"]
            if isinstance(error.get("code"), str) and isinstance(error.get("message"), str):
                raise VstError(error["code"], error["message"])
    except (OSError, ValueError) as exc:
        raise VstError("worker_protocol", f"VST worker response was unreadable: {exc}") from exc
    raise VstError("worker_protocol", "VST worker returned an invalid response.")


def inspect_vst(
    vst: Path, *, plugin_name: str | None = None, timeout: float = DEFAULT_TIMEOUT,
    initial_preset: Path | None = None,
) -> dict:
    plugin = validate_vst_path(vst)
    preset = str(validate_initial_preset(initial_preset)) if initial_preset is not None else None
    with TemporaryDirectory(prefix="tonematch-vst-") as directory:
        return _run_worker(
            {"command": "inspect", "vst": str(plugin), "plugin_name": plugin_name,
             "initial_preset": preset},
            Path(directory), timeout,
        )


def render_vst(
    vst: Path,
    input_path: Path,
    preset: Path,
    output: Path,
    *,
    plugin_name: str | None = None,
    timeout: float = DEFAULT_TIMEOUT,
    dry_run: bool = False,
    initial_preset: Path | None = None,
    dual_mono: bool = False,
) -> dict:
    plugin = validate_vst_path(vst)
    native_preset = str(validate_initial_preset(initial_preset)) if initial_preset is not None else None
    if output.suffix.lower() != ".wav" or output.resolve().is_relative_to(plugin):
        raise VstError("invalid_output_path", "Choose a WAV output path outside the VST3 bundle.")
    if output.exists() or output.is_symlink():
        raise VstError("output_exists", f"Output already exists: {output}")
    request = {
        "command": "dry-run" if dry_run else "render",
        "vst": str(plugin), "plugin_name": plugin_name, "input": str(input_path.absolute()),
        "raw_parameters": read_preset(preset), "initial_preset": native_preset,
        "dual_mono": dual_mono,
    }
    with TemporaryDirectory(prefix="tonematch-vst-") as directory:
        workdir = Path(directory)
        result = _run_worker(request, workdir, timeout)
        if not dry_run:
            staged = workdir / "render.wav"
            if not staged.is_file() or staged.stat().st_size == 0:
                raise VstError("worker_protocol", "VST worker produced no output WAV.")
            output.parent.mkdir(parents=True, exist_ok=True)
            with staged.open("rb") as source:
                try:
                    destination = output.open("xb")
                except FileExistsError as exc:
                    raise VstError("output_exists", f"Output already exists: {output}") from exc
                try:
                    with destination:
                        copyfileobj(source, destination)
                except BaseException:
                    output.unlink(missing_ok=True)
                    raise
        return {**result, "output": str(output.absolute())}
