"""Read native-rate WAV and write float32 WAV without overwriting files."""
from __future__ import annotations

import os
from pathlib import Path
from typing import BinaryIO

import numpy as np
import soundfile as sf

from .model import AudioBuffer, validate_samples


def _check_container(source: BinaryIO, path: Path) -> None:
    header = source.read(12)
    if len(header) != 12 or header[8:12] != b"WAVE":
        raise ValueError(f"Expected a WAV file: {path}")
    marker = header[:4]
    if marker == b"RF64":
        ds64 = source.read(16)
        if len(ds64) != 16 or ds64[:4] != b"ds64":
            raise ValueError(f"Invalid RF64 size header: {path}")
        declared_size = int.from_bytes(ds64[8:16], "little")
    elif marker in {b"RIFF", b"RIFX"}:
        declared_size = int.from_bytes(header[4:8], "big" if marker == b"RIFX" else "little")
    else:
        raise ValueError(f"Expected RIFF, RIFX or RF64 WAV: {path}")
    # libsndfile can decode the samples available in a truncated WAV.
    if declared_size + 8 > os.fstat(source.fileno()).st_size:
        raise ValueError(f"WAV is truncated: {path}")
    source.seek(0)


def read_wav(path: Path) -> AudioBuffer:
    try:
        with path.open("rb") as stream:
            _check_container(stream, path)
            with sf.SoundFile(stream) as source:
                if source.channels not in (1, 2):
                    raise ValueError(f"Expected mono or stereo WAV: {path}")
                samples = source.read(dtype="float32", always_2d=True)
                if len(samples) != source.frames:
                    raise ValueError(f"WAV has incomplete sample data: {path}")
                audio = AudioBuffer(samples.T, source.samplerate)
    except sf.SoundFileError as exc:
        raise ValueError(f"Cannot read WAV {path}: {exc}") from exc
    if not np.any(audio.samples):
        raise ValueError(f"WAV is silent: {path}")
    return audio


def write_wav(path: Path, audio: AudioBuffer) -> None:
    validate_samples(audio.samples)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x+b") as output:
        try:
            sf.write(output, audio.samples.T, audio.sample_rate, format="WAV", subtype="FLOAT")
        except sf.SoundFileError as exc:
            raise ValueError(f"Cannot write WAV {path}: {exc}") from exc
