"""Opt-in validation against one user-authorized, installed VST3."""
from __future__ import annotations

import json
import os
from pathlib import Path
import unittest

try:
    import pytest
except ModuleNotFoundError as exc:
    if exc.name != "pytest":
        raise
    raise unittest.SkipTest("Install the dev extra to run opt-in VST tests.") from exc

from tonematch.fixtures import make_fixtures
from tonematch.vst.host import inspect_vst, render_vst


@pytest.mark.vst_integration
def test_installed_vst3_parameter_and_repeatability(tmp_path: Path) -> None:
    plugin_path = os.environ.get("TONEMATCH_TEST_VST3")
    if not plugin_path:
        pytest.skip("Set TONEMATCH_TEST_VST3 to opt in with a known local VST3.")

    import numpy as np

    from tonematch.audio.io import read_wav

    key = os.environ.get("TONEMATCH_TEST_VST_PARAMETER")
    raw_a = os.environ.get("TONEMATCH_TEST_VST_RAW_A")
    raw_b = os.environ.get("TONEMATCH_TEST_VST_RAW_B")
    assert key and raw_a is not None and raw_b is not None, (
        "Set TONEMATCH_TEST_VST_PARAMETER and TONEMATCH_TEST_VST_RAW_A/RAW_B."
    )
    settings = (float(raw_a), float(raw_b))
    assert all(0 <= raw <= 1 for raw in settings) and settings[0] != settings[1]
    native_preset = os.environ.get("TONEMATCH_TEST_VST_INITIAL_PRESET")
    options = {
        "plugin_name": os.environ.get("TONEMATCH_TEST_VST_NAME"),
        "initial_preset": Path(native_preset) if native_preset else None,
    }
    vst = Path(plugin_path)
    inspection = inspect_vst(vst, **options)
    parameter, = [item for item in inspection["parameters"] if item["key"] == key]
    assert parameter["display_type"] == "number"

    source, *_ = make_fixtures(tmp_path / "fixtures")
    channels = os.environ.get("TONEMATCH_TEST_VST_CHANNELS", "1")
    assert channels in {"1", "2"}, "Set TONEMATCH_TEST_VST_CHANNELS to 1 or 2."
    rendered = []
    for index, raw in enumerate((*settings, settings[0])):
        preset = tmp_path / f"preset-{index}.json"
        preset.write_text(json.dumps({"schema_version": 1, "raw_parameters": {key: raw}}))
        output = tmp_path / f"render-{index}.wav"
        report = render_vst(vst, source, preset, output, dual_mono=channels == "2", **options)
        assert report["plugin"]["identifier"] == inspection["plugin"]["identifier"]
        assert report["input"]["render_channels"] == int(channels)
        rendered.append(read_wav(output).samples)

    repeat_deviation = float(np.max(np.abs(rendered[0] - rendered[2])))
    parameter_difference = float(np.max(np.abs(rendered[0] - rendered[1])))
    tolerance = 1e-6  # Peak deviation relative to full scale (-120 dBFS).
    assert repeat_deviation <= tolerance, f"Repeat peak deviation {repeat_deviation:g}"
    assert parameter_difference > tolerance, f"Parameter peak difference {parameter_difference:g}"
