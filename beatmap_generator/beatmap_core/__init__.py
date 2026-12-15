"""Pure-Python audio analysis and beat map generation core for Deep Cuts."""

from .pipeline import analyze_track
from .schema import (
    DIFFICULTIES,
    FORMAT_VERSION,
    LANE_COUNT,
    VALID_NOTE_TYPES,
    VALID_SECTION_LABELS,
    AnalysisDebugData,
    BeatMap,
    Note,
    OnsetEvent,
    Section,
    validate_beatmap,
)

__all__ = [
    "DIFFICULTIES",
    "FORMAT_VERSION",
    "LANE_COUNT",
    "VALID_NOTE_TYPES",
    "VALID_SECTION_LABELS",
    "AnalysisDebugData",
    "BeatMap",
    "Note",
    "OnsetEvent",
    "Section",
    "analyze_track",
    "validate_beatmap",
]
