"""Seeded matching, artifact integrity and partial-run behavior."""
from __future__ import annotations

from contextlib import redirect_stdout
import csv
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from tonematch.cli import main
from tonematch.vst.model import VstError, read_preset


@unittest.skipUnless(
    all(importlib.util.find_spec(name) for name in ("librosa", "numpy", "optuna", "scipy", "soundfile")),
    "Install the analysis and optimizer extras.",
)
class MatchTests(unittest.TestCase):
    def setUp(self) -> None:
        import numpy as np

        from tonematch.audio.io import write_wav
        from tonematch.audio.model import AudioBuffer

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.source = self.base / "input.wav"
        self.reference = self.base / "reference.wav"
        self.search = self.base / "search.json"
        self.vst = self.base / "mock.vst3"
        self.vst.mkdir()
        self.plugin = {"identifier": "mock", "name": "Effect", "version": "1", "pedalboard_version": "test"}
        self.baseline_hash = "a" * 64
        self.initial = {"drive": 0.08, "color": 0.08, "mix": 0.08}
        self.keys = tuple(self.initial)
        self.signal = AudioBuffer(
            np.random.default_rng(20).uniform(-0.3, 0.3, size=(1, 9000)), 44100,
        )
        write_wav(self.source, self.signal)
        write_wav(self.reference, self._process(self.signal, {name: 0.6 for name in self.keys}))
        self.manifest = {
            "schema_version": 1,
            "baseline_raw_parameters": self.initial,
            "parameters": [
                {"name": name, "type": "float", "low": 0.1, "high": 0.9} for name in self.keys
            ],
        }
        self.search.write_text(json.dumps(self.manifest))
        inspection = {"plugin": self.plugin, "parameters": [
            {"key": name, "display_type": "number"} for name in self.keys
        ]}
        self.inspection = self.enterContext(
            patch("tonematch.pipeline.match.inspect_vst", return_value=inspection)
        )

    def _process(self, audio, params):
        import numpy as np

        from tonematch.audio.model import AudioBuffer

        raw = audio.samples
        delayed = np.roll(raw, 1, axis=1)
        shaped = np.tanh((1 + 8 * params["drive"]) * (raw + params["color"] * delayed)) * 0.4
        return AudioBuffer((1 - params["mix"]) * raw + params["mix"] * shaped, audio.sample_rate)

    def _renderer(self, vst, source, preset, output, **options):
        from tonematch.audio.io import read_wav, write_wav

        params = read_preset(preset)
        write_wav(output, self._process(read_wav(source), params))
        return {
            "plugin": self.plugin, "baseline_sha256": self.baseline_hash, "over_full_scale_fraction": 0,
            "input": {"path": str(source)}, "applied_parameters": params, "output": str(output),
        }

    def _run(self, name, renderer, *, trials=5):
        from tonematch.pipeline.match import match_tone

        destination = self.base / name
        with patch("tonematch.pipeline.match.render_vst", side_effect=renderer):
            report = match_tone(
                self.reference, self.source, self.vst, self.search, destination, trials=trials,
            )
        return destination, report

    @staticmethod
    def _rows(destination: Path) -> list[dict]:
        with (destination / "trials.csv").open(newline="", encoding="utf-8") as file:
            return list(csv.DictReader(file))

    def test_same_seed_and_best_preset_replay(self) -> None:
        import numpy as np

        from tonematch.audio.io import read_wav

        first, report = self._run("first", self._renderer)
        second, repeat = self._run("second", self._renderer)
        self.assertEqual(report["status"], "completed")
        self.assertEqual(report["trial_counts"], {"complete": 5, "failed": 0, "cancelled": 0})
        self.assertLess(report["best_loss"], report["baseline_loss"])
        self.assertEqual(report["best_loss"], repeat["best_loss"])
        self.assertEqual(
            [(row["raw_parameters"], row["loss"]) for row in self._rows(first)],
            [(row["raw_parameters"], row["loss"]) for row in self._rows(second)],
        )
        files = {path.name for path in first.iterdir()}
        self.assertEqual(files, {
            "analysis.json", "baseline.wav", "best_tone.wav", "best_preset.json", "run.json", "trials.csv",
        })
        replay = self._process(self.signal, read_preset(first / "best_preset.json"))
        np.testing.assert_array_equal(replay.samples, read_wav(first / "best_tone.wav").samples)
        preset = json.loads((first / "best_preset.json").read_text())
        self.assertEqual(preset["schema_version"], 2)
        self.assertEqual(preset["render_context"]["baseline_sha256"], self.baseline_hash)
        self.assertEqual(preset["render_context"]["plugin"]["identifier"], "mock")
        analysis = json.loads((first / "analysis.json").read_text())
        self.assertEqual(analysis["best"]["comparison"]["loss"], report["best_loss"])

    def test_cancel_preserves_baseline_and_trial_journal(self) -> None:
        def interrupt(vst, source, preset, output, **options):
            if read_preset(preset) != self.initial:
                raise KeyboardInterrupt
            return self._renderer(vst, source, preset, output, **options)

        destination, report = self._run("cancelled", interrupt)
        self.assertEqual(report["status"], "cancelled")
        self.assertTrue((destination / "baseline.wav").is_file())
        self.assertEqual([row["status"] for row in self._rows(destination)], ["complete", "cancelled"])
        self.assertEqual(json.loads((destination / "run.json").read_text())["status"], "cancelled")

    def test_failures_are_logged_and_all_failed_search_has_no_best(self) -> None:
        def fail_search(vst, source, preset, output, **options):
            if read_preset(preset) != self.initial:
                raise VstError("worker_timeout", "Mock worker timed out.")
            return self._renderer(vst, source, preset, output, **options)

        destination, report = self._run("failed", fail_search, trials=3)
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["error"]["code"], "all_search_trials_failed")
        self.assertFalse((destination / "best_tone.wav").exists())
        self.assertFalse((destination / "best_preset.json").exists())
        self.assertEqual([row["error_code"] for row in self._rows(destination)],
                         ["", "worker_timeout", "worker_timeout"])

    def test_invalid_render_is_skipped_and_next_trial_can_succeed(self) -> None:
        calls = 0

        def clipping(vst, source, preset, output, **options):
            nonlocal calls
            calls += 1
            result = self._renderer(vst, source, preset, output, **options)
            if calls == 2:
                result["over_full_scale_fraction"] = 0.01
            if calls == 3:
                result["baseline_sha256"] = "changed"
            return result

        destination, report = self._run("partial", clipping)
        self.assertEqual(report["status"], "completed_with_failures")
        self.assertEqual([row["error_code"] for row in self._rows(destination)][1:3],
                         ["clipping", "baseline_changed"])
        self.assertTrue((destination / "best_tone.wav").is_file())

    def test_config_maps_integer_and_choice_and_rejects_unknown_keys(self) -> None:
        from tonematch.optimizer.search import read_search

        self.manifest["parameters"][1] = {
            "name": "color", "type": "int", "low": 4, "high": 6, "raw_values": [0.2, 0.5, 0.8],
        }
        self.manifest["parameters"][2] = {"name": "mix", "type": "choice", "choices": [0.2, 0.8]}
        self.search.write_text(json.dumps(self.manifest))
        config = read_search(self.search)
        self.assertEqual(config.parameters[1].to_raw(5), 0.5)
        self.assertEqual(config.parameters[2].to_raw(0.8), 0.8)
        self.manifest["parameters"][2]["name"] = "unknown"
        self.search.write_text(json.dumps(self.manifest))
        destination, report = self._run("unknown", self._renderer)
        self.assertEqual(report["status"], "failed")
        self.assertIn("unknown", report["error"]["message"])
        self.assertEqual(self._rows(destination), [])

    def test_match_cli_passes_helix_baseline_and_channel_options(self) -> None:
        destination = self.base / "cli"
        preset = self.base / "initial.vstpreset"
        preset.write_bytes(b"mock native state")
        args = [
            "match", "--reference", str(self.reference), "--input", str(self.source),
            "--vst", str(self.vst), "--search", str(self.search), "--output", str(destination),
            "--initial-preset", str(preset), "--dual-mono", "--trials", "2",
        ]
        with redirect_stdout(io.StringIO()), patch(
            "tonematch.pipeline.match.render_vst", side_effect=self._renderer,
        ) as render:
            self.assertEqual(main(args), 0)
        self.assertTrue(render.call_args.kwargs["dual_mono"])
        self.assertEqual(render.call_args.kwargs["initial_preset"].suffix, ".vstpreset")
        report = json.loads((destination / "run.json").read_text())
        self.assertEqual(report["initial_preset"]["path"], str(preset))
        self.assertEqual(preset.read_bytes(), b"mock native state")

    def test_probe_distinguishes_inactive_level_and_tone_controls(self) -> None:
        import numpy as np

        from tonematch.audio.io import read_wav, write_wav
        from tonematch.audio.model import AudioBuffer
        from tonematch.pipeline.probe import probe_vst

        def model(vst, source, preset, output, **options):
            raw = read_preset(preset)
            audio = read_wav(source)
            shaped = audio.samples + raw["drive"] * np.roll(audio.samples, 2, axis=1)
            write_wav(output, AudioBuffer(shaped * (0.5 + 0.25 * raw["color"]), audio.sample_rate))
            return {
                "plugin": self.plugin, "baseline_sha256": "unchanged", "over_full_scale_fraction": 0,
                "input": {"path": str(source)}, "applied_parameters": raw, "initial_preset": None,
            }

        output = self.base / "probe.json"
        with (
            patch("tonematch.pipeline.probe.inspect_vst", return_value=self.inspection.return_value),
            patch("tonematch.pipeline.probe.render_vst", side_effect=model) as render,
        ):
            report = probe_vst(self.vst, self.source, self.search, output)
            self.assertEqual(render.call_count, 7)
            with self.assertRaises(FileExistsError):
                probe_vst(self.vst, self.source, self.search, output)
        self.assertEqual({item["key"]: item["effect"] for item in report["parameters"]}, {
            "drive": "tone_change", "color": "signal_change", "mix": "no_change",
        })
        self.assertEqual(len(json.loads(output.read_text())["parameters"]), 3)
