"""Debug waveform widget showing spectral onsets, sections, and playhead seeking."""

from __future__ import annotations

from typing import List, Optional

import numpy as np
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen, QWheelEvent
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollBar,
    QVBoxLayout,
    QWidget,
)

from beatmap_core.schema import AnalysisDebugData, Note, Section
from gui.theme import LANE_COLORS, SECTION_COLORS


class _WaveformCanvas(QWidget):
    """Inner painted canvas rendering zoomed waveform, sections, and onset ticks."""

    seek_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumHeight(140)
        self._debug: Optional[AnalysisDebugData] = None
        self._sections: List[Section] = []
        self._chart_notes: List[Note] = []
        self._duration_ms: int = 0
        self._current_ms: int = 0
        self._zoom: float = 1.0
        self._view_start_ms: int = 0
        self._mode: str = "onsets"  # "onsets" or "notes"

    def set_data(
        self,
        debug: Optional[AnalysisDebugData],
        sections: List[Section],
        chart_notes: List[Note],
        duration_ms: int,
    ) -> None:
        self._debug = debug
        self._sections = list(sections)
        self._chart_notes = list(chart_notes)
        self._duration_ms = max(0, int(duration_ms))
        self.update()

    def set_chart_notes(self, notes: List[Note]) -> None:
        self._chart_notes = list(notes)
        self.update()

    def set_sections(self, sections: List[Section]) -> None:
        self._sections = list(sections)
        self.update()

    def set_current_ms(self, ms: int) -> None:
        self._current_ms = max(0, int(ms))
        self.update()

    def set_mode(self, mode: str) -> None:
        self._mode = mode
        self.update()

    def set_view(self, zoom: float, view_start_ms: int) -> None:
        self._zoom = max(1.0, min(32.0, float(zoom)))
        self._view_start_ms = max(0, int(view_start_ms))
        self.update()

    def _window_bounds(self) -> tuple[int, int]:
        if self._duration_ms <= 0:
            return 0, 1
        span = max(500, int(round(self._duration_ms / self._zoom)))
        start = min(self._view_start_ms, max(0, self._duration_ms - span))
        return start, start + span

    def _ms_to_x(self, ms: int, start_ms: int, end_ms: int) -> float:
        span = max(1, end_ms - start_ms)
        return ((ms - start_ms) / float(span)) * self.width()

    def _x_to_ms(self, x: float) -> int:
        start_ms, end_ms = self._window_bounds()
        frac = max(0.0, min(1.0, x / max(1.0, float(self.width()))))
        return int(round(start_ms + frac * (end_ms - start_ms)))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._duration_ms <= 0:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            self.seek_requested.emit(self._x_to_ms(event.position().x()))

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor("#0E1116"))
        w = float(self.width())
        h = float(self.height())

        if self._duration_ms <= 0:
            painter.setPen(QColor("#8B949E"))
            painter.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "Debug waveform overlay appears after analysis")
            return

        start_ms, end_ms = self._window_bounds()
        header_h = 20.0
        wave_top = header_h
        wave_h = max(40.0, h - header_h)
        mid_y = wave_top + wave_h * 0.5

        # 1. Section background bands + labels
        font = QFont("Segoe UI", 8, QFont.Weight.DemiBold)
        painter.setFont(font)
        for sec in self._sections:
            if sec.end_ms < start_ms or sec.start_ms > end_ms:
                continue
            x0 = max(0.0, self._ms_to_x(sec.start_ms, start_ms, end_ms))
            x1 = min(w, self._ms_to_x(sec.end_ms, start_ms, end_ms))
            col = QColor(SECTION_COLORS.get(sec.label, "#2D3644"))
            col.setAlpha(75)
            painter.fillRect(QRectF(x0, wave_top, max(1.0, x1 - x0), wave_h), col)
            header_col = QColor(SECTION_COLORS.get(sec.label, "#2D3644"))
            header_col.setAlpha(180)
            painter.fillRect(QRectF(x0, 0.0, max(1.0, x1 - x0), header_h), header_col)
            painter.setPen(QColor("#232A36"))
            painter.drawLine(int(x0), 0, int(x0), int(h))
            if x1 - x0 >= 44.0:
                painter.setPen(QColor("#E6EDF3"))
                painter.drawText(
                    QRectF(x0 + 4.0, 0.0, x1 - x0 - 6.0, header_h),
                    Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                    f"{sec.label} ({sec.intensity:.2f})",
                )

        # 2. Waveform envelope
        if self._debug is not None and len(self._debug.waveform_times_ms) > 0:
            times = self._debug.waveform_times_ms
            mins = self._debug.waveform_min
            maxs = self._debug.waveform_max
            i0 = max(0, int(np.searchsorted(times, start_ms)) - 1)
            i1 = min(len(times), int(np.searchsorted(times, end_ms)) + 1)

            painter.setPen(QPen(QColor("#3C4859"), 1.0))
            step = max(1, (i1 - i0) // max(1, int(w * 2)))
            amp = wave_h * 0.44
            for idx in range(i0, i1, step):
                x = self._ms_to_x(int(times[idx]), start_ms, end_ms)
                y_hi = mid_y - float(maxs[idx]) * amp
                y_lo = mid_y - float(mins[idx]) * amp
                painter.drawLine(int(x), int(y_hi), int(x), int(y_lo))

            # Beat grid ticks along bottom
            painter.setPen(QPen(QColor(255, 255, 255, 45), 1.0))
            for bt in self._debug.beat_times_ms:
                if bt < start_ms:
                    continue
                if bt > end_ms:
                    break
                bx = self._ms_to_x(bt, start_ms, end_ms)
                painter.drawLine(int(bx), int(h - 10), int(bx), int(h))

        # 3. Lane onset or note ticks (3 horizontal bands across waveform height)
        band_h = wave_h / 3.0
        if self._mode == "onsets" and self._debug is not None:
            for lane in range(3):
                col = QColor(LANE_COLORS[lane])
                y_top = wave_top + lane * band_h + 2.0
                y_bot = y_top + band_h - 4.0
                for ev in self._debug.onsets_by_lane.get(lane, []):
                    t_ms = ev.raw_time_ms
                    if t_ms < start_ms or t_ms > end_ms:
                        continue
                    tx = self._ms_to_x(t_ms, start_ms, end_ms)
                    c = QColor(col)
                    c.setAlpha(int(120 + 135 * ev.strength))
                    pen_style = Qt.PenStyle.SolidLine if ev.was_snapped else Qt.PenStyle.DashLine
                    painter.setPen(QPen(c, 1.5, pen_style))
                    painter.drawLine(int(tx), int(y_top), int(tx), int(y_bot))
        else:
            for note in self._chart_notes:
                if note.time_ms < start_ms or note.time_ms > end_ms:
                    continue
                col = QColor(LANE_COLORS[note.lane])
                y_top = wave_top + note.lane * band_h + 2.0
                y_bot = y_top + band_h - 4.0
                tx = self._ms_to_x(note.time_ms, start_ms, end_ms)
                painter.setPen(QPen(col, 2.0))
                painter.drawLine(int(tx), int(y_top), int(tx), int(y_bot))
                if note.type == "hold" and note.duration_ms:
                    ex = self._ms_to_x(min(end_ms, note.time_ms + note.duration_ms), start_ms, end_ms)
                    bar_col = QColor(col)
                    bar_col.setAlpha(85)
                    painter.fillRect(QRectF(tx, y_top + 4.0, max(2.0, ex - tx), max(4.0, band_h - 12.0)), bar_col)

        # 4. Playhead
        if start_ms <= self._current_ms <= end_ms:
            px = self._ms_to_x(self._current_ms, start_ms, end_ms)
            painter.setPen(QPen(QColor("#FFFFFF"), 1.8))
            painter.drawLine(int(px), 0, int(px), int(h))


class DebugWaveformWidget(QWidget):
    """Composite debug panel with zoom/pan controls and onset/note overlay mode."""

    seek_requested = Signal(int)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self._duration_ms: int = 0
        self._zoom: float = 1.0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)
        title = QLabel("Debug Waveform Overlay")
        title.setStyleSheet("font-weight: 600; color: #E6EDF3;")
        toolbar.addWidget(title)

        self._mode_combo = QComboBox()
        self._mode_combo.addItem("Detected Onsets (solid=snapped, dashed=swung)", "onsets")
        self._mode_combo.addItem("Charted Notes (active difficulty)", "notes")
        self._mode_combo.currentIndexChanged.connect(self._on_mode_changed)
        toolbar.addWidget(self._mode_combo)

        toolbar.addStretch(1)

        zoom_out_btn = QPushButton("-")
        zoom_out_btn.setFixedWidth(26)
        zoom_out_btn.clicked.connect(lambda: self._adjust_zoom(0.67))
        zoom_in_btn = QPushButton("+")
        zoom_in_btn.setFixedWidth(26)
        zoom_in_btn.clicked.connect(lambda: self._adjust_zoom(1.5))
        zoom_reset_btn = QPushButton("1x")
        zoom_reset_btn.setFixedWidth(34)
        zoom_reset_btn.clicked.connect(lambda: self.set_zoom(1.0))

        self._zoom_lbl = QLabel("1.0x")
        self._zoom_lbl.setStyleSheet("color: #8B949E;")
        toolbar.addWidget(QLabel("Zoom:"))
        toolbar.addWidget(zoom_out_btn)
        toolbar.addWidget(self._zoom_lbl)
        toolbar.addWidget(zoom_in_btn)
        toolbar.addWidget(zoom_reset_btn)
        layout.addLayout(toolbar)

        self._canvas = _WaveformCanvas(self)
        self._canvas.seek_requested.connect(self.seek_requested.emit)
        layout.addWidget(self._canvas, 1)

        self._scroll = QScrollBar(Qt.Orientation.Horizontal, self)
        self._scroll.setEnabled(False)
        self._scroll.valueChanged.connect(self._on_scroll)
        layout.addWidget(self._scroll)

    def set_data(
        self,
        debug: Optional[AnalysisDebugData],
        sections: List[Section],
        chart_notes: List[Note],
        duration_ms: int,
    ) -> None:
        self._duration_ms = max(0, int(duration_ms))
        self._canvas.set_data(debug, sections, chart_notes, duration_ms)
        self.set_zoom(1.0)

    def set_chart_notes(self, notes: List[Note]) -> None:
        self._canvas.set_chart_notes(notes)

    def set_sections(self, sections: List[Section]) -> None:
        self._canvas.set_sections(sections)

    def set_current_ms(self, ms: int) -> None:
        self._canvas.set_current_ms(ms)

    def _on_mode_changed(self) -> None:
        mode = self._mode_combo.currentData() or "onsets"
        self._canvas.set_mode(str(mode))

    def _adjust_zoom(self, factor: float) -> None:
        self.set_zoom(self._zoom * factor)

    def set_zoom(self, zoom: float) -> None:
        self._zoom = max(1.0, min(32.0, float(zoom)))
        self._zoom_lbl.setText(f"{self._zoom:.1f}x")
        if self._duration_ms <= 0 or self._zoom <= 1.01:
            self._scroll.setEnabled(False)
            self._scroll.setRange(0, 0)
            self._canvas.set_view(1.0, 0)
            return
        span = max(500, int(round(self._duration_ms / self._zoom)))
        max_start = max(0, self._duration_ms - span)
        self._scroll.setEnabled(max_start > 0)
        self._scroll.setPageStep(span)
        self._scroll.setRange(0, max_start)
        self._canvas.set_view(self._zoom, self._scroll.value())

    def _on_scroll(self, val: int) -> None:
        self._canvas.set_view(self._zoom, val)

    def wheelEvent(self, event: QWheelEvent) -> None:
        delta = event.angleDelta().y()
        if delta > 0:
            self._adjust_zoom(1.25)
        elif delta < 0:
            self._adjust_zoom(0.8)
        event.accept()
