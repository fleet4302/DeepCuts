"""Frequency-band separation, silence masking, and onset detection for 3 lanes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List

import librosa
import numpy as np
from scipy.ndimage import binary_closing, median_filter
from scipy.signal import butter, find_peaks, sosfiltfilt

from .schema import OnsetEvent

N_FFT = 2048
HOP_LENGTH = 512


@dataclass
class BandAnalysis:
    """Outputs of multi-band spectral analysis and onset extraction."""

    onsets_by_lane: Dict[int, List[OnsetEvent]]
    silence_mask: np.ndarray
    frame_times_ms: np.ndarray
    rms_env: np.ndarray
    low_rms_env: np.ndarray
    percussive_audio: np.ndarray


def _bandpass_rms(
    mono: np.ndarray,
    sr: int,
    low_hz: float,
    high_hz: float,
    frame_length: int = N_FFT,
    hop_length: int = HOP_LENGTH,
) -> np.ndarray:
    """Compute time-domain RMS envelope of a Butterworth band-passed signal."""
    nyq = 0.5 * sr
    lo = max(10.0, low_hz) / nyq
    hi = min(nyq * 0.96, high_hz) / nyq
    if lo >= hi:
        return np.zeros(1 + len(mono) // hop_length, dtype=np.float32)
    sos = butter(4, [lo, hi], btype="bandpass", output="sos")
    filtered = sosfiltfilt(sos, mono.astype(np.float64)).astype(np.float32)
    rms = librosa.feature.rms(y=filtered, frame_length=frame_length, hop_length=hop_length)[0]
    return rms.astype(np.float32)


def _band_flux(S_mag: np.ndarray, freqs: np.ndarray, low_hz: float, high_hz: float) -> np.ndarray:
    """Compute positive spectral flux within [low_hz, high_hz] using sqrt power compression."""
    mask = (freqs >= low_hz) & (freqs <= high_hz)
    if not np.any(mask):
        return np.zeros(S_mag.shape[1], dtype=np.float32)
    band = np.sqrt(np.maximum(0.0, S_mag[mask, :]))
    diff = np.diff(band, axis=1, prepend=band[:, :1])
    flux = np.sum(np.maximum(0.0, diff), axis=0)
    return flux.astype(np.float32)


def _pick_band_onsets(
    novelty: np.ndarray,
    frame_times_ms: np.ndarray,
    silence_mask: np.ndarray,
    min_distance_frames: int,
    rel_threshold: float,
    prominence_ratio: float,
) -> List[tuple[int, float]]:
    """Pick onset (frame_idx, normalized_strength) pairs above noise & adaptive local floor."""
    if novelty.size < 4:
        return []

    active = ~silence_mask
    global_ref = float(np.percentile(novelty[active], 97)) if np.any(active) else float(np.max(novelty))
    if global_ref <= 1e-7:
        return []

    norm = novelty / global_ref
    # Adaptive local baseline (~0.9 s window) to reject slow background swells
    local_med = median_filter(norm, size=max(9, int(round(0.9 * 44100 / HOP_LENGTH)) | 1))
    adaptive = np.maximum(0.0, norm - 0.85 * local_med)

    noise_floor = max(0.06, rel_threshold)
    peaks, props = find_peaks(
        adaptive,
        height=noise_floor,
        prominence=noise_floor * prominence_ratio,
        distance=max(2, int(min_distance_frames)),
    )

    if len(peaks) == 0:
        return []

    peak_heights = props["peak_heights"]
    scale_ref = max(0.40, float(np.percentile(peak_heights, 94)) if len(peak_heights) >= 4 else float(np.max(peak_heights)))

    results: List[tuple[int, float]] = []
    for idx, raw_h in zip(peaks, peak_heights):
        if silence_mask[idx]:
            continue
        # Reject micro-transients right on silence boundaries where surrounding RMS is dead
        lo_i = max(0, idx - 2)
        hi_i = min(len(silence_mask), idx + 3)
        if np.mean(silence_mask[lo_i:hi_i]) > 0.6:
            continue
        strength = float(np.clip(raw_h / scale_ref, 0.05, 1.0))
        results.append((int(idx), strength))
    return results


def analyze_bands(mono: np.ndarray, sr: int) -> BandAnalysis:
    """Split audio into 3 frequency-driven rhythm lanes with HPSS and silence masking."""
    S = librosa.stft(mono, n_fft=N_FFT, hop_length=HOP_LENGTH)
    S_mag = np.abs(S).astype(np.float32)
    n_frames = S_mag.shape[1]
    frame_times_ms = (np.arange(n_frames, dtype=np.float64) * HOP_LENGTH * 1000.0 / float(sr)).round().astype(np.int64)
    frame_ms = HOP_LENGTH * 1000.0 / float(sr)

    # Strong percussive separation rejects off-grid sustained vocals and harmonic pads
    _, S_perc = librosa.decompose.hpss(S_mag, margin=(1.0, 2.5))
    percussive_audio = librosa.istft(
        S_perc * np.exp(1j * np.angle(S)),
        hop_length=HOP_LENGTH,
        length=len(mono),
    ).astype(np.float32)

    rms_env = librosa.feature.rms(y=mono, frame_length=N_FFT, hop_length=HOP_LENGTH)[0].astype(np.float32)
    if len(rms_env) != n_frames:
        rms_env = np.resize(rms_env, n_frames)

    low_rms_env = _bandpass_rms(mono, sr, 25.0, 160.0, frame_length=N_FFT, hop_length=HOP_LENGTH)
    if len(low_rms_env) != n_frames:
        low_rms_env = np.resize(low_rms_env, n_frames)

    # Silence mask: -42 dB below 99.5th percentile RMS or absolute floor
    peak_rms = max(float(np.percentile(rms_env, 99.5)), 1e-6)
    rms_db = 20.0 * np.log10(np.maximum(rms_env, 1e-8) / peak_rms)
    raw_silent = (rms_db < -42.0) | (rms_env < 2e-4)
    # Close brief (<~175 ms) dips in active music while preserving real silent sections
    active = ~raw_silent
    active_closed = binary_closing(active, structure=np.ones(15, dtype=bool))
    silence_mask = ~active_closed

    freqs = librosa.fft_frequencies(sr=sr, n_fft=N_FFT)
    mono_rms = float(np.sqrt(np.mean(mono.astype(np.float64) ** 2)))
    perc_rms = float(np.sqrt(np.mean(percussive_audio.astype(np.float64) ** 2)))
    perc_ratio = perc_rms / max(mono_rms, 1e-8)

    # --- Lane 0: Kick & 808 (25 - 190 Hz on full signal) ---
    global_low_peak = max(float(np.percentile(low_rms_env, 98)), 1e-6)
    flux_low = _band_flux(S_mag, freqs, 25.0, 190.0)
    low_rise = np.maximum(0.0, np.diff(low_rms_env, prepend=low_rms_env[:1]))
    if float(np.percentile(low_rise, 98)) < 0.02 * global_low_peak:
        lane0_raw_peaks = []
    else:
        low_rise_norm = low_rise / max(float(np.percentile(low_rise, 98)), 1e-6)
        flux_low_norm = flux_low / max(float(np.percentile(flux_low, 98)), 1e-6)
        novelty_0 = 0.55 * flux_low_norm + 0.45 * low_rise_norm

        lane0_raw_peaks = _pick_band_onsets(
            novelty=novelty_0,
            frame_times_ms=frame_times_ms,
            silence_mask=silence_mask,
            min_distance_frames=max(9, int(round(130.0 / frame_ms))),
            rel_threshold=0.14,
            prominence_ratio=0.75,
        )

    # Gate out quiet sub-pad rumble well below real kick/808 energy and scale strength
    lane0_peaks: List[tuple[int, float]] = []
    for f0, strength in lane0_raw_peaks:
        local_peak = float(np.max(low_rms_env[f0 : min(n_frames, f0 + 6)]))
        if local_peak < 0.08 * global_low_peak:
            continue
        energy_scale = float(np.clip(local_peak / (0.35 * global_low_peak), 0.25, 1.0))
        lane0_peaks.append((f0, float(np.clip(strength * energy_scale, 0.05, 1.0))))

    # Measure 808 sustain for Lane 0 hold detection
    lane0_onsets: List[OnsetEvent] = []
    max_sustain_frames = int(round(1500.0 / frame_ms))
    start_check_offset = max(2, int(round(40.0 / frame_ms)))
    gap_before_next = max(3, int(round(55.0 / frame_ms)))

    for i, (f0, strength) in enumerate(lane0_peaks):
        next_f = lane0_peaks[i + 1][0] if i + 1 < len(lane0_peaks) else n_frames
        limit_f = min(n_frames, f0 + max_sustain_frames, next_f - gap_before_next)
        local_peak = float(np.max(low_rms_env[f0 : min(n_frames, f0 + 6)]))
        sustain_thresh = max(0.36 * local_peak, 0.08 * global_low_peak)

        sustain_ms = 0
        if limit_f > f0 + start_check_offset and local_peak > 0.10 * global_low_peak:
            last_active = f0
            dip_count = 0
            for f in range(f0 + start_check_offset, limit_f):
                if not silence_mask[f] and low_rms_env[f] >= sustain_thresh:
                    last_active = f
                    dip_count = 0
                else:
                    dip_count += 1
                    if dip_count > 3:
                        break
            dur_ms = int(round((last_active - f0) * frame_ms))
            if dur_ms >= 240:
                sustain_ms = dur_ms

        lane0_onsets.append(
            OnsetEvent(
                raw_time_ms=int(frame_times_ms[f0]),
                lane=0,
                strength=strength,
                sustain_ms=sustain_ms,
            )
        )

    if perc_ratio < 0.025:
        return BandAnalysis(
            onsets_by_lane={0: lane0_onsets, 1: [], 2: []},
            silence_mask=silence_mask,
            frame_times_ms=frame_times_ms,
            rms_env=rms_env,
            low_rms_env=low_rms_env,
            percussive_audio=percussive_audio,
        )

    # --- Lane 1: Snare & Clap (200 - 3500 Hz on percussive STFT) ---
    flux_mid_low = _band_flux(S_perc, freqs, 200.0, 650.0)
    flux_mid_snap = _band_flux(S_perc, freqs, 650.0, 3500.0)
    snap_ref = max(float(np.percentile(flux_mid_snap, 98)), 1e-6)
    body_ref = max(float(np.percentile(flux_mid_low, 98)), 1e-6)
    novelty_1 = 0.75 * (flux_mid_snap / snap_ref) + 0.25 * (flux_mid_low / body_ref)

    lane1_peaks = _pick_band_onsets(
        novelty=novelty_1,
        frame_times_ms=frame_times_ms,
        silence_mask=silence_mask,
        min_distance_frames=max(7, int(round(95.0 / frame_ms))),
        rel_threshold=0.12,
        prominence_ratio=0.65,
    )

    # Suppress kick bleed into Lane 1 when a candidate sits on a strong Lane 0 hit without snare snap
    lane1_onsets: List[OnsetEvent] = []
    lane0_frames = [(f, s) for f, s in lane0_peaks]
    snap_median = max(float(np.median([flux_mid_snap[f] for f, _ in lane1_peaks])), 1e-6) if lane1_peaks else 1e-6
    for f1, strength in lane1_peaks:
        near_kick = any(abs(f1 - f0) <= 2 and s0 > 0.45 for f0, s0 in lane0_frames)
        if near_kick and flux_mid_snap[f1] < 0.35 * snap_median:
            continue
        lane1_onsets.append(
            OnsetEvent(
                raw_time_ms=int(frame_times_ms[f1]),
                lane=1,
                strength=strength,
            )
        )

    # --- Lane 2: Hi-Hats & High Percussion (5500 - 16000 Hz on percussive STFT) ---
    high_cap = min(16000.0, 0.48 * sr)
    flux_high = _band_flux(S_perc, freqs, 5500.0, high_cap)
    lane2_peaks = _pick_band_onsets(
        novelty=flux_high,
        frame_times_ms=frame_times_ms,
        silence_mask=silence_mask,
        min_distance_frames=max(4, int(round(55.0 / frame_ms))),
        rel_threshold=0.10,
        prominence_ratio=0.55,
    )
    lane2_onsets = [
        OnsetEvent(raw_time_ms=int(frame_times_ms[f2]), lane=2, strength=strength)
        for f2, strength in lane2_peaks
    ]

    return BandAnalysis(
        onsets_by_lane={0: lane0_onsets, 1: lane1_onsets, 2: lane2_onsets},
        silence_mask=silence_mask,
        frame_times_ms=frame_times_ms,
        rms_env=rms_env,
        low_rms_env=low_rms_env,
        percussive_audio=percussive_audio,
    )
