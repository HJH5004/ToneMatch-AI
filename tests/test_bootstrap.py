"""Phase 0 smoke tests; standard-library only."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import tempfile
import unittest
import wave

from tonematch.cli import main
from tonematch.doctor import environment_report
from tonematch.fixtures import make_fixtures, OUTPUT_NAMES, SAMPLE_RATE, DURATION_SECONDS


class BootstrapTests(unittest.TestCase):
    def test_environment_report_shape(self) -> None:
        result = environment_report()
        self.assertIn("pedalboard", result["dependencies"])
        self.assertIn("python", result)
        self.assertIn("os", result)

    def test_doctor_json(self) -> None:
        stream = io.StringIO()
        with redirect_stdout(stream):
            result = main(["doctor", "--json"])
        report = json.loads(stream.getvalue())
        self.assertEqual(result, 0 if report["python_supported"] else 1)
        self.assertIn("dependencies", report)

    def test_fixtures_valid_and_deterministic(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            base = Path(temp)
            first = make_fixtures(base / "one")
            second = make_fixtures(base / "two")
            self.assertEqual(tuple(path.name for path in first), OUTPUT_NAMES)
            for a, b in zip(first, second):
                self.assertEqual(a.read_bytes(), b.read_bytes())
            for path in first[:4]:
                with wave.open(str(path), "rb") as handle:
                    self.assertEqual(handle.getnchannels(), 1)
                    self.assertEqual(handle.getsampwidth(), 2)
                    self.assertEqual(handle.getframerate(), SAMPLE_RATE)
                    self.assertEqual(handle.getnframes(), SAMPLE_RATE * DURATION_SECONDS)
            self.assertNotEqual(first[0].read_bytes(), first[1].read_bytes())
            with wave.open(str(first[3]), "rb") as silence:
                self.assertFalse(any(silence.readframes(silence.getnframes())))

    def test_fixtures_refuse_overwrite(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            dest = Path(temp)
            original = dest / "raw.wav"
            original.write_bytes(b"user content")
            with self.assertRaises(FileExistsError):
                make_fixtures(dest)
            self.assertEqual(original.read_bytes(), b"user content")

    def test_cli_fixture_errors_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "raw.wav"
            path.write_bytes(b"existing")
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                code = main(["make-fixtures", "--output", temp])
            self.assertEqual(code, 1)
            self.assertIn("already exists", stderr.getvalue())
            self.assertEqual(path.read_bytes(), b"existing")


if __name__ == "__main__":
    unittest.main()
