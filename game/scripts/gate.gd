extends Node3D

## The north gate to Glass Gardens. It opens only when all pylons are awake.
@export var area_id := "glass_gardens"

@onready var barrier: MeshInstance3D = get_node_or_null("Barrier")
@onready var barrier_body: StaticBody3D = get_node_or_null("BarrierBody")
@onready var label: Label3D = get_node_or_null("Label")


func _ready() -> void:
	add_to_group("interactable")
	if not GameState.state_changed.is_connected(_sync):
		GameState.state_changed.connect(_sync)
	if not GameState.area_unlocked.is_connected(_on_area_unlocked):
		GameState.area_unlocked.connect(_on_area_unlocked)
	_sync()


func is_open() -> bool:
	return GameState.state.is_area_unlocked(area_id)


func can_interact() -> bool:
	return not is_open()


func get_prompt() -> String:
	if is_open():
		return ""
	return "Gate to Glass Gardens - wake all 3 signal pylons (%d/3)" % GameState.state.pylons_awake()


func interact(_player: Node3D) -> void:
	if is_open():
		return
	GameState.notify("The gate is sealed. Wake all three signal pylons.")


func _on_area_unlocked(unlocked_id: String) -> void:
	if unlocked_id == area_id:
		_sync()


func _sync() -> void:
	var open := is_open()
	if barrier != null:
		barrier.visible = not open
	if barrier_body != null:
		var collider := barrier_body.get_node_or_null("CollisionShape3D") as CollisionShape3D
		if collider != null:
			collider.set_deferred("disabled", open)
	if label != null:
		label.text = "GLASS GARDENS OPEN" if open else "GLASS GARDENS"
