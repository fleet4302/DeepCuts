"""Synthetic audio generators for deterministic beat map testing."""

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple

import numpy as np
import soundfile as sf


def _add_kick_808(
    buf: np.ndarray,
    sr: int,
    t_sec: float,
    amp: float = 0.85,
    sustain_sec: float = 0.0,
) -> None:
    """Synthesize a punchy kick + optional sustained 808 sub tail at t_sec."""
    idx = int(round(t_sec * sr))
    if idx >= len(buf):
        return
    # Punchy kick transient (140 Hz -> 48 Hz pitch drop over 90 ms)
    k_len = min(int(round(0.14 * sr)), len(buf) - idx)
    tk = np.arange(k_len, dtype=np.float64) / float(sr)
    freq_k = 48.0 + 95.0 * np.exp(-tk * 38.0)
    phase_k = 2.0 * np.pi * np.cumsum(freq_k) / float(sr)
    kick = amp * np.sin(phase_k) * np.exp(-tk * 18.0)
    buf[idx : idx + k_len] += kick.astype(np.float32)

    if sustain_sec > 0.05:
        s_len = min(int(round(sustain_sec * sr)), len(buf) - idx)
        ts = np.arange(s_len, dtype=np.float64) / float(sr)
        sub_freq = 55.0
        env = np.minimum(1.0, ts / 0.015) * np.exp(-ts * 1.15)
        sub = (amp * 0.78) * np.sin(2.0 * np.pi * sub_freq * ts) * env
        buf[idx : idx + s_len] += sub.astype(np.float32)


def _add_clap(buf: np.ndarray, sr: int, t_sec: float, amp: float = 0.75, seed: int = 1) -> None:
    """Synthesize a layered 900-2800 Hz trap clap/snare hit."""
    idx = int(round(t_sec * sr))
    if idx >= len(buf):
        return
    c_len = min(int(round(0.11 * sr)), len(buf) - idx)
    rng = np.random.default_rng(seed)
    t = np.arange(c_len, dtype=np.float64) / float(sr)
    noise = rng.standard_normal(c_len)
    # Band-emphasize via simple resonant + high-mid carrier modulation
    clap_body = (
        np.sin(2.0 * np.pi * 1250.0 * t) * 0.35
        + np.sin(2.0 * np.pi * 2100.0 * t) * 0.25
        + noise * 0.55
    )
    # Multi-burst clap envelope
    burst = np.exp(-t * 42.0) * (1.0 + 0.5 * np.exp(-((t - 0.012) * 180.0) ** 2))
    # High-pass feel: subtract slow DC/low drift
    hit = amp * clap_body * burst
    hit -= np.mean(hit)
    buf[idx : idx + c_len] += hit.astype(np.float32)


def _add_hihat(buf: np.ndarray, sr: int, t_sec: float, amp: float = 0.45, seed: int = 2) -> None:
    """Synthesize a crisp 7.5-12 kHz hi-hat tick."""
    idx = int(round(t_sec * sr))
    if idx >= len(buf):
        return
    h_len = min(int(round(0.045 * sr)), len(buf) - idx)
    rng = np.random.default_rng(seed)
    t = np.arange(h_len, dtype=np.float64) / float(sr)
    noise = rng.standard_normal(h_len)
    # Modulate noise up into high frequencies (>6.5 kHz) so low/mid bands stay clean
    carrier = np.sin(2.0 * np.pi * 9200.0 * t) + 0.6 * np.sin(2.0 * np.pi * 11400.0 * t)
    hat = amp * (0.65 * carrier + 0.35 * np.diff(noise, prepend=0.0) * carrier) * np.exp(-t * 95.0)
    buf[idx : idx + h_len] += hat.astype(np.float32)


def generate_pluggnb_test_track(
    out_path: Path,
    sr: int = 44100,
) -> Tuple[Path, List[float], Tuple[int, int]]:
    """Create a ~44 s 140 BPM pluggnb-style WAV with:
    - 0..10 s: quiet intro (soft kicks & sparse claps)
    - 10..30 s: heavy drop with sustained 600 ms 808s, +34 ms swung claps, 8th hi-hats,
               and off-grid mid-band autotuned-style vocal glides
    - 30..33 s: strict silence breakdown
    - 33..44 s: calmer outro
    Returns (path, swung_clap_times_ms, (silence_start_ms, silence_end_ms)).
    """
    duration_sec = 44.0
    n_samples = int(round(duration_sec * sr))
    buf = np.zeros(n_samples, dtype=np.float32)

    bpm = 140.0
    beat_sec = 60.0 / bpm  # ~0.42857 s
    swung_clap_times_ms: List[float] = []

    # Quiet intro (0.5s .. 9.8s)
    t = 0.5
    step = 0
    while t < 9.5:
        if step % 2 == 0:
            _add_kick_808(buf, sr, t, amp=0.45, sustain_sec=0.0)
        if step % 4 == 2:
            _add_clap(buf, sr, t, amp=0.38, seed=10 + step)
        t += beat_sec
        step += 1

    # Heavy drop (10.0s .. 29.8s) with sustained 808s, +34ms swung claps, crisp hi-hats
    t = 10.0
    beat_idx = 0
    while t < 29.5:
        if beat_idx % 4 == 0:
            # Sustained 808 hold (650 ms)
            _add_kick_808(buf, sr, t, amp=0.95, sustain_sec=0.65)
        elif beat_idx % 4 == 2:
            # Punchy kick only
            _add_kick_808(buf, sr, t, amp=0.80, sustain_sec=0.0)

        if beat_idx % 2 == 1:
            # Intentionally swung clap: +34 ms late off rigid beat
            clap_t = t + 0.034
            _add_clap(buf, sr, clap_t, amp=0.82, seed=100 + beat_idx)
            swung_clap_times_ms.append(clap_t * 1000.0)

        # Crisp 8th-note hi-hats
        _add_hihat(buf, sr, t, amp=0.42, seed=300 + beat_idx)
        if t + 0.5 * beat_sec < 29.5:
            _add_hihat(buf, sr, t + 0.5 * beat_sec, amp=0.38, seed=600 + beat_idx)

        t += beat_sec
        beat_idx += 1

    # Off-grid sustained melodic/vocal-like glide during drop (450 - 1100 Hz)
    v_start = int(round(10.2 * sr))
    v_end = int(round(29.0 * sr))
    tv = np.arange(v_end - v_start, dtype=np.float64) / float(sr)
    v_freq = 580.0 + 220.0 * np.sin(2.0 * np.pi * 0.7 * tv)
    v_phase = 2.0 * np.pi * np.cumsum(v_freq) / float(sr)
    vocal = 0.22 * np.sin(v_phase) * (0.6 + 0.4 * np.sin(2.0 * np.pi * 1.1 * tv))
    buf[v_start:v_end] += vocal.astype(np.float32)

    # 30.0s .. 33.0s is pure digital silence (must yield ZERO notes)

    # Outro (33.5s .. 43.0s)
    t = 33.5
    step = 0
    while t < 43.0:
        if step % 2 == 0:
            _add_kick_808(buf, sr, t, amp=0.42, sustain_sec=0.0)
        if step % 4 == 2:
            _add_clap(buf, sr, t, amp=0.35, seed=900 + step)
        t += beat_sec
        step += 1

    peak = float(np.max(np.abs(buf)))
    if peak > 0.95:
        buf = buf * (0.92 / peak)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), buf, sr, subtype="FLOAT")
    return out_path, swung_clap_times_ms, (30000, 33000)


def generate_ambient_drone_track(out_path: Path, sr: int = 44100) -> Path:
    """Create a 20 s beatless ambient drone track to trigger low tempo confidence."""
    duration_sec = 20.0
    n_samples = int(round(duration_sec * sr))
    t = np.arange(n_samples, dtype=np.float64) / float(sr)
    drone = (
        0.25 * np.sin(2.0 * np.pi * 110.0 * t)
        + 0.18 * np.sin(2.0 * np.pi * 165.0 * t + 0.4)
        + 0.12 * np.sin(2.0 * np.pi * 220.0 * t + 1.1)
    )
    fade = np.minimum(1.0, t / 2.0) * np.minimum(1.0, (duration_sec - t) / 2.0)
    buf = (drone * fade).astype(np.float32)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    sf.write(str(out_path), buf, sr, subtype="FLOAT")
    return out_path
