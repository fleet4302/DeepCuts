"""Main desktop window for Deep Cuts Beat Map Generator."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import List, Optional

from PySide6.QtCore import Qt, QThread, QTimer, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QSlider,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from beatmap_core import DIFFICULTIES, AnalysisDebugData, BeatMap
from beatmap_core.audio_io import SUPPORTED_EXTENSIONS, AudioData, load_audio
from beatmap_core.pipeline import analyze_audio_data, compute_waveform_peaks
from beatmap_core.tempo import LOW_CONFIDENCE_THRESHOLD
from cli import process_batch
from gui.audio_player import AudioPlayer
from gui.debug_waveform_widget import DebugWaveformWidget
from gui.highway_widget import HighwayWidget
from gui.theme import APP_STYLESHEET


class _AnalyzeWorker(QThread):
    """Background worker running beat map analysis without blocking the GUI thread."""

    progress = Signal(int, str)
    finished_ok = Signal(object, object, object)  # AudioData, BeatMap, AnalysisDebugData
    failed = Signal(str)

    def __init__(self, audio_path: Path, cached_audio: Optional[AudioData] = None) -> None:
        super().__init__()
        self._audio_path = audio_path
        self._cached_audio = cached_audio

    def run(self) -> None:
        try:
            audio = self._cached_audio
            if audio is None:
                self.progress.emit(5, f"Loading {self._audio_path.name}...")
                audio = load_audio(self._audio_path)
            beatmap, debug = analyze_audio_data(
                audio,
                progress_cb=lambda pct, msg: self.progress.emit(pct, msg),
            )
            self.finished_ok.emit(audio, beatmap, debug)
        except Exception as exc:
            self.failed.emit(str(exc))


class _BatchWorker(QThread):
    """Background worker running folder batch generation."""

    log_line = Signal(str)
    finished_batch = Signal(int, int, int)  # generated, skipped, failed

    def __init__(self, folder: Path, export_ogg: bool, overwrite: bool) -> None:
        super().__init__()
        self._folder = folder
        self._export_ogg = export_ogg
        self._overwrite = overwrite

    def run(self) -> None:
        results = process_batch(
            input_path=self._folder,
            output_dir=None,
            export_ogg=self._export_ogg,
            recursive=False,
            overwrite=self._overwrite,
            log_cb=lambda msg: self.log_line.emit(msg),
        )
        gen = sum(1 for r in results if not r.skipped and r.error is None)
        skip = sum(1 for r in results if r.skipped)
        err = sum(1 for r in results if r.error is not None)
        self.finished_batch.emit(gen, skip, err)


def _fmt_mmss(ms: int) -> str:
    sec = max(0, int(ms)) // 1000
    m, s = divmod(sec, 60)
    rem = max(0, int(ms)) % 1000
    return f"{m:02d}:{s:02d}.{rem:03d}"


class MainWindow(QMainWindow):
    """Main desktop window with drag-and-drop, 3-lane highway, nudge, editing, and debug view."""

    def __init__(self, initial_path: Optional[Path] = None) -> None:
        super().__init__()
        self.setWindowTitle("Deep Cuts — Beat Map Generator")
        self.resize(1240, 800)
        self.setAcceptDrops(True)

        self._player = AudioPlayer()
        self._audio_path: Optional[Path] = None
        self._audio_data: Optional[AudioData] = None
        self._json_path: Optional[Path] = None
        self._beatmap: Optional[BeatMap] = None
        self._debug_data: Optional[AnalysisDebugData] = None
        self._active_diff: str = "normal"
        self._dirty: bool = False
        self._seeking_slider: bool = False

        self._analyze_worker: Optional[_AnalyzeWorker] = None
        self._batch_worker: Optional[_BatchWorker] = None

        self._build_ui()
        self._bind_shortcuts()

        self._frame_timer = QTimer(self)
        self._frame_timer.setInterval(16)
        self._frame_timer.timeout.connect(self._on_frame_tick)
        self._frame_timer.start()

        if initial_path is not None and initial_path.exists():
            self.load_path(initial_path)

    # --- UI construction ---
    def _build_ui(self) -> None:
        root = QWidget(self)
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(10, 8, 10, 8)
        outer.setSpacing(8)

        # Top toolbar
        top = QHBoxLayout()
        top.setSpacing(6)

        self._open_audio_btn = QPushButton("Open Audio")
        self._open_audio_btn.clicked.connect(self._choose_audio_file)
        top.addWidget(self._open_audio_btn)

        self._generate_btn = QPushButton("Generate")
        self._generate_btn.setObjectName("primaryBtn")
        self._generate_btn.setEnabled(False)
        self._generate_btn.clicked.connect(self.start_generation)
        top.addWidget(self._generate_btn)

        self._open_json_btn = QPushButton("Open JSON")
        self._open_json_btn.clicked.connect(self._choose_json_file)
        top.addWidget(self._open_json_btn)

        self._save_btn = QPushButton("Save JSON")
        self._save_btn.setEnabled(False)
        self._save_btn.clicked.connect(self.save_json)
        top.addWidget(self._save_btn)

        top.addSpacing(8)
        top.addWidget(QLabel("Difficulty:"))
        self._diff_combo = QComboBox()
        for diff in DIFFICULTIES:
            self._diff_combo.addItem(diff.capitalize(), diff)
        self._diff_combo.setCurrentIndex(DIFFICULTIES.index("normal"))
        self._diff_combo.currentIndexChanged.connect(self._on_difficulty_changed)
        top.addWidget(self._diff_combo)

        self._debug_toggle = QPushButton("Debug View")
        self._debug_toggle.setCheckable(True)
        self._debug_toggle.setChecked(True)
        self._debug_toggle.toggled.connect(self._on_debug_toggled)
        top.addWidget(self._debug_toggle)

        top.addStretch(1)

        self._batch_btn = QPushButton("Batch Folder...")
        self._batch_btn.clicked.connect(self._run_batch_dialog)
        top.addWidget(self._batch_btn)

        self._track_lbl = QLabel("No track loaded (drag & drop .mp3 / .wav / .flac / .ogg)")
        self._track_lbl.setStyleSheet("color: #8B949E; padding-left: 8px;")
        top.addWidget(self._track_lbl)
        outer.addLayout(top)

        # Low-confidence warning banner
        self._warning_banner = QLabel("")
        self._warning_banner.setObjectName("warningBanner")
        self._warning_banner.setVisible(False)
        self._warning_banner.setWordWrap(True)
        outer.addWidget(self._warning_banner)

        # Main workspace: Left/Center splitter (Highway + Debug) | Right controls
        body_split = QSplitter(Qt.Orientation.Horizontal, self)
        outer.addWidget(body_split, 1)

        left_split = QSplitter(Qt.Orientation.Vertical, body_split)
        self._highway = HighwayWidget(left_split)
        self._highway.set_time_provider(self._player.current_time_ms)
        self._highway.notes_changed.connect(self._on_highway_notes_changed)
        self._highway.status_message.connect(self._set_status)
        left_split.addWidget(self._highway)

        self._debug_widget = DebugWaveformWidget(left_split)
        self._debug_widget.seek_requested.connect(self._seek_to_ms)
        left_split.addWidget(self._debug_widget)
        left_split.setStretchFactor(0, 3)
        left_split.setStretchFactor(1, 1)

        # Right panel
        right_frame = QFrame(body_split)
        right_frame.setObjectName("panel")
        right_frame.setMinimumWidth(330)
        right_frame.setMaximumWidth(440)
        right_lay = QVBoxLayout(right_frame)
        right_lay.setContentsMargins(10, 8, 10, 8)
        right_lay.setSpacing(8)

        # Playback group
        pb_group = QGroupBox("Playback & Preview")
        pb_lay = QVBoxLayout(pb_group)
        pb_lay.setSpacing(6)

        pb_btns = QHBoxLayout()
        self._play_btn = QPushButton("Play")
        self._play_btn.setEnabled(False)
        self._play_btn.clicked.connect(self.toggle_playback)
        pb_btns.addWidget(self._play_btn)

        self._stop_btn = QPushButton("Stop")
        self._stop_btn.setEnabled(False)
        self._stop_btn.clicked.connect(self.stop_playback)
        pb_btns.addWidget(self._stop_btn)

        self._clicks_chk = QCheckBox("Hit Clicks")
        self._clicks_chk.toggled.connect(self._on_clicks_toggled)
        pb_btns.addWidget(self._clicks_chk)
        pb_btns.addStretch(1)

        self._time_lbl = QLabel("00:00.000 / 00:00.000")
        self._time_lbl.setStyleSheet("font-family: 'Cascadia Mono', Consolas, monospace;")
        pb_btns.addWidget(self._time_lbl)
        pb_lay.addLayout(pb_btns)

        self._seek_slider = QSlider(Qt.Orientation.Horizontal)
        self._seek_slider.setRange(0, 0)
        self._seek_slider.sliderPressed.connect(lambda: setattr(self, "_seeking_slider", True))
        self._seek_slider.sliderReleased.connect(self._on_seek_released)
        self._seek_slider.valueChanged.connect(self._on_seek_moved)
        pb_lay.addWidget(self._seek_slider)

        sliders_row = QHBoxLayout()
        sliders_row.addWidget(QLabel("Speed:"))
        self._speed_slider = QSlider(Qt.Orientation.Horizontal)
        self._speed_slider.setRange(180, 800)
        self._speed_slider.setValue(420)
        self._speed_slider.valueChanged.connect(lambda v: self._highway.set_scroll_speed(float(v)))
        sliders_row.addWidget(self._speed_slider)

        sliders_row.addWidget(QLabel("Vol:"))
        self._vol_slider = QSlider(Qt.Orientation.Horizontal)
        self._vol_slider.setRange(0, 100)
        self._vol_slider.setValue(85)
        self._vol_slider.valueChanged.connect(lambda v: self._player.set_volume(v / 100.0))
        sliders_row.addWidget(self._vol_slider)
        pb_lay.addLayout(sliders_row)
        right_lay.addWidget(pb_group)

        # Nudge group
        nudge_group = QGroupBox("Timing Nudge (Shifts Entire Map)")
        nudge_lay = QVBoxLayout(nudge_group)
        nudge_lay.setSpacing(6)

        preset_row = QHBoxLayout()
        preset_row.setSpacing(4)
        for delta in (-25, -10, -5, -1, 1, 5, 10, 25):
            sign = "+" if delta > 0 else ""
            btn = QPushButton(f"{sign}{delta}")
            btn.setMinimumWidth(34)
            btn.clicked.connect(lambda _checked=False, d=delta: self.apply_nudge(d))
            preset_row.addWidget(btn)
        nudge_lay.addLayout(preset_row)

        custom_row = QHBoxLayout()
        self._custom_nudge = QSpinBox()
        self._custom_nudge.setRange(-2000, 2000)
        self._custom_nudge.setSingleStep(5)
        self._custom_nudge.setSuffix(" ms")
        custom_row.addWidget(self._custom_nudge)

        apply_nudge_btn = QPushButton("Apply")
        apply_nudge_btn.clicked.connect(lambda: self.apply_nudge(self._custom_nudge.value()))
        custom_row.addWidget(apply_nudge_btn)

        reset_nudge_btn = QPushButton("Reset Offset")
        reset_nudge_btn.clicked.connect(self.reset_nudge)
        custom_row.addWidget(reset_nudge_btn)

        self._offset_lbl = QLabel("Offset: 0 ms")
        self._offset_lbl.setStyleSheet("color: #7CFF6B; font-weight: 600;")
        custom_row.addWidget(self._offset_lbl)
        nudge_lay.addLayout(custom_row)
        right_lay.addWidget(nudge_group)

        # Sections list
        sec_group = QGroupBox("Sections (Click to Seek)")
        sec_lay = QVBoxLayout(sec_group)
        self._sections_list = QListWidget()
        self._sections_list.setMaximumHeight(135)
        self._sections_list.itemClicked.connect(self._on_section_clicked)
        sec_lay.addWidget(self._sections_list)
        right_lay.addWidget(sec_group)

        # Analysis log & editing hints
        log_group = QGroupBox("Analysis Log")
        log_lay = QVBoxLayout(log_group)
        self._log_edit = QPlainTextEdit()
        self._log_edit.setReadOnly(True)
        log_lay.addWidget(self._log_edit)
        hint = QLabel(
            "Edit: Left-click note=Delete | Left-click empty=Add Tap | "
            "Drag up=Add Hold | Right-click=Tap/Hold | Space=Play/Pause"
        )
        hint.setWordWrap(True)
        hint.setStyleSheet("color: #8B949E; font-size: 11px;")
        log_lay.addWidget(hint)
        right_lay.addWidget(log_group, 1)

        body_split.setStretchFactor(0, 3)
        body_split.setStretchFactor(1, 1)

        # Bottom status / progress bar
        bottom = QHBoxLayout()
        self._status_lbl = QLabel("Ready.")
        self._status_lbl.setStyleSheet("color: #8B949E;")
        bottom.addWidget(self._status_lbl, 1)

        self._progress = QProgressBar()
        self._progress.setFixedWidth(220)
        self._progress.setVisible(False)
        bottom.addWidget(self._progress)
        outer.addLayout(bottom)

    def _bind_shortcuts(self) -> None:
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self.toggle_playback)
        QShortcut(QKeySequence.StandardKey.Save, self, activated=self.save_json)
        QShortcut(QKeySequence.StandardKey.Undo, self, activated=self._highway.undo)
        QShortcut(QKeySequence.StandardKey.Redo, self, activated=self._highway.redo)

    # --- Drag & Drop ---
    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                p = Path(url.toLocalFile())
                if p.suffix.lower() in SUPPORTED_EXTENSIONS or p.suffix.lower() == ".json":
                    event.acceptProposedAction()
                    return

    def dropEvent(self, event: QDropEvent) -> None:
        for url in event.mimeData().urls():
            p = Path(url.toLocalFile())
            if p.exists():
                self.load_path(p)
                break

    # --- File loading & generation ---
    def _choose_audio_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open Audio Track",
            "",
            "Audio Files (*.mp3 *.wav *.flac *.ogg);;All Files (*)",
        )
        if path_str:
            self.load_path(Path(path_str))

    def _choose_json_file(self) -> None:
        path_str, _ = QFileDialog.getOpenFileName(
            self,
            "Open Beat Map JSON",
            "",
            "Beat Map JSON (*.json);;All Files (*)",
        )
        if path_str:
            self.load_path(Path(path_str))

    def load_path(self, path: Path) -> None:
        """Load either an audio file (and matching JSON if present) or a JSON beat map."""
        suffix = path.suffix.lower()
        if suffix == ".json":
            self._load_json_file(path)
            return
        if suffix not in SUPPORTED_EXTENSIONS:
            QMessageBox.warning(self, "Unsupported File", f"Unsupported file type: {path.name}")
            return

        self.stop_playback()
        self._audio_path = path
        self._json_path = path.with_suffix(".json")
        self._set_status(f"Loading audio: {path.name}...")
        try:
            audio = load_audio(path)
        except Exception as exc:
            QMessageBox.critical(self, "Audio Load Failed", str(exc))
            self._set_status("Audio load failed.")
            return

        self._audio_data = audio
        self._player.load_buffer(audio.playback_stereo, audio.playback_sr)
        self._seek_slider.setRange(0, audio.duration_ms)
        self._play_btn.setEnabled(True)
        self._stop_btn.setEnabled(True)
        self._generate_btn.setEnabled(True)
        self._track_lbl.setText(f"{path.name} ({_fmt_mmss(audio.duration_ms)})")

        if self._json_path.exists():
            try:
                loaded_map = BeatMap.load_json(self._json_path)
                wf_t, wf_min, wf_max = compute_waveform_peaks(audio.mono_analysis, audio.duration_ms)
                dummy_debug = AnalysisDebugData(
                    waveform_times_ms=wf_t,
                    waveform_min=wf_min,
                    waveform_max=wf_max,
                    beat_times_ms=[],
                    onsets_by_lane={0: [], 1: [], 2: []},
                    silence_mask=wf_min[:0],
                    frame_times_ms=wf_t[:0],
                    tempo=loaded_map.tempo,
                    tempo_confidence=loaded_map.tempo_confidence,
                    warnings=[],
                    log_lines=[f"Loaded existing beat map: {self._json_path.name}"],
                )
                self.set_beatmap(loaded_map, dummy_debug, json_path=self._json_path, dirty=False)
                self._set_status(f"Loaded audio + existing JSON ({self._json_path.name}). Click Generate to re-analyze.")
                return
            except Exception:
                pass

        self._beatmap = None
        self._debug_data = None
        self._save_btn.setEnabled(False)
        self._warning_banner.setVisible(False)
        self._sections_list.clear()
        self._highway.set_chart_data([], audio.duration_ms)
        self._debug_widget.set_data(None, [], [], audio.duration_ms)
        self._log_edit.setPlainText(f"Audio loaded: {path.name}\nClick Generate to analyze.")
        self._set_status("Audio ready. Click Generate to build beat map.")

    def _load_json_file(self, json_path: Path) -> None:
        try:
            bm = BeatMap.load_json(json_path)
        except Exception as exc:
            QMessageBox.critical(self, "JSON Load Failed", str(exc))
            return

        candidate_audio = json_path.parent / bm.audio_file if bm.audio_file else None
        if candidate_audio and candidate_audio.exists():
            self._audio_path = candidate_audio
            self._audio_data = load_audio(candidate_audio)
            self._player.load_buffer(self._audio_data.playback_stereo, self._audio_data.playback_sr)
            self._seek_slider.setRange(0, self._audio_data.duration_ms)
            self._play_btn.setEnabled(True)
            self._stop_btn.setEnabled(True)
            self._generate_btn.setEnabled(True)
            wf_t, wf_min, wf_max = compute_waveform_peaks(self._audio_data.mono_analysis, self._audio_data.duration_ms)
        else:
            self._audio_path = None
            self._audio_data = None
            self._player.stop()
            self._play_btn.setEnabled(False)
            self._stop_btn.setEnabled(False)
            self._generate_btn.setEnabled(False)
            self._seek_slider.setRange(0, bm.duration_ms)
            wf_t = wf_min = wf_max = []  # type: ignore[assignment]

        import numpy as np

        dummy_debug = AnalysisDebugData(
            waveform_times_ms=np.asarray(wf_t, dtype=np.int64),
            waveform_min=np.asarray(wf_min, dtype=np.float32),
            waveform_max=np.asarray(wf_max, dtype=np.float32),
            beat_times_ms=[],
            onsets_by_lane={0: [], 1: [], 2: []},
            silence_mask=np.zeros(0, dtype=bool),
            frame_times_ms=np.zeros(0, dtype=np.int64),
            tempo=bm.tempo,
            tempo_confidence=bm.tempo_confidence,
            warnings=[],
            log_lines=[f"Loaded JSON: {json_path.name} (tempo {bm.tempo:.1f} BPM, confidence {bm.tempo_confidence:.2f})"],
        )
        self._json_path = json_path
        self._track_lbl.setText(f"{bm.title} ({_fmt_mmss(bm.duration_ms)})")
        self.set_beatmap(bm, dummy_debug, json_path=json_path, dirty=False)

    def start_generation(self) -> None:
        """Analyze the currently loaded audio file on a background thread."""
        if self._audio_path is None:
            return
        if self._analyze_worker is not None and self._analyze_worker.isRunning():
            return
        self.stop_playback()
        self._generate_btn.setEnabled(False)
        self._open_audio_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setRange(0, 100)
        self._progress.setValue(0)

        self._analyze_worker = _AnalyzeWorker(self._audio_path, cached_audio=self._audio_data)
        self._analyze_worker.progress.connect(self._on_analyze_progress)
        self._analyze_worker.finished_ok.connect(self._on_analyze_done)
        self._analyze_worker.failed.connect(self._on_analyze_failed)
        self._analyze_worker.start()

    def _on_analyze_progress(self, pct: int, msg: str) -> None:
        self._progress.setValue(pct)
        self._set_status(msg)

    def _on_analyze_done(self, audio: AudioData, beatmap: BeatMap, debug: AnalysisDebugData) -> None:
        self._progress.setVisible(False)
        self._generate_btn.setEnabled(True)
        self._open_audio_btn.setEnabled(True)
        self._audio_data = audio

        target_json = self._audio_path.with_suffix(".json") if self._audio_path else Path(f"{beatmap.title}.json")
        beatmap.save_json(target_json)
        self.set_beatmap(beatmap, debug, json_path=target_json, dirty=False)
        self._set_status(f"Generated & saved -> {target_json.name}")

    def _on_analyze_failed(self, err: str) -> None:
        self._progress.setVisible(False)
        self._generate_btn.setEnabled(True)
        self._open_audio_btn.setEnabled(True)
        QMessageBox.critical(self, "Analysis Failed", err)
        self._set_status("Analysis failed.")

    # --- State binding & editing ---
    def set_beatmap(
        self,
        beatmap: BeatMap,
        debug: Optional[AnalysisDebugData] = None,
        json_path: Optional[Path] = None,
        dirty: bool = False,
    ) -> None:
        """Bind a BeatMap + optional AnalysisDebugData into all UI widgets."""
        self._beatmap = beatmap
        if debug is not None:
            self._debug_data = debug
        if json_path is not None:
            self._json_path = json_path
        self._dirty = dirty
        self._save_btn.setEnabled(True)
        self._update_offset_label()
        self._refresh_warning_banner()
        self._refresh_sections_list()
        self._refresh_log()
        self._load_active_difficulty_into_views(clear_history=True)

    def _refresh_warning_banner(self) -> None:
        if self._beatmap is None:
            self._warning_banner.setVisible(False)
            return
        warns: List[str] = list(self._debug_data.warnings) if self._debug_data else []
        if self._beatmap.tempo_confidence < LOW_CONFIDENCE_THRESHOLD and not warns:
            warns.append(
                f"Low tempo confidence ({self._beatmap.tempo_confidence:.2f}): "
                "timing may be inaccurate. Inspect Debug View and nudge/edit notes."
            )
        if warns:
            self._warning_banner.setText("WARNING: " + " | ".join(warns))
            self._warning_banner.setVisible(True)
        else:
            self._warning_banner.setVisible(False)

    def _refresh_sections_list(self) -> None:
        self._sections_list.clear()
        if self._beatmap is None:
            return
        for sec in self._beatmap.sections:
            text = f"{sec.label.upper():<5s}  {_fmt_mmss(sec.start_ms)} - {_fmt_mmss(sec.end_ms)}  (int {sec.intensity:.2f})"
            item = QListWidgetItem(text)
            item.setData(Qt.ItemDataRole.UserRole, sec.start_ms)
            self._sections_list.addItem(item)

    def _refresh_log(self) -> None:
        if self._debug_data is not None and self._debug_data.log_lines:
            self._log_edit.setPlainText("\n".join(self._debug_data.log_lines))
        elif self._beatmap is not None:
            self._log_edit.setPlainText(
                f"Title: {self._beatmap.title}\nTempo: {self._beatmap.tempo:.2f} BPM "
                f"(conf {self._beatmap.tempo_confidence:.2f})"
            )

    def _load_active_difficulty_into_views(self, clear_history: bool = True) -> None:
        if self._beatmap is None:
            return
        notes = self._beatmap.difficulties.get(self._active_diff, [])
        beat_times = self._debug_data.beat_times_ms if self._debug_data else []
        self._highway.set_chart_data(
            notes=notes,
            duration_ms=self._beatmap.duration_ms,
            beat_times_ms=beat_times,
            sections=self._beatmap.sections,
            clear_history=clear_history,
        )
        self._debug_widget.set_data(
            debug=self._debug_data,
            sections=self._beatmap.sections,
            chart_notes=notes,
            duration_ms=self._beatmap.duration_ms,
        )
        self._player.set_click_notes(notes)

    def _on_difficulty_changed(self) -> None:
        self._commit_highway_edits()
        diff = self._diff_combo.currentData()
        if diff:
            self._active_diff = str(diff)
        self._load_active_difficulty_into_views(clear_history=True)

    def _commit_highway_edits(self) -> None:
        if self._beatmap is not None:
            self._beatmap.difficulties[self._active_diff] = self._highway.export_notes()

    def _on_highway_notes_changed(self) -> None:
        self._commit_highway_edits()
        if self._beatmap is not None:
            notes = self._beatmap.difficulties[self._active_diff]
            self._debug_widget.set_chart_notes(notes)
            self._player.set_click_notes(notes)
            self._mark_dirty()

    def _mark_dirty(self) -> None:
        self._dirty = True
        self._save_btn.setText("Save JSON *")

    def _update_offset_label(self) -> None:
        off = self._beatmap.offset_ms if self._beatmap is not None else 0
        sign = "+" if off > 0 else ""
        self._offset_lbl.setText(f"Offset: {sign}{off} ms")

    def apply_nudge(self, delta_ms: int) -> None:
        """Shift the entire beat map earlier (<0) or later (>0) across all difficulties."""
        if self._beatmap is None or delta_ms == 0:
            return
        self._commit_highway_edits()
        self._beatmap.apply_nudge(delta_ms)
        self._update_offset_label()
        self._load_active_difficulty_into_views(clear_history=True)
        self._mark_dirty()
        self._set_status(f"Nudged map by {delta_ms:+d} ms (total offset: {self._beatmap.offset_ms:+d} ms)")

    def reset_nudge(self) -> None:
        """Undo all cumulative timing nudge back to offset_ms == 0."""
        if self._beatmap is None or self._beatmap.offset_ms == 0:
            return
        self.apply_nudge(-self._beatmap.offset_ms)

    def save_json(self, target_path: Optional[Path] = None) -> Optional[Path]:
        """Save current beat map (including nudges and note edits) back to JSON."""
        if self._beatmap is None:
            return None
        self._commit_highway_edits()
        out = target_path or self._json_path
        if out is None:
            path_str, _ = QFileDialog.getSaveFileName(
                self,
                "Save Beat Map JSON",
                f"{self._beatmap.title}.json",
                "Beat Map JSON (*.json)",
            )
            if not path_str:
                return None
            out = Path(path_str)
        self._beatmap.save_json(out)
        self._json_path = out
        self._dirty = False
        self._save_btn.setText("Save JSON")
        self._set_status(f"Saved -> {out}")
        return out

    # --- Playback ---
    def toggle_playback(self) -> None:
        if not self._player.has_audio:
            return
        playing = self._player.toggle_play_pause()
        self._play_btn.setText("Pause" if playing else "Play")

    def stop_playback(self) -> None:
        self._player.stop()
        self._play_btn.setText("Play")
        self._highway.set_current_ms(0)
        self._debug_widget.set_current_ms(0)
        self._seek_slider.setValue(0)
        total = self._player.duration_ms
        self._time_lbl.setText(f"00:00.000 / {_fmt_mmss(total)}")

    def _seek_to_ms(self, ms: int) -> None:
        self._player.seek_ms(ms)
        self._highway.set_current_ms(ms)
        self._debug_widget.set_current_ms(ms)
        if not self._seeking_slider:
            self._seek_slider.blockSignals(True)
            self._seek_slider.setValue(ms)
            self._seek_slider.blockSignals(False)

    def _on_seek_released(self) -> None:
        self._seeking_slider = False
        self._seek_to_ms(self._seek_slider.value())

    def _on_seek_moved(self, val: int) -> None:
        if self._seeking_slider:
            self._highway.set_current_ms(val)
            self._debug_widget.set_current_ms(val)

    def _on_clicks_toggled(self, checked: bool) -> None:
        self._player.set_clicks_enabled(checked)

    def _on_section_clicked(self, item: QListWidgetItem) -> None:
        start_ms = item.data(Qt.ItemDataRole.UserRole)
        if start_ms is not None:
            self._seek_to_ms(int(start_ms))

    def _on_debug_toggled(self, checked: bool) -> None:
        self._debug_widget.setVisible(checked)

    def _on_frame_tick(self) -> None:
        if not self._player.has_audio:
            return
        cur_ms = self._player.current_time_ms()
        total_ms = self._player.duration_ms
        self._highway.set_current_ms(cur_ms)
        self._debug_widget.set_current_ms(cur_ms)
        if not self._seeking_slider:
            self._seek_slider.blockSignals(True)
            self._seek_slider.setValue(cur_ms)
            self._seek_slider.blockSignals(False)
        self._time_lbl.setText(f"{_fmt_mmss(cur_ms)} / {_fmt_mmss(total_ms)}")
        if not self._player.is_playing and self._play_btn.text() == "Pause":
            self._play_btn.setText("Play")

    # --- Batch dialog ---
    def _run_batch_dialog(self) -> None:
        folder_str = QFileDialog.getExistingDirectory(self, "Select Songs Folder to Batch Process")
        if not folder_str:
            return
        folder = Path(folder_str)
        reply = QMessageBox.question(
            self,
            "Batch Export Options",
            "Also export Vorbis .ogg copies next to the JSONs for Godot user://songs?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.No,
        )
        if reply == QMessageBox.StandardButton.Cancel:
            return
        export_ogg = reply == QMessageBox.StandardButton.Yes
        self._log_edit.clear()
        self._batch_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)
        self._batch_worker = _BatchWorker(folder=folder, export_ogg=export_ogg, overwrite=True)
        self._batch_worker.log_line.connect(self._log_edit.appendPlainText)
        self._batch_worker.finished_batch.connect(self._on_batch_done)
        self._batch_worker.start()

    def _on_batch_done(self, generated: int, skipped: int, failed: int) -> None:
        self._progress.setVisible(False)
        self._progress.setRange(0, 100)
        self._batch_btn.setEnabled(True)
        self._set_status(f"Batch complete: {generated} generated, {skipped} skipped, {failed} failed.")

    def _set_status(self, text: str) -> None:
        self._status_lbl.setText(text)

    def closeEvent(self, event) -> None:
        self._player.close()
        super().closeEvent(event)


def run_gui(initial_path: Optional[Path] = None) -> int:
    """Launch the PySide6 desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)
    app.setStyleSheet(APP_STYLESHEET)
    win = MainWindow(initial_path=initial_path)
    win.show()
    return app.exec()
