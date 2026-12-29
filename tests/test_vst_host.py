"""Phase 2 validation, process isolation and mocked offline rendering."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from hashlib import sha256
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import PropertyMock, patch

from tonematch.cli import main
from tonematch.fixtures import make_fixtures
from tonematch.vst.host import inspect_vst, render_vst, validate_vst_path
from tonematch.vst.model import PluginInfo, VstError, read_preset

HAS_AUDIO = all(importlib.util.find_spec(name) for name in ("numpy", "soundfile"))
HAS_VST = HAS_AUDIO and importlib.util.find_spec("pedalboard") is not None


class HostTests(unittest.TestCase):
    def setUp(self) -> None:
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.plugin = self.root / "테스트 Effect.VST3"
        self.plugin.mkdir()
        self.preset = self.root / "preset.json"
        self.preset.write_text('{"schema_version": 1, "raw_parameters": {"gain": 0.5}}')
        self.output = self.root / "results" / "render.wav"

    def test_plugin_path_and_preset_validation(self) -> None:
        self.assertEqual(validate_vst_path(self.plugin), self.plugin.resolve())
        file_vst = self.root / "effect.vst3"
        file_vst.touch()
        self.assertEqual(validate_vst_path(file_vst), file_vst.resolve())
        for path in (self.root / "missing.vst3", self.preset):
            with self.assertRaises(VstError) as error:
                validate_vst_path(path)
            self.assertEqual(error.exception.code, "invalid_vst_path")
        self.assertEqual(read_preset(self.preset), {"gain": 0.5})
        for invalid in (
            '{"schema_version": true, "raw_parameters": {}}',
            '{"schema_version": 1, "raw_parameters": {"gain": 0, "gain": 1}}',
            '{"schema_version": 1, "raw_parameters": {"gain": NaN}}',
            '{"schema_version": 1, "raw_parameters": {"gain": true}}',
            '{"schema_version": 1, "raw_parameters": {"gain": "0.4"}}',
            '{"schema_version": 1, "raw_parameters": {"gain": 1.1}}',
        ):
            with self.subTest(invalid=invalid):
                self.preset.write_text(invalid)
                with self.assertRaises(VstError) as error:
                    read_preset(self.preset)
                self.assertEqual(error.exception.code, "invalid_preset")

    @unittest.skipUnless(HAS_AUDIO, "Install the analysis or VST extra.")
    def test_cli_dry_run_validates_inputs_without_loading_plugin(self) -> None:
        source, *_ = make_fixtures(self.root / "fixtures")
        args = [
            "render", "--vst", str(self.plugin), "--input", str(source),
            "--preset", str(self.preset), "--output", str(self.output), "--dry-run", "--dual-mono",
        ]
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            self.assertEqual(main(args), 0, stderr.getvalue())
        report = json.loads(stdout.getvalue())
        self.assertTrue(report["dry_run"])
        self.assertEqual(report["input"]["sample_rate"], 44100)
        self.assertEqual(report["input"]["channels"], 1)
        self.assertEqual(report["input"]["render_channels"], 2)
        self.assertFalse(self.output.parent.exists())

        args[args.index("--input") + 1] = str(self.root / "missing.wav")
        with redirect_stderr(stderr):
            self.assertEqual(main(args), 1)
        self.assertEqual(json.loads(stderr.getvalue())["error"]["code"], "invalid_audio")

    @unittest.skipUnless(HAS_VST, "Install the VST extra.")
    def test_unloadable_file_returns_worker_load_error(self) -> None:
        missing_binary = self.root / "not-an-effect.vst3"
        missing_binary.write_bytes(b"test placeholder")
        with self.assertRaises(VstError) as error:
            inspect_vst(missing_binary)
        self.assertEqual(error.exception.code, "load_failed")

    def test_timeout_and_crash_reap_worker_and_leave_no_output(self) -> None:
        run = subprocess.run
        for script, timeout, code in (
            ("import time; time.sleep(30)", 0.5, "worker_timeout"),
            ("import os; os._exit(42)", 15, "worker_crash"),
            ("pass", 15, "worker_protocol"),
        ):
            with self.subTest(code=code):
                directories = []

                def launch_test_worker(command, **options):
                    directories.append(options["cwd"])
                    return run([sys.executable, "-c", script], **options)

                with patch("tonematch.vst.host.subprocess.run", side_effect=launch_test_worker):
                    with self.assertRaises(VstError) as error:
                        render_vst(self.plugin, self.preset, self.preset, self.output, timeout=timeout)
                self.assertEqual(error.exception.code, code)
                self.assertFalse(self.output.parent.exists())
                self.assertFalse(directories[0].exists())

    def test_output_collisions_are_rejected_before_starting_worker(self) -> None:
        self.output.parent.mkdir()
        self.output.write_bytes(b"existing")
        for output, code in (
            (self.output, "output_exists"), (self.plugin / "inside.wav", "invalid_output_path"),
        ):
            with self.subTest(code=code):
                with self.assertRaises(VstError) as error:
                    render_vst(self.plugin, self.preset, self.preset, output)
                self.assertEqual(error.exception.code, code)
        self.assertEqual(self.output.read_bytes(), b"existing")

    def test_match_preset_restores_options_and_rejects_mismatching_state(self) -> None:
        native = self.root / "amp.vstpreset"
        native.write_bytes(b"native state")
        context = {
            "plugin": {"identifier": "effect-1", "version": "2", "pedalboard_version": "test"},
            "baseline_sha256": "1" * 64,
            "initial_preset": {"path": str(native), "sha256": sha256(b"native state").hexdigest()},
            "plugin_name": "Amp", "dual_mono": True,
        }
        self.preset.write_text(json.dumps({
            "schema_version": 2, "raw_parameters": {"gain": 0.5},
            "applied_parameters": {"gain": {"raw": 0.5, "display": "50%"}},
            "render_context": context,
        }))

        def fake_worker(request, workdir, timeout):
            self.assertTrue(request["dual_mono"])
            self.assertEqual(request["plugin_name"], "Amp")
            snapshot = Path(request["initial_preset"])
            self.assertNotEqual(snapshot, native)
            self.assertEqual(snapshot.read_bytes(), b"native state")
            (workdir / "render.wav").write_bytes(b"worker staging")
            return {"plugin": context["plugin"], "baseline_sha256": "0" * 64}

        with patch("tonematch.vst.host._run_worker", side_effect=fake_worker) as run:
            with self.assertRaises(VstError) as error:
                render_vst(self.plugin, self.preset, self.preset, self.output)
            self.assertEqual(error.exception.code, "preset_context_mismatch")
            self.assertFalse(self.output.exists())
            native.write_bytes(b"changed preset bytes")
            with self.assertRaises(VstError) as error:
                render_vst(self.plugin, self.preset, self.preset, self.output)
            self.assertEqual(error.exception.code, "preset_context_mismatch")
            self.assertEqual(run.call_count, 1)


class GainParameter:
    type = float
    name = "Gain"
    units = "dB"
    range = (-12.0, 12.0, None)
    valid_values = []

    def __init__(self) -> None:
        self.raw_value = 0.5

    @property
    def string_value(self) -> str:
        return f"{24 * self.raw_value - 12:g} dB"


class StatefulEffect:
    is_effect = True
    is_instrument = False
    reported_latency_samples = 17

    def __init__(self) -> None:
        self.parameters = {"gain": GainParameter()}
        self.history = 0

    @property
    def raw_state(self) -> bytes:
        return str(self.parameters["gain"].raw_value).encode()

    @raw_state.setter
    def raw_state(self, state: bytes) -> None:
        self.parameters["gain"].raw_value = float(state)

    def reset(self) -> None:
        self.history = 0

    def process(self, samples, sample_rate, *, buffer_size, reset):
        if reset:
            raise AssertionError("DSP must be reset before restoring settings.")
        result = samples * self.parameters["gain"].raw_value + self.history
        self.history = 1
        return result


@unittest.skipUnless(HAS_VST, "Install the VST extra.")
class AdapterTests(unittest.TestCase):
    def setUp(self) -> None:
        import numpy as np

        from tonematch.audio.model import AudioBuffer
        from tonematch.vst.pedalboard_host import PedalboardHost

        self.np = np
        self.effect = StatefulEffect()
        self.info = PluginInfo("fake.vst3", "mock-gain", "Mock Gain", "1", "Test", "mock")
        self.host = PedalboardHost(self.effect, self.info)
        self.input = AudioBuffer(np.array([[0.2, -0.4, 0.8], [0.3, 0.2, -0.1]]), 48000)

    def test_inspection_identifies_raw_and_display_values(self) -> None:
        report = self.host.inspect()
        self.assertEqual(report["plugin"]["identifier"], "mock-gain")
        parameter, = report["parameters"]
        self.assertEqual(parameter["raw_range"], (0.0, 1.0))
        self.assertEqual(parameter["display_range"], (-12.0, 12.0, None))
        self.assertEqual(parameter["value"], {"raw": 0.5, "display": "0 dB"})

    def test_order_independence_and_level_preserving_processing(self) -> None:
        original = self.input.samples.copy()
        a, report = self.host.render(self.input, {"gain": 0.25})
        b, _ = self.host.render(self.input, {"gain": 0.75})
        repeat, _ = self.host.render(self.input, {"gain": 0.25})
        baseline, _ = self.host.render(self.input, {})
        self.np.testing.assert_array_equal(a.samples, original * 0.25)
        self.np.testing.assert_array_equal(b.samples, original * 0.75)
        self.np.testing.assert_array_equal(repeat.samples, a.samples)
        self.np.testing.assert_array_equal(baseline.samples, original * 0.5)
        self.np.testing.assert_array_equal(self.input.samples, original)
        self.assertEqual(a.sample_rate, 48000)
        self.assertEqual(report["reported_latency_samples"], 17)

    def test_invalid_outputs_are_rejected(self) -> None:
        for bad in (
            self.input.samples[:, :0], self.input.samples[:1, :],
            self.np.zeros_like(self.input.samples),
            self.np.full_like(self.input.samples, self.np.nan),
            self.np.full_like(self.input.samples, self.np.inf),
            self.np.ones_like(self.input.samples, dtype=self.np.complex64),
        ):
            with patch.object(self.effect, "process", return_value=bad):
                with self.assertRaises(VstError) as error:
                    self.host.render(self.input, {})
                self.assertEqual(error.exception.code, "invalid_output")

    def test_rejected_or_quantized_controls_fail_before_rendering(self) -> None:
        with patch.object(self.effect, "process") as process:
            with self.assertRaises(VstError) as error:
                self.host.render(self.input, {"missing": 0.5})
            self.assertEqual(error.exception.code, "invalid_preset")
            # A fake native setter accepts a value but returns a quantized value.
            with patch.object(GainParameter, "raw_value", PropertyMock(return_value=0.5), create=True):
                with self.assertRaises(VstError) as error:
                    self.host.render(self.input, {"gain": 0.25})
            self.assertEqual(error.exception.code, "parameter_failed")
            process.assert_not_called()

    def test_worker_renders_float_wav_and_reuses_native_rate(self) -> None:
        from tonematch.audio.io import read_wav, write_wav

        mock_worker = """
import runpy
from pathlib import Path
import sys
from unittest.mock import patch
from tonematch.vst.pedalboard_host import PedalboardHost
from tonematch.vst.worker import main

tests = runpy.run_path(sys.argv[1])
effect = tests["StatefulEffect"]()
info = tests["PluginInfo"]("fake.vst3", "mock-gain", "Mock Gain", "1", "Test", "mock")
with patch.object(PedalboardHost, "load", return_value=PedalboardHost(effect, info)):
    raise SystemExit(main(Path(sys.argv[2])))
"""
        run = subprocess.run

        def launch_mock_worker(command, **options):
            return run([sys.executable, "-c", mock_worker, str(Path(__file__).resolve()), command[-1]],
                       **options)

        with TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input.wav"
            plugin = root / "fake.vst3"
            plugin.mkdir()
            preset = root / "preset.json"
            preset.write_text('{"schema_version": 1, "raw_parameters": {"gain": 0.75}}')
            output = root / "output.wav"
            write_wav(source, self.input)
            args = ["render", "--vst", str(plugin), "--input", str(source), "--preset", str(preset),
                    "--output", str(output)]
            stdout, stderr = io.StringIO(), io.StringIO()
            with (
                patch("tonematch.vst.host.subprocess.run", side_effect=launch_mock_worker),
                redirect_stdout(stdout), redirect_stderr(stderr),
            ):
                self.assertEqual(main(args), 0, stderr.getvalue())
            report = json.loads(stdout.getvalue())
            rendered = read_wav(output)
            self.np.testing.assert_array_equal(rendered.samples, self.input.samples * 0.75)
            self.assertEqual(rendered.sample_rate, 48000)
            self.assertEqual(report["applied_parameters"]["gain"]["display"], "6 dB")
