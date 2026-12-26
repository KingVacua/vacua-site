extends CharacterBody3D

## Third-person avatar controller for keyboard, mouse and touch.
## Movement and camera are deliberately simple so the web build stays smooth.

signal prompt_changed(text: String)

const ACCELERATION := 20.0
const DECELERATION := 24.0
const GRAVITY := 22.0
const CAMERA_DISTANCE := 7.2
const CAMERA_TARGET_HEIGHT := 1.55
const CAMERA_MIN_ELEVATION := 0.12
const CAMERA_MAX_ELEVATION := 0.95
const MOUSE_SENSITIVITY := 0.0026
const TOUCH_SENSITIVITY := 0.0055
const INTERACT_RADIUS := 3.0
const INTERACT_SCAN_INTERVAL := 0.08
const SESSION_SYNC_INTERVAL := 0.25

@export var spawn_point := Vector3(0, 0.06, 11.5)

var yaw := 0.0
var elevation := 0.38
var test_input := Vector2.ZERO
var test_sprint := false
var controls_locked := false
var movement: CharacterMovement = CharacterMovement.new()

var camera: Camera3D
var _avatar: Node3D = null
var _parts: Dictionary = {}
var _accessory_anchor: Node3D
var _character_signature := ""
var _hud: Node = null
var _current_interactable: Node3D = null
var _prompt_text := ""
var _interact_was_down := false
var _walk_time := 0.0
var _idle_time := 0.0
var _camera_ready := false
var _interact_scan_timer := 0.0
var _session_sync_timer := 0.0


func _ready() -> void:
	add_to_group("player")
	var avatar := get_node_or_null("Avatar") as Node3D
	if avatar == null:
		avatar = Node3D.new()
		avatar.name = "Avatar"
		add_child(avatar)
	_avatar = avatar
	camera = Camera3D.new()
	camera.name = "Camera3D"
	camera.fov = 62.0
	camera.near = 0.1
	camera.far = 75.0
	camera.top_level = true
	add_child(camera)
	camera.current = true
	global_position = spawn_point
	_restore_session_snapshot()
	refresh_character_from_state(true)
	if not GameState.state_changed.is_connected(_on_game_state_changed):
		GameState.state_changed.connect(_on_game_state_changed)


func bind_hud(hud: Node) -> void:
	_hud = hud
	if hud != null and hud.has_method("set_prompt"):
		hud.set_prompt(_prompt_text)


func get_current_prompt() -> String:
	return _prompt_text


func respawn() -> void:
	velocity = Vector3.ZERO
	global_position = spawn_point + Vector3(0, 0.15, 0)


func get_session_snapshot() -> Dictionary:
	return {
		"position": global_position,
		"yaw": yaw,
		"elevation": elevation,
		"movement_state": movement.state,
		"gait": movement.gait,
		"stamina": movement.stamina,
	}


func get_movement_status_text() -> String:
	return movement.status_text()


func get_movement_state() -> String:
	return movement.state


func get_gait() -> String:
	return movement.gait


func get_stamina() -> float:
	return movement.stamina


func get_stamina_max() -> float:
	return movement.stamina_max


func get_body_weight_kg() -> float:
	return movement.body_weight_kg


func get_equipment_weight_kg() -> float:
	return movement.equipment_weight_kg


func apply_session_snapshot(snapshot: Dictionary) -> void:
	if not (snapshot is Dictionary):
		return
	var saved_position = snapshot.get("position", null)
	if saved_position is Vector3:
		global_position = saved_position
	elif saved_position is Array and saved_position.size() == 3:
		global_position = Vector3(float(saved_position[0]), float(saved_position[1]), float(saved_position[2]))
	var saved_yaw = snapshot.get("yaw", yaw)
	if typeof(saved_yaw) == TYPE_INT or typeof(saved_yaw) == TYPE_FLOAT:
		yaw = wrapf(float(saved_yaw), -PI, PI)
	var saved_elevation = snapshot.get("elevation", elevation)
	if typeof(saved_elevation) == TYPE_INT or typeof(saved_elevation) == TYPE_FLOAT:
		elevation = clampf(float(saved_elevation), CAMERA_MIN_ELEVATION, CAMERA_MAX_ELEVATION)
	velocity = Vector3.ZERO
	_camera_ready = false


func _restore_session_snapshot() -> void:
	if GameState.state == null:
		return
	apply_session_snapshot({
		"position": GameState.state.character_position,
		"yaw": GameState.state.character_yaw,
		"elevation": GameState.state.character_elevation,
	})


func _physics_process(delta: float) -> void:
	if controls_locked:
		velocity = Vector3.ZERO
		movement.step(delta, false, false)
		_animate_avatar(delta, 0.0, Vector3.ZERO)
		return
	var move_input := _read_move_input()
	var forward := Vector3(-sin(yaw), 0, -cos(yaw))
	var right := Vector3(cos(yaw), 0, -sin(yaw))
	var direction := right * move_input.x + forward * (-move_input.y)
	if direction.length() > 1.0:
		direction = direction.normalized()
	var moving := direction.length() > 0.01
	movement.step(delta, moving, _read_sprint_input())
	var target_speed := movement.current_speed()

	var horizontal := Vector3(velocity.x, 0, velocity.z)
	if moving:
		horizontal = horizontal.move_toward(direction * target_speed, ACCELERATION * delta)
	else:
		horizontal = horizontal.move_toward(Vector3.ZERO, DECELERATION * delta)
	velocity.x = horizontal.x
	velocity.z = horizontal.z
	if is_on_floor():
		velocity.y = 0.0
	else:
		velocity.y -= GRAVITY * delta
	move_and_slide()

	if global_position.y < -6.0:
		respawn()

	_animate_avatar(delta, horizontal.length(), direction)
	_interact_scan_timer -= delta
	if _interact_scan_timer <= 0.0:
		_interact_scan_timer = INTERACT_SCAN_INTERVAL
		_update_nearest_interactable(false)
	_session_sync_timer -= delta
	if _session_sync_timer <= 0.0:
		_session_sync_timer = SESSION_SYNC_INTERVAL
		GameState.record_character_state(global_position, yaw, elevation)

	var interact_down := Input.is_key_pressed(KEY_E)
	if interact_down and not _interact_was_down:
		try_interact()
	_interact_was_down = interact_down
	if _hud != null and _hud.has_method("consume_interact") and _hud.consume_interact():
		try_interact()


func _process(delta: float) -> void:
	_update_camera(delta)


func _read_move_input() -> Vector2:
	var x := 0.0
	var y := 0.0
	if Input.is_key_pressed(KEY_D) or Input.is_key_pressed(KEY_RIGHT):
		x += 1.0
	if Input.is_key_pressed(KEY_A) or Input.is_key_pressed(KEY_LEFT):
		x -= 1.0
	if Input.is_key_pressed(KEY_S) or Input.is_key_pressed(KEY_DOWN):
		y += 1.0
	if Input.is_key_pressed(KEY_W) or Input.is_key_pressed(KEY_UP):
		y -= 1.0
	var combined := Vector2(x, y) + test_input
	if _hud != null and _hud.has_method("get_move_vector"):
		combined += _hud.get_move_vector()
	if combined.length() > 1.0:
		combined = combined.normalized()
	return combined


func _read_sprint_input() -> bool:
	return test_sprint or Input.is_key_pressed(KEY_SHIFT)


func _unhandled_input(event: InputEvent) -> void:
	if event is InputEventMouseMotion and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		_orbit(-event.relative.x * MOUSE_SENSITIVITY, event.relative.y * MOUSE_SENSITIVITY)
	elif event is InputEventMouseButton:
		if event.button_index == MOUSE_BUTTON_LEFT and event.pressed and Input.mouse_mode != Input.MOUSE_MODE_CAPTURED:
			Input.mouse_mode = Input.MOUSE_MODE_CAPTURED
	elif event is InputEventScreenDrag:
		_orbit(-event.relative.x * TOUCH_SENSITIVITY, event.relative.y * TOUCH_SENSITIVITY)
	elif event is InputEventKey and event.pressed and event.keycode == KEY_ESCAPE:
		if Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
			Input.mouse_mode = Input.MOUSE_MODE_VISIBLE


func _orbit(delta_yaw: float, delta_elevation: float) -> void:
	yaw = wrapf(yaw + delta_yaw, -PI, PI)
	elevation = clampf(elevation + delta_elevation, CAMERA_MIN_ELEVATION, CAMERA_MAX_ELEVATION)


func _update_camera(delta: float) -> void:
	if camera == null:
		return
	var target := global_position + Vector3(0, CAMERA_TARGET_HEIGHT, 0)
	var radius := CAMERA_DISTANCE * cos(elevation)
	var desired := target + Vector3(sin(yaw) * radius, CAMERA_DISTANCE * sin(elevation), cos(yaw) * radius)
	var world := get_world_3d()
	if world != null:
		var space := world.direct_space_state
		if space != null:
			var query := PhysicsRayQueryParameters3D.create(target, desired, 1)
			query.exclude = [get_rid()]
			var hit := space.intersect_ray(query)
			if not hit.is_empty():
				var hit_pos: Vector3 = hit.position
				var direction := (desired - target).normalized()
				desired = hit_pos - direction * 0.3
				if desired.distance_to(target) < 1.2:
					desired = target + direction * 1.2
	if not _camera_ready:
		camera.global_position = desired
		_camera_ready = true
	else:
		camera.global_position = camera.global_position.lerp(desired, clampf(14.0 * delta, 0.0, 1.0))
	camera.look_at(target, Vector3.UP)


func _animate_avatar(delta: float, speed: float, direction: Vector3) -> void:
	var model := _parts.get("model") as Node3D
	if model != null and direction.length() > 0.01:
		var target_yaw := atan2(-direction.x, -direction.z)
		var avatar := model.get_parent() as Node3D
		if avatar != null:
			avatar.rotation.y = lerp_angle(avatar.rotation.y, target_yaw, clampf(12.0 * delta, 0.0, 1.0))
	var moving := speed > 0.35
	var leg_l := _parts.get("leg_l") as Node3D
	var leg_r := _parts.get("leg_r") as Node3D
	var arm_l := _parts.get("arm_l") as Node3D
	var arm_r := _parts.get("arm_r") as Node3D
	var settle := clampf(10.0 * delta, 0.0, 1.0)
	if moving:
		var winded := movement.state == CharacterMovement.STATE_WINDED
		var speed_ratio := clampf(speed / CharacterMovement.WALK_SPEED, 0.65, 1.42)
		var load_factor := clampf(movement.total_load_kg() / CharacterMovement.REFERENCE_BODY_WEIGHT_KG, 0.70, 1.80)
		_walk_time += delta * 9.5 * speed_ratio * (0.82 if winded else 1.0)
		var amplitude := 0.55 * clampf(speed_ratio, 0.72, 1.15) * (0.72 if winded else 1.0)
		var swing := sin(_walk_time) * amplitude
		if leg_l != null:
			leg_l.rotation.x = swing
		if leg_r != null:
			leg_r.rotation.x = -swing
		if arm_l != null:
			arm_l.rotation.x = -swing * 0.8
		if arm_r != null:
			arm_r.rotation.x = swing * 0.8
		if model != null:
			var bob := absf(sin(_walk_time)) * clampf(0.032 * (0.75 + 0.35 * load_factor), 0.020, 0.060)
			var lean := clampf(0.025 + 0.045 * (load_factor - 1.0) + (0.060 if movement.gait == CharacterMovement.GAIT_RUN else 0.0), 0.015, 0.14)
			if winded:
				lean += 0.030
			model.position.y = bob
			model.rotation.x = lerpf(model.rotation.x, -lean, settle)
	else:
		_idle_time += delta
		var winded := movement.state == CharacterMovement.STATE_WINDED
		var breath := sin(_idle_time * (2.6 if winded else 1.7))
		var breath_amp := 0.011 if winded else 0.006
		if leg_l != null:
			leg_l.rotation.x = lerpf(leg_l.rotation.x, 0.0, settle)
		if leg_r != null:
			leg_r.rotation.x = lerpf(leg_r.rotation.x, 0.0, settle)
		if arm_l != null:
			arm_l.rotation.x = lerpf(arm_l.rotation.x, 0.04 + breath * 0.025, settle)
		if arm_r != null:
			arm_r.rotation.x = lerpf(arm_r.rotation.x, 0.04 - breath * 0.025, settle)
		if model != null:
			model.position.y = lerpf(model.position.y, breath * breath_amp, settle)
			model.rotation.x = lerpf(model.rotation.x, 0.035 if winded else 0.0, settle)


func set_controls_locked(locked: bool) -> void:
	controls_locked = locked
	if locked:
		velocity = Vector3.ZERO
		test_input = Vector2.ZERO
		if _prompt_text != "":
			_prompt_text = ""
			prompt_changed.emit("")
			if _hud != null and _hud.has_method("set_prompt"):
				_hud.set_prompt("")


func _current_character_source() -> Dictionary:
	if GameState.state != null and GameState.state.has_character:
		return {
			"profile": GameState.state.character_profile,
			"combat_seconds": GameState.state.combat_seconds,
		}
	return {"profile": CharacterProfile.default_profile(), "combat_seconds": 0.0}


func refresh_character_from_state(force: bool = false) -> void:
	var source := _current_character_source()
	var profile := CharacterProfile.sanitize(source.get("profile", {}))
	var combat := float(source.get("combat_seconds", 0.0))
	_configure_movement(profile, combat)
	var signature := CharacterProfile.avatar_signature(profile, combat)
	if not force and signature == _character_signature:
		_sync_accessory()
		return
	_character_signature = signature
	if _avatar == null:
		return
	var old_model := _avatar.get_node_or_null("Model")
	if old_model != null:
		_avatar.remove_child(old_model)
		old_model.queue_free()
	_parts = AvatarFactory.build(_avatar, AvatarFactory.player_palette(), profile, combat)
	_accessory_anchor = _parts.get("accessory_anchor") as Node3D
	_sync_accessory()


func _configure_movement(profile: Dictionary, combat_seconds: float) -> void:
	var gear_weight := 0.0
	if GameState.state != null:
		gear_weight = GameState.state.equipment_weight_kg()
	movement.configure(profile, combat_seconds, gear_weight)


func _on_game_state_changed() -> void:
	_sync_accessory()
	refresh_character_from_state()


func _sync_accessory() -> void:
	if _accessory_anchor != null:
		_accessory_anchor.visible = GameState.state.equipped_accessory == WorldState.ITEM_HALO


func _update_nearest_interactable(force_emit: bool) -> void:
	var best: Node3D = null
	var best_distance := INF
	var best_prompt := ""
	var here := Vector2(global_position.x, global_position.z)
	for node in get_tree().get_nodes_in_group("interactable"):
		if not (node is Node3D) or not is_instance_valid(node):
			continue
		if not node.has_method("get_prompt") or not node.has_method("can_interact"):
			continue
		if not bool(node.can_interact()):
			continue
		var prompt := str(node.get_prompt())
		if prompt == "":
			continue
		var world_node := node as Node3D
		var distance := here.distance_to(Vector2(world_node.global_position.x, world_node.global_position.z))
		if distance <= INTERACT_RADIUS and distance < best_distance:
			best = world_node
			best_distance = distance
			best_prompt = prompt
	_current_interactable = best
	if best_prompt != _prompt_text or force_emit:
		_prompt_text = best_prompt
		prompt_changed.emit(_prompt_text)
		if _hud != null and _hud.has_method("set_prompt"):
			_hud.set_prompt(_prompt_text)


func refresh_interaction() -> void:
	_update_nearest_interactable(true)


func try_interact() -> void:
	if _current_interactable == null or not is_instance_valid(_current_interactable):
		return
	if not _current_interactable.has_method("interact") or not _current_interactable.can_interact():
		return
	_current_interactable.interact(self)
	_update_nearest_interactable(true)
