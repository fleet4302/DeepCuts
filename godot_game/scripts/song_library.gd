extends Node
## Manages user://songs, first-run bundled track seeding, beat map JSON loading, and audio streams.

const SONGS_DIR := "user://songs"
const BUNDLED_SEEDS := [
	{"src": "res://bundled_songs/sample_track.ogg.seed", "dst": "user://songs/sample_track.ogg"},
	{"src": "res://bundled_songs/sample_track.json", "dst": "user://songs/sample_track.json"},
]

var selected_song: Dictionary = {}
var selected_difficulty: String = "normal"


func _ready() -> void:
	selected_difficulty = Config.last_difficulty
	ensure_songs_dir()
	seed_bundled_songs()


func ensure_songs_dir() -> void:
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(SONGS_DIR))


func get_songs_display_path() -> String:
	return ProjectSettings.globalize_path(SONGS_DIR)


func get_scan_directories() -> Array[String]:
	var dirs: Array[String] = [SONGS_DIR]
	if OS.get_name() == "Android":
		var ext_dir := "/storage/emulated/0/Android/data/com.deepcuts.rhythm/files/songs"
		if DirAccess.dir_exists_absolute(ext_dir):
			dirs.append(ext_dir)
		else:
			DirAccess.make_dir_recursive_absolute(ext_dir)
			if DirAccess.dir_exists_absolute(ext_dir):
				dirs.append(ext_dir)
	return dirs


func seed_bundled_songs() -> void:
	ensure_songs_dir()
	for entry in BUNDLED_SEEDS:
		var src_path: String = entry["src"]
		var dst_path: String = entry["dst"]
		if FileAccess.file_exists(dst_path):
			continue
		if not FileAccess.file_exists(src_path):
			continue
		var bytes := FileAccess.get_file_as_bytes(src_path)
		if bytes.is_empty():
			continue
		var out := FileAccess.open(dst_path, FileAccess.WRITE)
		if out != null:
			out.store_buffer(bytes)
			out.close()


func scan_songs() -> Array[Dictionary]:
	ensure_songs_dir()
	var results: Array[Dictionary] = []
	var seen_keys: Dictionary = {}

	for dir_path in get_scan_directories():
		var d := DirAccess.open(dir_path)
		if d == null:
			continue
		d.list_dir_begin()
		var fname := d.get_next()
		while fname != "":
			if not d.current_is_dir() and fname.to_lower().ends_with(".json"):
				var json_path := dir_path.path_join(fname)
				var entry := _try_load_song_entry(dir_path, json_path)
				if not entry.is_empty():
					var key: String = str(entry["stem"]).to_lower()
					if not seen_keys.has(key):
						seen_keys[key] = true
						results.append(entry)
			fname = d.get_next()
		d.list_dir_end()

	results.sort_custom(func(a: Dictionary, b: Dictionary) -> bool:
		return str(a.get("title", "")).nocasecmp_to(str(b.get("title", ""))) < 0
	)
	return results


func _try_load_song_entry(dir_path: String, json_path: String) -> Dictionary:
	var txt := FileAccess.get_file_as_string(json_path)
	if txt.is_empty():
		return {}
	var parsed: Variant = JSON.parse_string(txt)
	if typeof(parsed) != TYPE_DICTIONARY:
		return {}
	var data: Dictionary = parsed
	if not data.has("difficulties"):
		return {}

	var stem := json_path.get_file().get_basename()
	var audio_path := _resolve_audio_path(dir_path, stem, str(data.get("audio_file", "")))
	if audio_path.is_empty():
		return {}

	return {
		"stem": stem,
		"title": str(data.get("title", stem)),
		"tempo": float(data.get("tempo", 120.0)),
		"tempo_confidence": float(data.get("tempo_confidence", 1.0)),
		"duration_ms": int(data.get("duration_ms", 0)),
		"sections": data.get("sections", []),
		"difficulties": data.get("difficulties", {}),
		"json_path": json_path,
		"audio_path": audio_path,
	}


func _resolve_audio_path(dir_path: String, stem: String, audio_file_field: String) -> String:
	# Match same-name stem first (.ogg or .mp3), then fallback to audio_file field in same folder
	var candidates: Array[String] = [
		dir_path.path_join(stem + ".ogg"),
		dir_path.path_join(stem + ".mp3"),
	]
	if not audio_file_field.is_empty():
		var base_audio := audio_file_field.get_file()
		var ext := base_audio.get_extension().to_lower()
		if ext == "ogg" or ext == "mp3":
			candidates.append(dir_path.path_join(base_audio))
	for cand in candidates:
		if FileAccess.file_exists(cand):
			return cand
	return ""


func load_audio_stream(audio_path: String) -> AudioStream:
	var ext := audio_path.get_extension().to_lower()
	if ext == "ogg":
		return AudioStreamOggVorbis.load_from_file(audio_path)
	if ext == "mp3":
		var bytes := FileAccess.get_file_as_bytes(audio_path)
		if bytes.is_empty():
			return null
		var mp3 := AudioStreamMP3.new()
		mp3.data = bytes
		return mp3
	return null
