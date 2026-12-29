"""Inspect the development environment without importing native audio libraries."""
from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version
import platform
import sys
from typing import Any

from . import __version__

PACKAGES = ("numpy", "scipy", "librosa", "soundfile", "pedalboard", "optuna", "pytest")


def environment_report() -> dict[str, Any]:
    """Return detected package versions; missing packages are represented as null."""
    dependencies: dict[str, str | None] = {}
    for package in PACKAGES:
        try:
            dependencies[package] = version(package)
        except PackageNotFoundError:
            dependencies[package] = None
    return {
        "tonematch": __version__,
        "python": platform.python_version(),
        "python_supported": (3, 11) <= sys.version_info[:2] < (3, 13),
        "python_executable": sys.executable,
        "os": platform.system(),
        "architecture": platform.machine(),
        "dependencies": dependencies,
        "note": "Installed version does not establish successful import or VST compatibility.",
    }
