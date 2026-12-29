"""Frame-based timbre features and native-rate level measurements."""
from __future__ import annotations

from dataclasses import dataclass
from math import isfinite

import librosa
import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from numpy.typing import NDArray
from scipy.fft import rfft, rfftfreq

from ..audio.model import AudioBuffer, validate_samples
from ..audio.preprocess import resample

FULL_SCALE_THRESHOLD = 1.0 - 1.0 / 32768.0
FFT_BATCH_FRAMES = 256


@dataclass(frozen=True)
class AnalysisConfig:
    sample_rate: int = 44100
    n_fft: int = 2048
    hop_length: int = 512
    n_mels: int = 40
    n_mfcc: int = 13
    silence_threshold_db: float = -60.0
    epsilon: float = 1e-12
    rolloff_fraction: float = 0.85

    def __post_init__(self) -> None:
        sizes = (self.sample_rate, self.n_fft, self.hop_length, self.n_mels, self.n_mfcc)
        if any(type(size) is not int or size <= 0 for size in sizes):
            raise ValueError("Analysis rate, transform sizes and feature counts must be positive integers.")
        if self.n_fft < 4 or self.hop_length > self.n_fft or self.n_mfcc >= self.n_mels:
            raise ValueError("Require FFT >= 4, hop <= FFT and MFCC count < mel count.")
        if not isfinite(self.silence_threshold_db) or self.silence_threshold_db >= 0:
            raise ValueError("Silence threshold must be a finite negative dB value.")
        if not 0 < self.epsilon < 1 or not 0 < self.rolloff_fraction < 1:
            raise ValueError("Epsilon and rolloff fraction must be between 0 and 1.")


@dataclass(frozen=True)
class Summary:
    mean: tuple[float, ...]
    std: tuple[float, ...]


@dataclass(frozen=True)
class FeatureSet:
    config: AnalysisConfig
    source_sample_rate: int
    channels: int
    source_frames: int
    analysis_frames: int
    total_windows: int
    active_windows: int
    rms_dbfs: float
    peak_dbfs: float
    near_full_scale_fraction: float
    mfcc: Summary
    log_mel_db: Summary
    centroid_hz: Summary
    rolloff_hz: Summary
    flatness_db: Summary
    relative_rms_db: Summary
    crest_db: Summary


def _summarize(values: NDArray[np.float64]) -> Summary:
    return Summary(tuple(map(float, values.mean(axis=0))), tuple(map(float, values.std(axis=0))))


def _spectral_rows(
    windows: NDArray[np.float32],
    active: NDArray[np.intp],
    config: AnalysisConfig,
) -> NDArray[np.float64]:
    window = np.sin(np.pi * (np.arange(config.n_fft) + 0.5) / config.n_fft) ** 2
    frequencies = rfftfreq(config.n_fft, d=1.0 / config.sample_rate)
    mel_bank = librosa.filters.mel(
        sr=config.sample_rate, n_fft=config.n_fft, n_mels=config.n_mels,
        htk=False, norm=None, dtype=np.float64,
    )
    if not mel_bank.any(axis=1).all():
        raise ValueError("Mel bands are too narrow for the configured FFT.")

    rows = []
    for start in range(0, len(active), FFT_BATCH_FRAMES):
        frames = windows[:, active[start:start + FFT_BATCH_FRAMES], :]
        spectrum = rfft(frames * window, axis=-1)
        # Average channel power so inverted stereo cannot cancel.
        power = (spectrum.real ** 2 + spectrum.imag ** 2).mean(axis=0)
        interior_end = -1 if config.n_fft % 2 == 0 else None
        power[:, 1:interior_end] *= 2
        power /= power.sum(axis=1, keepdims=True)
        centroid = power @ frequencies
        cumulative = np.cumsum(power, axis=1)
        cumulative[:, -1] = 1.0
        rolloff = frequencies[(cumulative >= config.rolloff_fraction).argmax(axis=1)]
        # A uniform spectrum has a geometric/arithmetic power ratio of 1.
        flatness = 10 * np.log10(
            np.maximum(power * power.shape[1], config.epsilon)
        ).mean(axis=1)
        mel = power @ mel_bank.T
        mel /= np.maximum(mel.sum(axis=1, keepdims=True), config.epsilon)
        log_mel = 10 * np.log10(np.maximum(mel, config.epsilon))
        mfcc = librosa.feature.mfcc(
            S=log_mel.T, n_mfcc=config.n_mfcc + 1, dct_type=2, norm="ortho",
        )[1:].T
        rows.append(np.column_stack((mfcc, log_mel, centroid, rolloff, flatness)))
    return np.concatenate(rows)


def extract_features(audio: AudioBuffer, config: AnalysisConfig = AnalysisConfig()) -> FeatureSet:
    validate_samples(audio.samples)
    native = audio.samples.astype(np.float64)
    peak = float(np.max(np.abs(native)))
    if peak == 0.0:
        raise ValueError("Audio is silent.")
    native_rms = float(np.sqrt(np.mean(native ** 2)))
    near_full_scale = float(np.mean(np.abs(native) >= FULL_SCALE_THRESHOLD))

    # Peak normalization is limited to the analysis copy.
    analysis = resample(AudioBuffer(native / peak, audio.sample_rate), config.sample_rate)
    samples = analysis.samples
    if analysis.frames < config.n_fft:
        raise ValueError(
            f"Audio is too short: need at least {config.n_fft} frames at "
            f"{config.sample_rate} Hz, got {analysis.frames}."
        )
    remaining = (analysis.frames - config.n_fft) % config.hop_length
    if remaining:
        samples = np.pad(samples, ((0, 0), (0, config.hop_length - remaining)))
    windows = sliding_window_view(samples, config.n_fft, axis=1)[:, ::config.hop_length, :]
    mean_square = np.einsum("cfn,cfn->f", windows, windows, dtype=np.float64)
    rms = np.sqrt(mean_square / (analysis.channels * config.n_fft))
    max_rms = float(rms.max())
    if max_rms == 0.0:
        raise ValueError("Audio is silent after resampling.")
    relative_rms = rms / max_rms
    relative_db = np.full(rms.shape, -np.inf)
    np.log10(relative_rms, out=relative_db, where=rms > 0)
    relative_db *= 20
    active = np.flatnonzero(relative_db >= config.silence_threshold_db)
    # Reducing the strided view avoids materializing every overlapping window.
    frame_peak = np.maximum(windows.max(axis=(0, 2)), -windows.min(axis=(0, 2)))
    crest = 20 * np.log10(frame_peak[active] / rms[active])

    spectral = _spectral_rows(windows, active, config)
    mel_end = config.n_mfcc + config.n_mels
    return FeatureSet(
        config=config,
        source_sample_rate=audio.sample_rate,
        channels=audio.channels,
        source_frames=audio.frames,
        analysis_frames=analysis.frames,
        total_windows=windows.shape[1],
        active_windows=len(active),
        rms_dbfs=float(20 * np.log10(native_rms)),
        peak_dbfs=float(20 * np.log10(peak)),
        near_full_scale_fraction=near_full_scale,
        mfcc=_summarize(spectral[:, :config.n_mfcc]),
        log_mel_db=_summarize(spectral[:, config.n_mfcc:mel_end]),
        centroid_hz=_summarize(spectral[:, mel_end:mel_end + 1]),
        rolloff_hz=_summarize(spectral[:, mel_end + 1:mel_end + 2]),
        flatness_db=_summarize(spectral[:, mel_end + 2:mel_end + 3]),
        relative_rms_db=_summarize(relative_db[active, None]),
        crest_db=_summarize(crest[:, None]),
    )
