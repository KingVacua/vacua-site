extends Node3D

## A signal pylon. Waking it is a play action that earns game currency.
@export var pylon_id := "dawn"
@export var display_name := "Dawn Pylon"

@onready var crystal: MeshInstance3D = get_node_or_null("Crystal")
@onready var beam: MeshInstance3D = get_node_or_null("Beam")
@onready var ring: MeshInstance3D = get_node_or_null("Ring")

var _crystal_mat: StandardMaterial3D
var _time := 0.0
var _base_y := 3.25


func _ready() -> void:
	add_to_group("interactable")
	if crystal != null:
		_base_y = crystal.position.y
		var current = crystal.material_override
		if current is StandardMaterial3D:
			_crystal_mat = current.duplicate()
			crystal.material_override = _crystal_mat
	if not GameState.state_changed.is_connected(_sync):
		GameState.state_changed.connect(_sync)
	_sync()


func _process(delta: float) -> void:
	_time += delta
	if ring != null:
		ring.rotate_y(delta * (1.15 if is_awake() else 0.25))
	if crystal != null and is_awake():
		crystal.position.y = _base_y + sin(_time * 1.9 + float(pylon_id.length())) * 0.05


func is_awake() -> bool:
	return GameState.state.is_pylon_active(pylon_id)


func can_interact() -> bool:
	return not is_awake()


func get_prompt() -> String:
	if is_awake():
		return ""
	return "Wake the %s" % display_name


func interact(_player: Node3D) -> void:
	var result: Dictionary = GameState.activate_pylon(pylon_id)
	if not bool(result.get("ok", false)):
		return
	var earned := int(result.get("earned", 0))
	var unlocked := str(result.get("unlocked_area", ""))
	if unlocked == WorldState.AREA_GARDENS:
		GameState.notify("%s awake. Glass Gardens is open. +%d Sparks" % [display_name, earned])
	else:
		GameState.notify("%s awake. +%d Sparks" % [display_name, earned])


func _sync() -> void:
	var awake := is_awake()
	if beam != null:
		beam.visible = awake
	if _crystal_mat == null:
		return
	if awake:
		_crystal_mat.albedo_color = Color(1.0, 0.82, 0.38)
		_crystal_mat.emission_enabled = true
		_crystal_mat.emission = Color(1.0, 0.72, 0.28)
		_crystal_mat.emission_energy_multiplier = 2.8
	else:
		_crystal_mat.albedo_color = Color(0.16, 0.42, 0.48)
		_crystal_mat.emission_enabled = true
		_crystal_mat.emission = Color(0.12, 0.45, 0.55)
		_crystal_mat.emission_energy_multiplier = 0.9
