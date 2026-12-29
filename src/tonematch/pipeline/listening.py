"""Prepare blind listening files and preserve listener judgments."""
from __future__ import annotations

from datetime import datetime, timezone
from hashlib import file_digest, sha256
import json
from math import log10, sqrt
from pathlib import Path
from random import Random
from shutil import copyfile
from tempfile import TemporaryDirectory

import numpy as np

from ..audio.io import read_wav, write_wav
from ..audio.model import AudioBuffer

HEADROOM_DBFS = -1.0
PEAK_LIMIT = 10 ** (HEADROOM_DBFS / 20)
LISTENING_CHOICES = ("A", "B", "indistinguishable")


def prepare_listening(reference: Path, run: Path, output: Path, *, seed: int = 42) -> dict:
    """Write a reference and two blind comparison files to a new directory."""
    if type(seed) is not int or not 0 <= seed < 2**32:
        raise ValueError("Listening seed must be an unsigned 32-bit integer.")
    run_report = json.loads((run / "run.json").read_text(encoding="utf-8"))
    if (
        not isinstance(run_report, dict)
        or run_report.get("schema_version") != 1
        or run_report.get("status") not in {"completed", "completed_with_failures", "cancelled"}
        or run_report.get("best_trial") is None
        or not isinstance(run_report.get("reference"), dict)
        or not isinstance(run_report["reference"].get("sha256"), str)
    ):
        raise ValueError("Expected a ToneMatch run with a baseline, best result and reference hash.")

    with TemporaryDirectory(prefix="tonematch-listening-") as temporary:
        reference_copy = Path(temporary) / "reference.wav"
        copyfile(reference, reference_copy)
        with reference_copy.open("rb") as stream:
            reference_hash = file_digest(stream, "sha256").hexdigest()
        if reference_hash != run_report["reference"]["sha256"]:
            raise ValueError("The reference WAV differs from the reference used in this run.")
        tracks = {
            "reference": read_wav(reference_copy),
            "baseline": read_wav(run / "baseline.wav"),
            "best": read_wav(run / "best_tone.wav"),
        }

    if tracks["baseline"].samples.shape != tracks["best"].samples.shape or (
        tracks["baseline"].sample_rate != tracks["best"].sample_rate
    ):
        raise ValueError("The baseline and best WAVs must have the same length, channel count and rate.")
    # Float64 accumulation supports very quiet and over-scale float32 input safely.
    rms = {
        role: sqrt(float(np.mean(np.square(track.samples, dtype=np.float64))))
        for role, track in tracks.items()
    }
    peaks = {role: float(np.max(np.abs(track.samples))) for role, track in tracks.items()}
    target_rms = min(rms[role] * min(1.0, PEAK_LIMIT / peaks[role]) for role in tracks)

    candidates = ["baseline", "best"]
    Random(seed).shuffle(candidates)
    assignment = dict(zip(("reference", "A", "B"), ("reference", *candidates)))
    report = {
        "schema_version": 1, "run": str(run.resolve()), "reference_sha256": reference_hash,
        "seed": seed, "best_trial": run_report["best_trial"], "target_rms_dbfs": 20 * log10(target_rms),
        "peak_limit_dbfs": HEADROOM_DBFS, "files": {},
    }
    matched_tracks = {}
    for label, role in assignment.items():
        track = tracks[role]
        gain = target_rms / rms[role]
        # Multiply in float64 before writing float32, since a common target can be very small.
        samples = np.multiply(track.samples, gain, dtype=np.float64)
        matched = AudioBuffer(samples, track.sample_rate)
        if not np.any(matched.samples):
            raise ValueError(f"The level-matched {label} track underflowed to silence.")
        name = f"{label}.wav"
        matched_tracks[name] = matched
        report["files"][name] = {
            "source": role, "gain_db": 20 * log10(gain), "sample_rate": track.sample_rate,
            "channels": track.channels, "frames": track.frames,
        }
    output.mkdir(parents=True, exist_ok=False)
    for name, track in matched_tracks.items():
        write_wav(output / name, track)
    with (output / "listening.json").open("x", encoding="utf-8") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    return report


def record_listening(
    listening: Path, output: Path, *, choice: str, notes: str = "",
) -> dict:
    """Save a supplied judgment with the identities of the files reviewed."""
    if choice not in LISTENING_CHOICES:
        raise ValueError("Choose A, B or indistinguishable.")
    manifest_bytes = (listening / "listening.json").read_bytes()
    manifest = json.loads(manifest_bytes)
    files = manifest.get("files") if isinstance(manifest, dict) else None
    labels = {"reference.wav", "A.wav", "B.wav"}
    if (
        not isinstance(files, dict)
        or manifest.get("schema_version") != 1
        or files.keys() != labels
        or not all(isinstance(metadata, dict) for metadata in files.values())
        or files["reference.wav"].get("source") != "reference"
        or sorted(str(files[name].get("source")) for name in ("A.wav", "B.wav"))
        != ["baseline", "best"]
    ):
        raise ValueError("Expected a ToneMatch listening manifest with reference, A and B files.")

    hashes = {}
    for name in sorted(labels):
        with (listening / name).open("rb") as stream:
            hashes[name] = file_digest(stream, "sha256").hexdigest()
    report = {
        "schema_version": 1,
        "recorded_at": datetime.now(timezone.utc).isoformat(),
        "listening": str(listening.resolve()),
        "manifest_sha256": sha256(manifest_bytes).hexdigest(),
        "audio_sha256": hashes,
        "run": manifest.get("run"),
        "best_trial": manifest.get("best_trial"),
        "choice": choice,
        "selected_source": files[f"{choice}.wav"]["source"] if choice in {"A", "B"} else None,
        "notes": notes,
    }
    payload = json.dumps(report, indent=2, ensure_ascii=False, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("x", encoding="utf-8") as stream:
        stream.write(payload)
    return report
