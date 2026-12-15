"""Data schema, serialization, nudge operations, and validation for beat maps."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

FORMAT_VERSION = 1
LANE_COUNT = 3
DIFFICULTIES: Tuple[str, ...] = ("easy", "normal", "hard")
VALID_NOTE_TYPES = {"tap", "hold"}
VALID_SECTION_LABELS = {"intro", "verse", "hook", "drop", "outro"}
MIN_HOLD_DURATION_MS = 150


@dataclass
class Note:
    """Single rhythm-game note placed in one of three lanes."""

    time_ms: int
    lane: int
    type: str = "tap"
    duration_ms: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        """Serialize note to a flat JSON-compatible dictionary."""
        data: Dict[str, Any] = {
            "time_ms": int(self.time_ms),
            "lane": int(self.lane),
            "type": str(self.type),
        }
        if self.type == "hold":
            dur = int(self.duration_ms if self.duration_ms is not None else MIN_HOLD_DURATION_MS)
            data["duration_ms"] = max(MIN_HOLD_DURATION_MS, dur)
        return data

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Note":
        """Deserialize a note from a dictionary."""
        note_type = str(data.get("type", "tap"))
        duration = data.get("duration_ms")
        if note_type == "hold":
            duration = int(duration if duration is not None else MIN_HOLD_DURATION_MS)
        else:
            duration = None
        return cls(
            time_ms=int(data["time_ms"]),
            lane=int(data["lane"]),
            type=note_type,
            duration_ms=duration,
        )

    def copy(self) -> "Note":
        """Return a shallow copy of this note."""
        return Note(
            time_ms=self.time_ms,
            lane=self.lane,
            type=self.type,
            duration_ms=self.duration_ms,
        )


@dataclass
class Section:
    """Contiguous song section with label and normalized intensity."""

    label: str
    start_ms: int
    end_ms: int
    intensity: float

    def to_dict(self) -> Dict[str, Any]:
        """Serialize section to a dictionary."""
        return {
            "label": str(self.label),
            "start_ms": int(self.start_ms),
            "end_ms": int(self.end_ms),
            "intensity": round(float(self.intensity), 4),
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Section":
        """Deserialize a section from a dictionary."""
        return cls(
            label=str(data["label"]),
            start_ms=int(data["start_ms"]),
            end_ms=int(data["end_ms"]),
            intensity=float(data["intensity"]),
        )


@dataclass
class OnsetEvent:
    """Detected spectral-band onset used internally for charting and debug overlays."""

    raw_time_ms: int
    lane: int
    strength: float
    sustain_ms: int = 0
    snapped_time_ms: Optional[int] = None
    was_snapped: bool = False

    @property
    def chart_time_ms(self) -> int:
        """Return snapped time if snapped, otherwise raw onset time."""
        return self.snapped_time_ms if self.snapped_time_ms is not None else self.raw_time_ms


@dataclass
class AnalysisDebugData:
    """Intermediate analysis products for the debug waveform view and logging."""

    waveform_times_ms: np.ndarray
    waveform_min: np.ndarray
    waveform_max: np.ndarray
    beat_times_ms: List[int]
    onsets_by_lane: Dict[int, List[OnsetEvent]]
    silence_mask: np.ndarray
    frame_times_ms: np.ndarray
    tempo: float
    tempo_confidence: float
    warnings: List[str] = field(default_factory=list)
    log_lines: List[str] = field(default_factory=list)


@dataclass
class BeatMap:
    """Complete multi-difficulty beat map ready for Godot 4 consumption."""

    title: str
    audio_file: str
    tempo: float
    tempo_confidence: float
    duration_ms: int
    offset_ms: int = 0
    sections: List[Section] = field(default_factory=list)
    difficulties: Dict[str, List[Note]] = field(
        default_factory=lambda: {diff: [] for diff in DIFFICULTIES}
    )
    format_version: int = FORMAT_VERSION

    def apply_nudge(self, delta_ms: int) -> None:
        """Shift all note timestamps across all difficulties by delta_ms.

        Notes are clamped to [0, duration_ms] and holds are trimmed if their tail
        would extend past duration_ms. Cumulative offset_ms is updated so the
        user can track or reset total applied shift, while Godot reads time_ms directly.
        """
        delta = int(delta_ms)
        if delta == 0:
            return
        self.offset_ms += delta
        max_ms = max(0, int(self.duration_ms))
        for diff in list(self.difficulties.keys()):
            shifted: List[Note] = []
            for note in self.difficulties[diff]:
                new_time = max(0, min(max_ms, int(note.time_ms) + delta))
                if note.type == "hold" and note.duration_ms is not None:
                    end_time = min(max_ms, new_time + int(note.duration_ms))
                    new_dur = end_time - new_time
                    if new_dur >= MIN_HOLD_DURATION_MS:
                        shifted.append(
                            Note(
                                time_ms=new_time,
                                lane=note.lane,
                                type="hold",
                                duration_ms=new_dur,
                            )
                        )
                    else:
                        shifted.append(Note(time_ms=new_time, lane=note.lane, type="tap"))
                else:
                    shifted.append(Note(time_ms=new_time, lane=note.lane, type="tap"))
            shifted.sort(key=lambda n: (n.time_ms, n.lane))
            self.difficulties[diff] = shifted

    def to_dict(self) -> Dict[str, Any]:
        """Serialize beat map to a flat JSON-ready dictionary."""
        return {
            "format_version": int(self.format_version),
            "title": str(self.title),
            "audio_file": str(self.audio_file),
            "tempo": round(float(self.tempo), 2),
            "tempo_confidence": round(float(self.tempo_confidence), 4),
            "duration_ms": int(self.duration_ms),
            "offset_ms": int(self.offset_ms),
            "sections": [sec.to_dict() for sec in self.sections],
            "difficulties": {
                diff: [
                    note.to_dict()
                    for note in sorted(self.difficulties.get(diff, []), key=lambda n: (n.time_ms, n.lane))
                ]
                for diff in DIFFICULTIES
            },
        }

    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "BeatMap":
        """Deserialize a beat map from a parsed JSON dictionary."""
        raw_diffs = data.get("difficulties", {})
        diffs: Dict[str, List[Note]] = {}
        for diff in DIFFICULTIES:
            notes = [Note.from_dict(item) for item in raw_diffs.get(diff, [])]
            notes.sort(key=lambda n: (n.time_ms, n.lane))
            diffs[diff] = notes

        sections = [Section.from_dict(item) for item in data.get("sections", [])]
        return cls(
            format_version=int(data.get("format_version", FORMAT_VERSION)),
            title=str(data.get("title", "untitled")),
            audio_file=str(data.get("audio_file", "")),
            tempo=float(data.get("tempo", 120.0)),
            tempo_confidence=float(data.get("tempo_confidence", 0.0)),
            duration_ms=int(data.get("duration_ms", 0)),
            offset_ms=int(data.get("offset_ms", 0)),
            sections=sections,
            difficulties=diffs,
        )

    def save_json(self, path: str | Path) -> Path:
        """Write beat map JSON to disk with readable indentation."""
        out_path = Path(path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        with out_path.open("w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=2)
            fh.write("\n")
        return out_path

    @classmethod
    def load_json(cls, path: str | Path) -> "BeatMap":
        """Read and deserialize a beat map JSON file from disk."""
        in_path = Path(path)
        with in_path.open("r", encoding="utf-8") as fh:
            data = json.load(fh)
        return cls.from_dict(data)


def validate_beatmap(beatmap: BeatMap) -> List[str]:
    """Validate structural invariants on a BeatMap; return list of error strings."""
    errors: List[str] = []
    if beatmap.format_version != FORMAT_VERSION:
        errors.append(f"Unsupported format_version: {beatmap.format_version}")
    if beatmap.duration_ms <= 0:
        errors.append("duration_ms must be positive")
    if beatmap.tempo <= 0:
        errors.append("tempo must be positive")
    if not (0.0 <= beatmap.tempo_confidence <= 1.0):
        errors.append("tempo_confidence must be in [0.0, 1.0]")

    for idx, sec in enumerate(beatmap.sections):
        if sec.label not in VALID_SECTION_LABELS:
            errors.append(f"Section {idx} has invalid label: {sec.label!r}")
        if sec.start_ms < 0 or sec.end_ms > beatmap.duration_ms or sec.start_ms >= sec.end_ms:
            errors.append(
                f"Section {idx} has invalid bounds [{sec.start_ms}, {sec.end_ms}] for duration {beatmap.duration_ms}"
            )
        if not (0.0 <= sec.intensity <= 1.0):
            errors.append(f"Section {idx} intensity out of [0, 1]: {sec.intensity}")

    for diff in DIFFICULTIES:
        if diff not in beatmap.difficulties:
            errors.append(f"Missing difficulty: {diff}")
            continue
        prev_time = -1
        for idx, note in enumerate(beatmap.difficulties[diff]):
            if note.lane < 0 or note.lane >= LANE_COUNT:
                errors.append(f"{diff}[{idx}] invalid lane {note.lane}")
            if note.type not in VALID_NOTE_TYPES:
                errors.append(f"{diff}[{idx}] invalid type {note.type!r}")
            if note.time_ms < 0 or note.time_ms > beatmap.duration_ms:
                errors.append(f"{diff}[{idx}] time_ms {note.time_ms} out of bounds")
            if note.time_ms < prev_time:
                errors.append(f"{diff}[{idx}] notes are not sorted by time_ms")
            prev_time = note.time_ms
            if note.type == "hold":
                if note.duration_ms is None or note.duration_ms < MIN_HOLD_DURATION_MS:
                    errors.append(f"{diff}[{idx}] hold duration_ms invalid: {note.duration_ms}")
                elif note.time_ms + note.duration_ms > beatmap.duration_ms:
                    errors.append(f"{diff}[{idx}] hold tail exceeds duration_ms")
    return errors
