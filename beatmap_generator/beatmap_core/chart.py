"""Selective swing-preserving quantization and multi-difficulty beat map generation."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple

import numpy as np

from .schema import MIN_HOLD_DURATION_MS, Note, OnsetEvent


@dataclass(frozen=True)
class DifficultyProfile:
    """Per-difficulty filtering, chord, spacing, and density constraints."""

    name: str
    allowed_lanes: Tuple[int, ...]
    lane_thresholds: Dict[int, float]
    max_nps: float
    min_spacing_ms: int
    min_lane_spacing_ms: int
    allow_chords: bool
    max_chord_lanes: int
    min_hold_ms: int
    chord_merge_window_ms: int = 18


DIFFICULTY_PROFILES: Dict[str, DifficultyProfile] = {
    "easy": DifficultyProfile(
        name="easy",
        allowed_lanes=(0, 1),
        lane_thresholds={0: 0.42, 1: 0.44, 2: 1.01},
        max_nps=2.5,
        min_spacing_ms=260,
        min_lane_spacing_ms=320,
        allow_chords=False,
        max_chord_lanes=1,
        min_hold_ms=320,
    ),
    "normal": DifficultyProfile(
        name="normal",
        allowed_lanes=(0, 1, 2),
        lane_thresholds={0: 0.25, 1: 0.27, 2: 0.42},
        max_nps=4.5,
        min_spacing_ms=140,
        min_lane_spacing_ms=180,
        allow_chords=True,
        max_chord_lanes=2,
        min_hold_ms=260,
    ),
    "hard": DifficultyProfile(
        name="hard",
        allowed_lanes=(0, 1, 2),
        lane_thresholds={0: 0.14, 1: 0.15, 2: 0.16},
        max_nps=8.0,
        min_spacing_ms=75,
        min_lane_spacing_ms=100,
        allow_chords=True,
        max_chord_lanes=2,
        min_hold_ms=240,
    ),
}


def build_subdivision_grid(beat_times_ms: List[int], duration_ms: int) -> np.ndarray:
    """Build 1/4, 1/8, 1/16, and 1/12 triplet anchors across the track."""
    if len(beat_times_ms) < 2:
        return np.array([], dtype=np.int64)

    beats = sorted(beat_times_ms)
    ibis = np.diff(np.asarray(beats, dtype=np.float64))
    pos_ibis = ibis[ibis > 100.0]
    median_ibi = float(np.median(pos_ibis)) if pos_ibis.size > 0 else 500.0

    # Extrapolate backwards from first beat to 0 and forwards past last beat
    extended = list(beats)
    t = float(beats[0])
    while t - median_ibi >= -median_ibi:
        t -= median_ibi
        extended.insert(0, int(round(t)))
    t = float(beats[-1])
    while t + median_ibi <= duration_ms + median_ibi:
        t += median_ibi
        extended.append(int(round(t)))

    anchors: List[int] = []
    for i in range(len(extended) - 1):
        b0 = float(extended[i])
        b1 = float(extended[i + 1])
        span = b1 - b0
        if span <= 50.0:
            continue
        for k in range(4):
            a = int(round(b0 + (k / 4.0) * span))
            if 0 <= a <= duration_ms:
                anchors.append(a)
        for k in (1, 2):
            a = int(round(b0 + (k / 3.0) * span))
            if 0 <= a <= duration_ms:
                anchors.append(a)

    if not anchors:
        return np.array([], dtype=np.int64)
    return np.unique(np.asarray(anchors, dtype=np.int64))


def apply_selective_quantization(
    onsets_by_lane: Dict[int, List[OnsetEvent]],
    beat_times_ms: List[int],
    duration_ms: int,
    snap_tolerance_ms: int = 22,
) -> None:
    """Snap onsets within snap_tolerance_ms of a grid subdivision; keep swung hits raw."""
    grid = build_subdivision_grid(beat_times_ms, duration_ms)
    for lane_events in onsets_by_lane.values():
        for ev in lane_events:
            if grid.size == 0:
                ev.snapped_time_ms = ev.raw_time_ms
                ev.was_snapped = False
                continue
            idx = int(np.searchsorted(grid, ev.raw_time_ms))
            best_dist = 10**9
            best_anchor = ev.raw_time_ms
            for cand_idx in (idx - 1, idx):
                if 0 <= cand_idx < grid.size:
                    anchor = int(grid[cand_idx])
                    dist = abs(ev.raw_time_ms - anchor)
                    if dist < best_dist:
                        best_dist = dist
                        best_anchor = anchor
            if best_dist <= snap_tolerance_ms:
                ev.snapped_time_ms = best_anchor
                ev.was_snapped = True
            else:
                ev.snapped_time_ms = ev.raw_time_ms
                ev.was_snapped = False


def _is_in_silence(
    time_ms: int,
    silence_mask: np.ndarray,
    frame_times_ms: np.ndarray,
) -> bool:
    """Check whether time_ms falls inside a silent frame."""
    if silence_mask.size == 0 or frame_times_ms.size == 0:
        return False
    idx = int(np.searchsorted(frame_times_ms, time_ms))
    idx = max(0, min(idx, len(silence_mask) - 1))
    # Check nearest frame
    if idx > 0 and abs(int(frame_times_ms[idx - 1]) - time_ms) < abs(int(frame_times_ms[idx]) - time_ms):
        idx -= 1
    return bool(silence_mask[idx])


def _cluster_events(
    candidates: List[OnsetEvent],
    profile: DifficultyProfile,
) -> List[List[OnsetEvent]]:
    """Group near-simultaneous onsets into chord clusters (or keep singletons for Easy)."""
    if not candidates:
        return []
    ordered = sorted(candidates, key=lambda e: (e.chart_time_ms, -e.strength, e.lane))

    if not profile.allow_chords:
        # Easy mode: suppress collisions within 65 ms by keeping strongest hit
        clusters: List[List[OnsetEvent]] = []
        for ev in ordered:
            if not clusters:
                clusters.append([ev])
                continue
            prev = clusters[-1][0]
            if ev.chart_time_ms - prev.chart_time_ms < 65:
                if ev.strength > prev.strength:
                    clusters[-1] = [ev]
            else:
                clusters.append([ev])
        return clusters

    clusters = []
    cur: List[OnsetEvent] = [ordered[0]]
    for ev in ordered[1:]:
        if ev.chart_time_ms - cur[0].chart_time_ms <= profile.chord_merge_window_ms:
            cur.append(ev)
        else:
            clusters.append(cur)
            cur = [ev]
    clusters.append(cur)

    # Deduplicate same lane within a cluster and cap chord width to max_chord_lanes
    cleaned: List[List[OnsetEvent]] = []
    for cl in clusters:
        best_per_lane: Dict[int, OnsetEvent] = {}
        for ev in cl:
            if ev.lane not in best_per_lane or ev.strength > best_per_lane[ev.lane].strength:
                best_per_lane[ev.lane] = ev
        chosen = sorted(best_per_lane.values(), key=lambda e: (-e.strength, e.lane))
        chosen = chosen[: profile.max_chord_lanes]
        # Align chord timestamps to the strongest hit's chart_time_ms
        anchor_time = chosen[0].chart_time_ms
        aligned = [
            OnsetEvent(
                raw_time_ms=ev.raw_time_ms,
                lane=ev.lane,
                strength=ev.strength,
                sustain_ms=ev.sustain_ms,
                snapped_time_ms=anchor_time,
                was_snapped=ev.was_snapped,
            )
            for ev in sorted(chosen, key=lambda e: e.lane)
        ]
        cleaned.append(aligned)
    return cleaned


def _cleanup_holds(notes: List[Note], duration_ms: int) -> List[Note]:
    """Ensure hold tails never overlap subsequent notes on the same lane or past duration_ms."""
    by_lane: Dict[int, List[Note]] = {0: [], 1: [], 2: []}
    for n in sorted(notes, key=lambda x: (x.time_ms, x.lane)):
        by_lane[n.lane].append(n)

    result: List[Note] = []
    for lane_notes in by_lane.values():
        for i, note in enumerate(lane_notes):
            t = max(0, min(duration_ms, note.time_ms))
            if note.type != "hold":
                result.append(Note(time_ms=t, lane=note.lane, type="tap"))
                continue
            max_end = duration_ms
            if i + 1 < len(lane_notes):
                max_end = min(max_end, lane_notes[i + 1].time_ms - 80)
            dur = min(note.duration_ms or MIN_HOLD_DURATION_MS, max_end - t)
            if dur >= 200:
                result.append(Note(time_ms=t, lane=note.lane, type="hold", duration_ms=int(dur)))
            else:
                result.append(Note(time_ms=t, lane=note.lane, type="tap"))

    result.sort(key=lambda n: (n.time_ms, n.lane))
    return result


def _generate_for_profile(
    onsets_by_lane: Dict[int, List[OnsetEvent]],
    silence_mask: np.ndarray,
    frame_times_ms: np.ndarray,
    duration_ms: int,
    profile: DifficultyProfile,
) -> List[Note]:
    """Filter onsets, resolve chords, and enforce NPS/spacing limits for one difficulty."""
    candidates: List[OnsetEvent] = []
    # Adaptive fallback scale if a very quiet track yields fewer than 8 notes at base threshold
    scale = 1.0
    for attempt in range(3):
        candidates = []
        for lane in profile.allowed_lanes:
            thresh = profile.lane_thresholds[lane] * scale
            for ev in onsets_by_lane.get(lane, []):
                if ev.strength < thresh:
                    continue
                t_ms = max(0, min(duration_ms, ev.chart_time_ms))
                if _is_in_silence(t_ms, silence_mask, frame_times_ms):
                    continue
                candidates.append(ev)
        if len(candidates) >= 8 or attempt == 2:
            break
        scale *= 0.65

    clusters = _cluster_events(candidates, profile)
    max_notes_per_sec_window = max(1, int(np.floor(profile.max_nps + 1e-6)))

    accepted: List[Note] = []
    last_cluster_time = -10**9
    last_lane_time: Dict[int, int] = {}
    recent_note_times: deque[int] = deque()

    for cl in clusters:
        t_ms = max(0, min(duration_ms, cl[0].chart_time_ms))
        if t_ms - last_cluster_time < profile.min_spacing_ms:
            continue

        # Enforce per-lane minimum spacing
        lane_valid = [
            ev for ev in cl if (t_ms - last_lane_time.get(ev.lane, -10**9)) >= profile.min_lane_spacing_ms
        ]
        if not lane_valid:
            continue

        # Prune sliding 1000 ms window for NPS cap
        while recent_note_times and (t_ms - recent_note_times[0]) >= 1000:
            recent_note_times.popleft()
        remaining_budget = max_notes_per_sec_window - len(recent_note_times)
        if remaining_budget <= 0:
            continue

        if len(lane_valid) > remaining_budget:
            lane_valid = sorted(lane_valid, key=lambda e: -e.strength)[:remaining_budget]
            lane_valid.sort(key=lambda e: e.lane)

        for ev in lane_valid:
            if ev.lane == 0 and ev.sustain_ms >= profile.min_hold_ms:
                dur = min(ev.sustain_ms, max(0, duration_ms - t_ms))
                if dur >= MIN_HOLD_DURATION_MS:
                    accepted.append(Note(time_ms=t_ms, lane=0, type="hold", duration_ms=int(dur)))
                else:
                    accepted.append(Note(time_ms=t_ms, lane=0, type="tap"))
            else:
                accepted.append(Note(time_ms=t_ms, lane=ev.lane, type="tap"))
            last_lane_time[ev.lane] = t_ms
            recent_note_times.append(t_ms)

        last_cluster_time = t_ms

    return _cleanup_holds(accepted, duration_ms)


def build_difficulties(
    onsets_by_lane: Dict[int, List[OnsetEvent]],
    beat_times_ms: List[int],
    silence_mask: np.ndarray,
    frame_times_ms: np.ndarray,
    duration_ms: int,
) -> Dict[str, List[Note]]:
    """Quantize selectively and generate easy, normal, and hard note charts."""
    apply_selective_quantization(onsets_by_lane, beat_times_ms, duration_ms, snap_tolerance_ms=22)
    return {
        diff: _generate_for_profile(
            onsets_by_lane=onsets_by_lane,
            silence_mask=silence_mask,
            frame_times_ms=frame_times_ms,
            duration_ms=duration_ms,
            profile=profile,
        )
        for diff, profile in DIFFICULTY_PROFILES.items()
    }
