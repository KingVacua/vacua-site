extends Node

## Headless test runner for the Godot 3D prototype.
## Run with: godot --headless --path game res://tests/test_runner.tscn

var _passed := 0
var _failed := 0
var _main: Node = null


func _ready() -> void:
	await get_tree().process_frame
	await _run_all()
	print("GODOT TESTS: %d passed, %d failed" % [_passed, _failed])
	if _failed > 0:
		print("GODOT TESTS FAIL")
		get_tree().quit(1)
	else:
		print("GODOT TESTS PASS (%d)" % _passed)
		get_tree().quit(0)


func _run_all() -> void:
	_test_economy()
	_test_boundaries()
	_test_save_shapes()
	_test_save_security()
	await _test_game_state_persistence()
	await _test_player_session_restore()
	await _test_scene_and_play()


func _check(condition: bool, label: String) -> void:
	if condition:
		_passed += 1
	else:
		_failed += 1
		print("FAIL ", label)


func _test_economy() -> void:
	var state := WorldState.new()
	_check(state.sparks == 0, "new state starts with zero sparks")
	_check(state.is_area_unlocked(WorldState.AREA_PLAZA), "plaza starts unlocked")
	_check(not state.is_area_unlocked(WorldState.AREA_GARDENS), "gardens start locked")
	_check(not bool(state.activate_pylon("unknown")["ok"]), "unknown pylon refused")

	var first := state.activate_pylon("dawn")
	_check(bool(first["ok"]) and int(first["earned"]) == 10, "first pylon earns 10 sparks")
	_check(state.sparks == 10, "sparks after first pylon is 10")
	var duplicate := state.activate_pylon("dawn")
	_check(not bool(duplicate["ok"]) and state.sparks == 10, "duplicate pylon does not double credit")
	_check(state.activate_pylon("noon")["ok"], "second pylon wakes")
	_check(not state.is_area_unlocked(WorldState.AREA_GARDENS), "gardens stay locked after two pylons")
	var third := state.activate_pylon("dusk")
	_check(bool(third["ok"]), "third pylon wakes")
	_check(str(third.get("unlocked_area", "")) == WorldState.AREA_GARDENS, "third pylon unlocks gardens")
	_check(int(third["earned"]) == 35, "third pylon earns pylon and area rewards")
	_check(state.is_area_unlocked(WorldState.AREA_GARDENS), "gardens unlocked by play")
	_check(state.sparks == 55, "three pylons give 55 sparks")

	var ari := state.meet_resident("ari")
	_check(bool(ari["ok"]) and int(ari["earned"]) == 5, "meeting Ari earns 5 sparks")
	var ari_again := state.meet_resident("ari")
	_check(not bool(ari_again["ok"]) and state.sparks == 60, "meeting Ari again gives nothing")
	_check(bool(state.meet_resident("nia")["ok"]) and state.sparks == 65, "meeting Nia earns 5 sparks")
	_check(not bool(state.meet_resident("nobody")["ok"]), "unknown resident refused")

	_check(not bool(state.equip_item(WorldState.ITEM_HALO)["ok"]), "cannot equip unowned halo")
	var bought := state.buy_item(WorldState.ITEM_HALO)
	_check(bool(bought["ok"]) and state.sparks == 45, "halo costs 20 game sparks")
	_check(state.owns_item(WorldState.ITEM_HALO), "halo is owned after purchase")
	var bought_again := state.buy_item(WorldState.ITEM_HALO)
	_check(not bool(bought_again["ok"]) and state.sparks == 45, "buying owned item does not charge again")
	_check(bool(state.equip_item(WorldState.ITEM_HALO)["ok"]), "owned halo can be equipped")
	_check(state.equipped_accessory == WorldState.ITEM_HALO, "halo is equipped after equip")
	state.unequip_item()
	_check(state.equipped_accessory == "", "halo can be removed")
	_check(state.ledger.size() == 7, "ledger records each wallet change")
	var ledger_total := 0
	var game_only := true
	for entry in state.ledger:
		ledger_total += int(entry["amount"])
		if str(entry["wallet"]) != "game":
			game_only = false
	_check(game_only, "ledger entries stay in the game wallet")
	_check(ledger_total == state.sparks, "ledger total matches game balance")

	var poor := WorldState.new()
	var refused := poor.buy_item(WorldState.ITEM_HALO)
	_check(not bool(refused["ok"]) and str(refused["reason"]) == "not_enough_sparks", "buy refused without enough sparks")
	_check(poor.sparks == 0 and not poor.owns_item(WorldState.ITEM_HALO), "refused buy changes nothing")
	_check(not bool(poor.buy_item("missing_item")["ok"]), "unknown item refused")


func _test_boundaries() -> void:
	_check(WorldState.game_wallet_can_fund("game"), "game wallet funds game items")
	_check(not WorldState.game_wallet_can_fund("cash"), "cash never funds game items")
	_check(not WorldState.game_wallet_can_fund(""), "empty wallet never funds game items")
	_check(str(WorldState.ITEMS[WorldState.ITEM_HALO]["wallet"]) == "game", "halo listing uses game wallet")

	var state := WorldState.new()
	var forbidden := false
	for method in state.get_method_list():
		var method_name := str(method.get("name", ""))
		if method_name.contains("cash") or method_name == "unlock_area" or method_name == "buy_area":
			forbidden = true
	_check(not forbidden, "state has no cash or area-purchase method")
	state.activate_pylon("dawn")
	state.activate_pylon("noon")
	state.buy_item(WorldState.ITEM_HALO)
	state.meet_resident("ari")
	_check(not state.is_area_unlocked(WorldState.AREA_GARDENS), "other play actions cannot unlock gardens early")
	_check(WorldState.AREAS.size() == 2, "only known areas exist")


func _test_save_shapes() -> void:
	var state := WorldState.new()
	state.activate_pylon("dawn")
	state.activate_pylon("noon")
	state.activate_pylon("dusk")
	state.meet_resident("ari")
	state.meet_resident("nia")
	state.buy_item(WorldState.ITEM_HALO)
	state.equip_item(WorldState.ITEM_HALO)
	state.set_door_open("dawn_house", true)
	var text := JSON.stringify(state.to_save_dict())
	var parsed = JSON.parse_string(text)
	var loaded := WorldState.from_save_dict(parsed)
	_check(loaded.sparks == state.sparks, "save round trip keeps sparks")
	_check(loaded.activated_pylons.size() == 3, "save round trip keeps pylons")
	_check(loaded.met_residents.size() == 2, "save round trip keeps residents")
	_check(loaded.is_area_unlocked(WorldState.AREA_GARDENS), "save round trip keeps unlocked area")
	_check(loaded.is_door_open(WorldState.DOOR_GATE), "save round trip keeps unlocked gate open")
	_check(loaded.is_door_open("dawn_house") and not loaded.is_door_open("dusk_house"), "save round trip keeps each house door")
	_check(loaded.owns_item(WorldState.ITEM_HALO), "save round trip keeps owned item")
	_check(loaded.equipped_accessory == WorldState.ITEM_HALO, "save round trip keeps equipped item")
	var before := loaded.sparks
	_check(not bool(loaded.activate_pylon("dawn")["ok"]) and loaded.sparks == before, "loaded pylon stays idempotent")
	_check(not bool(loaded.set_door_open("missing_door", true)["ok"]), "unknown door is refused")

	var tampered = JSON.parse_string("{\"version\":1,\"sparks\":-50,\"activated_pylons\":[\"dawn\",\"fake\"],\"met_residents\":\"bad\",\"unlocked_areas\":[\"glass_gardens\"],\"open_doors\":[\"north_gate\",\"fake\"],\"owned_items\":[\"gilded_halo\",\"fake\"],\"equipped_accessory\":\"gilded_halo\"}")
	var clean := WorldState.from_save_dict(tampered)
	_check(clean.sparks == 0, "negative saved sparks clamp to zero")
	_check(clean.activated_pylons == ["dawn"], "unknown saved pylon is dropped")
	_check(clean.met_residents.is_empty(), "bad saved resident list is dropped")
	_check(not clean.is_area_unlocked(WorldState.AREA_GARDENS), "save cannot unlock gardens without all pylons")
	_check(clean.open_doors.is_empty(), "save cannot open the gate or unknown doors early")
	_check(not bool(clean.set_door_open(WorldState.DOOR_GATE, true)["ok"]), "locked gate refuses door state change")
	_check(WorldState.from_save_dict({"version": 99}).sparks == 0, "wrong save version resets safely")
	_check(WorldState.from_save_dict("not a dictionary").sparks == 0, "bad save shape resets safely")
	var legacy_open = {"version": 1, "sparks": 55, "activated_pylons": ["dawn", "noon", "dusk"]}
	_check(WorldState.from_save_dict(legacy_open).is_door_open(WorldState.DOOR_GATE), "older unlocked save opens its gate")


func _test_save_security() -> void:
	var full := WorldState.new()
	full.activate_pylon("dawn")
	full.activate_pylon("noon")
	full.activate_pylon("dusk")
	full.meet_resident("ari")
	full.meet_resident("nia")
	full.buy_item(WorldState.ITEM_HALO)
	full.equip_item(WorldState.ITEM_HALO)
	full.set_door_open("dawn_house", true)
	full.record_character(Vector3(4.0, 0.1, -16.0), 1.2, 0.6)
	full.play_seconds = 123.5
	full.save_sequence = 7
	full.last_saved_unix = 1234567890
	var payload = JSON.parse_string(JSON.stringify(full.to_save_dict()))
	var loaded := WorldState.from_save_dict(payload)
	_check(loaded.character_position.distance_to(Vector3(4.0, 0.1, -16.0)) < 0.05, "save round trip keeps position")
	_check(is_equal_approx(loaded.character_yaw, 1.2), "save round trip keeps facing")
	_check(absf(loaded.character_elevation - 0.6) < 0.01, "save round trip keeps camera angle")
	_check(loaded.area_id() == WorldState.AREA_GARDENS, "save round trip keeps current area")
	_check(loaded.is_door_open(WorldState.DOOR_GATE) and loaded.is_door_open("dawn_house"), "save round trip keeps open doors")
	_check(absf(loaded.play_seconds - 123.5) < 0.01, "save round trip keeps play time")
	_check(loaded.save_sequence == 7 and loaded.last_saved_unix == 1234567890, "save round trip keeps session record")
	_check(loaded.ledger.size() == full.ledger.size(), "valid ledger is kept on load")

	var teleport = full.to_save_dict()
	teleport["activated_pylons"] = []
	teleport["owned_items"] = []
	teleport["equipped_accessory"] = ""
	teleport["sparks"] = 0
	teleport["ledger"] = []
	teleport["character"] = {"position": [0.0, 0.1, -20.0], "yaw": 0.0, "elevation": 0.4}
	var locked := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(teleport)))
	_check(locked.character_position.z > -13.0, "save cannot place the character behind the locked gate")
	_check(not locked.is_area_unlocked(WorldState.AREA_GARDENS), "save still keeps the gardens locked")
	_check(not locked.is_door_open(WorldState.DOOR_GATE), "save cannot keep the gate open without its area")

	var bounds = teleport.duplicate(true)
	bounds["character"]["position"] = [200.0, 0.1, 0.0]
	var clamped := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(bounds)))
	_check(clamped.character_position.distance_to(Vector3(0.0, 0.06, 11.5)) < 0.01, "out-of-world position resets to the spawn")

	var edited = full.to_save_dict()
	edited["sparks"] = 999999
	var capped := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(edited)))
	_check(capped.sparks == 45, "saved sparks cannot exceed earned progress")

	var impossible := WorldState.new()
	impossible.activate_pylon("dawn")
	var cheat = impossible.to_save_dict()
	cheat["owned_items"] = ["gilded_halo"]
	cheat["equipped_accessory"] = "gilded_halo"
	cheat["sparks"] = 45
	cheat["ledger"] = []
	var safe := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(cheat)))
	_check(not safe.owns_item(WorldState.ITEM_HALO), "save cannot own an item without enough Sparks")
	_check(safe.equipped_accessory == "", "save cannot equip an unowned item")
	_check(safe.sparks == 10, "sparks clamp to the earned amount")

	var legacy = {"version": 1, "sparks": 10, "activated_pylons": ["dawn"], "ledger": [{"event_id": "pylon:dawn", "wallet": "game", "amount": 10, "reason": "pylon"}]}
	var migrated := WorldState.from_save_dict(legacy)
	_check(migrated.sparks == 10 and migrated.is_pylon_active("dawn"), "version 1 save still loads")
	_check(migrated.character_position.distance_to(Vector3(0.0, 0.06, 11.5)) < 0.01, "version 1 save gets the default position")
	_check(migrated.ledger.size() == 1, "valid legacy ledger is kept")


func _cleanup_save_files(path: String) -> void:
	for suffix in ["", ".bak", ".tmp", ".bak.tmp"]:
		var full: String = path + str(suffix)
		if FileAccess.file_exists(full):
			DirAccess.remove_absolute(ProjectSettings.globalize_path(full))


func _test_game_state_persistence() -> void:
	var stamp := Time.get_ticks_msec()
	var path := "user://test_world_state_%d.json" % stamp
	_cleanup_save_files(path)
	GameState.reset_for_tests(path, true)
	GameState.activate_pylon("dawn")
	GameState.activate_pylon("noon")
	GameState.activate_pylon("dusk")
	GameState.meet_resident("ari")
	GameState.buy_item(WorldState.ITEM_HALO)
	GameState.toggle_accessory(WorldState.ITEM_HALO)
	GameState.set_door_open("dawn_house", true)
	GameState.record_character_state(Vector3(4.0, 0.1, -16.0), 1.25, 0.6)
	_check(GameState.autosave_tick(3.1), "session autosave writes after the interval")
	_check(FileAccess.file_exists(path), "game state writes a save file")
	_check(FileAccess.file_exists(path + ".bak"), "game state keeps a backup after a second save")
	GameState.state = WorldState.new()
	GameState.load_state()
	_check(GameState.get_last_load_source() == "primary", "load reads the primary save")
	_check(GameState.state.sparks == 40, "autoload load restores sparks")
	_check(GameState.state.is_area_unlocked(WorldState.AREA_GARDENS), "autoload load restores gardens unlock")
	_check(GameState.state.equipped_accessory == WorldState.ITEM_HALO, "autoload load restores equipped halo")
	_check(GameState.state.is_door_open("dawn_house") and GameState.state.is_door_open(WorldState.DOOR_GATE), "autoload load restores door states")
	_check(GameState.state.character_position.distance_to(Vector3(4.0, 0.1, -16.0)) < 0.05, "autoload load restores position")
	_check(absf(GameState.state.character_yaw - 1.25) < 0.01, "autoload load restores facing")
	_check(absf(GameState.state.character_elevation - 0.6) < 0.01, "autoload load restores camera angle")
	_check(GameState.state.area_id() == WorldState.AREA_GARDENS, "autoload load restores current area")
	_cleanup_save_files(path)

	var auto_path := "user://test_world_auto_%d.json" % stamp
	_cleanup_save_files(auto_path)
	GameState.reset_for_tests(auto_path, true)
	GameState.activate_pylon("dawn")
	GameState.record_character_state(Vector3(2.0, 0.1, 8.0), 0.5, 0.4)
	var sequence := GameState.state.save_sequence
	_check(not GameState.autosave_tick(1.0), "autosave waits before its interval")
	_check(GameState.autosave_tick(2.1), "autosave writes the session after its interval")
	_check(GameState.state.save_sequence == sequence + 1, "autosave records a new sequence")
	_check(not FileAccess.file_exists(auto_path + ".tmp"), "save leaves no temp file behind")
	GameState.record_character_state(Vector3(3.0, 0.1, 6.0), 0.7, 0.45)
	GameState.notification(NOTIFICATION_APPLICATION_PAUSED)
	_check(GameState.state.save_sequence == sequence + 2, "pause saves the last instance at once")
	GameState.record_character_state(Vector3(3.5, 0.1, 5.0), 0.8, 0.5)
	GameState.notification(NOTIFICATION_WM_WINDOW_FOCUS_OUT)
	_check(GameState.state.save_sequence == sequence + 3, "focus loss saves the last instance at once")
	GameState.record_character_state(Vector3(3.8, 0.1, 4.0), 0.9, 0.5)
	GameState.notification(NOTIFICATION_WM_CLOSE_REQUEST)
	_check(GameState.state.save_sequence == sequence + 4, "close request saves the last instance at once")
	GameState.state = WorldState.new()
	GameState.load_state()
	_check(GameState.state.character_position.distance_to(Vector3(3.8, 0.1, 4.0)) < 0.05, "reload restores the last saved position")
	_check(absf(GameState.state.character_yaw - 0.9) < 0.01, "reload restores the last saved facing")
	_cleanup_save_files(auto_path)

	var recover_path := "user://test_world_recover_%d.json" % stamp
	_cleanup_save_files(recover_path)
	GameState.reset_for_tests(recover_path, true)
	GameState.activate_pylon("dawn")
	GameState.activate_pylon("noon")
	var handle := FileAccess.open(recover_path, FileAccess.WRITE)
	handle.store_string("{broken")
	handle.close()
	GameState.state = WorldState.new()
	GameState.load_state()
	_check(GameState.get_last_load_source() == "backup", "damaged save falls back to the backup")
	_check(GameState.state.sparks == 10 and GameState.state.is_pylon_active("dawn"), "backup restores the last good progress")
	GameState.load_state()
	_check(GameState.get_last_load_source() == "primary", "backup repairs the main save file")
	_cleanup_save_files(recover_path)

	var temp_path := "user://test_world_temp_%d.json" % stamp
	_cleanup_save_files(temp_path)
	GameState.reset_for_tests(temp_path, true)
	GameState.activate_pylon("dawn")
	GameState.activate_pylon("noon")
	var read_file := FileAccess.open(temp_path, FileAccess.READ)
	var newest := read_file.get_as_text()
	read_file.close()
	var temp_file := FileAccess.open(temp_path + ".tmp", FileAccess.WRITE)
	temp_file.store_string(newest)
	temp_file.close()
	var broken := FileAccess.open(temp_path, FileAccess.WRITE)
	broken.store_string("not json")
	broken.close()
	GameState.state = WorldState.new()
	GameState.load_state()
	_check(GameState.get_last_load_source() == "temp", "verified temp save is used when it is newest")
	_check(GameState.state.sparks == 20 and GameState.state.is_pylon_active("noon"), "temp save restores the newest progress")
	GameState.load_state()
	_check(GameState.get_last_load_source() == "primary", "temp save repairs the main save file")
	_cleanup_save_files(temp_path)

	GameState.reset_for_tests("", false)


func _test_player_session_restore() -> void:
	GameState.reset_for_tests("", false)
	GameState.state.activate_pylon("dawn")
	GameState.state.activate_pylon("noon")
	GameState.state.activate_pylon("dusk")
	GameState.state.record_character(Vector3(4.0, 0.1, -16.0), 1.25, 0.6)
	var packed: PackedScene = load("res://scenes/player.tscn")
	_check(packed != null, "player scene loads for session restore")
	if packed == null:
		GameState.reset_for_tests("", false)
		return
	var restored = packed.instantiate()
	add_child(restored)
	await get_tree().process_frame
	await get_tree().physics_frame
	var pos: Vector3 = restored.global_position
	_check(absf(pos.x - 4.0) < 0.2 and absf(pos.z + 16.0) < 0.2, "player restores the saved position on load")
	_check(is_equal_approx(restored.yaw, 1.25), "player restores the saved facing on load")
	_check(absf(restored.elevation - 0.6) < 0.01, "player restores the saved camera angle on load")
	var snapshot: Dictionary = restored.get_session_snapshot()
	_check(snapshot.get("position") is Vector3 and is_equal_approx(float(snapshot.get("yaw", 0.0)), 1.25), "player exposes a session snapshot")
	restored.queue_free()
	await get_tree().process_frame
	GameState.reset_for_tests("", false)


func _test_scene_and_play() -> void:
	GameState.reset_for_tests("", false)
	var packed: PackedScene = load("res://scenes/main.tscn")
	_check(packed != null, "main scene loads")
	_main = packed.instantiate()
	add_child(_main)
	await get_tree().process_frame
	await get_tree().process_frame
	await get_tree().physics_frame
	for _i in range(8):
		await get_tree().physics_frame

	_check(_main.get_node_or_null("World") != null, "world exists")
	_check(_main.get_node_or_null("Player") != null, "player exists")
	_check(_main.get_node_or_null("HUD") != null, "hud exists")
	_check(_main.get_node_or_null("QualityGovernor") != null, "quality governor exists")

	var world := _main.get_node("World")
	var player := _main.get_node("Player")
	var hud := _main.get_node("HUD")
	var quality := _main.get_node("QualityGovernor")
	_check(Engine.max_fps == 60, "engine targets 60 fps")
	_check(world.get_node_or_null("WorldEnvironment") != null, "world has an environment")
	var sun := world.get_node_or_null("Sun") as DirectionalLight3D
	_check(sun != null and sun.shadow_enabled, "sun light casts shadows on high quality")
	_test_day_night(world, sun)
	_check(player.camera != null and player.camera.current, "player camera is active")
	_check(player.global_position.y > -0.5 and player.global_position.y < 0.6, "player rests on the plaza floor")
	_check(hud.area_label != null and hud.area_label.text == "Arrival Plaza", "hud starts in Arrival Plaza")
	_check(hud.joystick != null and hud.interact_button != null, "touch controls exist")
	_check(hud.help_panel != null and not hud.help_panel.visible, "help starts closed")

	var interactables := get_tree().get_nodes_in_group("interactable")
	_check(interactables.size() == 9, "world has three pylons, two residents, gate, two house doors and tailor")

	# Movement: push test input north and check the character moves.
	var start: Vector3 = player.global_position
	player.test_input = Vector2(0, -1)
	for _i in range(24):
		await get_tree().physics_frame
	player.test_input = Vector2.ZERO
	_check(player.global_position.z < start.z - 0.5, "player moves with input")
	await get_tree().process_frame
	_check(player.camera.global_position.distance_to(player.global_position) > 2.0, "camera follows player")

	# Locked gate gives a plain notice and keeps its collider.
	var gate := world.get_node("Gate")
	var gate_shape := gate.get_node("DoorwayBody/CollisionShape3D") as CollisionShape3D
	var gate_left := gate.get_node("HingeLeft") as Node3D
	_check(not gate.is_open() and absf(gate_left.rotation.y) < 0.01, "gate starts locked and closed")
	_check(not gate_shape.disabled, "locked gate collider is active")
	gate.interact(player)
	_check(hud.toast_label.text.contains("sealed") or hud.toast_label.text.contains("pylons"), "locked gate explains the requirement")
	player.global_position = Vector3(0, 0.1, -10.3)
	player.velocity = Vector3.ZERO
	player.yaw = 0.0
	player.test_input = Vector2(0, -1)
	for _i in range(36):
		await get_tree().physics_frame
	player.test_input = Vector2.ZERO
	var locked_pos: Vector3 = player.global_position
	_check(locked_pos.z > -12.15 and locked_pos.z < -11.4, "locked gate blocks the player")

	# Pylon interaction through player proximity and prompt.
	var pylon_dawn := world.get_node("PylonDawn")
	player.global_position = Vector3(0, 0.1, 9.0)
	await get_tree().physics_frame
	player.refresh_interaction()
	_check(player.get_current_prompt().contains("Dawn Pylon"), "pylon prompt appears in range")
	player.try_interact()
	await get_tree().process_frame
	_check(GameState.state.is_pylon_active("dawn"), "interacting wakes the first pylon")
	_check(GameState.state.sparks == 10, "first pylon gives 10 sparks")
	_check((pylon_dawn.get_node("Beam") as Node3D).visible, "woken pylon beam shows")
	_check(player.get_current_prompt() == "", "spent pylon prompt clears")

	# Pause AI-free checks for the rest of the progression via the scene nodes.
	world.get_node("PylonNoon").interact(player)
	world.get_node("PylonDusk").interact(player)
	await get_tree().process_frame
	await get_tree().physics_frame
	_check(GameState.state.is_area_unlocked(WorldState.AREA_GARDENS), "scene unlocks Glass Gardens after three pylons")
	await _wait_frames(40)
	_check(gate.is_open(), "gate opens when the gardens unlock")
	_check(gate_shape.disabled, "open gate disables its collider")
	_check(gate_left.rotation.y > 1.2, "gate doors swing open in the same scene")
	_check(hud.objective_label.text.contains("Lumen Tailor"), "objective points to the tailor")
	await _test_doors(player, world, hud)

	# Residents.
	var ari := world.get_node("ResidentAri")
	ari.interact(player)
	_check(GameState.state.is_resident_met("ari") and GameState.state.sparks == 60, "meeting Ari in the scene earns 5 sparks")
	var ari_sparks := GameState.state.sparks
	ari.interact(player)
	_check(GameState.state.sparks == ari_sparks, "talking to Ari again gives nothing")
	world.get_node("ResidentNia").interact(player)
	_check(GameState.state.is_resident_met("nia") and GameState.state.sparks == 65, "meeting Nia earns 5 sparks")

	# Tailor kiosk with game currency only.
	var tailor := world.get_node("TailorKiosk")
	var display_halo := tailor.get_node("DisplayHalo") as Node3D
	var accessory := player._accessory_anchor as Node3D
	_check(display_halo.visible and not accessory.visible, "halo display shows and avatar halo is hidden")
	_check(tailor.get_prompt().contains("20 Sparks") and tailor.get_prompt().contains("game currency"), "tailor prompt labels game currency")
	tailor.interact(player)
	await get_tree().process_frame
	_check(GameState.state.owns_item(WorldState.ITEM_HALO) and GameState.state.sparks == 45, "tailor unlocks halo for 20 sparks")
	_check(not display_halo.visible, "kiosk display hides owned halo")
	tailor.interact(player)
	await get_tree().process_frame
	_check(GameState.state.equipped_accessory == WorldState.ITEM_HALO and accessory.visible, "tailor equips halo on the avatar")
	tailor.interact(player)
	await get_tree().process_frame
	_check(GameState.state.equipped_accessory == "" and not accessory.visible, "tailor takes halo off")
	_check(hud.sparks_label.text == "Sparks: 45", "hud shows game currency balance")

	# Help toggle and area name change.
	hud.toggle_help(true)
	_check(hud.help_panel.visible, "help panel opens")
	hud.toggle_help(false)
	_check(not hud.help_panel.visible, "help panel closes")
	await _test_world_solids(player, world)
	player.global_position = Vector3(0, 0.1, -14.5)
	await get_tree().process_frame
	await get_tree().process_frame
	_check(hud.area_label.text == "Glass Gardens", "hud shows Glass Gardens inside the second area")

	# Quality governor switches reversible settings.
	quality.set_level(2)
	_check(quality.level_name() == "Low", "quality can switch to low")
	_check(is_equal_approx(get_viewport().scaling_3d_scale, 0.7), "low quality uses 0.7 render scale")
	_check(not sun.shadow_enabled, "low quality disables sun shadows")
	quality.set_level(0)
	_check(quality.level_name() == "High", "quality can switch back to high")
	_check(is_equal_approx(get_viewport().scaling_3d_scale, 1.0), "high quality uses full render scale")
	_check(sun.shadow_enabled, "high quality restores sun shadows")

	_test_quality_guard(quality)
	_test_performance_budget(world)

	_main.queue_free()
	_main = null
	await get_tree().process_frame
	GameState.reset_for_tests("", false)


func _wait_frames(count: int) -> void:
	for _i in range(count):
		await get_tree().physics_frame


func _wait_process_frames(count: int) -> void:
	for _i in range(count):
		await get_tree().process_frame


func _test_doors(player: Node3D, world: Node3D, _hud: Node) -> void:
	# The unlocked gate can be closed and opened by the player.
	var gate := world.get_node("Gate")
	var gate_shape := gate.get_node("DoorwayBody/CollisionShape3D") as CollisionShape3D
	var gate_left := gate.get_node("HingeLeft") as Node3D
	player.global_position = Vector3(0, 0.1, -10.0)
	player.velocity = Vector3.ZERO
	await get_tree().physics_frame
	GameState.set_door_open(WorldState.DOOR_GATE, false)
	_check(not gate.is_open(), "player can close the unlocked gate")
	_check(gate.get_prompt() == "Open Glass Gardens gate", "closed gate offers to open again")
	await _wait_frames(40)
	_check(not gate_shape.disabled and absf(gate_left.rotation.y) < 0.05, "closed gate collider and leaves return")
	gate.interact(player)
	_check(gate.is_open(), "player can open the unlocked gate again")
	await _wait_frames(40)
	_check(gate_shape.disabled and gate_left.rotation.y > 1.2, "reopened gate clears the way")

	# Dawn House door: blocks when closed, swings open, and lets the player walk in.
	var dawn_door := world.get_node("DawnHouse/DawnHouseDoor")
	var dawn_hinge := dawn_door.get_node("HingeLeft") as Node3D
	var dawn_shape := dawn_door.get_node("DoorwayBody/CollisionShape3D") as CollisionShape3D
	GameState.set_door_open("dawn_house", false)
	await _wait_frames(2)
	_check(not dawn_shape.disabled, "closed house door collider is active")
	var blocked := await _probe_push(player, Vector3(-16.4, 0.1, 4.0), Vector2(-1, 0))
	_check(blocked.x > -17.95 and blocked.x < -17.1 and absf(blocked.z - 4.0) < 0.3, "closed house door blocks the player")
	player.global_position = Vector3(-16.5, 0.1, 4.0)
	player.velocity = Vector3.ZERO
	await get_tree().physics_frame
	player.refresh_interaction()
	_check(player.get_current_prompt() == "Open Dawn House", "house door prompt appears in range")
	player.try_interact()
	await _wait_frames(2)
	_check(GameState.state.is_door_open("dawn_house") and dawn_shape.disabled, "interacting opens the house door and clears its collider")
	_check(player.get_current_prompt() == "Close Dawn House", "open house door offers to close")
	await _wait_frames(40)
	_check(dawn_door.open_fraction() >= 0.99 and dawn_hinge.rotation.y > 1.4, "house door leaf swings open")
	_check(get_tree().get_first_node_in_group("world") == world and world.is_inside_tree(), "opening a door stays in the same world scene")
	var entered := await _probe_push(player, Vector3(-16.4, 0.1, 4.0), Vector2(-1, 0), 44)
	_check(entered.x < -18.5 and absf(entered.z - 4.0) < 0.6, "player walks through the open door into the room")

	# A closed door waits for the player to step out of the doorway.
	player.global_position = Vector3(-18.0, 0.1, 4.0)
	player.velocity = Vector3.ZERO
	await get_tree().physics_frame
	dawn_door.interact(player)
	_check(not GameState.state.is_door_open("dawn_house"), "house door closes from the doorway")
	await _wait_frames(40)
	_check(dawn_shape.disabled, "closed door keeps its collider off while the player blocks it")
	player.global_position = Vector3(-20.0, 0.1, 4.0)
	player.velocity = Vector3.ZERO
	await _wait_process_frames(3)
	_check(not dawn_shape.disabled, "closed door collider returns after the doorway is clear")
	await get_tree().physics_frame
	player.refresh_interaction()
	_check(player.get_current_prompt() == "Open Dawn House", "house door can be opened from inside")
	player.try_interact()
	await _wait_frames(40)
	_check(GameState.state.is_door_open("dawn_house") and dawn_shape.disabled and dawn_hinge.rotation.y > 1.4, "inside door opens without a loading screen")

	# Dusk House door works on the other side of the plaza.
	var dusk_door := world.get_node("DuskHouse/DuskHouseDoor")
	var dusk_hinge := dusk_door.get_node("HingeLeft") as Node3D
	var dusk_shape := dusk_door.get_node("DoorwayBody/CollisionShape3D") as CollisionShape3D
	GameState.set_door_open("dusk_house", false)
	await _wait_frames(2)
	player.global_position = Vector3(16.5, 0.1, 4.0)
	player.velocity = Vector3.ZERO
	await get_tree().physics_frame
	player.refresh_interaction()
	_check(player.get_current_prompt() == "Open Dusk House", "second house door prompt appears in range")
	player.try_interact()
	await _wait_frames(40)
	_check(GameState.state.is_door_open("dusk_house") and dusk_shape.disabled and dusk_hinge.rotation.y > 1.4, "second house door opens and swings")

	# Door lamps follow the same day and night cycle as the world.
	world.set_cycle_time(0.0)
	await _wait_process_frames(2)
	var day_lamp := float(dawn_door.lamp_energy())
	world.set_cycle_time(world.DAY_SECONDS + world.DUSK_SECONDS + 5.0)
	await _wait_process_frames(2)
	var night_lamp := float(dawn_door.lamp_energy())
	_check(day_lamp > 0.0 and night_lamp > day_lamp * 2.0, "door lamp brightens with the night")
	world.set_cycle_time(world.DEFAULT_START_TIME)


func _test_day_night(world: Node, sun: DirectionalLight3D) -> void:
	if sun == null:
		_check(false, "day and night cycle has a directional light")
		return
	var env := (world.get_node("WorldEnvironment") as WorldEnvironment).environment
	var sky_mat := env.sky.sky_material as ProceduralSkyMaterial
	_check(world.CYCLE_SECONDS <= 120.0, "full day and night cycle lasts two minutes at most")
	_check(world.DAY_SECONDS <= 60.0, "day phase lasts one minute at most")
	_check(world.NIGHT_SECONDS <= 45.0, "night phase stays under a minute")
	_check(absf(world.DAY_SECONDS - world.NIGHT_SECONDS) <= 20.0, "day and night lengths are balanced")

	world.set_cycle_time(0.0)
	_check(world.day_phase_name() == "day" and world.daylight_amount() >= 0.99, "cycle starts with daylight")
	var morning_rotation := sun.rotation
	var day_energy := sun.light_energy
	var day_color := sun.light_color
	var day_ambient := env.ambient_light_energy
	var day_sky := sky_mat.sky_top_color
	world.set_cycle_time(world.DAY_SECONDS * 0.5)
	_check(sun.rotation != morning_rotation, "sun rotates across the sky during the day")
	_check(sun.rotation_degrees.x < -40.0, "sun sits high at midday")
	_check(day_energy > 1.0 and day_color.r > day_color.b, "daytime light is strong and warm")

	world.set_cycle_time(world.DAY_SECONDS + world.DUSK_SECONDS * 0.5)
	_check(world.day_phase_name() == "dusk" and world.daylight_amount() > 0.1 and world.daylight_amount() < 0.9, "dusk blends between day and night")
	world.set_cycle_time(world.DAY_SECONDS + world.DUSK_SECONDS + world.NIGHT_SECONDS * 0.5)
	_check(world.day_phase_name() == "night" and world.daylight_amount() <= 0.01, "night phase is dark")
	var night_energy := sun.light_energy
	var night_color := sun.light_color
	_check(night_energy > 0.0 and night_energy < day_energy * 0.5, "night uses softer moonlight")
	_check(night_color.b > night_color.r, "night light is cool blue moonlight")
	_check(env.ambient_light_energy < day_ambient, "night ambient light is dimmer")
	_check(sky_mat.sky_top_color.get_luminance() < day_sky.get_luminance(), "night sky is darker than the day sky")
	_check(sun.rotation_degrees.x < -5.0, "moonlight sits above the horizon at night")
	world.set_cycle_time(world.DAY_SECONDS + world.DUSK_SECONDS + 2.0)
	var early_night_rotation := sun.rotation
	world.set_cycle_time(world.DAY_SECONDS + world.DUSK_SECONDS + world.NIGHT_SECONDS - 2.0)
	_check(sun.rotation != early_night_rotation, "moonlight rotates across the night sky")

	world.set_cycle_time(world.CYCLE_SECONDS - world.DAWN_SECONDS * 0.5)
	_check(world.day_phase_name() == "dawn" and world.daylight_amount() > 0.1 and world.daylight_amount() < 0.9, "dawn blends between night and day")
	world.set_cycle_time(world.CYCLE_SECONDS - 0.25)
	world.advance_cycle(0.5)
	_check(world.cycle_time() > 0.2 and world.cycle_time() < 0.3, "cycle wraps cleanly to the next day")
	world.set_cycle_time(world.DEFAULT_START_TIME)
	_check(world.day_phase_name() == "day", "world starts in daytime")


func _feed_quality_frames(quality: Node, frame_ms: float, seconds: float) -> void:
	var count := int(ceil(seconds * 1000.0 / frame_ms))
	for _i in range(count):
		quality.sample_frame_ms(frame_ms)


func _test_quality_guard(quality: Node) -> void:
	quality.auto_adapt = true
	quality.set_level(0)
	quality.reset_metrics(0.75)
	for _i in range(5):
		quality.sample_frame_ms(120.0)
	_check(quality.level_name() == "High", "startup warmup ignores early slow frames")
	_feed_quality_frames(quality, 16.0, 1.0)
	_check(quality.level_name() == "High", "steady fast frames keep high quality")

	quality.set_level(0)
	quality.reset_metrics(0.0)
	quality.sample_frame_ms(120.0)
	_feed_quality_frames(quality, 16.0, 0.45)
	_check(quality.level_name() == "Balanced", "one long hitch steps quality down in half a second")

	quality.set_level(0)
	quality.reset_metrics(0.0)
	_feed_quality_frames(quality, 60.0, 0.6)
	_check(quality.level_name() == "Balanced", "sustained lag steps quality down quickly")
	_feed_quality_frames(quality, 60.0, 2.0)
	_check(quality.level_name() == "Low", "long lag steps down again after the cooldown")

	quality.set_level(2)
	quality.reset_metrics(0.0)
	_feed_quality_frames(quality, 16.0, 3.0)
	_check(quality.level_name() == "Balanced", "steady fast frames recover one quality level")

	quality.set_level(0)
	quality.reset_metrics(0.0)
	quality.sample_frame_ms(150.0)
	quality.notification(NOTIFICATION_WM_WINDOW_FOCUS_IN)
	_feed_quality_frames(quality, 16.0, 1.0)
	_check(quality.level_name() == "High", "focus return ignores a paused frame")

	quality.auto_adapt = false
	quality.set_level(0)
	quality.reset_metrics(0.0)
	_feed_quality_frames(quality, 100.0, 1.0)
	_check(quality.level_name() == "High", "disabled auto adapt leaves quality unchanged")
	quality.auto_adapt = true
	quality.set_level(0)
	quality.reset_metrics(0.0)


func _probe_push(player: Node3D, start: Vector3, push: Vector2, frames: int = 36) -> Vector3:
	player.test_input = Vector2.ZERO
	player.velocity = Vector3.ZERO
	player.yaw = 0.0
	player.global_position = start
	player.test_input = push
	await get_tree().physics_frame
	for _i in range(frames):
		await get_tree().physics_frame
	player.test_input = Vector2.ZERO
	player.velocity = Vector3.ZERO
	return player.global_position


func _test_world_solids(player: Node3D, world: Node3D) -> void:
	# Garden walls block movement on all sides.
	var hit := await _probe_push(player, Vector3(-6.85, 0.1, -10.8), Vector2(0, -1))
	_check(hit.z > -12.75 and hit.z < -11.9, "south garden wall left blocks the player")
	hit = await _probe_push(player, Vector3(6.85, 0.1, -10.8), Vector2(0, -1))
	_check(hit.z > -12.75 and hit.z < -11.9, "south garden wall right blocks the player")
	hit = await _probe_push(player, Vector3(8.8, 0.1, -21.8), Vector2(1, 0))
	_check(hit.x < 10.75 and hit.x > 9.9, "east garden wall blocks the player")
	hit = await _probe_push(player, Vector3(-8.8, 0.1, -21.8), Vector2(-1, 0))
	_check(hit.x > -10.75 and hit.x < -9.9, "west garden wall blocks the player")
	hit = await _probe_push(player, Vector3(0, 0.1, -28.0), Vector2(0, -1))
	_check(hit.z > -29.95 and hit.z < -29.1, "north garden wall blocks the player")

	# Passive outer limits block movement on all four sides.
	hit = await _probe_push(player, Vector3(20, 0.1, -45.6), Vector2(0, -1))
	_check(hit.z > -47.55 and hit.z < -46.8, "north outer boundary blocks the player")
	hit = await _probe_push(player, Vector3(20, 0.1, 45.6), Vector2(0, 1))
	_check(hit.z < 47.55 and hit.z > 46.8, "south outer boundary blocks the player")
	hit = await _probe_push(player, Vector3(45.6, 0.1, 20), Vector2(1, 0))
	_check(hit.x < 47.55 and hit.x > 46.8, "east outer boundary blocks the player")
	hit = await _probe_push(player, Vector3(-45.6, 0.1, 20), Vector2(-1, 0))
	_check(hit.x > -47.55 and hit.x < -46.8, "west outer boundary blocks the player")

	# Solid scenery and residents block movement.
	hit = await _probe_push(player, Vector3(0, 0.1, 4.4), Vector2(0, -1))
	_check(hit.z > 2.75 and hit.z < 3.2, "beacon blocks the player")
	hit = await _probe_push(player, Vector3(5.816788, 0.1, 16.6), Vector2(0, -1))
	_check(hit.z > 14.85 and hit.z < 15.3, "column blocks the player")
	hit = await _probe_push(player, Vector3(2.976, 0.1, 13.3), Vector2(0, -1))
	_check(hit.z > 11.6 and hit.z < 12.1, "lantern post blocks the player")
	hit = await _probe_push(player, Vector3(0, 0.1, -21.65), Vector2(0, -1))
	_check(hit.z > -23.5 and hit.z < -22.9, "glass tree blocks the player")
	hit = await _probe_push(player, Vector3(4.593, 0.1, 36.3), Vector2(0, -1))
	_check(hit.z > 34.5 and hit.z < 35.0, "skyline spire blocks the player")
	hit = await _probe_push(player, Vector3(3.4, 0.1, 7.45), Vector2(0, -1))
	_check(hit.z > 5.72 and hit.z < 6.1, "resident blocks the player")

	# Only the intended play objects are interactable.
	var expected := ["DawnHouseDoor", "DuskHouseDoor", "Gate", "PylonDawn", "PylonDusk", "PylonNoon", "ResidentAri", "ResidentNia", "TailorKiosk"]
	expected.sort()
	var found: Array = []
	for node in get_tree().get_nodes_in_group("interactable"):
		found.append(str(node.name))
	found.sort()
	_check(found == expected, "only the nine play objects are interactable")
	for path in ["Beacon", "ColumnBases", "LanternPosts", "Spire0", "GlassGardens/GlassTree"]:
		var node := world.get_node_or_null(path)
		_check(node != null and not node.is_in_group("interactable") and not node.has_method("interact"), "noninteractive part cannot be used: " + path)
	player.global_position = Vector3(0, 0.1, 3.0)
	player.velocity = Vector3.ZERO
	await get_tree().physics_frame
	player.refresh_interaction()
	_check(player.get_current_prompt() == "", "solid scenery gives no interaction prompt")
	var sparks_before := GameState.state.sparks
	player.try_interact()
	await get_tree().process_frame
	_check(GameState.state.sparks == sparks_before, "solid scenery cannot be interacted with")


func _count_nodes(root: Node) -> int:
	var total := 1
	for child in root.get_children():
		total += _count_nodes(child)
	return total


func _mesh_triangles(mesh: Mesh) -> int:
	if mesh == null:
		return 0
	var triangles := 0
	for surface in range(mesh.get_surface_count()):
		var arrays = mesh.surface_get_arrays(surface)
		var indices = arrays[Mesh.ARRAY_INDEX]
		if indices != null and indices.size() > 0:
			triangles += indices.size() / 3
		else:
			var vertices = arrays[Mesh.ARRAY_VERTEX]
			if vertices != null:
				triangles += vertices.size() / 3
	return triangles


func _test_performance_budget(world: Node = null) -> void:
	if world == null and _main != null:
		world = _main.get_node("World")
	if world == null:
		return
	var budget_file := FileAccess.open("res://config/performance_budget.json", FileAccess.READ)
	_check(budget_file != null, "performance budget file is readable")
	if budget_file == null:
		return
	var parsed = JSON.parse_string(budget_file.get_as_text())
	budget_file.close()
	_check(parsed is Dictionary, "performance budget is valid JSON")
	if not (parsed is Dictionary):
		return
	var budget: Dictionary = parsed

	var mesh_instances := 0
	var multimesh_instances := 0
	var directional_lights := 0
	var omni_lights := 0
	var spot_lights := 0
	var particle_emitters := 0
	var particle_total := 0
	var triangles := 0
	var stack: Array = [world]
	while not stack.is_empty():
		var node: Node = stack.pop_back()
		for child in node.get_children():
			stack.append(child)
		if node is MeshInstance3D:
			mesh_instances += 1
			triangles += _mesh_triangles((node as MeshInstance3D).mesh)
		elif node is MultiMeshInstance3D:
			multimesh_instances += 1
			var multimesh := (node as MultiMeshInstance3D).multimesh
			if multimesh != null and multimesh.mesh != null:
				triangles += _mesh_triangles(multimesh.mesh) * multimesh.instance_count
		elif node is DirectionalLight3D:
			directional_lights += 1
		elif node is OmniLight3D:
			omni_lights += 1
		elif node is SpotLight3D:
			spot_lights += 1
		elif node is CPUParticles3D:
			particle_emitters += 1
			particle_total += (node as CPUParticles3D).amount
		elif node is GPUParticles3D:
			particle_emitters += 1
			var gp := node as GPUParticles3D
			particle_total += int(gp.amount * gp.amount_ratio)

	var node_count := _count_nodes(world)
	print("PERF world_nodes=%d mesh_instances=%d multimesh_instances=%d triangles=%d directional_lights=%d omni_lights=%d particle_emitters=%d particles=%d" % [node_count, mesh_instances, multimesh_instances, triangles, directional_lights, omni_lights, particle_emitters, particle_total])
	_check(node_count <= int(budget["max_world_nodes"]), "world node count is inside budget")
	_check(mesh_instances <= int(budget["max_mesh_instances"]), "mesh instance count is inside budget")
	_check(multimesh_instances <= int(budget["max_multimesh_instances"]), "multimesh count is inside budget")
	_check(triangles <= int(budget["max_triangles"]), "triangle count is inside budget")
	_check(directional_lights <= int(budget["max_directional_lights"]), "directional lights are inside budget")
	_check(omni_lights <= int(budget["max_omni_lights"]), "omni lights are inside budget")
	_check(spot_lights <= int(budget["max_spot_lights"]), "spot lights are inside budget")
	_check(particle_emitters <= int(budget["max_particles_emitters"]), "particle emitters are inside budget")
	_check(particle_total <= int(budget["max_particles_total"]), "particle total is inside budget")
