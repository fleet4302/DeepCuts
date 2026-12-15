extends Control
## Audio latency calibration screen: steady 120 BPM click track averaged over 16 taps.

@onready var _safe_margin: MarginContainer = %SafeMargin
@onready var _back_btn: Button = %BackBtn
@onready var _status_lbl: Label = %StatusLbl
@onready var _pulse_rect: ColorRect = %PulseRect
@onready var _tap_count_lbl: Label = %TapCountLbl
@onready var _offset_lbl: Label = %OffsetLbl
@onready var _tap_zone: Control = %TapZone
@onready var _minus_btn: Button = %MinusBtn
@onready var _plus_btn: Button = %PlusBtn
@onready var _restart_btn: Button = %RestartBtn
@onready var _save_btn: Button = %SaveBtn
@onready var _player: AudioStreamPlayer = %ClickPlayer

var _beat_interval_ms: float = 500.0
var _loop_beats: int = 4
var _loop_duration_ms: float = 2000.0
var _samples: Array[float] = []
var _last_tap_usec: int = 0
var _done: bool = false


func _ready() -> void:
	Config.apply_safe_area_margins(_safe_margin, 24)
	_beat_interval_ms = 60000.0 / Config.calibration_bpm
	_loop_duration_ms = _beat_interval_ms * float(_loop_beats)

	_back_btn.pressed.connect(_on_back_pressed)
	_minus_btn.pressed.connect(func() -> void: _nudge_saved_offset(-5.0))
	_plus_btn.pressed.connect(func() -> void: _nudge_saved_offset(5.0))
	_restart_btn.pressed.connect(_restart_calibration)
	_save_btn.pressed.connect(_on_back_pressed)
	_tap_zone.gui_input.connect(_on_tap_zone_input)

	_player.stream = _build_click_loop_stream()
	_restart_calibration()


func _build_click_loop_stream() -> AudioStreamWAV:
	var sr := 44100
	var total_samples := int(round((_loop_duration_ms / 1000.0) * float(sr)))
	var pcm := PackedByteArray()
	pcm.resize(total_samples * 2)
	pcm.fill(0)

	var click_len := int(round(0.030 * float(sr)))
	for beat in range(_loop_beats):
		var start_idx := int(round((float(beat) * _beat_interval_ms / 1000.0) * float(sr)))
		var freq := 1320.0 if beat == 0 else 880.0
		var amp := 0.75 if beat == 0 else 0.55
		for i in range(click_len):
			var idx := start_idx + i
			if idx >= total_samples:
				break
			var t := float(i) / float(sr)
			var env := exp(-t * 140.0)
			var val := clampi(int(round(amp * sin(TAU * freq * t) * env * 32767.0)), -32767, 32767)
			pcm.encode_s16(idx * 2, val)

	var wav := AudioStreamWAV.new()
	wav.format = AudioStreamWAV.FORMAT_16_BITS
	wav.mix_rate = sr
	wav.stereo = false
	wav.data = pcm
	wav.loop_mode = AudioStreamWAV.LOOP_FORWARD
	wav.loop_begin = 0
	wav.loop_end = total_samples
	return wav


func _restart_calibration() -> void:
	_samples.clear()
	_done = false
	_save_btn.disabled = false
	_status_lbl.text = "Tap the pad below in time with the click (%d taps)" % Config.calibration_tap_target
	_tap_count_lbl.text = "0 / %d taps" % Config.calibration_tap_target
	_offset_lbl.text = "Current Saved Offset: %+.1f ms" % Config.calibration_offset_ms
	_player.stop()
	_player.play(0.0)


func _current_click_ms() -> float:
	if not _player.playing:
		return 0.0
	var pos_sec := (
		_player.get_playback_position()
		+ AudioServer.get_time_since_last_mix()
		- AudioServer.get_output_latency()
	)
	return fposmod(pos_sec * 1000.0, _loop_duration_ms)


func _process(_delta: float) -> void:
	var t_ms := _current_click_ms()
	var beat_phase := fposmod(t_ms, _beat_interval_ms) / _beat_interval_ms
	var pulse := maxf(0.0, 1.0 - beat_phase * 4.0)
	_pulse_rect.color = Color(0.49, 1.0, 0.42, 0.15 + 0.75 * pulse)


func _on_tap_zone_input(event: InputEvent) -> void:
	if event is InputEventScreenTouch:
		var touch := event as InputEventScreenTouch
		if touch.pressed:
			_record_tap()
		_tap_zone.accept_event()
		return
	if event is InputEventMouseButton:
		if event.device == InputEvent.DEVICE_ID_EMULATION:
			return
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT and mb.pressed:
			_record_tap()
			_tap_zone.accept_event()


func _input(event: InputEvent) -> void:
	if event is InputEventKey:
		var ke := event as InputEventKey
		if ke.pressed and not ke.echo and (ke.keycode == KEY_SPACE or ke.keycode == KEY_F):
			_record_tap()


func _record_tap() -> void:
	if _done:
		return
	var now_usec := Time.get_ticks_usec()
	if now_usec - _last_tap_usec < 140000:  # debounce <140ms double-taps
		return
	_last_tap_usec = now_usec

	var t_ms := _current_click_ms()
	var rem := fposmod(t_ms, _beat_interval_ms)
	if rem > _beat_interval_ms * 0.5:
		rem -= _beat_interval_ms  # negative = tapped early, positive = tapped late

	_samples.append(rem)
	_pulse_rect.color = Color("#FFFFFF")
	_tap_count_lbl.text = "%d / %d taps  (last %+.1f ms)" % [
		_samples.size(),
		Config.calibration_tap_target,
		rem,
	]

	if _samples.size() >= Config.calibration_tap_target:
		_finalize_calibration()


func _finalize_calibration() -> void:
	_done = true
	var sorted := _samples.duplicate()
	sorted.sort()
	# Trim 2 lowest & 2 highest outliers when >= 12 taps
	var trim := 2 if sorted.size() >= 12 else 0
	var total := 0.0
	var cnt := 0
	for i in range(trim, sorted.size() - trim):
		total += sorted[i]
		cnt += 1
	var avg_ms := total / maxf(1.0, float(cnt))
	Config.calibration_offset_ms = snappedf(avg_ms, 0.5)
	Config.save_settings()
	_status_lbl.text = "Calibration complete! Offset saved."
	_offset_lbl.text = "Saved Offset: %+.1f ms" % Config.calibration_offset_ms


func _nudge_saved_offset(delta_ms: float) -> void:
	Config.calibration_offset_ms = snappedf(Config.calibration_offset_ms + delta_ms, 0.5)
	Config.save_settings()
	_offset_lbl.text = "Saved Offset: %+.1f ms" % Config.calibration_offset_ms


func _on_back_pressed() -> void:
	_player.stop()
	get_tree().change_scene_to_file("res://scenes/song_select.tscn")
