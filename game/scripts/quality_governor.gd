extends Node

## Keeps the frame rate steady with simple, reversible quality steps.
## It watches short windows and frame debt, and steps down on a hitch or a
## rising slow-frame trend before a long freeze starts. Higher quality returns
## only after several clean windows so the view does not flicker.

signal changed(level_name: String)

const TARGET_FPS := 60
const TARGET_FRAME_MS := 1000.0 / 60.0
const LOW_FPS := 49.0
const HIGH_FPS := 58.0
const PREDICT_FPS := 54.0
const EVAL_WINDOW := 0.5
const WARMUP_SECONDS := 0.75
const HITCH_MS := 90.0
const DEBT_LIMIT_MS := 120.0
const DEBT_HIGH_LIMIT_MS := 40.0
const COOLDOWN_SECONDS := 1.0
const RECOVERY_COOLDOWN_SECONDS := 1.5
const RECOVERY_WINDOWS := 4
const LEVELS := [
	{"name": "High", "render_scale": 1.0, "shadows": true, "shadow_distance": 45.0, "motes": true},
	{"name": "Balanced", "render_scale": 0.85, "shadows": true, "shadow_distance": 30.0, "motes": true},
	{"name": "Low", "render_scale": 0.7, "shadows": false, "shadow_distance": 20.0, "motes": false},
]

var auto_adapt := true
var level_index := 0
var sun: DirectionalLight3D = null
var motes: CPUParticles3D = null

var _applied_once := false
var _warmup_left := WARMUP_SECONDS
var _cooldown_left := 0.0
var _window_time := 0.0
var _window_frames := 0
var _window_debt_ms := 0.0
var _window_slow_frames := 0
var _window_hitch := false
var _low_windows := 0
var _high_windows := 0


func _ready() -> void:
	Engine.max_fps = TARGET_FPS
	if _should_start_balanced():
		level_index = 1
	_applied_once = true
	_apply_visuals()


func _notification(what: int) -> void:
	if what in [
		NOTIFICATION_WM_WINDOW_FOCUS_IN,
		NOTIFICATION_APPLICATION_RESUMED,
		NOTIFICATION_APPLICATION_FOCUS_IN,
	]:
		reset_metrics(0.25)


func _should_start_balanced() -> bool:
	if DisplayServer.get_name() == "headless":
		return false
	if OS.has_feature("web") or OS.has_feature("mobile") or OS.has_feature("android") or OS.has_feature("ios"):
		return true
	return OS.get_processor_count() <= 2


func setup(world_root: Node) -> void:
	if world_root == null:
		return
	sun = world_root.get_node_or_null("Sun") as DirectionalLight3D
	motes = world_root.get_node_or_null("PlazaMotes") as CPUParticles3D
	_apply_visuals()


func level_name() -> String:
	return str(LEVELS[level_index]["name"])


func current_render_scale() -> float:
	return float(LEVELS[level_index]["render_scale"])


func set_level(index: int) -> void:
	var clamped := clampi(index, 0, LEVELS.size() - 1)
	if clamped == level_index and _applied_once:
		return
	level_index = clamped
	_reset_window()
	_low_windows = 0
	_high_windows = 0
	_cooldown_left = 0.0
	_applied_once = true
	_apply_visuals()
	changed.emit(level_name())


func reset_metrics(warmup_seconds: float = WARMUP_SECONDS) -> void:
	## Tests use this to start measurement from a known point.
	_warmup_left = maxf(0.0, warmup_seconds)
	_cooldown_left = 0.0
	_reset_window()
	_low_windows = 0
	_high_windows = 0


func sample_frame_ms(frame_ms: float) -> void:
	## Feed one frame time. _process calls this on real displays; tests call it
	## directly so the response can be checked without a GPU.
	if not auto_adapt:
		return
	var ms := clampf(frame_ms, 0.0, 1000.0)
	if ms <= 0.0:
		return
	if _warmup_left > 0.0:
		_warmup_left = maxf(0.0, _warmup_left - ms / 1000.0)
		return
	if _cooldown_left > 0.0:
		_cooldown_left = maxf(0.0, _cooldown_left - ms / 1000.0)
		return
	_window_time += ms / 1000.0
	_window_frames += 1
	if ms > TARGET_FRAME_MS:
		_window_debt_ms += ms - TARGET_FRAME_MS
	if ms >= HITCH_MS:
		_window_hitch = true
	if ms > TARGET_FRAME_MS * 1.35:
		_window_slow_frames += 1
	if _window_time < EVAL_WINDOW:
		return
	var fps := float(_window_frames) / maxf(_window_time, 0.001)
	var slow_ratio := float(_window_slow_frames) / float(maxi(1, _window_frames))
	var hitch := _window_hitch
	var debt := _window_debt_ms
	var predicted_low := fps < PREDICT_FPS and slow_ratio >= 0.25
	var urgent := hitch or fps < LOW_FPS - 4.0 or debt >= DEBT_LIMIT_MS
	var low := fps < LOW_FPS or debt >= DEBT_LIMIT_MS or hitch or predicted_low
	var high := fps > HIGH_FPS and not hitch and debt < DEBT_HIGH_LIMIT_MS
	_reset_window()
	if low:
		_low_windows += 1
		_high_windows = 0
		if level_index < LEVELS.size() - 1 and (urgent or _low_windows >= 2):
			set_level(level_index + 1)
			_cooldown_left = COOLDOWN_SECONDS
	elif high:
		_high_windows += 1
		_low_windows = 0
		if level_index > 0 and _high_windows >= RECOVERY_WINDOWS:
			set_level(level_index - 1)
			_cooldown_left = RECOVERY_COOLDOWN_SECONDS
	else:
		_low_windows = 0
		_high_windows = 0


func _process(delta: float) -> void:
	if not auto_adapt or DisplayServer.get_name() == "headless":
		return
	sample_frame_ms(delta * 1000.0)


func _reset_window() -> void:
	_window_time = 0.0
	_window_frames = 0
	_window_debt_ms = 0.0
	_window_slow_frames = 0
	_window_hitch = false


func _apply_visuals() -> void:
	var cfg: Dictionary = LEVELS[level_index]
	var viewport := get_viewport()
	if viewport != null:
		viewport.scaling_3d_scale = float(cfg["render_scale"])
	if is_instance_valid(sun):
		sun.shadow_enabled = bool(cfg["shadows"])
		sun.directional_shadow_max_distance = float(cfg["shadow_distance"])
	if is_instance_valid(motes):
		motes.emitting = bool(cfg["motes"])
