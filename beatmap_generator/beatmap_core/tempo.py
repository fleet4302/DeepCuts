"""Tempo detection, beat-grid estimation, and confidence scoring."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

import librosa
import numpy as np

from .schema import OnsetEvent

LOW_CONFIDENCE_THRESHOLD = 0.50


@dataclass
class TempoResult:
    """Detected tempo, beat grid timestamps, confidence score, and warnings."""

    tempo: float
    confidence: float
    beat_times_ms: List[int]
    warnings: List[str] = field(default_factory=list)


def _tempogram_energy_at(tg_mean: np.ndarray, tg_freqs: np.ndarray, target_bpm: float) -> float:
    """Return max mean tempogram energy within +/- 6% of target_bpm."""
    valid = np.isfinite(tg_freqs) & (tg_freqs > 0)
    if not np.any(valid):
        return 0.0
    mask = valid & (np.abs(tg_freqs - target_bpm) <= 0.06 * target_bpm)
    if not np.any(mask):
        idx = int(np.argmin(np.abs(np.where(valid, tg_freqs, 1e9) - target_bpm)))
        return float(tg_mean[idx])
    return float(np.max(tg_mean[mask]))


def _interpolate_double_beats(beat_times_ms: List[int]) -> List[int]:
    """Double beat density by inserting midpoints between consecutive beats."""
    if len(beat_times_ms) < 2:
        return beat_times_ms
    doubled: List[int] = []
    for i in range(len(beat_times_ms) - 1):
        b0 = beat_times_ms[i]
        b1 = beat_times_ms[i + 1]
        doubled.append(b0)
        doubled.append((b0 + b1) // 2)
    doubled.append(beat_times_ms[-1])
    return doubled


def _build_check_grid(beat_times_ms: List[int]) -> np.ndarray:
    """Build 16th-note and 12th-note anchors for tempo alignment scoring."""
    if len(beat_times_ms) < 2:
        return np.array([], dtype=np.float64)
    anchors: List[float] = []
    for i in range(len(beat_times_ms) - 1):
        b0 = float(beat_times_ms[i])
        b1 = float(beat_times_ms[i + 1])
        span = b1 - b0
        if span <= 0:
            continue
        for k in range(4):
            anchors.append(b0 + (k / 4.0) * span)
        for k in (1, 2):
            anchors.append(b0 + (k / 3.0) * span)
    anchors.append(float(beat_times_ms[-1]))
    return np.sort(np.unique(np.array(anchors, dtype=np.float64)))


def detect_tempo_and_beats(
    mono: np.ndarray,
    sr: int,
    hop_length: int = 512,
    percussive_audio: Optional[np.ndarray] = None,
    onsets_by_lane: Optional[Dict[int, List[OnsetEvent]]] = None,
) -> TempoResult:
    """Estimate BPM, beat grid, and pulse confidence; warn if confidence is low."""
    y_track = percussive_audio if percussive_audio is not None else mono
    duration_sec = max(len(mono) / float(sr), 0.1)

    onset_env = librosa.onset.onset_strength(y=y_track, sr=sr, hop_length=hop_length)
    if onset_env.size < 8 or float(np.max(onset_env)) <= 1e-6:
        return TempoResult(
            tempo=120.0,
            confidence=0.05,
            beat_times_ms=[],
            warnings=["Low tempo confidence (0.05): no clear percussive pulse detected."],
        )

    tg = librosa.feature.tempogram(onset_envelope=onset_env, sr=sr, hop_length=hop_length)
    tg_mean = np.mean(tg, axis=1)
    tg_freqs = librosa.tempo_frequencies(tg.shape[0], sr=sr, hop_length=hop_length)

    tempo_raw, beat_frames = librosa.beat.beat_track(
        onset_envelope=onset_env,
        sr=sr,
        hop_length=hop_length,
        start_bpm=135.0,
    )
    tempo = float(np.atleast_1d(tempo_raw)[0]) if np.size(tempo_raw) > 0 else 120.0
    if tempo <= 0 or not np.isfinite(tempo):
        tempo = 120.0

    beat_times_sec = librosa.frames_to_time(beat_frames, sr=sr, hop_length=hop_length)
    beat_times_ms = sorted({int(round(t * 1000.0)) for t in beat_times_sec if t >= 0.0})

    # Resolve half-time / double-time ambiguity common in pluggnb & trap (110-175 BPM)
    if tempo < 85.0 and 105.0 <= 2.0 * tempo <= 185.0:
        e_base = _tempogram_energy_at(tg_mean, tg_freqs, tempo)
        e_dbl = _tempogram_energy_at(tg_mean, tg_freqs, 2.0 * tempo)
        if e_dbl >= 0.45 * max(e_base, 1e-6):
            tempo *= 2.0
            beat_times_ms = _interpolate_double_beats(beat_times_ms)
    elif tempo > 188.0 and 92.0 <= 0.5 * tempo <= 160.0:
        e_base = _tempogram_energy_at(tg_mean, tg_freqs, tempo)
        e_half = _tempogram_energy_at(tg_mean, tg_freqs, 0.5 * tempo)
        if e_half >= 0.65 * max(e_base, 1e-6):
            tempo *= 0.5
            beat_times_ms = beat_times_ms[::2]

    # --- Confidence scoring ---
    # 1. Normalized autocorrelation pulse clarity
    env_centered = onset_env - np.mean(onset_env)
    ac_max_lag = min(len(env_centered) - 1, int(round(2.0 * sr / hop_length)))
    min_lag = max(2, int(round(0.25 * sr / hop_length)))  # <= 240 BPM
    ac_score = 0.0
    if ac_max_lag > min_lag + 2:
        ac = librosa.autocorrelate(env_centered, max_size=ac_max_lag)
        if ac[0] > 1e-9:
            ac_norm = ac[min_lag:] / ac[0]
            ac_peak = float(np.max(ac_norm))
            ac_score = float(np.clip((ac_peak - 0.08) / 0.45, 0.0, 1.0))

    # 2. Onset envelope pulse contrast (peaks vs quiet floor)
    p95 = float(np.percentile(onset_env, 95))
    p50 = float(np.percentile(onset_env, 50))
    pulse_ratio = p95 / max(p50, 1e-4)
    pulse_score = float(np.clip((pulse_ratio - 1.8) / 5.0, 0.0, 1.0))

    # Also check percussive transient density across lanes 0 & 1
    strong_times: List[int] = []
    if onsets_by_lane:
        for lane in (0, 1):
            for ev in onsets_by_lane.get(lane, []):
                if ev.strength >= 0.25:
                    strong_times.append(ev.raw_time_ms)
    onset_density = len(strong_times) / duration_sec if onsets_by_lane is not None else (len(beat_times_ms) / duration_sec)
    density_factor = float(np.clip(onset_density / 0.8, 0.2, 1.0))

    # 3. Beat interval regularity
    reg_score = 0.0
    if len(beat_times_ms) >= 4:
        ibi = np.diff(np.array(beat_times_ms, dtype=np.float64))
        mean_ibi = float(np.mean(ibi))
        if mean_ibi > 0:
            cv = float(np.std(ibi)) / mean_ibi
            reg_score = float(np.clip(1.0 - (cv / 0.30), 0.0, 1.0))

    # 4. Subdivision alignment of percussive hits (allows swing, checks macro rhythm)
    align_score = 0.5
    if strong_times and len(beat_times_ms) >= 4:
        grid = _build_check_grid(beat_times_ms)
        if grid.size > 0:
            diffs = [float(np.min(np.abs(grid - t))) for t in strong_times]
            aligned = sum(1 for d in diffs if d <= 48.0) / len(diffs)
            align_score = float(np.clip((aligned - 0.20) / 0.65, 0.0, 1.0))

    confidence = (0.42 * ac_score + 0.23 * pulse_score + 0.20 * reg_score + 0.15 * align_score) * density_factor
    if percussive_audio is not None:
        mono_rms = float(np.sqrt(np.mean(mono.astype(np.float64) ** 2)))
        perc_rms = float(np.sqrt(np.mean(percussive_audio.astype(np.float64) ** 2)))
        perc_ratio = perc_rms / max(mono_rms, 1e-8)
        perc_factor = float(np.clip((perc_ratio - 0.015) / 0.055, 0.05, 1.0))
        confidence *= perc_factor
        if perc_ratio < 0.03:
            confidence = min(confidence, 0.20)
    if len(beat_times_ms) < 4:
        confidence = min(confidence, 0.25)
    if onsets_by_lane is not None and len(strong_times) < 4:
        confidence = min(confidence, 0.25)
    confidence = float(np.clip(confidence, 0.0, 1.0))

    warnings: List[str] = []
    if confidence < LOW_CONFIDENCE_THRESHOLD:
        warnings.append(
            f"Low tempo confidence ({confidence:.2f} < {LOW_CONFIDENCE_THRESHOLD:.2f}): "
            f"estimated {tempo:.1f} BPM may be inaccurate. Check Debug View and nudge/edit as needed."
        )

    return TempoResult(
        tempo=round(tempo, 2),
        confidence=round(confidence, 4),
        beat_times_ms=beat_times_ms,
        warnings=warnings,
    )
