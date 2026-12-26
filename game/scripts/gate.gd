extends "res://scripts/door.gd"

## The north gate to Glass Gardens. It stays sealed until all three signal
## pylons wake, then swings open as two doors in the same world scene. After
## that the player can open or close it again.


func _init() -> void:
	door_id = "north_gate"
	display_name = "Glass Gardens gate"
	locked_until_area = "glass_gardens"
	locked_prompt = "Gate to Glass Gardens - wake all 3 signal pylons (%d/3)"
	locked_notice = "The gate is sealed. Wake all three signal pylons."
	open_angle_degrees = 100.0
	right_open_angle_degrees = -100.0
	doorway_half_width = 2.7
	doorway_half_depth = 0.7
