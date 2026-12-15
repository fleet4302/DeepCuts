"""End-to-end analysis pipeline orchestrating audio loading, bands, tempo, sections, and charting."""

from __future__ import annotations

from pathlib import Path
from typing import Callable, List, Optional, Tuple

import numpy as np

from .audio_io import AudioData, load_audio
from .bands import analyze_bands
from .chart import build_difficulties
from .schema import DIFFICULTIES, AnalysisDebugData, BeatMap
from .sections import detect_sections
from .tempo import detect_tempo_and_beats

ProgressCallback = Callable[[int, str], None]


def compute_waveform_peaks(
    mono: np.ndarray,
    duration_ms: int,
    num_buckets: int = 4000,
) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Downsample mono waveform into (times_ms, min_peaks, max_peaks) for fast UI rendering."""
    n = len(mono)
    if n == 0:
        return (
            np.zeros(1, dtype=np.int64),
            np.zeros(1, dtype=np.float32),
            np.zeros(1, dtype=np.float32),
        )
    buckets = min(max(64, int(num_buckets)), n)
    edges = np.linspace(0, n, buckets + 1, dtype=np.int64)
    mins = np.empty(buckets, dtype=np.float32)
    maxs = np.empty(buckets, dtype=np.float32)
    for i in range(buckets):
        seg = mono[edges[i] : edges[i + 1]]
        if seg.size == 0:
            mins[i] = 0.0
            maxs[i] = 0.0
        else:
            mins[i] = float(np.min(seg))
            maxs[i] = float(np.max(seg))
    centers = 0.5 * (edges[:-1] + edges[1:]) / float(n)
    times_ms = np.round(centers * float(duration_ms)).astype(np.int64)
    return times_ms, mins, maxs


def _format_ms(ms: int) -> str:
    """Format milliseconds as mm:ss.mmm."""
    sec, rem = divmod(max(0, int(ms)), 1000)
    mins, secs = divmod(sec, 60)
    return f"{mins:02d}:{secs:02d}.{rem:03d}"


def analyze_audio_data(
    audio: AudioData,
    progress_cb: Optional[ProgressCallback] = None,
) -> Tuple[BeatMap, AnalysisDebugData]:
    """Run full beat map analysis on an already-loaded AudioData buffer."""

    def _emit(pct: int, msg: str) -> None:
        if progress_cb is not None:
            progress_cb(pct, msg)

    _emit(20, "Separating frequency bands & detecting onsets...")
    bands = analyze_bands(audio.mono_analysis, audio.analysis_sr)

    _emit(48, "Estimating tempo, beat grid & pulse confidence...")
    tempo_res = detect_tempo_and_beats(
        mono=audio.mono_analysis,
        sr=audio.analysis_sr,
        percussive_audio=bands.percussive_audio,
        onsets_by_lane=bands.onsets_by_lane,
    )

    _emit(72, "Segmenting song sections & intensity...")
    sections = detect_sections(
        mono=audio.mono_analysis,
        sr=audio.analysis_sr,
        beat_times_ms=tempo_res.beat_times_ms,
        duration_ms=audio.duration_ms,
        rms_env=bands.rms_env,
        low_rms_env=bands.low_rms_env,
        frame_times_ms=bands.frame_times_ms,
        onsets_by_lane=bands.onsets_by_lane,
    )

    _emit(88, "Building Easy / Normal / Hard note charts...")
    difficulties = build_difficulties(
        onsets_by_lane=bands.onsets_by_lane,
        beat_times_ms=tempo_res.beat_times_ms,
        silence_mask=bands.silence_mask,
        frame_times_ms=bands.frame_times_ms,
        duration_ms=audio.duration_ms,
    )

    _emit(95, "Preparing waveform preview & analysis log...")
    wf_times, wf_min, wf_max = compute_waveform_peaks(audio.mono_analysis, audio.duration_ms)

    beatmap = BeatMap(
        title=audio.path.stem,
        audio_file=audio.path.name,
        tempo=tempo_res.tempo,
        tempo_confidence=tempo_res.confidence,
        duration_ms=audio.duration_ms,
        offset_ms=0,
        sections=sections,
        difficulties=difficulties,
    )

    log_lines: List[str] = [
        f"Track: {audio.path.name} ({_format_ms(audio.duration_ms)})",
        f"Tempo: {tempo_res.tempo:.2f} BPM | Confidence: {tempo_res.confidence:.2f} | Beats: {len(tempo_res.beat_times_ms)}",
    ]
    for warn in tempo_res.warnings:
        log_lines.append(f"WARNING: {warn}")

    raw_counts = {lane: len(bands.onsets_by_lane.get(lane, [])) for lane in (0, 1, 2)}
    snapped_counts = {
        lane: sum(1 for ev in bands.onsets_by_lane.get(lane, []) if ev.was_snapped)
        for lane in (0, 1, 2)
    }
    log_lines.append(
        "Detected onsets: "
        f"L0(Kick/808)={raw_counts[0]} ({snapped_counts[0]} snapped), "
        f"L1(Snare/Clap)={raw_counts[1]} ({snapped_counts[1]} snapped), "
        f"L2(Hi-Hat)={raw_counts[2]} ({snapped_counts[2]} snapped)"
    )

    log_lines.append(f"Sections ({len(sections)}):")
    for sec in sections:
        log_lines.append(
            f"  - {sec.label:<5s} [{_format_ms(sec.start_ms)} -> {_format_ms(sec.end_ms)}] "
            f"intensity={sec.intensity:.2f}"
        )

    for diff in DIFFICULTIES:
        notes = difficulties[diff]
        holds = sum(1 for n in notes if n.type == "hold")
        log_lines.append(f"Chart [{diff}]: {len(notes)} notes ({holds} holds)")

    debug_data = AnalysisDebugData(
        waveform_times_ms=wf_times,
        waveform_min=wf_min,
        waveform_max=wf_max,
        beat_times_ms=tempo_res.beat_times_ms,
        onsets_by_lane=bands.onsets_by_lane,
        silence_mask=bands.silence_mask,
        frame_times_ms=bands.frame_times_ms,
        tempo=tempo_res.tempo,
        tempo_confidence=tempo_res.confidence,
        warnings=list(tempo_res.warnings),
        log_lines=log_lines,
    )

    _emit(100, "Analysis complete.")
    return beatmap, debug_data


def analyze_track(
    audio_path: str | Path,
    progress_cb: Optional[ProgressCallback] = None,
) -> Tuple[BeatMap, AnalysisDebugData]:
    """Load an audio file from disk and generate a BeatMap + AnalysisDebugData."""
    if progress_cb is not None:
        progress_cb(5, f"Loading {Path(audio_path).name}...")
    audio = load_audio(audio_path)
    return analyze_audio_data(audio, progress_cb=progress_cb)
