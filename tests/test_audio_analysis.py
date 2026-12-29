"""Phase 1 checks using generated measurement signals only."""
from __future__ import annotations

from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
import io
import json
import math
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from tonematch.cli import main
from tonematch.fixtures import make_fixtures

try:
    import librosa
    import numpy as np
    from scipy.signal import butter, sosfilt
    import soundfile as sf
except ModuleNotFoundError as exc:
    if exc.name not in {"librosa", "numpy", "scipy", "soundfile"}:
        raise
    raise unittest.SkipTest("Install the analysis extra to run Phase 1 tests.") from exc

from tonematch.analysis.features import AnalysisConfig, Summary, extract_features
from tonematch.audio.io import read_wav, write_wav
from tonematch.audio.model import AudioBuffer
from tonematch.audio.preprocess import resample
from tonematch.similarity.loss import compare_features


class AnalysisTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        temp = TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name)
        cls.raw, cls.target, cls.quiet, cls.silence, _ = make_fixtures(cls.root / "fixtures")
        cls.audio = read_wav(cls.raw)
        cls.reference = extract_features(cls.audio)

    def test_identical_wav_and_gain_only(self) -> None:
        exact = compare_features(self.reference, extract_features(read_wav(self.raw)))
        self.assertEqual(exact.loss, 0.0)
        gain = AudioBuffer(self.audio.samples * 0.25, self.audio.sample_rate)
        scaled = compare_features(self.reference, extract_features(gain))
        self.assertEqual(scaled.tone_loss, 0.0)
        self.assertAlmostEqual(scaled.level_delta_db, 20 * math.log10(0.25), places=12)

        quantized = compare_features(self.reference, extract_features(read_wav(self.quiet)))
        # Independent PCM16 rounding is allowed 0.1 dB on the 10 dB spectral scale.
        self.assertLess(quantized.components["log_mel"], 0.01)
        self.assertAlmostEqual(quantized.level_delta_db, 20 * math.log10(0.25), delta=0.01)

    def test_filter_and_saturation_independently_change_tone(self) -> None:
        rate = self.audio.sample_rate
        lowpass = butter(2, 1000, fs=rate, output="sos")
        filtered = AudioBuffer(sosfilt(lowpass, self.audio.samples), rate)
        saturated = AudioBuffer(0.65 * np.tanh(6 * self.audio.samples), rate)
        filter_loss = compare_features(self.reference, extract_features(filtered))
        saturation_loss = compare_features(self.reference, extract_features(saturated))
        # 1 dB RMS in log-mel summaries and 0.6 dB RMS in dynamics on their declared scales.
        self.assertGreater(filter_loss.components["log_mel"], 0.1)
        self.assertGreater(saturation_loss.components["dynamics"], 0.1)
        self.assertGreater(saturation_loss.tone_loss, 0)

    def test_stereo_round_trip_resampling_and_different_lengths(self) -> None:
        left = self.audio.samples[0, :24001]
        stereo = AudioBuffer(np.stack((left, -left)), 48000)
        path = self.root / "stereo.wav"
        write_wav(path, stereo)
        loaded = read_wav(path)
        self.assertEqual(loaded.sample_rate, 48000)
        self.assertEqual(loaded.samples.dtype, np.float32)
        self.assertTrue(loaded.samples.flags.c_contiguous)
        np.testing.assert_array_equal(loaded.samples, stereo.samples)
        with self.assertRaises(FileExistsError):
            write_wav(path, self.audio)
        np.testing.assert_array_equal(read_wav(path).samples, stereo.samples)

        converted = resample(loaded, 44100)
        self.assertEqual(converted.samples.shape, (2, math.ceil(len(left) * 44100 / 48000)))
        self.assertEqual(converted.samples.dtype, np.float32)
        np.testing.assert_array_equal(converted.samples[0], -converted.samples[1])
        features = extract_features(loaded)
        mono = extract_features(AudioBuffer(left[None, :], 48000))
        # Mean channel power and RMS agree to double-precision rounding.
        self.assertAlmostEqual(compare_features(mono, features).tone_loss, 0.0, places=10)
        self.assertNotEqual(self.reference.active_windows, features.active_windows)
        self.assertTrue(math.isfinite(compare_features(self.reference, features).loss))

    def test_minimum_length_and_relative_silence_gate(self) -> None:
        config = replace(AnalysisConfig(), hop_length=2048)
        one = np.full((1, config.n_fft), 0.25, dtype=np.float32)
        with self.assertRaisesRegex(ValueError, "too short"):
            extract_features(AudioBuffer(one[:, :-1], 44100), config)
        self.assertEqual(extract_features(AudioBuffer(one, 44100), config).active_windows, 1)
        samples = np.concatenate((one, one / 10000, np.zeros_like(one)), axis=1)
        result = extract_features(AudioBuffer(samples, 44100), config)
        self.assertEqual(result.total_windows, 3)
        self.assertEqual(result.active_windows, 1)

    def test_invalid_wav(self) -> None:
        with self.assertRaisesRegex(ValueError, "silent"):
            read_wav(self.silence)
        self._assert_invalid_wav("empty", np.empty((0, 1)), "empty")
        self._assert_invalid_wav("channels", np.ones((2048, 3)), "mono or stereo")
        for name, value in (("nan", np.nan), ("inf", np.inf)):
            self._assert_invalid_wav(name, np.full(2048, value), "NaN or infinity")
        corrupt = self.root / "corrupt.wav"
        corrupt.write_bytes(b"corrupt file")
        with self.assertRaisesRegex(ValueError, "Expected a WAV"):
            read_wav(corrupt)
        truncated = self.root / "truncated.wav"
        truncated.write_bytes(self.raw.read_bytes()[:-100])
        with self.assertRaisesRegex(ValueError, "truncated"):
            read_wav(truncated)

    def _assert_invalid_wav(self, name: str, samples: np.ndarray, message: str) -> None:
        path = self.root / f"{name}.wav"
        sf.write(path, samples, 44100, subtype="FLOAT")
        with self.assertRaisesRegex(ValueError, message):
            read_wav(path)

    def test_candidate_overload_penalty_is_separate_from_tone(self) -> None:
        clipped_risk = extract_features(AudioBuffer(self.audio.samples * 4, 44100))
        result = compare_features(self.reference, clipped_risk)
        self.assertEqual(result.tone_loss, 0.0)
        self.assertEqual(result.loss, clipped_risk.near_full_scale_fraction)
        self.assertGreater(result.near_full_scale_penalty, 0)
        self.assertEqual(compare_features(clipped_risk, clipped_risk).loss, 0.0)

    def test_incompatible_features_are_rejected(self) -> None:
        mismatched = replace(self.reference, config=AnalysisConfig(n_mfcc=12))
        with self.assertRaisesRegex(ValueError, "same analysis configuration"):
            compare_features(self.reference, mismatched)
        malformed = replace(self.reference, mfcc=Summary((0.0,), (0.0,)))
        with self.assertRaisesRegex(ValueError, "dimensions"):
            compare_features(self.reference, malformed)

    def test_cli_reports_strict_json_and_preserves_existing_output(self) -> None:
        analyze = self.root / "reports" / "analysis.json"
        compare = self.root / "reports" / "comparison.json"
        invalid = self.root / "reports" / "invalid.json"
        analyze_args = ["analyze", "--audio", str(self.raw), "--output", str(analyze)]
        compare_args = [
            "compare", "--reference", str(self.raw), "--candidate", str(self.target),
            "--output", str(compare),
        ]
        errors = io.StringIO()
        with redirect_stdout(io.StringIO()), redirect_stderr(errors):
            self.assertEqual(main(analyze_args), 0, errors.getvalue())
            self.assertEqual(main(compare_args), 0, errors.getvalue())
            original = analyze.read_bytes()
            self.assertEqual(main(analyze_args), 1)
            self.assertEqual(
                main(["analyze", "--audio", str(self.silence), "--output", str(invalid)]), 1
            )
        self.assertEqual(analyze.read_bytes(), original)
        self.assertFalse(invalid.exists())
        self.assertIn("silent", errors.getvalue())

        def reject_constant(token: str) -> None:
            self.fail(f"Nonfinite JSON number: {token}")

        report = json.loads(original, parse_constant=reject_constant)
        self.assertEqual(report["inputs"]["audio"]["features"]["config"]["n_fft"], 2048)
        result = json.loads(compare.read_bytes(), parse_constant=reject_constant)
        self.assertGreater(result["comparison"]["loss"], 0)
