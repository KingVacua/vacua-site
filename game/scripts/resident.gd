extends Node3D

## A resident avatar in the world. Meeting one is an early play interaction.
@export var resident_id := "ari"
@export var display_name := "Ari"
@export var greeting := "Welcome to the plaza. Wake the signal pylons and the gate will open."
@export var repeat_line := "Good to see you again."

@onready var model: Node3D = get_node_or_null("Model")
@onready var arm_l: Node3D = get_node_or_null("Model/ArmL")
@onready var arm_r: Node3D = get_node_or_null("Model/ArmR")

var _time := 0.0


func _ready() -> void:
	add_to_group("interactable")
	_time = float(resident_id.length()) * 0.7


func _process(delta: float) -> void:
	_time += delta
	if model != null:
		model.position.y = sin(_time * 1.5) * 0.018
	if arm_l != null:
		arm_l.rotation.z = sin(_time * 1.2) * 0.06
	if arm_r != null:
		arm_r.rotation.z = -sin(_time * 1.2) * 0.06


func can_interact() -> bool:
	return true


func get_prompt() -> String:
	if GameState.state.is_resident_met(resident_id):
		return "Talk to %s" % display_name
	return "Meet %s" % display_name


func interact(_player: Node3D) -> void:
	var result: Dictionary = GameState.meet_resident(resident_id)
	if bool(result.get("ok", false)):
		GameState.notify("%s: %s +%d Sparks" % [display_name, greeting, int(result.get("earned", 0))])
	else:
		GameState.notify("%s: %s" % [display_name, repeat_line])
