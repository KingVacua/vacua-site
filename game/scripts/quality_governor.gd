extends Node

## Keeps the frame rate steady with simple, reversible quality steps.
## Automatic changes use a hysteresis window so the view does not flicker.

signal changed(level_name: String)

const TARGET_FPS := 60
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
var _window_time := 0.0
var _frames := 0
var _low_windows := 0
var _high_windows := 0


func _ready() -> void:
	Engine.max_fps = TARGET_FPS
	_applied_once = true
	_apply_visuals()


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
	_low_windows = 0
	_high_windows = 0
	_applied_once = true
	_apply_visuals()
	changed.emit(level_name())


func _process(delta: float) -> void:
	if not auto_adapt or DisplayServer.get_name() == "headless":
		return
	_window_time += delta
	_frames += 1
	if _window_time < 1.0:
		return
	var fps := float(_frames) / _window_time
	_window_time = 0.0
	_frames = 0
	if fps < float(TARGET_FPS) * 0.82:
		_low_windows += 1
		_high_windows = 0
	elif fps > float(TARGET_FPS) * 0.96:
		_high_windows += 1
		_low_windows = 0
	else:
		_low_windows = 0
		_high_windows = 0
	if _low_windows >= 2 and level_index < LEVELS.size() - 1:
		set_level(level_index + 1)
	elif _high_windows >= 5 and level_index > 0:
		set_level(level_index - 1)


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
