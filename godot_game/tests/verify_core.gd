extends SceneTree
## Headless verification suite for Deep Cuts Rhythm Core Prototype.


func _init() -> void:
	call_deferred("_run_checks")


func _fail(msg: String) -> void:
	push_error("VERIFY_CORE_FAILED: " + msg)
	quit(1)


func _run_checks() -> void:
	# 1. Verify Config autoload & judgment thresholds
	var cfg := root.get_node_or_null("Config")
	if cfg == null:
		_fail("Config autoload missing")
		return
	if cfg.judge_error_ms(0.0) != "PERFECT" or cfg.judge_error_ms(45.0) != "PERFECT":
		_fail("Perfect threshold failed")
		return
	if cfg.judge_error_ms(45.1) != "GOOD" or cfg.judge_error_ms(100.0) != "GOOD":
		_fail("Good threshold failed")
		return
	if cfg.judge_error_ms(100.1) != "MISS":
		_fail("Miss threshold failed")
		return

	var prev_offset: float = cfg.calibration_offset_ms
	cfg.calibration_offset_ms = 27.5
	cfg.save_settings()
	cfg.calibration_offset_ms = 0.0
	cfg.load_settings()
	if not is_equal_approx(cfg.calibration_offset_ms, 27.5):
		_fail("Settings round-trip failed")
		return
	cfg.calibration_offset_ms = prev_offset
	cfg.save_settings()

	# 2. Verify SongLibrary seeding & loading of bundled sample_track
	var lib := root.get_node_or_null("SongLibrary")
	if lib == null:
		_fail("SongLibrary autoload missing")
		return
	lib.seed_bundled_songs()
	var songs: Array = lib.scan_songs()
	if songs.is_empty():
		_fail("Expected at least 1 seeded song in user://songs")
		return

	var gameplay_script: GDScript = load("res://scripts/gameplay_scene.gd")
	if gameplay_script == null:
		_fail("Failed to load gameplay_scene.gd")
		return

	var found_sample := false
	for s_var in songs:
		var s: Dictionary = s_var
		if str(s.get("stem", "")) == "sample_track":
			found_sample = true
			var diffs: Dictionary = s.get("difficulties", {})
			if not (diffs.has("easy") and diffs.has("normal") and diffs.has("hard")):
				_fail("Missing difficulties in sample_track.json")
				return
			if (diffs["normal"] as Array).size() <= 100:
				_fail("Expected >100 normal notes in sample_track.json")
				return
			var stream: AudioStream = lib.load_audio_stream(str(s["audio_path"]))
			if stream == null or stream.get_length() <= 100.0:
				_fail("Failed to load sample_track.ogg AudioStream")
				return
			var runtime_notes: Array = gameplay_script.build_runtime_notes(diffs["hard"])
			if runtime_notes.size() != (diffs["hard"] as Array).size():
				_fail("build_runtime_notes count mismatch")
				return
			break
	if not found_sample:
		_fail("Bundled sample_track was not seeded/scanned")
		return

	# 3. Instantiate all 3 scenes cleanly
	for scene_path in [
		"res://scenes/song_select.tscn",
		"res://scenes/gameplay.tscn",
		"res://scenes/calibration.tscn",
	]:
		var packed: PackedScene = load(scene_path)
		if packed == null:
			_fail("Failed to load scene: " + scene_path)
			return
		var inst: Node = packed.instantiate()
		if inst == null:
			_fail("Failed to instantiate scene: " + scene_path)
			return
		inst.free()

	print("VERIFY_CORE_OK: Config, SongLibrary, AudioStream, NoteRuntime, and 3 scenes passed.")
	quit(0)
