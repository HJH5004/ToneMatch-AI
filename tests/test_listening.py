"""Check listening exports and verify that run artifacts stay read-only."""
from __future__ import annotations

from contextlib import redirect_stdout
from hashlib import sha256
import importlib.util
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tonematch.cli import main


@unittest.skipUnless(
    all(importlib.util.find_spec(name) for name in ("numpy", "soundfile")),
    "Install the analysis or VST extra.",
)
class ListeningTests(unittest.TestCase):
    def setUp(self) -> None:
        import numpy as np
        from tonematch.audio.io import write_wav
        from tonematch.audio.model import AudioBuffer

        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.run = self.root / "run"
        self.run.mkdir()
        self.reference = self.root / "reference.wav"
        self.baseline = self.run / "baseline.wav"
        self.best = self.run / "best_tone.wav"
        stereo = np.repeat(np.array([[0.2, -0.8, 2.5, -1.0]], dtype=np.float32), 2, axis=0)
        write_wav(self.reference, AudioBuffer(stereo[:1] * 0.25, 44100))
        write_wav(self.baseline, AudioBuffer(stereo * 0.5, 48000))
        write_wav(self.best, AudioBuffer(stereo * 0.8, 48000))
        (self.run / "run.json").write_text(json.dumps({
            "schema_version": 1, "status": "completed", "best_trial": 1,
            "reference": {"sha256": sha256(self.reference.read_bytes()).hexdigest()},
        }), encoding="utf-8")

    def test_cli_exports_level_matched_copies_and_preserves_source_geometry(self) -> None:
        import numpy as np
        from tonematch.audio.io import read_wav

        original = {path: path.read_bytes() for path in (self.reference, self.baseline, self.best)}
        output = self.root / "listening"
        with redirect_stdout(StringIO()):
            self.assertEqual(main([
                "prepare-listening", "--reference", str(self.reference), "--run", str(self.run),
                "--output", str(output), "--seed", "42",
            ]), 0)
        manifest = json.loads((output / "listening.json").read_text(encoding="utf-8"))
        self.assertEqual(set(manifest["files"]), {"reference.wav", "A.wav", "B.wav"})
        self.assertEqual(
            {manifest["files"][label]["source"] for label in ("A.wav", "B.wav")},
            {"baseline", "best"},
        )
        for label, item in manifest["files"].items():
            rendered = read_wav(output / label)
            self.assertEqual(rendered.frames, 4)
            self.assertEqual(rendered.sample_rate, 44100 if label == "reference.wav" else 48000)
            self.assertEqual(rendered.channels, 1 if label == "reference.wav" else 2)
            level = 10 * np.log10(np.mean(np.square(rendered.samples, dtype=np.float64)))
            self.assertAlmostEqual(level, manifest["target_rms_dbfs"], places=5)
            self.assertLessEqual(float(np.max(np.abs(rendered.samples))), 10 ** (-1 / 20) + 1e-7)
            self.assertLessEqual(item["gain_db"], 0)
        self.assertEqual(original, {path: path.read_bytes() for path in original})

    def test_wrong_reference_and_existing_output_are_rejected(self) -> None:
        from tonematch.pipeline.listening import prepare_listening

        output = self.root / "listening"
        with self.assertRaisesRegex(ValueError, "differs"):
            prepare_listening(self.best, self.run, output)
        self.assertFalse(output.exists())
        first = prepare_listening(self.reference, self.run, output, seed=7)
        second = prepare_listening(self.reference, self.run, self.root / "repeat", seed=7)
        self.assertEqual(first, second)
        with self.assertRaises(FileExistsError):
            prepare_listening(self.reference, self.run, output)

    def test_record_cli_preserves_choice_and_links_listening_artifacts(self) -> None:
        from tonematch.pipeline.listening import prepare_listening, record_listening

        listening = self.root / "listening"
        manifest = prepare_listening(self.reference, self.run, listening, seed=7)
        output = self.root / "judgment.json"
        with redirect_stdout(StringIO()):
            self.assertEqual(main([
                "record-listening", "--listening", str(listening), "--choice", "B",
                "--notes", "테스트 메모", "--output", str(output),
            ]), 0)
        saved = json.loads(output.read_text(encoding="utf-8"))
        self.assertEqual(saved["choice"], "B")
        self.assertEqual(saved["selected_source"], manifest["files"]["B.wav"]["source"])
        self.assertEqual(saved["notes"], "테스트 메모")
        self.assertEqual(saved["best_trial"], 1)
        self.assertEqual(saved["manifest_sha256"], sha256((listening / "listening.json").read_bytes()).hexdigest())
        self.assertEqual(saved["audio_sha256"]["B.wav"], sha256((listening / "B.wav").read_bytes()).hexdigest())
        with self.assertRaises(FileExistsError):
            record_listening(listening, output, choice="A")
        tie = record_listening(listening, self.root / "tie.json", choice="indistinguishable")
        self.assertIsNone(tie["selected_source"])

        (listening / "A.wav").unlink()
        missing = self.root / "missing.json"
        with self.assertRaises(FileNotFoundError):
            record_listening(listening, missing, choice="B")
        self.assertFalse(missing.exists())
