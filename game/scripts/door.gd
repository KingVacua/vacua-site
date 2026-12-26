extends Node3D

## Operable door in the continuous world scene. It swings real leaves, keeps
## one doorway collider in step, and never changes scenes or opens a loading
## screen. Door state lives in WorldState so the save file keeps it.
@export var door_id := "door"
@export var display_name := "Door"
@export var locked_until_area := ""
@export var locked_prompt := "Locked (%d/3)"
@export var locked_notice := "This door is sealed."
@export var open_angle_degrees := 95.0
@export var right_open_angle_degrees := 0.0
@export var swing_seconds := 0.45
@export var doorway_half_width := 1.0
@export var doorway_half_depth := 0.8

@onready var hinge_left: Node3D = get_node_or_null("HingeLeft")
@onready var hinge_right: Node3D = get_node_or_null("HingeRight")
@onready var doorway_body: StaticBody3D = get_node_or_null("DoorwayBody")
@onready var doorway_shape: CollisionShape3D = get_node_or_null("DoorwayBody/CollisionShape3D")
@onready var lamp: MeshInstance3D = get_node_or_null("DoorLamp")

var _closed_left := Vector3.ZERO
var _closed_right := Vector3.ZERO
var _lamp_mat: StandardMaterial3D = null
var _open_amount := 0.0
var _target_open := 0.0
var _synced_once := false
var _collider_disabled := false


func _ready() -> void:
	add_to_group("interactable")
	if hinge_left != null:
		_closed_left = hinge_left.rotation
	if hinge_right != null:
		_closed_right = hinge_right.rotation
	if lamp != null:
		var current = lamp.material_override
		if current is StandardMaterial3D:
			_lamp_mat = current.duplicate()
			lamp.material_override = _lamp_mat
	if not GameState.state_changed.is_connected(_sync):
		GameState.state_changed.connect(_sync)
	_sync()


func _process(delta: float) -> void:
	var step := delta / maxf(swing_seconds, 0.01)
	_open_amount = move_toward(_open_amount, _target_open, step)
	_apply_swing()
	_apply_lamp()
	_refresh_collider()


func is_locked() -> bool:
	return locked_until_area != "" and not GameState.state.is_area_unlocked(locked_until_area)


func is_open() -> bool:
	return GameState.state.is_door_open(door_id)


func can_interact() -> bool:
	return true


func get_prompt() -> String:
	if is_locked():
		return locked_prompt % GameState.state.pylons_awake()
	if is_open():
		return "Close %s" % display_name
	return "Open %s" % display_name


func interact(_player: Node3D) -> void:
	if is_locked():
		GameState.notify(locked_notice)
		return
	var want_open := not GameState.state.is_door_open(door_id)
	var result: Dictionary = GameState.set_door_open(door_id, want_open)
	if bool(result.get("ok", false)):
		GameState.notify("%s %s." % [display_name, "opened" if want_open else "closed"])


func open_fraction() -> float:
	return _open_amount


func lamp_energy() -> float:
	if _lamp_mat == null:
		return 0.0
	return _lamp_mat.emission_energy_multiplier


func _sync() -> void:
	_target_open = 1.0 if is_open() else 0.0
	if not _synced_once:
		_synced_once = true
		_open_amount = _target_open
		_apply_swing()
	_refresh_collider()


func _apply_swing() -> void:
	var eased := _open_amount * _open_amount * (3.0 - 2.0 * _open_amount)
	if hinge_left != null:
		hinge_left.rotation = _closed_left + Vector3(0.0, deg_to_rad(open_angle_degrees) * eased, 0.0)
	if hinge_right != null:
		hinge_right.rotation = _closed_right + Vector3(0.0, deg_to_rad(right_open_angle_degrees) * eased, 0.0)


func _apply_lamp() -> void:
	if _lamp_mat == null:
		return
	var daylight := 1.0
	var world := get_tree().get_first_node_in_group("world")
	if world != null and world.has_method("daylight_amount"):
		daylight = clampf(float(world.daylight_amount()), 0.0, 1.0)
	_lamp_mat.emission_energy_multiplier = lerpf(2.6, 0.25, daylight)


func _refresh_collider() -> void:
	if doorway_shape == null:
		return
	var should_disable := false
	if not is_locked():
		should_disable = _target_open > 0.01 or _open_amount > 0.02
		if not should_disable and _collider_disabled and _player_in_doorway():
			# Keep a closing door clear until the player steps out.
			should_disable = true
	if should_disable == _collider_disabled:
		return
	_collider_disabled = should_disable
	doorway_shape.set_deferred("disabled", should_disable)


func _player_in_doorway() -> bool:
	var player := get_tree().get_first_node_in_group("player") as Node3D
	if player == null:
		return false
	var local := to_local(player.global_position)
	return (
		absf(local.x) <= doorway_half_width
		and absf(local.z) <= doorway_half_depth
		and local.y >= -0.2
		and local.y <= 3.6
	)
