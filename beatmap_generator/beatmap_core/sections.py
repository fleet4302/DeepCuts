"""Energy & spectral section segmentation and intensity tagging."""

from __future__ import annotations

from typing import Dict, List

import librosa
import numpy as np

from .schema import OnsetEvent, Section


def _block_average(matrix: np.ndarray, block_size: int) -> np.ndarray:
    """Downsample a (D, T) feature matrix by averaging contiguous blocks."""
    n_frames = matrix.shape[1]
    n_blocks = max(1, n_frames // block_size)
    trimmed = matrix[:, : n_blocks * block_size]
    if trimmed.shape[1] == 0:
        return np.mean(matrix, axis=1, keepdims=True)
    reshaped = trimmed.reshape(matrix.shape[0], n_blocks, block_size)
    return np.mean(reshaped, axis=2)


def _snap_to_beat(t_ms: int, beat_times_ms: List[int], max_snap_ms: int = 1500) -> int:
    """Snap a boundary timestamp to the nearest beat if within max_snap_ms."""
    if not beat_times_ms:
        return t_ms
    arr = np.asarray(beat_times_ms, dtype=np.int64)
    idx = int(np.argmin(np.abs(arr - t_ms)))
    cand = int(arr[idx])
    if abs(cand - t_ms) <= max_snap_ms:
        return cand
    return t_ms


def detect_sections(
    mono: np.ndarray,
    sr: int,
    beat_times_ms: List[int],
    duration_ms: int,
    rms_env: np.ndarray,
    low_rms_env: np.ndarray,
    frame_times_ms: np.ndarray,
    onsets_by_lane: Dict[int, List[OnsetEvent]],
    hop_length: int = 512,
) -> List[Section]:
    """Segment track into contiguous intro/verse/hook/drop/outro sections."""
    duration_ms = max(1, int(duration_ms))
    duration_sec = duration_ms / 1000.0

    if duration_sec < 8.0 or len(frame_times_ms) < 8:
        return [Section(label="drop", start_ms=0, end_ms=duration_ms, intensity=0.75)]

    mfcc = librosa.feature.mfcc(y=mono, sr=sr, n_mfcc=13, hop_length=hop_length)
    contrast = librosa.feature.spectral_contrast(y=mono, sr=sr, hop_length=hop_length)

    n_frames = min(mfcc.shape[1], contrast.shape[1], len(rms_env), len(low_rms_env))
    rms_row = (rms_env[:n_frames] / max(float(np.max(rms_env)), 1e-6))[None, :]
    low_row = (low_rms_env[:n_frames] / max(float(np.max(low_rms_env)), 1e-6))[None, :]

    def _zscore(mat: np.ndarray) -> np.ndarray:
        mu = np.mean(mat, axis=1, keepdims=True)
        sd = np.std(mat, axis=1, keepdims=True) + 1e-6
        return (mat - mu) / sd

    feats = np.vstack([
        _zscore(mfcc[:, :n_frames]),
        0.7 * _zscore(contrast[:, :n_frames]),
        1.4 * _zscore(rms_row),
        1.2 * _zscore(low_row),
    ])

    block_size = max(1, int(round(0.5 * sr / hop_length)))
    block_feats = _block_average(feats, block_size)
    n_blocks = block_feats.shape[1]

    if duration_sec >= 30.0:
        target_k = int(np.clip(round(duration_sec / 22.0), 3, 10))
    else:
        target_k = int(np.clip(round(duration_sec / 10.0), 2, 4))
    target_k = min(target_k, max(1, n_blocks))

    if target_k <= 1 or n_blocks <= 2:
        raw_bounds_ms = [0, duration_ms]
    else:
        bound_blocks = librosa.segment.agglomerative(block_feats, target_k)
        block_ms = (block_size * hop_length * 1000.0) / float(sr)
        raw_bounds_ms = [0]
        for b_idx in bound_blocks[1:]:
            t_ms = int(round(float(b_idx) * block_ms))
            snapped = _snap_to_beat(t_ms, beat_times_ms, max_snap_ms=1500)
            if 1000 < snapped < duration_ms - 1000:
                raw_bounds_ms.append(snapped)
        raw_bounds_ms.append(duration_ms)
        raw_bounds_ms = sorted(set(raw_bounds_ms))

    # Merge overly short slivers
    min_len_ms = 5500 if duration_ms >= 24000 else 2500
    bounds = list(raw_bounds_ms)
    changed = True
    while changed and len(bounds) > 2:
        changed = False
        for i in range(len(bounds) - 1):
            if bounds[i + 1] - bounds[i] < min_len_ms:
                if i == 0:
                    bounds.pop(1)
                elif i == len(bounds) - 2:
                    bounds.pop(-2)
                else:
                    # Drop the boundary that creates the smaller merge
                    left_span = bounds[i] - bounds[i - 1]
                    right_span = bounds[i + 2] - bounds[i + 1]
                    if left_span <= right_span:
                        bounds.pop(i)
                    else:
                        bounds.pop(i + 1)
                changed = True
                break

    all_onsets_ms = np.array(
        sorted(ev.raw_time_ms for lane_events in onsets_by_lane.values() for ev in lane_events),
        dtype=np.int64,
    )

    seg_rms: List[float] = []
    seg_low: List[float] = []
    seg_density: List[float] = []
    seg_mfcc: List[np.ndarray] = []

    for i in range(len(bounds) - 1):
        s_ms, e_ms = bounds[i], bounds[i + 1]
        mask = (frame_times_ms >= s_ms) & (frame_times_ms < e_ms)
        if not np.any(mask):
            idx0 = int(np.searchsorted(frame_times_ms, s_ms))
            idx0 = min(idx0, len(rms_env) - 1)
            mean_r = float(rms_env[idx0])
            mean_l = float(low_rms_env[idx0])
            mean_m = mfcc[:, min(idx0, mfcc.shape[1] - 1)]
        else:
            mean_r = float(np.mean(rms_env[mask]))
            mean_l = float(np.mean(low_rms_env[mask]))
            m_mask = mask[: mfcc.shape[1]]
            mean_m = np.mean(mfcc[:, m_mask], axis=1) if np.any(m_mask) else np.mean(mfcc, axis=1)

        seg_rms.append(mean_r)
        seg_low.append(mean_l)
        seg_mfcc.append(mean_m)

        cnt = int(np.sum((all_onsets_ms >= s_ms) & (all_onsets_ms < e_ms))) if all_onsets_ms.size else 0
        seg_density.append(cnt / max((e_ms - s_ms) / 1000.0, 0.25))

    max_r = max(max(seg_rms), 1e-6)
    max_l = max(max(seg_low), 1e-6)
    max_d = max(max(seg_density), 1e-6)

    intensities = [
        float(
            np.clip(
                0.45 * (r / max_r) + 0.25 * (l / max_l) + 0.30 * (d / max_d),
                0.05,
                1.0,
            )
        )
        for r, l, d in zip(seg_rms, seg_low, seg_density)
    ]

    n_sec = len(intensities)
    labels: List[str] = ["verse"] * n_sec
    if n_sec == 1:
        labels[0] = "drop" if intensities[0] >= 0.6 else "verse"
    else:
        mean_int = float(np.mean(intensities))
        labels[0] = "drop" if intensities[0] >= 0.88 and intensities[0] > mean_int + 0.15 else "intro"
        if n_sec >= 3 or intensities[-1] <= intensities[0] + 0.05:
            labels[-1] = "outro"

        mid_indices = [i for i in range(n_sec) if not (i == 0 and labels[0] == "intro") and not (i == n_sec - 1 and labels[-1] == "outro")]
        if mid_indices:
            peak_mid = max(intensities[i] for i in mid_indices)
            for i in mid_indices:
                prev_int = intensities[i - 1] if i > 0 else intensities[i]
                rise = intensities[i] - prev_int
                if intensities[i] >= peak_mid - 0.10 and (rise >= 0.14 or intensities[i] == peak_mid):
                    labels[i] = "drop"
                elif intensities[i] >= 0.56:
                    labels[i] = "hook"
                else:
                    # Check spectral similarity to another energetic mid section
                    is_repeat = False
                    for j in mid_indices:
                        if i != j and intensities[j] >= 0.60:
                            v1, v2 = seg_mfcc[i], seg_mfcc[j]
                            cos = float(np.dot(v1, v2) / (np.linalg.norm(v1) * np.linalg.norm(v2) + 1e-8))
                            if cos >= 0.90 and intensities[i] >= 0.48:
                                is_repeat = True
                                break
                    labels[i] = "hook" if is_repeat else "verse"

    return [
        Section(
            label=labels[i],
            start_ms=int(bounds[i]),
            end_ms=int(bounds[i + 1]),
            intensity=round(intensities[i], 4),
        )
        for i in range(n_sec)
    ]
