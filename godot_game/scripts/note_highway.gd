class_name NoteHighway
extends Control
## 3-lane perspective rhythm highway with multitouch lane zones, tap/hold rendering, and hit flashes.

signal lane_pressed(lane: int)
signal lane_released(lane: int)

const STATE_PENDING := 0
const STATE_HOLDING := 1
const STATE_DONE := 2
const STATE_MISSED := 3

const HOLD_SEGMENTS := 5

var _song_time_ms: float = -1500.0
var _approach_ms: float = 1250.0
var _notes: Array = []

var _lane_touch_counts: Array[int] = [0, 0, 0]
var _finger_lanes: Dictionary = {}  # pointer_id -> lane_idx
var _lane_flash_alpha: Array[float] = [0.0, 0.0, 0.0]
var _lane_flash_colors: Array[Color] = [Color.WHITE, Color.WHITE, Color.WHITE]


func _ready() -> void:
	mouse_filter = Control.MOUSE_FILTER_STOP
	set_process(true)
	set_process_input(true)


func set_approach_ms(ms: float) -> void:
	_approach_ms = maxf(300.0, ms)


func set_playback_state(song_time_ms: float, notes: Array) -> void:
	_song_time_ms = song_time_ms
	_notes = notes
	queue_redraw()


func trigger_lane_flash(lane: int, judgment: String) -> void:
	if lane < 0 or lane > 2:
		return
	_lane_flash_alpha[lane] = 1.0
	if judgment == "PERFECT":
		_lane_flash_colors[lane] = Config.color_perfect
	elif judgment == "GOOD":
		_lane_flash_colors[lane] = Config.color_good
	else:
		_lane_flash_colors[lane] = Config.color_miss
	queue_redraw()


func _process(delta: float) -> void:
	var dirty := false
	for i in range(3):
		if _lane_flash_alpha[i] > 0.0:
			_lane_flash_alpha[i] = maxf(0.0, _lane_flash_alpha[i] - delta * 4.5)
			dirty = true
	if dirty:
		queue_redraw()


# --- Multitouch + desktop mouse/keyboard input ---
func _x_to_lane(x: float) -> int:
	var w := maxf(1.0, size.x)
	return clampi(int(floor((x / w) * 3.0)), 0, 2)


func _press_pointer(pointer_id: int, lane: int) -> void:
	if _finger_lanes.has(pointer_id):
		var old_lane: int = int(_finger_lanes[pointer_id])
		if old_lane == lane:
			return
		_release_pointer(pointer_id)
	_finger_lanes[pointer_id] = lane
	_lane_touch_counts[lane] += 1
	if _lane_touch_counts[lane] == 1:
		lane_pressed.emit(lane)
		queue_redraw()


func _release_pointer(pointer_id: int) -> void:
	if not _finger_lanes.has(pointer_id):
		return
	var lane: int = int(_finger_lanes[pointer_id])
	_finger_lanes.erase(pointer_id)
	_lane_touch_counts[lane] = maxi(0, _lane_touch_counts[lane] - 1)
	if _lane_touch_counts[lane] == 0:
		lane_released.emit(lane)
		queue_redraw()


func _gui_input(event: InputEvent) -> void:
	if event is InputEventScreenTouch:
		var touch := event as InputEventScreenTouch
		if touch.pressed:
			_press_pointer(touch.index, _x_to_lane(touch.position.x))
		else:
			_release_pointer(touch.index)
		accept_event()
		return

	if event is InputEventScreenDrag:
		var drag := event as InputEventScreenDrag
		if _finger_lanes.has(drag.index):
			_press_pointer(drag.index, _x_to_lane(drag.position.x))
		accept_event()
		return

	if event is InputEventMouseButton:
		if event.device == InputEvent.DEVICE_ID_EMULATION:
			return
		var mb := event as InputEventMouseButton
		if mb.button_index == MOUSE_BUTTON_LEFT:
			if mb.pressed:
				_press_pointer(-100, _x_to_lane(mb.position.x))
			else:
				_release_pointer(-100)
			accept_event()


func _input(event: InputEvent) -> void:
	if not is_visible_in_tree():
		return
	if event is InputEventKey:
		var ke := event as InputEventKey
		if ke.echo:
			return
		var lane := -1
		if ke.keycode == KEY_D or ke.keycode == KEY_1:
			lane = 0
		elif ke.keycode == KEY_F or ke.keycode == KEY_2:
			lane = 1
		elif ke.keycode == KEY_J or ke.keycode == KEY_3:
			lane = 2
		if lane >= 0:
			var pid := -200 - lane
			if ke.pressed:
				_press_pointer(pid, lane)
			else:
				_release_pointer(pid)


# --- Perspective projection helpers ---
func _persp_y(t: float, y_top: float, y_hit: float) -> float:
	return lerpf(y_top, y_hit, t)


func _persp_x(lane_frac: float, t: float, cx: float, top_w: float, hit_w: float) -> float:
	var w_at_t := lerpf(top_w, hit_w, t)
	return cx + (lane_frac - 0.5) * w_at_t


func _progress_to_persp(p: float) -> float:
	# p=0 at horizon, p=1 at hit line. Smooth perspective foreshortening.
	if p <= 0.0:
		return 0.0
	return pow(p, 1.35)


func _draw_lane_quad(
	lane: int,
	t0: float,
	t1: float,
	inset_frac: float,
	color: Color,
	y_top: float,
	y_hit: float,
	cx: float,
	top_w: float,
	hit_w: float,
) -> void:
	var f0 := (float(lane) + inset_frac) / 3.0
	var f1 := (float(lane + 1) - inset_frac) / 3.0
	var y0 := _persp_y(t0, y_top, y_hit)
	var y1 := _persp_y(t1, y_top, y_hit)
	var pts := PackedVector2Array([
		Vector2(_persp_x(f0, t0, cx, top_w, hit_w), y0),
		Vector2(_persp_x(f1, t0, cx, top_w, hit_w), y0),
		Vector2(_persp_x(f1, t1, cx, top_w, hit_w), y1),
		Vector2(_persp_x(f0, t1, cx, top_w, hit_w), y1),
	])
	draw_colored_polygon(pts, color)


func _draw() -> void:
	var w := size.x
	var h := size.y
	if w <= 10.0 or h <= 10.0:
		return

	var cx := w * 0.5
	var y_top := h * 0.05
	var y_hit := h * 0.80
	var t_bottom := (h - y_top) / maxf(1.0, y_hit - y_top)
	var top_w := minf(w * 0.42, 460.0)
	var hit_w := minf(w * 0.94, 1000.0)

	# 1. Highway lane surfaces
	for lane in range(3):
		var base_col := Color("#121720") if lane % 2 == 0 else Color("#0F131B")
		_draw_lane_quad(lane, 0.0, t_bottom, 0.0, base_col, y_top, y_hit, cx, top_w, hit_w)

		# Pressed touch zone highlight
		if _lane_touch_counts[lane] > 0:
			var press_col: Color = Config.lane_colors[lane]
			press_col.a = 0.16
			_draw_lane_quad(lane, 0.0, t_bottom, 0.01, press_col, y_top, y_hit, cx, top_w, hit_w)

		# Judgment hit flash near hit line
		if _lane_flash_alpha[lane] > 0.01:
			var fc := _lane_flash_colors[lane]
			fc.a = 0.42 * _lane_flash_alpha[lane]
			_draw_lane_quad(lane, 0.72, 1.06, 0.02, fc, y_top, y_hit, cx, top_w, hit_w)

	# 2. Perspective lane dividers & outer rails
	for i in range(4):
		var frac := float(i) / 3.0
		var p_top := Vector2(_persp_x(frac, 0.0, cx, top_w, hit_w), y_top)
		var p_bot := Vector2(_persp_x(frac, t_bottom, cx, top_w, hit_w), h)
		var rail_col := Color("#3B4659") if (i == 0 or i == 3) else Color("#252D3B")
		draw_line(p_top, p_bot, rail_col, 2.5 if (i == 0 or i == 3) else 1.5, true)

	# 3. Hit line & lane receptors
	var hit_left := _persp_x(0.0, 1.0, cx, top_w, hit_w)
	var hit_right := _persp_x(1.0, 1.0, cx, top_w, hit_w)
	draw_line(Vector2(hit_left, y_hit), Vector2(hit_right, y_hit), Color(0.49, 1.0, 0.42, 0.25), 14.0, true)
	draw_line(Vector2(hit_left, y_hit), Vector2(hit_right, y_hit), Color("#E6EDF3"), 3.5, true)

	for lane in range(3):
		var rc: Color = Config.lane_colors[lane]
		rc.a = 0.85 if _lane_touch_counts[lane] > 0 else 0.45
		_draw_lane_quad(lane, 0.985, 1.015, 0.08, Color(rc.r, rc.g, rc.b, 0.16), y_top, y_hit, cx, top_w, hit_w)
		var rx0 := _persp_x((float(lane) + 0.08) / 3.0, 1.0, cx, top_w, hit_w)
		var rx1 := _persp_x((float(lane + 1) - 0.08) / 3.0, 1.0, cx, top_w, hit_w)
		draw_rect(Rect2(rx0, y_hit - 10.0, rx1 - rx0, 20.0), rc, false, 2.5)

	# 4. Falling notes (taps and holds)
	for note_var in _notes:
		var note: Dictionary = note_var
		var state: int = int(note["state"])
		if state == STATE_DONE:
			continue

		var lane: int = int(note["lane"])
		var t_head: float = float(note["time_ms"])
		var t_tail: float = float(note["end_ms"])
		var is_hold: bool = bool(note["is_hold"])

		var p_head := 1.0 - ((t_head - _song_time_ms) / _approach_ms)
		var p_tail := 1.0 - ((t_tail - _song_time_ms) / _approach_ms)

		if p_tail < 0.0:
			continue
		if p_head > 1.25 and not (is_hold and p_tail <= 1.25):
			continue

		var base_col: Color = Config.lane_colors[lane]
		if state == STATE_MISSED:
			base_col = Color(0.45, 0.45, 0.50, 0.45)

		# Hold tail ribbon
		if is_hold:
			var vis_tail := clampf(p_tail, 0.0, 1.15)
			var vis_head := clampf(p_head, 0.0, 1.15)
			if state == STATE_HOLDING:
				vis_head = 1.0
			if vis_head > vis_tail:
				var body_col := Color(base_col.r, base_col.g, base_col.b, 0.52 if state != STATE_HOLDING else 0.78)
				for s in range(HOLD_SEGMENTS):
					var f0 := float(s) / float(HOLD_SEGMENTS)
					var f1 := float(s + 1) / float(HOLD_SEGMENTS)
					var pa := lerpf(vis_tail, vis_head, f0)
					var pb := lerpf(vis_tail, vis_head, f1)
					var ta := _progress_to_persp(pa)
					var tb := _progress_to_persp(pb)
					_draw_lane_quad(lane, ta, tb, 0.24, body_col, y_top, y_hit, cx, top_w, hit_w)

		# Note head cap
		var head_p := 1.0 if state == STATE_HOLDING else p_head
		if head_p >= 0.0 and head_p <= 1.22:
			var t_center := _progress_to_persp(head_p)
			var half_t := 0.015 + 0.012 * clampf(t_center, 0.0, 1.2)
			var head_col := Color.WHITE if state == STATE_HOLDING else base_col
			_draw_lane_quad(
				lane,
				maxf(0.0, t_center - half_t),
				t_center + half_t,
				0.10,
				head_col,
				y_top,
				y_hit,
				cx,
				top_w,
				hit_w,
			)

	# 5. Subtle touch-zone labels at bottom of highway
	var font := ThemeDB.fallback_font
	if font != null:
		var labels := ["KICK / 808", "SNARE / CLAP", "HI-HAT"]
		for lane in range(3):
			var lx0 := (w / 3.0) * float(lane)
			var lbl_col: Color = Config.lane_colors[lane]
			lbl_col.a = 0.72
			draw_string(
				font,
				Vector2(lx0, h - 32.0),
				labels[lane],
				HORIZONTAL_ALIGNMENT_CENTER,
				w / 3.0,
				24,
				lbl_col,
			)
