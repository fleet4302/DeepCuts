"""Scrolling 3-lane rhythm highway preview with click/drag note editing and undo/redo."""

from __future__ import annotations

from bisect import bisect_left
from typing import Callable, List, Optional, Tuple

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QWidget

from beatmap_core.schema import MIN_HOLD_DURATION_MS, Note, Section
from gui.theme import LANE_COLORS, LANE_NAMES, SECTION_COLORS


class HighwayWidget(QWidget):
    """Real-time scrolling 3-lane note highway with interactive click-to-add/delete editing."""

    notes_changed = Signal()
    status_message = Signal(str)

    def __init__(self, parent: Optional[QWidget] = None) -> None:
        super().__init__(parent)
        self.setMinimumSize(360, 420)
        self.setMouseTracking(True)

        self._notes: List[Note] = []
        self._note_times: List[int] = []
        self._beat_times_ms: List[int] = []
        self._sections: List[Section] = []
        self._duration_ms: int = 0
        self._current_ms: int = 0
        self._px_per_sec: float = 420.0
        self._hit_y_ratio: float = 0.82

        self._undo_stack: List[List[Note]] = []
        self._redo_stack: List[List[Note]] = []

        # Drag-to-create-hold state
        self._drag_active: bool = False
        self._drag_lane: int = 0
        self._drag_start_ms: int = 0
        self._drag_cur_ms: int = 0
        self._hover_pos: Optional[Tuple[int, int]] = None  # (lane, time_ms)

        self._time_provider: Optional[Callable[[], int]] = None

    def set_time_provider(self, provider: Callable[[], int]) -> None:
        """Bind callable returning current playback time in ms."""
        self._time_provider = provider

    def set_scroll_speed(self, px_per_sec: float) -> None:
        """Adjust vertical highway scroll speed in pixels/second."""
        self._px_per_sec = max(160.0, min(900.0, float(px_per_sec)))
        self.update()

    def set_current_ms(self, ms: int) -> None:
        """Update playback time cursor and repaint."""
        self._current_ms = max(0, int(ms))
        self.update()

    def set_chart_data(
        self,
        notes: List[Note],
        duration_ms: int,
        beat_times_ms: Optional[List[int]] = None,
        sections: Optional[List[Section]] = None,
        clear_history: bool = True,
    ) -> None:
        """Load notes, beat markers, and sections into the highway view."""
        self._notes = [n.copy() for n in sorted(notes, key=lambda x: (x.time_ms, x.lane))]
        self._rebuild_time_index()
        self._duration_ms = max(0, int(duration_ms))
        self._beat_times_ms = list(beat_times_ms or [])
        self._sections = list(sections or [])
        if clear_history:
            self._undo_stack.clear()
            self._redo_stack.clear()
        self.update()

    def export_notes(self) -> List[Note]:
        """Return a deep-copied sorted list of current highway notes."""
        return [n.copy() for n in sorted(self._notes, key=lambda x: (x.time_ms, x.lane))]

    def _rebuild_time_index(self) -> None:
        self._notes.sort(key=lambda n: (n.time_ms, n.lane))
        self._note_times = [n.time_ms for n in self._notes]

    def _push_undo(self) -> None:
        self._undo_stack.append([n.copy() for n in self._notes])
        if len(self._undo_stack) > 64:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    def undo(self) -> bool:
        """Revert the last manual note edit."""
        if not self._undo_stack:
            return False
        self._redo_stack.append([n.copy() for n in self._notes])
        self._notes = self._undo_stack.pop()
        self._rebuild_time_index()
        self.notes_changed.emit()
        self.update()
        return True

    def redo(self) -> bool:
        """Re-apply an undone manual note edit."""
        if not self._redo_stack:
            return False
        self._undo_stack.append([n.copy() for n in self._notes])
        self._notes = self._redo_stack.pop()
        self._rebuild_time_index()
        self.notes_changed.emit()
        self.update()
        return True

    # --- Geometry helpers ---
    def _highway_bounds(self) -> Tuple[float, float, float, float]:
        """Return (left_x, lane_width, hit_y, highway_width)."""
        pad = max(24.0, self.width() * 0.14)
        hw_width = max(180.0, self.width() - 2.0 * pad)
        hw_width = min(hw_width, 460.0)
        left_x = 0.5 * (self.width() - hw_width)
        lane_w = hw_width / 3.0
        hit_y = self.height() * self._hit_y_ratio
        return left_x, lane_w, hit_y, hw_width

    def _time_to_y(self, time_ms: int, cur_ms: int, hit_y: float) -> float:
        dt_sec = (time_ms - cur_ms) / 1000.0
        return hit_y - dt_sec * self._px_per_sec

    def _y_to_time(self, y: float, cur_ms: int, hit_y: float) -> int:
        dt_sec = (hit_y - y) / self._px_per_sec
        t_ms = int(round(cur_ms + dt_sec * 1000.0))
        if self._duration_ms > 0:
            t_ms = max(0, min(self._duration_ms, t_ms))
        else:
            t_ms = max(0, t_ms)
        return t_ms

    def _pos_to_lane_time(self, x: float, y: float, cur_ms: int) -> Optional[Tuple[int, int]]:
        left_x, lane_w, hit_y, hw_width = self._highway_bounds()
        if x < left_x or x > left_x + hw_width:
            return None
        lane = int((x - left_x) // lane_w)
        lane = max(0, min(2, lane))
        time_ms = self._y_to_time(y, cur_ms, hit_y)
        return lane, time_ms

    def _find_note_near(self, lane: int, time_ms: int, cur_ms: int) -> Optional[int]:
        """Return index of a note in `lane` visually close to click (within ~16 px)."""
        tol_ms = max(24, int(round((16.0 / self._px_per_sec) * 1000.0)))
        for idx, note in enumerate(self._notes):
            if note.lane != lane:
                continue
            if abs(note.time_ms - time_ms) <= tol_ms:
                return idx
            if note.type == "hold" and note.duration_ms:
                if note.time_ms - tol_ms <= time_ms <= note.time_ms + note.duration_ms + tol_ms:
                    return idx
        return None

    # --- Public edit helpers (also usable in tests) ---
    def add_or_delete_at(self, lane: int, time_ms: int, duration_ms: Optional[int] = None) -> str:
        """Delete an existing note near (lane, time_ms), or add a tap/hold note there."""
        if self._duration_ms > 0:
            time_ms = max(0, min(self._duration_ms, int(time_ms)))
        cur_ms = self._current_ms
        existing_idx = self._find_note_near(lane, time_ms, cur_ms)
        if existing_idx is not None:
            self._push_undo()
            removed = self._notes.pop(existing_idx)
            self._rebuild_time_index()
            self.notes_changed.emit()
            self.update()
            self.status_message.emit(f"Deleted {removed.type} note on lane {removed.lane} @ {removed.time_ms} ms")
            return "deleted"

        self._push_undo()
        if duration_ms is not None and duration_ms >= MIN_HOLD_DURATION_MS:
            dur = int(duration_ms)
            if self._duration_ms > 0:
                dur = min(dur, max(0, self._duration_ms - time_ms))
            if dur >= MIN_HOLD_DURATION_MS:
                note = Note(time_ms=time_ms, lane=lane, type="hold", duration_ms=dur)
            else:
                note = Note(time_ms=time_ms, lane=lane, type="tap")
        else:
            note = Note(time_ms=time_ms, lane=lane, type="tap")
        self._notes.append(note)
        self._rebuild_time_index()
        self.notes_changed.emit()
        self.update()
        self.status_message.emit(f"Added {note.type} note on lane {note.lane} @ {note.time_ms} ms")
        return "added"

    def toggle_hold_at(self, lane: int, time_ms: int, default_hold_ms: int = 350) -> bool:
        """Toggle an existing note near (lane, time_ms) between tap and hold."""
        idx = self._find_note_near(lane, time_ms, self._current_ms)
        if idx is None:
            return False
        self._push_undo()
        note = self._notes[idx]
        if note.type == "hold":
            self._notes[idx] = Note(time_ms=note.time_ms, lane=note.lane, type="tap")
        else:
            dur = default_hold_ms
            if self._duration_ms > 0:
                dur = min(dur, max(0, self._duration_ms - note.time_ms))
            if dur >= MIN_HOLD_DURATION_MS:
                self._notes[idx] = Note(time_ms=note.time_ms, lane=note.lane, type="hold", duration_ms=dur)
        self._rebuild_time_index()
        self.notes_changed.emit()
        self.update()
        return True

    # --- Mouse events ---
    def mousePressEvent(self, event: QMouseEvent) -> None:
        if self._duration_ms <= 0:
            return
        cur_ms = self._time_provider() if self._time_provider is not None else self._current_ms
        self._current_ms = cur_ms
        mapped = self._pos_to_lane_time(event.position().x(), event.position().y(), cur_ms)
        if mapped is None:
            return
        lane, time_ms = mapped

        if event.button() == Qt.MouseButton.RightButton:
            if self.toggle_hold_at(lane, time_ms):
                self.status_message.emit(f"Toggled tap/hold on lane {lane}")
            return

        if event.button() == Qt.MouseButton.LeftButton:
            existing_idx = self._find_note_near(lane, time_ms, cur_ms)
            if existing_idx is not None:
                self.add_or_delete_at(lane, time_ms)
                return
            self._drag_active = True
            self._drag_lane = lane
            self._drag_start_ms = time_ms
            self._drag_cur_ms = time_ms
            self.update()

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        cur_ms = self._time_provider() if self._time_provider is not None else self._current_ms
        mapped = self._pos_to_lane_time(event.position().x(), event.position().y(), cur_ms)
        self._hover_pos = mapped
        if self._drag_active and mapped is not None:
            self._drag_cur_ms = mapped[1]
        self.update()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton and self._drag_active:
            self._drag_active = False
            start_ms = min(self._drag_start_ms, self._drag_cur_ms)
            end_ms = max(self._drag_start_ms, self._drag_cur_ms)
            span_ms = end_ms - start_ms
            if span_ms >= MIN_HOLD_DURATION_MS:
                self.add_or_delete_at(self._drag_lane, start_ms, duration_ms=span_ms)
            else:
                self.add_or_delete_at(self._drag_lane, self._drag_start_ms)
            self.update()

    def leaveEvent(self, event) -> None:
        self._hover_pos = None
        self.update()

    # --- Painting ---
    def _current_section(self, ms: int) -> Optional[Section]:
        for sec in self._sections:
            if sec.start_ms <= ms < sec.end_ms:
                return sec
        return None

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.fillRect(self.rect(), QColor("#0B0D11"))

        left_x, lane_w, hit_y, hw_width = self._highway_bounds()
        cur_ms = self._current_ms
        top_ms = int(cur_ms + (hit_y / self._px_per_sec) * 1000.0) + 1600
        bottom_ms = max(0, int(cur_ms - ((self.height() - hit_y) / self._px_per_sec) * 1000.0) - 200)

        # Highway lane backgrounds
        for lane in range(3):
            lx = left_x + lane * lane_w
            bg = QColor("#12161E") if lane % 2 == 0 else QColor("#10141B")
            painter.fillRect(QRectF(lx, 0.0, lane_w, self.height()), bg)

        # Subtle outer rails and lane dividers
        painter.setPen(QPen(QColor("#273040"), 1.5))
        for i in range(4):
            x = left_x + i * lane_w
            painter.drawLine(int(x), 0, int(x), self.height())

        # Beat grid lines
        if self._beat_times_ms:
            b_idx = bisect_left(self._beat_times_ms, bottom_ms)
            painter.setPen(QPen(QColor(255, 255, 255, 26), 1))
            while b_idx < len(self._beat_times_ms):
                bt = self._beat_times_ms[b_idx]
                if bt > top_ms:
                    break
                by = self._time_to_y(bt, cur_ms, hit_y)
                if 0 <= by <= self.height():
                    painter.drawLine(int(left_x), int(by), int(left_x + hw_width), int(by))
                b_idx += 1

        # Hit line glow + bar
        painter.fillRect(QRectF(left_x, hit_y - 4.0, hw_width, 8.0), QColor(124, 255, 107, 36))
        painter.setPen(QPen(QColor("#7CFF6B"), 2.5))
        painter.drawLine(int(left_x), int(hit_y), int(left_x + hw_width), int(hit_y))

        # Lane receptors on hit line
        for lane in range(3):
            col = QColor(LANE_COLORS[lane])
            col.setAlpha(150)
            painter.setPen(QPen(col, 1.5))
            rx = left_x + lane * lane_w + 10
            rw = lane_w - 20
            painter.drawRoundedRect(QRectF(rx, hit_y - 9.0, rw, 18.0), 4.0, 4.0)

        # Visible notes via binary search
        start_idx = max(0, bisect_left(self._note_times, max(0, bottom_ms - 1800)))
        for idx in range(start_idx, len(self._notes)):
            note = self._notes[idx]
            if note.time_ms > top_ms:
                break
            col = QColor(LANE_COLORS[note.lane])
            nx = left_x + note.lane * lane_w + 12.0
            nw = lane_w - 24.0
            head_y = self._time_to_y(note.time_ms, cur_ms, hit_y)

            # Active flash if crossing hit line during playback
            is_hitting = abs(note.time_ms - cur_ms) <= 45

            if note.type == "hold" and note.duration_ms:
                tail_y = self._time_to_y(note.time_ms + note.duration_ms, cur_ms, hit_y)
                if tail_y > self.height() + 20 or head_y < -20:
                    continue
                top_y = min(head_y, tail_y)
                bot_y = max(head_y, tail_y)
                body_color = QColor(col)
                body_color.setAlpha(105)
                painter.fillRect(
                    QRectF(nx + nw * 0.22, top_y, nw * 0.56, max(4.0, bot_y - top_y)),
                    body_color,
                )
                painter.setPen(QPen(col, 1.2))
                painter.drawRect(QRectF(nx + nw * 0.22, top_y, nw * 0.56, max(4.0, bot_y - top_y)))

            if -20 <= head_y <= self.height() + 20:
                fill = QColor("#FFFFFF") if is_hitting else col
                painter.setBrush(fill)
                painter.setPen(QPen(QColor("#0B0D11"), 1.2))
                painter.drawRoundedRect(QRectF(nx, head_y - 8.0, nw, 16.0), 4.0, 4.0)
                painter.setBrush(Qt.BrushStyle.NoBrush)

        # Drag preview for creating a hold note
        if self._drag_active:
            s_ms = min(self._drag_start_ms, self._drag_cur_ms)
            e_ms = max(self._drag_start_ms, self._drag_cur_ms)
            y0 = self._time_to_y(s_ms, cur_ms, hit_y)
            y1 = self._time_to_y(e_ms, cur_ms, hit_y)
            nx = left_x + self._drag_lane * lane_w + 12.0
            nw = lane_w - 24.0
            preview_col = QColor(LANE_COLORS[self._drag_lane])
            preview_col.setAlpha(140)
            painter.setPen(QPen(preview_col, 2.0, Qt.PenStyle.DashLine))
            painter.drawRoundedRect(QRectF(nx, min(y0, y1) - 6.0, nw, max(12.0, abs(y0 - y1) + 12.0)), 4.0, 4.0)

        # Hover placement guide
        elif self._hover_pos is not None and self._duration_ms > 0:
            h_lane, h_ms = self._hover_pos
            hy = self._time_to_y(h_ms, cur_ms, hit_y)
            nx = left_x + h_lane * lane_w + 12.0
            nw = lane_w - 24.0
            hc = QColor(LANE_COLORS[h_lane])
            hc.setAlpha(70)
            painter.setPen(QPen(hc, 1.5, Qt.PenStyle.DotLine))
            painter.drawRoundedRect(QRectF(nx, hy - 8.0, nw, 16.0), 4.0, 4.0)

        # Lane labels at bottom
        font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
        painter.setFont(font)
        for lane in range(3):
            lx = left_x + lane * lane_w
            painter.setPen(QColor(LANE_COLORS[lane]))
            painter.drawText(
                QRectF(lx, hit_y + 16.0, lane_w, 24.0),
                Qt.AlignmentFlag.AlignCenter,
                LANE_NAMES[lane],
            )

        # Current section badge (top-left of highway)
        sec = self._current_section(cur_ms)
        if sec is not None:
            badge_col = QColor(SECTION_COLORS.get(sec.label, "#2D3644"))
            badge_col.setAlpha(210)
            badge_rect = QRectF(left_x + 8.0, 10.0, 168.0, 24.0)
            painter.fillRect(badge_rect, badge_col)
            painter.setPen(QColor("#E6EDF3"))
            painter.drawText(
                badge_rect,
                Qt.AlignmentFlag.AlignCenter,
                f"{sec.label.upper()}  ({sec.intensity:.2f})",
            )

        if self._duration_ms <= 0:
            painter.setPen(QColor("#8B949E"))
            painter.drawText(
                self.rect(),
                Qt.AlignmentFlag.AlignCenter,
                "Drop an audio file (.mp3, .wav, .flac, .ogg)\nand click Generate to build a beat map",
            )
