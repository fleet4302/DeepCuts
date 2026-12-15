extends Control
## Song selection screen listing tracks in user://songs with a difficulty picker and calibration link.

@onready var _safe_margin: MarginContainer = %SafeMargin
@onready var _offset_lbl: Label = %OffsetLbl
@onready var _calibrate_btn: Button = %CalibrateBtn
@onready var _refresh_btn: Button = %RefreshBtn
@onready var _song_list: ItemList = %SongList
@onready var _song_info_lbl: Label = %SongInfoLbl
@onready var _easy_btn: Button = %EasyBtn
@onready var _normal_btn: Button = %NormalBtn
@onready var _hard_btn: Button = %HardBtn
@onready var _play_btn: Button = %PlayBtn
@onready var _path_lbl: Label = %PathLbl

var _songs: Array[Dictionary] = []
var _selected_idx: int = -1


func _ready() -> void:
	Config.apply_safe_area_margins(_safe_margin, 24)
	_calibrate_btn.pressed.connect(_on_calibrate_pressed)
	_refresh_btn.pressed.connect(_refresh_songs)
	_song_list.item_selected.connect(_on_song_selected)
	_easy_btn.pressed.connect(func() -> void: _set_difficulty("easy"))
	_normal_btn.pressed.connect(func() -> void: _set_difficulty("normal"))
	_hard_btn.pressed.connect(func() -> void: _set_difficulty("hard"))
	_play_btn.pressed.connect(_on_play_pressed)

	_offset_lbl.text = "Audio Offset: %+.1f ms" % Config.calibration_offset_ms
	_path_lbl.text = "Songs folder: " + SongLibrary.get_songs_display_path()
	_set_difficulty(SongLibrary.selected_difficulty)
	_refresh_songs()


func _refresh_songs() -> void:
	SongLibrary.seed_bundled_songs()
	_songs = SongLibrary.scan_songs()
	_song_list.clear()

	if _songs.is_empty():
		_song_info_lbl.text = "No songs found. Drop <song>.ogg (or .mp3) + <song>.json into user://songs."
		_play_btn.disabled = true
		_selected_idx = -1
		return

	for s in _songs:
		var dur_sec := int(round(float(s.get("duration_ms", 0)) / 1000.0))
		var m := dur_sec / 60
		var sec := dur_sec % 60
		var label := "%s   |   %.0f BPM   |   %d:%02d" % [
			str(s.get("title", "Untitled")),
			float(s.get("tempo", 120.0)),
			m,
			sec,
		]
		_song_list.add_item(label)

	var initial_idx := 0
	if not SongLibrary.selected_song.is_empty():
		var prev_stem := str(SongLibrary.selected_song.get("stem", ""))
		for i in range(_songs.size()):
			if str(_songs[i].get("stem", "")) == prev_stem:
				initial_idx = i
				break

	_song_list.select(initial_idx)
	_on_song_selected(initial_idx)


func _on_song_selected(index: int) -> void:
	if index < 0 or index >= _songs.size():
		return
	_selected_idx = index
	var s := _songs[index]
	SongLibrary.selected_song = s
	_play_btn.disabled = false
	_update_song_info()


func _set_difficulty(diff: String) -> void:
	SongLibrary.selected_difficulty = diff
	Config.last_difficulty = diff
	Config.save_settings()

	_easy_btn.button_pressed = (diff == "easy")
	_normal_btn.button_pressed = (diff == "normal")
	_hard_btn.button_pressed = (diff == "hard")
	_update_song_info()


func _update_song_info() -> void:
	if _selected_idx < 0 or _selected_idx >= _songs.size():
		return
	var s := _songs[_selected_idx]
	var diffs: Dictionary = s.get("difficulties", {})
	var easy_cnt: int = (diffs.get("easy", []) as Array).size()
	var norm_cnt: int = (diffs.get("normal", []) as Array).size()
	var hard_cnt: int = (diffs.get("hard", []) as Array).size()
	var secs_cnt: int = (s.get("sections", []) as Array).size()
	_song_info_lbl.text = (
		"Selected: %s (%s)\nSections: %d   |   Notes — Easy: %d   Normal: %d   Hard: %d"
		% [
			str(s.get("title", "")),
			SongLibrary.selected_difficulty.to_upper(),
			secs_cnt,
			easy_cnt,
			norm_cnt,
			hard_cnt,
		]
	)


func _on_play_pressed() -> void:
	if _selected_idx < 0 or _selected_idx >= _songs.size():
		return
	SongLibrary.selected_song = _songs[_selected_idx]
	get_tree().change_scene_to_file("res://scenes/gameplay.tscn")


func _on_calibrate_pressed() -> void:
	get_tree().change_scene_to_file("res://scenes/calibration.tscn")
