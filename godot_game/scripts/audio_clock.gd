class_name AudioClock
extends RefCounted
## Hardware-audio-driven song clock with lead-in countdown, latency compensation, and monotonic guard.

var _player: AudioStreamPlayer
var _lead_in_ms: float = 1500.0
var _calibration_offset_ms: float = 0.0
var _duration_ms: float = 0.0

var _started: bool = false
var _playback_started: bool = false
var _finished: bool = false
var _lead_in_start_usec: int = 0
var _current_raw_ms: float = 0.0
var _max_raw_ms: float = 0.0


func setup(
	player: AudioStreamPlayer,
	duration_ms: float,
	lead_in_ms: float = 1500.0,
	calibration_offset_ms: float = 0.0,
) -> void:
	_player = player
	_duration_ms = maxf(0.0, duration_ms)
	_lead_in_ms = maxf(0.0, lead_in_ms)
	_calibration_offset_ms = calibration_offset_ms
	_started = false
	_playback_started = false
	_finished = false
	_current_raw_ms = -_lead_in_ms
	_max_raw_ms = 0.0


func start() -> void:
	_started = true
	_finished = false
	_max_raw_ms = 0.0
	if _lead_in_ms <= 0.0:
		_playback_started = true
		_current_raw_ms = 0.0
		if _player != null:
			_player.play(0.0)
	else:
		_playback_started = false
		_lead_in_start_usec = Time.get_ticks_usec()
		_current_raw_ms = -_lead_in_ms


func stop() -> void:
	_started = false
	_playback_started = false
	if _player != null and _player.playing:
		_player.stop()


func update() -> void:
	if not _started or _finished:
		return
	if not _playback_started:
		var elapsed_ms := float(Time.get_ticks_usec() - _lead_in_start_usec) / 1000.0
		_current_raw_ms = -_lead_in_ms + elapsed_ms
		if _current_raw_ms >= 0.0:
			_playback_started = true
			_current_raw_ms = 0.0
			if _player != null and _player.stream != null:
				_player.play(0.0)
		return

	if _player != null and _player.playing:
		var pos_sec: float = (
			_player.get_playback_position()
			+ AudioServer.get_time_since_last_mix()
			- AudioServer.get_output_latency()
		)
		var raw_ms := maxf(0.0, pos_sec * 1000.0)
		_max_raw_ms = maxf(_max_raw_ms, raw_ms)
		_current_raw_ms = _max_raw_ms
	else:
		_finished = true
		_current_raw_ms = maxf(_max_raw_ms, _duration_ms + 200.0)


func get_raw_audio_ms() -> float:
	return _current_raw_ms


func get_song_time_ms() -> float:
	return _current_raw_ms - _calibration_offset_ms


func get_output_latency_ms() -> float:
	return AudioServer.get_output_latency() * 1000.0


func is_finished() -> bool:
	return _finished


func is_playback_started() -> bool:
	return _playback_started
