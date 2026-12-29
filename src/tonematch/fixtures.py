"""Deterministic, non-musical test signals for DSP tests (no external audio)."""
from __future__ import annotations

import json
import math
from pathlib import Path
import random
import struct
import wave

SAMPLE_RATE = 44100
DURATION_SECONDS = 2
SEED = 42
OUTPUT_NAMES = ("raw.wav", "target.wav", "quiet.wav", "silence.wav", "manifest.json")


def _write_pcm16(path: Path, values: list[float]) -> None:
    samples = bytearray()
    for value in values:
        integer = round(max(-1.0, min(1.0, value)) * 32767)
        samples.extend(struct.pack("<h", integer))
    with path.open("xb") as stream:
        with wave.open(stream, "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(SAMPLE_RATE)
            handle.writeframes(samples)


def make_fixtures(destination: Path) -> list[Path]:
    """Write new deterministic fixtures without overwriting existing files."""
    destination.mkdir(parents=True, exist_ok=True)
    paths = [destination / name for name in OUTPUT_NAMES]
    existing = [path for path in paths if path.exists() or path.is_symlink()]
    if existing:
        raise FileExistsError(f"Fixture output already exists: {existing[0]}")
    generator = random.Random(SEED)
    count = SAMPLE_RATE * DURATION_SECONDS
    raw: list[float] = []
    target: list[float] = []
    filtered = 0.0
    for i in range(count):
        t = i / SAMPLE_RATE
        # Broadband sweep and seeded noise, not a musical phrase.
        envelope = min(1.0, t / 0.05, (DURATION_SECONDS - t) / 0.05)
        phase = 2.0 * math.pi * (120.0 * t + 750.0 * t * t)
        sample = envelope * (0.38 * math.sin(phase) + 0.13 * generator.uniform(-1.0, 1.0))
        raw.append(sample)
        filtered += 0.065 * (sample - filtered)
        target.append(0.65 * math.tanh(3.0 * filtered))
    _write_pcm16(paths[0], raw)
    _write_pcm16(paths[1], target)
    _write_pcm16(paths[2], [sample * 0.25 for sample in raw])
    _write_pcm16(paths[3], [0.0] * count)
    with paths[4].open("x", encoding="utf-8") as manifest:
        manifest.write(json.dumps(
            {
                "sample_rate": SAMPLE_RATE,
                "frames": count,
                "channels": 1,
                "seed": SEED,
                "source": "deterministic synthetic measurement signal; not music",
                "target": {"one_pole_coefficient": 0.065, "tanh_drive": 3.0, "output_gain": 0.65},
                "quiet_gain": 0.25,
            },
            indent=2,
        ) + "\n")
    return paths
