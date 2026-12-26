extends Node3D

## Runtime owner for the generated world scene. Handles a small amount of
## ambient motion only. Game logic lives in the scene scripts and GameState.
@onready var orb: Node3D = get_node_or_null("Beacon/Orb")
@onready var orb_ring: Node3D = get_node_or_null("Beacon/OrbRing")
@onready var beacon_light: OmniLight3D = get_node_or_null("Beacon/BeaconLight")

var _time := 0.0
var _orb_base_y := 1.85


func _ready() -> void:
	add_to_group("world")
	if orb != null:
		_orb_base_y = orb.position.y


func _process(delta: float) -> void:
	_time += delta
	if orb != null:
		orb.rotate_y(delta * 0.45)
		orb.position.y = _orb_base_y + sin(_time * 1.3) * 0.08
	if orb_ring != null:
		orb_ring.rotate_z(delta * 0.35)
	if beacon_light != null:
		beacon_light.light_energy = 1.35 + sin(_time * 1.7) * 0.12
