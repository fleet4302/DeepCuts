extends Node
## Central configuration for Deep Cuts Rhythm Core Prototype.
## Tweak judgment windows, visual approach speed, and calibration defaults here.

const SETTINGS_PATH := "user://settings.cfg"

# --- Timing & Judgment Windows (milliseconds) ---
var perfect_window_ms: float = 45.0
var good_window_ms: float = 100.0
var miss_early_window_ms: float = 140.0
var hold_release_grace_ms: float = 120.0

# --- Highway & Playback Timing (milliseconds) ---
var note_approach_ms: float = 1250.0
var lead_in_ms: float = 1500.0

# --- Calibration ---
var calibration_tap_target: int = 16
var calibration_bpm: float = 120.0

# --- Visual Theme (matches Deep Cuts 3-lane palette) ---
var lane_colors: Array[Color] = [
	Color("#7CFF6B"),  # Lane 0: Kick / 808 (Acid Green)
	Color("#FFB84D"),  # Lane 1: Snare / Clap (Amber)
	Color("#FF4D8D"),  # Lane 2: Hi-Hat (Hot Magenta)
]
var color_bg: Color = Color("#0D0F12")
var color_panel: Color = Color("#151920")
var color_border: Color = Color("#262D3A")
var color_text: Color = Color("#E6EDF3")
var color_muted: Color = Color("#8B949E")
var color_perfect: Color = Color("#7CFF6B")
var color_good: Color = Color("#FFB84D")
var color_miss: Color = Color("#FF4D8D")

# --- Saved User Settings ---
var calibration_offset_ms: float = 0.0
var debug_overlay_enabled: bool = true
var last_difficulty: String = "normal"


func _ready() -> void:
	load_settings()


func judge_error_ms(abs_err_ms: float) -> String:
	if abs_err_ms <= perfect_window_ms:
		return "PERFECT"
	if abs_err_ms <= good_window_ms:
		return "GOOD"
	return "MISS"


func load_settings() -> void:
	var cfg := ConfigFile.new()
	if cfg.load(SETTINGS_PATH) != OK:
		return
	calibration_offset_ms = float(cfg.get_value("audio", "calibration_offset_ms", 0.0))
	debug_overlay_enabled = bool(cfg.get_value("ui", "debug_overlay_enabled", true))
	last_difficulty = str(cfg.get_value("gameplay", "last_difficulty", "normal"))


func save_settings() -> void:
	var cfg := ConfigFile.new()
	cfg.set_value("audio", "calibration_offset_ms", calibration_offset_ms)
	cfg.set_value("ui", "debug_overlay_enabled", debug_overlay_enabled)
	cfg.set_value("gameplay", "last_difficulty", last_difficulty)
	cfg.save(SETTINGS_PATH)


func apply_safe_area_margins(margin_container: MarginContainer, base_pad: int = 24) -> void:
	if margin_container == null:
		return
	var top_pad: int = base_pad
	var bottom_pad: int = base_pad
	var left_pad: int = base_pad
	var right_pad: int = base_pad

	var win_size: Vector2i = DisplayServer.window_get_size()
	if win_size.x > 0 and win_size.y > 0:
		var safe: Rect2i = DisplayServer.get_display_safe_area()
		if safe.size.x > 0 and safe.size.y > 0:
			var vp_size: Vector2 = margin_container.get_viewport_rect().size
			if vp_size.x <= 0.0 or vp_size.y <= 0.0:
				vp_size = Vector2(1080.0, 1920.0)
			var sx: float = vp_size.x / float(win_size.x)
			var sy: float = vp_size.y / float(win_size.y)
			left_pad = maxi(base_pad, int(ceil(float(safe.position.x) * sx)) + base_pad)
			top_pad = maxi(base_pad, int(ceil(float(safe.position.y) * sy)) + base_pad)
			var right_px: int = maxi(0, win_size.x - (safe.position.x + safe.size.x))
			var bottom_px: int = maxi(0, win_size.y - (safe.position.y + safe.size.y))
			right_pad = maxi(base_pad, int(ceil(float(right_px) * sx)) + base_pad)
			bottom_pad = maxi(base_pad, int(ceil(float(bottom_px) * sy)) + base_pad)

	margin_container.add_theme_constant_override("margin_left", left_pad)
	margin_container.add_theme_constant_override("margin_top", top_pad)
	margin_container.add_theme_constant_override("margin_right", right_pad)
	margin_container.add_theme_constant_override("margin_bottom", bottom_pad)
