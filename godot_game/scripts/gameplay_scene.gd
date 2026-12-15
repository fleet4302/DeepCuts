extends Control
## Core rhythm gameplay screen: hardware-audio clock, tap/hold judge, debug overlay, and summary.

const HIGHWAY_SCRIPT := preload("res://scripts/note_highway.gd")

@onready var _safe_margin: MarginContainer = %SafeMargin
@onready var _back_btn: Button = %BackBtn
@onready var _title_lbl: Label = %TitleLbl
@onready var _debug_btn: Button = %DebugBtn
@onready var _progress_bar: ProgressBar = %ProgressBar
@onready var _highway: NoteHighway = %Highway
@onready var _judgment_lbl: Label = %JudgmentLbl
@onready var _combo_lbl: Label = %ComboLbl
@onready var _debug_panel: PanelContainer = %DebugPanel
@onready var _debug_lbl: Label = %DebugLbl
@onready var _summary_overlay: ColorRect = %SummaryOverlay
@onready var _summary_stats: Label = %SummaryStats
@onready var _replay_btn: Button = %ReplayBtn
@onready var _done_btn: Button = %DoneBtn
@onready var _player: AudioStreamPlayer = %AudioPlayer

var _clock := AudioClock.new()
var _notes: Array = []
var _duration_ms: float = 0.0
var _combo: int = 0
var _max_combo: int = 0
var _perfect_count: int = 0
var _good_count: int = 0
var _miss_count: int = 0
var _last_hit_error_ms: float = 0.0
var _has_last_error: bool = false
var _judgment_timer: float = 0.0
var _summary_shown: bool = false


func _ready() -> void:
	Config.apply_safe_area_margins(_safe_margin, 20)
	_back_btn.pressed.connect(_on_back_pressed)
	_debug_btn.pressed.connect(_on_debug_toggled)
	_replay_btn.pressed.connect(_on_replay_pressed)
	_done_btn.pressed.connect(_on_back_pressed)
	_highway.lane_pressed.connect(_on_lane_pressed)
	_highway.lane_released.connect(_on_lane_released)
	_highway.set_approach_ms(Config.note_approach_ms)

	_debug_panel.visible = Config.debug_overlay_enabled
	_debug_btn.text = "Debug: ON" if Config.debug_overlay_enabled else "Debug: OFF"
	_judgment_lbl.text = ""
	_combo_lbl.text = ""
	_summary_overlay.visible = false

	_load_and_start()


func _load_and_start() -> void:
	var song: Dictionary = SongLibrary.selected_song
	var diff: String = SongLibrary.selected_difficulty
	if song.is_empty():
		var all_songs := SongLibrary.scan_songs()
		if all_songs.is_empty():
			_title_lbl.text = "No songs found in user://songs"
			return
		song = all_songs[0]
		SongLibrary.selected_song = song

	var title := str(song.get("title", "Untitled"))
	_title_lbl.text = "%s  [%s]" % [title, diff.to_upper()]
	_duration_ms = float(song.get("duration_ms", 0))

	var raw_diffs: Dictionary = song.get("difficulties", {})
	var raw_notes: Array = raw_diffs.get(diff, [])
	_notes = build_runtime_notes(raw_notes)

	var stream := SongLibrary.load_audio_stream(str(song.get("audio_path", "")))
	if stream == null:
		_title_lbl.text = "Audio load failed: " + str(song.get("audio_path", ""))
		return
	_player.stream = stream
	if _duration_ms <= 0.0:
		_duration_ms = stream.get_length() * 1000.0

	_start_run()


static func build_runtime_notes(raw_notes: Array) -> Array:
	var out: Array = []
	for item_var in raw_notes:
		if typeof(item_var) != TYPE_DICTIONARY:
			continue
		var item: Dictionary = item_var
		var t_ms := float(item.get("time_ms", 0))
		var lane := clampi(int(item.get("lane", 0)), 0, 2)
		var note_type := str(item.get("type", "tap"))
		var dur_ms := float(item.get("duration_ms", 0)) if note_type == "hold" else 0.0
		var is_hold := (note_type == "hold" and dur_ms >= 150.0)
		out.append({
			"time_ms": t_ms,
			"end_ms": t_ms + (dur_ms if is_hold else 0.0),
			"lane": lane,
			"is_hold": is_hold,
			"state": NoteHighway.STATE_PENDING,
			"head_judgment": "PERFECT",
		})
	out.sort_custom(func(a: Dictionary, b: Dictionary) -> bool:
		if a["time_ms"] == b["time_ms"]:
			return int(a["lane"]) < int(b["lane"])
		return float(a["time_ms"]) < float(b["time_ms"])
	)
	return out


func _start_run() -> void:
	for n in _notes:
		n["state"] = NoteHighway.STATE_PENDING
	_combo = 0
	_max_combo = 0
	_perfect_count = 0
	_good_count = 0
	_miss_count = 0
	_has_last_error = false
	_summary_shown = false
	_summary_overlay.visible = false
	_judgment_lbl.text = ""
	_combo_lbl.text = ""

	_clock.setup(_player, _duration_ms, Config.lead_in_ms, Config.calibration_offset_ms)
	_clock.start()


func _process(delta: float) -> void:
	if _player.stream == null:
		return
	_clock.update()
	var song_ms := _clock.get_song_time_ms()

	# Check missed taps and completed holds
	for n_var in _notes:
		var n: Dictionary = n_var
		var st: int = int(n["state"])
		if st == NoteHighway.STATE_PENDING:
			if song_ms > float(n["time_ms"]) + Config.good_window_ms:
				n["state"] = NoteHighway.STATE_MISSED
				_register_miss(int(n["lane"]), false, 0.0)
		elif st == NoteHighway.STATE_HOLDING:
			if song_ms >= float(n["end_ms"]):
				n["state"] = NoteHighway.STATE_DONE
				_register_hit(str(n["head_judgment"]), int(n["lane"]), false, 0.0)

	_highway.set_playback_state(song_ms, _notes)
	if _duration_ms > 0.0:
		_progress_bar.value = clampf((song_ms / _duration_ms) * 100.0, 0.0, 100.0)

	if _judgment_timer > 0.0:
		_judgment_timer = maxf(0.0, _judgment_timer - delta)
		if _judgment_timer == 0.0:
			_judgment_lbl.text = ""

	_update_debug_overlay()

	if _clock.is_finished() and not _summary_shown:
		_show_summary()


func _on_lane_pressed(lane: int) -> void:
	if _summary_shown:
		return
	var song_ms := _clock.get_song_time_ms()
	var best_idx := -1
	var best_abs := 1e9

	for i in range(_notes.size()):
		var n: Dictionary = _notes[i]
		if int(n["state"]) != NoteHighway.STATE_PENDING:
			continue
		if int(n["lane"]) != lane:
			continue
		var dt := float(n["time_ms"]) - song_ms
		if dt > Config.miss_early_window_ms:
			break
		var abs_err := absf(dt)
		if abs_err <= Config.miss_early_window_ms and abs_err < best_abs:
			best_abs = abs_err
			best_idx = i

	if best_idx < 0:
		return

	var note: Dictionary = _notes[best_idx]
	var signed_err := song_ms - float(note["time_ms"])  # negative=early, positive=late
	var abs_err := absf(signed_err)
	var j := Config.judge_error_ms(abs_err)

	if j == "MISS":
		note["state"] = NoteHighway.STATE_MISSED
		_register_miss(lane, true, signed_err)
		return

	if bool(note["is_hold"]):
		note["state"] = NoteHighway.STATE_HOLDING
		note["head_judgment"] = j
		_last_hit_error_ms = signed_err
		_has_last_error = true
		_show_judgment(j)
		_highway.trigger_lane_flash(lane, j)
	else:
		note["state"] = NoteHighway.STATE_DONE
		_register_hit(j, lane, true, signed_err)


func _on_lane_released(lane: int) -> void:
	if _summary_shown:
		return
	var song_ms := _clock.get_song_time_ms()
	for n_var in _notes:
		var n: Dictionary = n_var
		if int(n["state"]) != NoteHighway.STATE_HOLDING:
			continue
		if int(n["lane"]) != lane:
			continue
		if song_ms >= float(n["end_ms"]) - Config.hold_release_grace_ms:
			n["state"] = NoteHighway.STATE_DONE
			_register_hit(str(n["head_judgment"]), lane, false, 0.0)
		else:
			n["state"] = NoteHighway.STATE_MISSED
			_register_miss(lane, false, 0.0)


func _register_hit(judgment: String, lane: int, record_err: bool, signed_err: float) -> void:
	if judgment == "PERFECT":
		_perfect_count += 1
	else:
		_good_count += 1
	_combo += 1
	_max_combo = maxi(_max_combo, _combo)
	if record_err:
		_last_hit_error_ms = signed_err
		_has_last_error = true
	_show_judgment(judgment)
	_combo_lbl.text = "COMBO %d" % _combo
	_highway.trigger_lane_flash(lane, judgment)


func _register_miss(lane: int, record_err: bool, signed_err: float) -> void:
	_miss_count += 1
	_combo = 0
	if record_err:
		_last_hit_error_ms = signed_err
		_has_last_error = true
	_show_judgment("MISS")
	_combo_lbl.text = ""
	_highway.trigger_lane_flash(lane, "MISS")


func _show_judgment(judgment: String) -> void:
	_judgment_lbl.text = judgment
	_judgment_timer = 0.55
	if judgment == "PERFECT":
		_judgment_lbl.add_theme_color_override("font_color", Config.color_perfect)
	elif judgment == "GOOD":
		_judgment_lbl.add_theme_color_override("font_color", Config.color_good)
	else:
		_judgment_lbl.add_theme_color_override("font_color", Config.color_miss)


func _update_debug_overlay() -> void:
	if not _debug_panel.visible:
		return
	var err_txt := ("%+.1f ms" % _last_hit_error_ms) if _has_last_error else "--"
	_debug_lbl.text = "Audio: %.1f ms  |  Lat: %.1f ms\nOffset: %+.1f ms  |  Last Err: %s" % [
		_clock.get_raw_audio_ms(),
		_clock.get_output_latency_ms(),
		Config.calibration_offset_ms,
		err_txt,
	]


func _show_summary() -> void:
	_summary_shown = true
	var total := _perfect_count + _good_count + _miss_count
	var acc := 0.0
	if total > 0:
		acc = ((float(_perfect_count) + 0.5 * float(_good_count)) / float(total)) * 100.0
	_summary_stats.text = (
		"PERFECT: %d\nGOOD: %d\nMISS: %d\n\nMAX COMBO: %d\nACCURACY: %.1f%%"
		% [_perfect_count, _good_count, _miss_count, _max_combo, acc]
	)
	_summary_overlay.visible = true


func _on_debug_toggled() -> void:
	Config.debug_overlay_enabled = not _debug_panel.visible
	_debug_panel.visible = Config.debug_overlay_enabled
	_debug_btn.text = "Debug: ON" if Config.debug_overlay_enabled else "Debug: OFF"
	Config.save_settings()


func _on_replay_pressed() -> void:
	_clock.stop()
	_start_run()


func _on_back_pressed() -> void:
	_clock.stop()
	get_tree().change_scene_to_file("res://scenes/song_select.tscn")
