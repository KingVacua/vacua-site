extends Node3D

## Main scene owner. Connects the world, player, HUD and quality governor.
## It also provides a repeatable benchmark mode for the performance tools.

@onready var world: Node3D = get_node_or_null("World")
@onready var player: CharacterBody3D = get_node_or_null("Player")
@onready var hud: CanvasLayer = get_node_or_null("HUD")
@onready var quality: Node = get_node_or_null("QualityGovernor")

var _area_name := "Arrival Plaza"
var _benchmark := false
var _bench_seconds := 6.0
var _bench_out := ""
var _bench_elapsed := 0.0
var _bench_warmup := 0.8
var _bench_frames_ms: Array = []


func _ready() -> void:
	if GameState.state != null and GameState.state.area_id() == WorldState.AREA_GARDENS:
		_area_name = "Glass Gardens"
	if quality != null and world != null and quality.has_method("setup"):
		quality.setup(world)
	if hud != null and player != null:
		hud.bind_player(player)
		hud.set_area_name(_area_name)
	if player != null and hud != null and player.has_signal("prompt_changed"):
		if not player.prompt_changed.is_connected(hud.set_prompt):
			player.prompt_changed.connect(hud.set_prompt)
	if quality != null and hud != null and quality.has_signal("changed"):
		if not quality.changed.is_connected(hud.set_quality_label):
			quality.changed.connect(hud.set_quality_label)
		hud.set_quality_label(quality.level_name())
	_parse_benchmark_args()
	if _benchmark:
		GameState.autosave_enabled = false
		if quality != null:
			quality.auto_adapt = false


func _process(delta: float) -> void:
	if _benchmark:
		_run_benchmark(delta)
		return
	if player != null and hud != null:
		var next_area := "Arrival Plaza"
		if player.global_position.z < -13.0 and GameState.state.is_area_unlocked(WorldState.AREA_GARDENS):
			next_area = "Glass Gardens"
		if next_area != _area_name:
			_area_name = next_area
			hud.set_area_name(_area_name)
			GameState.record_character_state(player.global_position, player.yaw, player.elevation)


func _parse_benchmark_args() -> void:
	for arg in OS.get_cmdline_user_args():
		if arg == "--benchmark":
			_benchmark = true
		elif arg.begins_with("--benchmark-seconds="):
			_bench_seconds = clampf(float(arg.get_slice("=", 1)), 1.0, 120.0)
			_benchmark = true
		elif arg.begins_with("--benchmark-out="):
			_bench_out = arg.get_slice("=", 1)
			_benchmark = true


func _run_benchmark(delta: float) -> void:
	if player != null:
		player.test_input = Vector2(0, -1)
		player.yaw = sin(_bench_elapsed * 0.5) * 0.9
	_bench_elapsed += delta
	if _bench_elapsed < _bench_warmup:
		return
	_bench_frames_ms.append(delta * 1000.0)
	if _bench_elapsed < _bench_warmup + _bench_seconds:
		return
	_finish_benchmark()


func _finish_benchmark() -> void:
	_benchmark = false
	var frames := _bench_frames_ms.duplicate()
	var count := frames.size()
	var total_ms := 0.0
	for value in frames:
		total_ms += float(value)
	frames.sort()
	var average_ms := total_ms / float(maxi(1, count))
	var p95_index := clampi(int(ceil(float(count) * 0.95)) - 1, 0, maxi(0, count - 1))
	var p95_ms := float(frames[p95_index]) if count > 0 else 0.0
	var max_ms := float(frames[count - 1]) if count > 0 else 0.0
	var measured_seconds := total_ms / 1000.0
	var avg_fps := float(count) / maxf(measured_seconds, 0.001)
	var adapter := RenderingServer.get_video_adapter_name()
	var gpu_measured := DisplayServer.get_name() != "headless" and adapter != ""
	var report := {
		"godot_version": str(Engine.get_version_info().get("string", "")),
		"renderer": str(ProjectSettings.get_setting("rendering/renderer/rendering_method", "")),
		"display_server": DisplayServer.get_name(),
		"adapter": adapter,
		"gpu_measured": gpu_measured,
		"quality_level": str(quality.level_name()) if quality != null and quality.has_method("level_name") else "",
		"target_fps": 60,
		"frames": count,
		"seconds": measured_seconds,
		"avg_fps": avg_fps,
		"p95_frame_ms": p95_ms,
		"max_frame_ms": max_ms,
		"draw_calls": int(RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_DRAW_CALLS_IN_FRAME)),
		"primitives": int(RenderingServer.get_rendering_info(RenderingServer.RENDERING_INFO_TOTAL_PRIMITIVES_IN_FRAME)),
	}
	var out_path := _bench_out
	if out_path == "":
		out_path = ProjectSettings.globalize_path("res://build/benchmark_report.json")
	var directory := out_path.get_base_dir()
	if directory != "":
		DirAccess.make_dir_recursive_absolute(directory)
	var file := FileAccess.open(out_path, FileAccess.WRITE)
	if file == null:
		push_error("Could not write benchmark report: %s" % out_path)
		print("VACUA BENCHMARK WRITE FAILED: ", out_path)
		get_tree().quit(1)
		return
	file.store_string(JSON.stringify(report, "  "))
	file.close()
	print("VACUA BENCHMARK SAVED: ", out_path)
	print("VACUA BENCHMARK avg_fps=%.2f p95_ms=%.2f gpu_measured=%s" % [avg_fps, p95_ms, str(gpu_measured)])
	get_tree().quit(0)
