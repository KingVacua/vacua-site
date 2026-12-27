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
	_test_characters()
	_test_movement_rules()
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


func _test_characters() -> void:
	var fresh := WorldState.new()
	_check(not fresh.has_character, "new state has no character yet")
	_check(fresh.character_profile.is_empty() and fresh.combat_hours() == 0.0, "new state starts with an empty character slot")
	_check(not bool(fresh.create_character("bad")["ok"]), "non-dictionary character refused")
	_check(not bool(fresh.record_combat_hours(1.0)["ok"]), "combat hours refused before a character exists")
	var starter := CharacterProfile.preset_profile("plaza_local")
	var created := fresh.create_character(starter)
	_check(bool(created["ok"]) and fresh.has_character, "first character can be created")
	var second := fresh.create_character(CharacterProfile.preset_profile("gate_warden"))
	_check(not bool(second["ok"]) and str(second["reason"]) == "slot_full", "second character creation is refused")
	_check(str(fresh.character_profile["build"]) == "balanced", "the one slot keeps the first character")
	var restyle := CharacterProfile.preset_profile("garden_keeper")
	var updated := fresh.update_character(restyle)
	_check(bool(updated["ok"]) and str(fresh.character_profile["sex"]) == "female", "the one saved character can change appearance")
	_check(not bool(fresh.update_character("bad")["ok"]), "bad appearance update refused")
	var first_hours := fresh.record_combat_hours(150.0)
	_check(bool(first_hours["ok"]) and absf(fresh.combat_hours() - 150.0) < 0.01, "combat hours add to the saved character")
	_check(not bool(fresh.record_combat_hours(-2.0)["ok"]), "negative combat hours refused")
	_check(not bool(fresh.record_combat_hours(NAN)["ok"]), "non-finite combat hours refused")
	var more_hours := fresh.record_combat_hours(400.0)
	_check(bool(more_hours["ok"]) and fresh.combat_hours() > 300.0, "combat hours can pass the growth cap")
	_check(fresh.combat_hours_to_growth_cap() == 0.0, "growth cap reports reached")
	var at_cap := CharacterProfile.resolve(fresh.character_profile, CharacterProfile.COMBAT_HOURS_CAP * 3600.0)
	var past_cap := CharacterProfile.resolve(fresh.character_profile, 2000.0 * 3600.0)
	_check(is_equal_approx(float(at_cap["upper_arm_radius"]), float(past_cap["upper_arm_radius"])), "growth stops at the combat cap")

	for field in ["sex", "eyes", "eye_color", "brows", "mouth", "cheeks", "jaw", "head_width", "head_height", "build", "leg_length", "leg_shape", "arm_width", "arm_shape", "skin", "hair", "hair_color"]:
		_check(CharacterProfile.FIELDS.has(field) and CharacterProfile.OPTIONS.has(field) and CharacterProfile.OPTIONS[field].size() >= 2, "character option group has choices: " + field)
	_check(CharacterProfile.OPTIONS["build"].size() >= 4 and CharacterProfile.OPTIONS["eyes"].size() >= 3, "body and face option groups give useful variety")
	_check(CharacterProfile.PRESETS.size() >= 6, "at least six character presets exist")
	var preset_keys := {}
	for preset in CharacterProfile.PRESETS:
		var preset_id := str(preset["id"])
		var preset_profile := CharacterProfile.preset_profile(preset_id)
		preset_keys[JSON.stringify(preset_profile)] = true
		_check(CharacterProfile.preset_id_for(preset_profile) == preset_id, "preset round trip keeps its look: " + preset_id)
	_check(preset_keys.size() == CharacterProfile.PRESETS.size(), "all presets look different")
	var seed_keys := {}
	for seed_value in range(1, 21):
		seed_keys[JSON.stringify(CharacterProfile.random_profile(seed_value))] = true
	_check(seed_keys.size() >= 15, "random generation gives many unique characters")
	var bad = CharacterProfile.sanitize({"sex": "unknown", "build": "giant", "eyes": 42, "head_width": "huge"})
	_check(str(bad["sex"]) == "male" and str(bad["build"]) == "balanced" and str(bad["eyes"]) == "almond", "bad profile values fall back to defaults")

	var sample_profiles: Array = []
	for preset in CharacterProfile.PRESETS:
		sample_profiles.append(CharacterProfile.preset_profile(str(preset["id"])))
	var heavy := CharacterProfile.default_profile()
	heavy["sex"] = "male"
	heavy["build"] = "broad"
	heavy["leg_length"] = "long"
	heavy["leg_shape"] = "sturdy"
	heavy["arm_width"] = "strong"
	heavy["arm_shape"] = "muscular"
	heavy["head_width"] = "broad"
	heavy["head_height"] = "tall"
	sample_profiles.append(CharacterProfile.sanitize(heavy))
	var soft_f := CharacterProfile.default_profile()
	soft_f["sex"] = "female"
	soft_f["build"] = "soft"
	soft_f["leg_length"] = "short"
	soft_f["leg_shape"] = "sturdy"
	soft_f["arm_width"] = "strong"
	soft_f["arm_shape"] = "muscular"
	soft_f["head_width"] = "narrow"
	soft_f["head_height"] = "short"
	sample_profiles.append(CharacterProfile.sanitize(soft_f))
	var slim_m := CharacterProfile.default_profile()
	slim_m["sex"] = "male"
	slim_m["build"] = "lean"
	slim_m["leg_length"] = "short"
	slim_m["leg_shape"] = "slender"
	slim_m["arm_width"] = "slim"
	slim_m["arm_shape"] = "tapered"
	slim_m["head_width"] = "narrow"
	slim_m["head_height"] = "short"
	sample_profiles.append(CharacterProfile.sanitize(slim_m))
	var athletic_f := CharacterProfile.default_profile()
	athletic_f["sex"] = "female"
	athletic_f["build"] = "athletic"
	athletic_f["leg_length"] = "long"
	athletic_f["leg_shape"] = "athletic"
	athletic_f["arm_width"] = "strong"
	athletic_f["arm_shape"] = "muscular"
	athletic_f["head_width"] = "broad"
	athletic_f["head_height"] = "tall"
	sample_profiles.append(CharacterProfile.sanitize(athletic_f))

	for profile in sample_profiles:
		var sex_id := str(profile["sex"])
		var is_male := sex_id == "male"
		var tag_base := "%s %s" % [sex_id, str(profile["build"])]
		for hours in [0.0, 300.0]:
			var res := CharacterProfile.resolve(profile, hours * 3600.0)
			var tag := "%s %.0fh" % [tag_base, hours]
			var height := float(res["height"])
			var head_h := float(res["head_height"])
			var head_w := float(res["head_width"])
			var shoulder := float(res["shoulder_width"])
			var chest := float(res["chest_width"])
			var waist := float(res["waist_width"])
			var hip := float(res["hip_width"])
			var upper_arm := float(res["upper_arm_radius"])
			var forearm := float(res["forearm_radius"])
			var thigh := float(res["thigh_radius"])
			var calf := float(res["calf_radius"])
			var leg_len := float(res["leg_length"])
			var arm_len := float(res["arm_length"])
			var max_shoulder := 0.54 if is_male else 0.43
			var max_chest := 0.40 if is_male else 0.34
			var max_waist := 0.36 if is_male else 0.30
			var max_hip := 0.37 if is_male else 0.39
			var max_upper := 0.080 if is_male else 0.064
			var max_forearm := 0.062 if is_male else 0.052
			var max_thigh := 0.122 if is_male else 0.118
			var max_calf := 0.078 if is_male else 0.070
			_check(height >= (1.64 if is_male else 1.50) and height <= (1.88 if is_male else 1.78), "height stays natural: " + tag)
			_check(head_h >= 0.208 and head_h <= 0.268 and head_w >= 0.132 and head_w <= 0.178, "head size stays natural: " + tag)
			_check(head_h >= height * 0.11 and head_h <= height * 0.16, "head fits body height: " + tag)
			_check(shoulder >= 0.30 and shoulder <= max_shoulder and shoulder <= height * 0.32, "shoulders stay natural: " + tag)
			_check(chest >= 0.24 and chest <= max_chest and chest < shoulder, "chest stays natural: " + tag)
			_check(waist >= 0.20 and waist <= max_waist and waist <= shoulder * 0.95, "waist stays natural: " + tag)
			_check(hip >= 0.26 and hip <= max_hip and hip >= waist * 0.85 and waist <= hip * 1.20, "hips stay natural: " + tag)
			_check(shoulder >= hip * 0.85, "frame keeps natural balance: " + tag)
			_check(leg_len >= height * 0.48 and leg_len <= height * 0.58, "leg length fits body height: " + tag)
			_check(arm_len >= height * 0.40 and arm_len <= height * 0.45, "arm length fits body height: " + tag)
			_check(upper_arm >= 0.032 and upper_arm <= max_upper and forearm >= 0.027 and forearm <= max_forearm, "arm widths stay natural: " + tag)
			_check(forearm < upper_arm, "forearm stays slimmer than upper arm: " + tag)
			_check(thigh >= 0.055 and thigh <= max_thigh and calf >= 0.038 and calf <= max_calf, "leg widths stay natural: " + tag)
			_check(calf < thigh, "calf stays slimmer than thigh: " + tag)

	var base_male := CharacterProfile.default_profile()
	var male_zero := CharacterProfile.resolve(base_male, 0.0)
	var male_cap := CharacterProfile.resolve(base_male, CharacterProfile.COMBAT_HOURS_CAP * 3600.0)
	var male_over := CharacterProfile.resolve(base_male, 900.0 * 3600.0)
	var base_female := CharacterProfile.default_profile()
	base_female["sex"] = "female"
	var female_zero := CharacterProfile.resolve(base_female, 0.0)
	var female_cap := CharacterProfile.resolve(base_female, CharacterProfile.COMBAT_HOURS_CAP * 3600.0)
	var female_over := CharacterProfile.resolve(base_female, 900.0 * 3600.0)
	for key in ["height", "head_height", "head_width", "neck_height", "torso_length", "leg_length", "arm_length"]:
		_check(is_equal_approx(float(male_zero[key]), float(male_cap[key])), "male combat growth leaves proportions fixed: " + str(key))
		_check(is_equal_approx(float(female_zero[key]), float(female_cap[key])), "female combat growth leaves proportions fixed: " + str(key))
	_check(str(male_zero["jaw"]) == str(male_cap["jaw"]) and str(male_zero["eyes"]) == str(male_cap["eyes"]), "combat growth leaves the face choices fixed")
	var male_arm_gain := float(male_cap["upper_arm_radius"]) / float(male_zero["upper_arm_radius"]) - 1.0
	var female_arm_gain := float(female_cap["upper_arm_radius"]) / float(female_zero["upper_arm_radius"]) - 1.0
	_check(male_arm_gain > 0.05 and male_arm_gain <= 0.121, "male arm growth reaches its cap")
	_check(female_arm_gain > 0.0 and female_arm_gain <= 0.031, "female arm growth stays inside the gentler cap")
	_check(female_arm_gain < male_arm_gain, "female growth is smaller than male growth")
	_check(float(male_cap["chest_width"]) > float(male_zero["chest_width"]), "male chest grows with combat hours")
	_check(float(male_cap["chest_width"]) / float(male_zero["chest_width"]) - 1.0 <= 0.081, "male chest growth stays capped")
	_check(float(male_cap["shoulder_width"]) / float(male_zero["shoulder_width"]) - 1.0 <= 0.061, "male shoulder growth stays capped")
	_check(float(male_cap["waist_width"]) / float(male_zero["waist_width"]) - 1.0 <= 0.011, "male core growth stays small")
	_check(float(female_cap["waist_width"]) == float(female_zero["waist_width"]) and float(female_cap["hip_width"]) == float(female_zero["hip_width"]), "female frame stays fixed with combat growth")
	_check(float(female_cap["chest_width"]) / float(female_zero["chest_width"]) - 1.0 <= 0.036, "female chest growth stays small")
	_check(float(female_cap["thigh_radius"]) > float(female_zero["thigh_radius"]), "female legs grow a little with combat hours")
	_check(is_equal_approx(float(male_cap["upper_arm_radius"]), float(male_over["upper_arm_radius"])), "male growth stops at the cap")
	_check(is_equal_approx(float(female_cap["upper_arm_radius"]), float(female_over["upper_arm_radius"])), "female growth stops at the cap")
	_check(CharacterProfile.combat_progress(CharacterProfile.COMBAT_HOURS_CAP * 3600.0) >= 0.999, "growth progress reaches full at the cap")
	_check(CharacterProfile.combat_progress(10000.0 * 3600.0) <= 1.0, "growth progress never passes the cap")

	var strong := CharacterProfile.default_profile()
	strong["sex"] = "male"
	strong["build"] = "broad"
	strong["leg_length"] = "long"
	strong["leg_shape"] = "sturdy"
	strong["arm_width"] = "strong"
	strong["arm_shape"] = "muscular"
	strong["head_width"] = "broad"
	strong["head_height"] = "tall"
	strong["jaw"] = "square"
	strong["hair"] = "long"
	strong["hair_color"] = "silver"
	strong["skin"] = "deep"
	strong["eye_color"] = "blue"
	strong["eyes"] = "round"
	strong["brows"] = "bold"
	strong["mouth"] = "full"
	strong["cheeks"] = "full"
	var slim := CharacterProfile.default_profile()
	slim["sex"] = "male"
	slim["build"] = "lean"
	slim["leg_length"] = "short"
	slim["leg_shape"] = "slender"
	slim["arm_width"] = "slim"
	slim["arm_shape"] = "tapered"
	slim["head_width"] = "narrow"
	slim["head_height"] = "short"
	slim["jaw"] = "tapered"
	slim["hair"] = "crop"
	slim["skin"] = "porcelain"
	slim["eye_color"] = "green"
	slim["eyes"] = "narrow"
	slim["brows"] = "thin"
	slim["mouth"] = "thin"
	slim["cheeks"] = "lean"
	var slim_res := CharacterProfile.resolve(slim, 0.0)
	var strong_res := CharacterProfile.resolve(strong, 0.0)
	_check(float(strong_res["upper_arm_radius"]) > float(slim_res["upper_arm_radius"]) * 1.2, "arm choices change arm width")
	_check(float(strong_res["leg_length"]) > float(slim_res["leg_length"]), "leg length choice changes leg length")
	_check(float(strong_res["shoulder_width"]) > float(slim_res["shoulder_width"]), "build choice changes shoulder frame")

	var holder_a := Node3D.new()
	add_child(holder_a)
	var slim_parts := AvatarFactory.build(holder_a, AvatarFactory.player_palette(), slim, 0.0)
	var slim_model := slim_parts["model"] as Node3D
	_check(slim_model != null, "avatar builder builds a player model")
	for part_name in ["Head", "Jaw", "CheekL", "CheekR", "BrowL", "BrowR", "Mouth", "EyeL", "EyeR", "Hair", "Chest", "Hips", "Belt", "ArmL", "ArmR", "LegL", "LegR", "AccessoryAnchor"]:
		_check(slim_model.get_node_or_null(part_name) != null, "character model has part: " + part_name)
	var slim_stats := _node_mesh_stats(slim_model)
	_check(slim_stats.x >= 20 and slim_stats.x <= 45, "character model stays lightweight in mesh count")
	_check(slim_stats.y <= 6500, "character model stays lightweight in triangles")

	var holder_b := Node3D.new()
	add_child(holder_b)
	var strong_parts := AvatarFactory.build(holder_b, AvatarFactory.player_palette(), strong, 0.0)
	var strong_model := strong_parts["model"] as Node3D
	_check((strong_model.get_node("LegL") as Node3D).position.y > (slim_model.get_node("LegL") as Node3D).position.y, "leg choice changes the 3D leg height")
	_check((strong_model.get_node("Head") as Node3D).scale.x > (slim_model.get_node("Head") as Node3D).scale.x, "head width choice changes the 3D head width")
	_check((strong_model.get_node("ArmL/UpperArm") as MeshInstance3D).mesh.radius > (slim_model.get_node("ArmL/UpperArm") as MeshInstance3D).mesh.radius, "arm choice changes the 3D arm width")
	_check((strong_model.get_node("LegL/Thigh") as MeshInstance3D).mesh.radius > (slim_model.get_node("LegL/Thigh") as MeshInstance3D).mesh.radius, "leg shape choice changes the 3D leg width")
	_check((strong_model.get_node("Chest") as Node3D).scale.x > (slim_model.get_node("Chest") as Node3D).scale.x, "build choice changes the 3D torso")

	var holder_grown := Node3D.new()
	add_child(holder_grown)
	var grown_parts := AvatarFactory.build(holder_grown, AvatarFactory.player_palette(), strong, CharacterProfile.COMBAT_HOURS_CAP * 3600.0)
	var grown_model := grown_parts["model"] as Node3D
	_check((grown_model.get_node("ArmL/UpperArm") as MeshInstance3D).mesh.radius > (strong_model.get_node("ArmL/UpperArm") as MeshInstance3D).mesh.radius, "combat growth makes the 3D arms larger")
	_check(is_equal_approx((grown_model.get_node("Head") as Node3D).scale.y, (strong_model.get_node("Head") as Node3D).scale.y), "combat growth leaves the 3D head size fixed")
	_check(is_equal_approx((grown_model.get_node("LegL") as Node3D).position.y, (strong_model.get_node("LegL") as Node3D).position.y), "combat growth leaves leg height fixed")

	var holder_res := Node3D.new()
	add_child(holder_res)
	var resident_parts := AvatarFactory.build(holder_res, {"primary": Color(0.2, 0.3, 0.4), "secondary": Color(0.1, 0.1, 0.15), "accent": Color(0.8, 0.6, 0.3), "skin": Color(0.6, 0.5, 0.4)})
	var resident_model := resident_parts["model"] as Node3D
	_check(resident_model != null and resident_model.get_node_or_null("Visor") != null, "resident avatar keeps its compact model")
	var resident_stats := _node_mesh_stats(resident_model)
	_check(resident_stats.x <= 15 and resident_stats.y <= 2500, "resident avatar stays inside the small world budget")
	for holder in [holder_a, holder_b, holder_grown, holder_res]:
		holder.queue_free()


func _test_movement_rules() -> void:
	var base := CharacterProfile.default_profile()
	var base_rules := CharacterMovement.rules_for(base, 0.0, 0.0)
	var base_weight := float(base_rules["body_weight_kg"])
	_check(base_weight >= 55.0 and base_weight <= 95.0, "base character body weight stays human sized")
	_check(is_equal_approx(float(base_rules["equipment_weight_kg"]), 0.0), "no gear means no added gear weight")
	_check(is_equal_approx(float(base_rules["load_kg"]), base_weight), "unloaded weight is body weight")
	_check(float(base_rules["stamina_max"]) >= 80.0 and float(base_rules["stamina_max"]) <= 130.0, "stamina pool stays inside a fair range")
	_check(float(base_rules["walk_speed"]) > 4.0 and float(base_rules["run_speed"]) > float(base_rules["walk_speed"]), "walk and run speeds stay useful")

	var heavy := CharacterProfile.default_profile()
	heavy["sex"] = "male"
	heavy["build"] = "broad"
	heavy["leg_length"] = "long"
	heavy["leg_shape"] = "sturdy"
	heavy["arm_width"] = "strong"
	heavy["arm_shape"] = "muscular"
	heavy["head_width"] = "broad"
	heavy["head_height"] = "tall"
	var slim := CharacterProfile.default_profile()
	slim["sex"] = "male"
	slim["build"] = "lean"
	slim["leg_length"] = "short"
	slim["leg_shape"] = "slender"
	slim["arm_width"] = "slim"
	slim["arm_shape"] = "tapered"
	slim["head_width"] = "narrow"
	slim["head_height"] = "short"
	var heavy_rules := CharacterMovement.rules_for(heavy, 0.0, 0.0)
	var slim_rules := CharacterMovement.rules_for(slim, 0.0, 0.0)
	_check(float(heavy_rules["body_weight_kg"]) > float(slim_rules["body_weight_kg"]) * 1.12, "heavier body build weighs more than a slim build")
	_check(float(heavy_rules["walk_effort"]) > float(slim_rules["walk_effort"]), "heavier body raises walking effort")
	_check(float(heavy_rules["run_effort"]) > float(slim_rules["run_effort"]), "heavier body raises running effort")
	_check(float(heavy_rules["walk_speed"]) < float(slim_rules["walk_speed"]), "heavier body walks slower")
	_check(float(heavy_rules["idle_recovery"]) < float(slim_rules["idle_recovery"]), "heavier body recovers slower while resting")

	var soft := CharacterProfile.default_profile()
	soft["sex"] = "female"
	soft["build"] = "soft"
	var athletic := CharacterProfile.default_profile()
	athletic["sex"] = "female"
	athletic["build"] = "athletic"
	var soft_rules := CharacterMovement.rules_for(soft, 0.0, 0.0)
	var athletic_rules := CharacterMovement.rules_for(athletic, 0.0, 0.0)
	_check(float(soft_rules["stamina_max"]) < float(athletic_rules["stamina_max"]), "athletic build has more stamina than a soft build")
	_check(float(soft_rules["walk_effort"]) > float(athletic_rules["walk_effort"]), "soft build spends more effort than an athletic build")
	_check(float(soft_rules["idle_recovery"]) < float(athletic_rules["idle_recovery"]), "athletic build recovers faster than a soft build")

	var gear_rules := CharacterMovement.rules_for(base, 0.0, 10.0)
	_check(is_equal_approx(float(gear_rules["equipment_weight_kg"]), 10.0), "gear weight is carried")
	_check(is_equal_approx(float(gear_rules["load_kg"]), base_weight + 10.0), "total load adds gear to body weight")
	_check(float(gear_rules["walk_effort"]) > float(base_rules["walk_effort"]), "gear raises walking effort")
	_check(float(gear_rules["run_effort"]) > float(base_rules["run_effort"]), "gear raises running effort")
	_check(float(gear_rules["walk_speed"]) < float(base_rules["walk_speed"]), "gear slows walking")
	_check(float(gear_rules["idle_recovery"]) < float(base_rules["idle_recovery"]), "gear slows rest recovery")
	_check(float(gear_rules["stamina_max"]) == float(base_rules["stamina_max"]), "gear changes effort and recovery but not stamina capacity")
	_check(is_equal_approx(float(CharacterMovement.rules_for(base, 0.0, -5.0)["equipment_weight_kg"]), 0.0), "negative gear weight clamps to zero")
	_check(is_equal_approx(float(CharacterMovement.rules_for(base, 0.0, NAN)["equipment_weight_kg"]), 0.0), "non-finite gear weight counts as zero")

	var grown_rules := CharacterMovement.rules_for(base, CharacterProfile.COMBAT_HOURS_CAP * 3600.0, 0.0)
	_check(float(grown_rules["body_weight_kg"]) > base_weight, "combat muscle growth adds a little body weight")
	_check(float(grown_rules["stamina_max"]) >= float(base_rules["stamina_max"]), "combat growth does not reduce stamina")

	var move := CharacterMovement.new()
	move.configure(base, 0.0, 0.0)
	_check(move.state == CharacterMovement.STATE_IDLE and move.gait == CharacterMovement.GAIT_IDLE, "movement starts idle")
	_check(is_equal_approx(move.stamina, move.stamina_max) and is_equal_approx(move.stamina_percent(), 100.0), "movement starts with full stamina")
	_check(is_equal_approx(move.current_speed(), 0.0), "idle movement has no speed")
	move.step(1.0, true, false)
	_check(move.state == CharacterMovement.STATE_ACTIVE and move.gait == CharacterMovement.GAIT_WALK, "walking switches to active movement")
	_check(move.stamina < move.stamina_max and move.stamina > 0.0, "walking spends stamina")
	_check(is_equal_approx(move.effort_rate, float(base_rules["walk_effort"])), "walk effort matches body and gear rules")
	_check(move.current_speed() > 0.0 and move.current_speed() <= CharacterMovement.WALK_SPEED + 0.15, "walking uses the load-adjusted walk speed")
	var after_walk := move.stamina
	move.step(1.0, true, true)
	_check(move.state == CharacterMovement.STATE_ACTIVE and move.gait == CharacterMovement.GAIT_RUN, "sprint input switches to running")
	_check(after_walk - move.stamina > float(base_rules["walk_effort"]) * 2.0, "running spends stamina faster than walking")
	_check(is_equal_approx(move.effort_rate, float(base_rules["run_effort"])), "run effort matches body and gear rules")
	_check(move.current_speed() > float(base_rules["walk_speed"]), "running is faster than walking")
	move.step(20.0, true, true)
	_check(move.stamina == 0.0 and move.state == CharacterMovement.STATE_WINDED and move.gait == CharacterMovement.GAIT_WALK, "empty stamina drops to a winded walk")
	_check(move.current_speed() < float(base_rules["walk_speed"]), "winded walking is slower")
	_check(is_equal_approx(move.effort_rate, 0.0), "winded walking cannot spend more stamina")
	move.step(0.5, true, true)
	_check(move.state == CharacterMovement.STATE_WINDED and move.stamina == 0.0 and move.gait == CharacterMovement.GAIT_WALK, "sprint stays locked while winded and moving")
	move.step(1.0, false, false)
	_check(move.gait == CharacterMovement.GAIT_IDLE and move.stamina > 0.0, "standing still recovers stamina")
	_check(move.state == CharacterMovement.STATE_WINDED and move.stamina < move.stamina_max * CharacterMovement.STAMINA_RECOVER_EXIT, "winded rest must recover before active again")
	move.step(100.0, false, false)
	_check(move.stamina == move.stamina_max and move.state == CharacterMovement.STATE_IDLE and not move.winded, "full rest clears winded and refills stamina")
	move.step(1.0, true, true)
	_check(move.gait == CharacterMovement.GAIT_RUN, "sprint works again after a full recovery")

	var gear_state := WorldState.new()
	gear_state.activate_pylon("dawn")
	gear_state.activate_pylon("noon")
	gear_state.activate_pylon("dusk")
	_check(is_equal_approx(gear_state.equipment_weight_kg(), 0.0), "unequipped character carries no gear weight")
	gear_state.buy_item(WorldState.ITEM_HALO)
	gear_state.equip_item(WorldState.ITEM_HALO)
	var halo_weight := float(WorldState.ITEMS[WorldState.ITEM_HALO]["weight_kg"])
	_check(halo_weight > 0.0 and is_equal_approx(gear_state.equipment_weight_kg(), halo_weight), "equipped halo adds its listed weight")
	_check(is_equal_approx(WorldState.item_weight_kg("missing_item"), 0.0), "unknown gear has zero weight")
	var halo_rules := CharacterMovement.rules_for(base, 0.0, gear_state.equipment_weight_kg())
	_check(float(halo_rules["walk_effort"]) > float(base_rules["walk_effort"]), "halo weight raises walking effort")
	_check(float(halo_rules["walk_speed"]) < float(base_rules["walk_speed"]), "halo weight slightly slows walking")
	gear_state.unequip_item()
	_check(is_equal_approx(gear_state.equipment_weight_kg(), 0.0), "removing gear clears its weight")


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
	var migrated_open := WorldState.from_save_dict(legacy_open)
	_check(migrated_open.is_door_open(WorldState.DOOR_GATE), "older unlocked save opens its gate")
	_check(migrated_open.has_character and migrated_open.character_profile == CharacterProfile.default_profile(), "older save keeps its default existing character")

	var with_char := WorldState.new()
	with_char.create_character(CharacterProfile.preset_profile("night_courier"))
	with_char.record_combat_hours(45.0)
	var char_loaded := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(with_char.to_save_dict())))
	_check(char_loaded.has_character and char_loaded.character_profile == with_char.character_profile, "save round trip keeps the one character")
	_check(absf(char_loaded.combat_hours() - 45.0) < 0.01, "save round trip keeps combat hours")
	var empty_loaded := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(WorldState.new().to_save_dict())))
	_check(not empty_loaded.has_character, "new save keeps the empty character slot empty")
	var tampered_char = with_char.to_save_dict()
	tampered_char["avatar"]["profile"]["sex"] = "unknown"
	tampered_char["avatar"]["profile"]["build"] = "giant"
	tampered_char["avatar"]["profile"]["eyes"] = "laser"
	tampered_char["avatar"]["profile"]["head_width"] = 999
	tampered_char["avatar"]["combat_seconds"] = 999999999999.0
	var clean_char := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(tampered_char)))
	_check(clean_char.has_character and str(clean_char.character_profile["sex"]) == "male" and str(clean_char.character_profile["build"]) == "balanced" and str(clean_char.character_profile["eyes"]) == "almond", "saved avatar options are sanitized")
	_check(clean_char.combat_seconds <= WorldState.MAX_COMBAT_SECONDS, "saved combat time is clamped")
	var bad_flag = with_char.to_save_dict()
	bad_flag["avatar"] = {"exists": "yes", "profile": clean_char.character_profile, "combat_seconds": 100.0}
	var no_slot := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(bad_flag)))
	_check(not no_slot.has_character and no_slot.combat_seconds == 0.0, "bad avatar exists flag leaves the slot empty")
	var bad_profile = with_char.to_save_dict()
	bad_profile["avatar"]["profile"] = "not a profile"
	var safe_profile := WorldState.from_save_dict(JSON.parse_string(JSON.stringify(bad_profile)))
	_check(safe_profile.has_character and safe_profile.character_profile == CharacterProfile.default_profile(), "bad saved profile falls back to a safe character")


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
	GameState.create_character(CharacterProfile.preset_profile("night_courier"))
	GameState.record_combat_hours(12.5)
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
	_check(GameState.state.has_character and str(GameState.state.character_profile["eyes"]) == "narrow", "autoload load restores the character look")
	_check(absf(GameState.state.combat_hours() - 12.5) < 0.01, "autoload load restores combat hours")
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
	_check(_main.get_node_or_null("CharacterMenu") != null, "character menu exists")

	var world := _main.get_node("World")
	var player := _main.get_node("Player")
	var hud := _main.get_node("HUD")
	var quality := _main.get_node("QualityGovernor")
	var character_menu := _main.get_node("CharacterMenu")
	await _test_character_menu(player, hud, character_menu)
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
	_check(hud.movement_label != null and hud.movement_label.text.contains("Stamina") and hud.movement_label.text.contains("Load"), "hud shows stamina and weight load")

	var interactables := get_tree().get_nodes_in_group("interactable")
	_check(interactables.size() == 9, "world has three pylons, two residents, gate, two house doors and tailor")

	# Movement: idle breathing, active walking, stamina use and rest recovery.
	await _wait_frames(8)
	var arm_l := player._parts.get("arm_l") as Node3D
	_check(player.get_movement_state() == CharacterMovement.STATE_IDLE, "player starts in idle state")
	_check(arm_l != null and absf(arm_l.rotation.x) > 0.005, "idle animation moves the arms")
	var leg_l := player._parts.get("leg_l") as Node3D
	var stamina_start: float = player.get_stamina()
	var start: Vector3 = player.global_position
	player.test_input = Vector2(0, -1)
	var max_leg_swing := 0.0
	for _i in range(24):
		await get_tree().physics_frame
		if leg_l != null:
			max_leg_swing = maxf(max_leg_swing, absf(leg_l.rotation.x))
	_check(player.get_movement_state() == CharacterMovement.STATE_ACTIVE and player.get_gait() == CharacterMovement.GAIT_WALK, "walking input switches the character to active")
	_check(max_leg_swing > 0.02, "active animation swings the legs")
	_check(player.get_stamina() < stamina_start, "walking spends stamina")
	hud.update_movement_status()
	_check(hud.movement_label.text.begins_with("Walking") and hud.movement_label.text.contains("Stamina"), "hud shows active walking and stamina")
	player.test_input = Vector2.ZERO
	_check(player.global_position.z < start.z - 0.5, "player moves with input")
	await get_tree().process_frame
	_check(player.camera.global_position.distance_to(player.global_position) > 2.0, "camera follows player")
	var stamina_after_walk: float = player.get_stamina()
	await _wait_frames(20)
	_check(player.get_stamina() > stamina_after_walk, "standing still recovers stamina")
	_check(player.get_movement_state() == CharacterMovement.STATE_IDLE, "resting returns the character to idle")

	# Sprint gait: hold Shift (or test_sprint) to run while stamina lasts.
	player.global_position = Vector3(0, 0.1, 11.5)
	player.velocity = Vector3.ZERO
	player.yaw = 0.0
	var stamina_before_run: float = player.get_stamina()
	player.test_input = Vector2(0, -1)
	player.test_sprint = true
	for _i in range(18):
		await get_tree().physics_frame
	_check(player.get_gait() == CharacterMovement.GAIT_RUN and player.get_movement_state() == CharacterMovement.STATE_ACTIVE, "sprint input switches to running")
	_check(stamina_before_run - player.get_stamina() > 2.0, "running spends stamina faster than walking")
	player.test_sprint = false
	player.test_input = Vector2.ZERO
	player.velocity = Vector3.ZERO
	await get_tree().physics_frame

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
	_check(player.get_equipment_weight_kg() > 0.0, "equipped halo adds gear weight to the character")
	hud.update_movement_status()
	_check(hud.movement_label.text.contains("gear 1.2 kg"), "hud shows equipped gear weight")
	tailor.interact(player)
	await get_tree().process_frame
	_check(GameState.state.equipped_accessory == "" and not accessory.visible, "tailor takes halo off")
	_check(player.get_equipment_weight_kg() == 0.0, "removing the halo clears gear weight")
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
	player.global_position = Vector3(24.5, 0.1, -10.4)
	await get_tree().process_frame
	await get_tree().process_frame
	_check(hud.area_label.text == "Lumen Bazaar", "hud shows Lumen Bazaar in the east district")
	player.global_position = Vector3(-24.5, 0.1, -10.4)
	await get_tree().process_frame
	await get_tree().process_frame
	_check(hud.area_label.text == "Starfall Grove", "hud shows Starfall Grove in the west district")
	var bazaar_label := world.get_node_or_null("LumenBazaar/EntryArch/Label") as Label3D
	_check(bazaar_label != null and bazaar_label.text == "LUMEN BAZAAR", "bazaar entry arch names the district")
	var grove_label := world.get_node_or_null("StarfallGrove/EntryArch/Label") as Label3D
	_check(grove_label != null and grove_label.text == "STARFALL GROVE", "grove entry arch names the district")
	player.global_position = Vector3(0, 0.1, 3.0)
	await get_tree().process_frame
	await get_tree().process_frame
	_check(hud.area_label.text == "Arrival Plaza", "hud returns to Arrival Plaza outside the districts")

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


func _test_character_menu(player: Node, hud: CanvasLayer, menu: CanvasLayer) -> void:
	_check(menu != null and menu.visible, "character menu opens on game start")
	_check(not hud.visible, "hud waits behind the character menu")
	_check(player.controls_locked, "player controls wait for character selection")
	_check(not GameState.state.has_character, "new game starts with an empty character slot")
	_check(menu.slot_label.text.contains("1 of 1") and menu.slot_label.text.contains("new character"), "character menu shows one new slot")
	_check(menu.option_buttons.size() == 17, "character menu exposes all generation options")
	_check(menu.preview_root.get_node_or_null("Model") != null, "character preview model exists")
	menu.select_preset("night_courier")
	_check(str(menu.get_draft_profile()["sex"]) == "female" and str(menu.get_draft_profile()["hair"]) == "bob", "preset choice updates the draft look")
	menu.set_option("eyes", "round")
	menu.set_option("leg_shape", "sturdy")
	_check(str(menu.get_draft_profile()["eyes"]) == "round" and str(menu.get_draft_profile()["leg_shape"]) == "sturdy", "feature choices update the draft look")
	_check(menu.preview_root.get_node_or_null("Model") != null, "preview stays built after feature changes")
	var draft: Dictionary = menu.get_draft_profile()
	menu.confirm_primary()
	await get_tree().process_frame
	await get_tree().process_frame
	_check(GameState.state.has_character, "confirming the menu creates the character")
	_check(GameState.state.character_profile == draft, "created character keeps the chosen look")
	_check(not menu.visible, "character menu closes after creation")
	_check(hud.visible, "hud shows after character creation")
	_check(not player.controls_locked, "player controls unlock after character creation")
	var model: Node = player._avatar.get_node_or_null("Model")
	_check(model != null and model.get_node_or_null("Jaw") != null and model.get_node_or_null("Mouth") != null and model.get_node_or_null("BrowL") != null, "player avatar rebuilds with the human face")
	_check(model != null and model.get_node_or_null("LegL") != null and model.get_node_or_null("ArmL") != null, "player avatar has limbs for animation")
	var before_res := CharacterProfile.resolve(GameState.state.character_profile, 0.0)
	var growth_result: Dictionary = GameState.record_combat_hours(300.0)
	_check(bool(growth_result.get("ok", false)), "game state records combat hours")
	await get_tree().process_frame
	await get_tree().process_frame
	var after_res := CharacterProfile.resolve(GameState.state.character_profile, GameState.state.combat_seconds)
	_check(absf(GameState.state.combat_hours() - 300.0) < 0.01, "combat hours stay on the saved character")
	_check(float(after_res["upper_arm_radius"]) > float(before_res["upper_arm_radius"]), "combat hours grow the selected build")
	_check(is_equal_approx(float(player._parts["resolved"]["upper_arm_radius"]), float(after_res["upper_arm_radius"])), "player avatar follows combat growth")
	_check(is_equal_approx(float(player._parts["resolved"]["head_height"]), float(before_res["head_height"])), "combat growth leaves head height alone")
	_check(is_equal_approx(float(player._parts["resolved"]["leg_length"]), float(before_res["leg_length"])), "combat growth leaves leg length alone")

	menu.open_for_state()
	await get_tree().process_frame
	_check(menu.visible and not menu.tabs.visible and menu.slot_card.visible, "returning character opens the one saved slot")
	_check(menu.primary_button.text == "Enter World" and menu.slot_label.text.contains("saved character"), "saved slot offers Enter World")
	menu.start_edit()
	menu.set_option("hair", "crop")
	menu.cancel_edit()
	_check(str(menu.get_draft_profile()["hair"]) == "bob", "cancel edit restores the saved look")
	menu.start_edit()
	menu.set_option("hair", "crop")
	menu.confirm_primary()
	await get_tree().process_frame
	await get_tree().process_frame
	_check(str(GameState.state.character_profile["hair"]) == "crop" and absf(GameState.state.combat_hours() - 300.0) < 0.01, "saved appearance edit keeps combat hours")
	_check(not menu.visible and hud.visible and not player.controls_locked, "saving appearance enters the world")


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

	# New district models block movement where they stand.
	hit = await _probe_push(player, Vector3(24.5, 0.1, -10.3), Vector2(0, -1))
	_check(hit.z > -12.0 and hit.z < -10.8, "bazaar fountain blocks the player")
	hit = await _probe_push(player, Vector3(24.5, 0.1, -19.0), Vector2(0, -1))
	_check(hit.z > -20.9 and hit.z < -19.7, "bazaar stall blocks the player")
	hit = await _probe_push(player, Vector3(-24.5, 0.1, -10.8), Vector2(0, -1))
	_check(hit.z > -13.1 and hit.z < -11.7, "armillary blocks the player")
	for path in ["LumenBazaar/Fountain", "LumenBazaar/Stalls", "StarfallGrove/Bridge", "StarfallGrove/StarTrees", "StarfallGrove/ObservatoryPlatform"]:
		_check(world.get_node_or_null(path) != null, "new district model exists: " + path)

	# Only the intended play objects are interactable.
	var expected := ["DawnHouseDoor", "DuskHouseDoor", "Gate", "PylonDawn", "PylonDusk", "PylonNoon", "ResidentAri", "ResidentNia", "TailorKiosk"]
	expected.sort()
	var found: Array = []
	for node in get_tree().get_nodes_in_group("interactable"):
		found.append(str(node.name))
	found.sort()
	_check(found == expected, "only the nine play objects are interactable")
	for path in ["Beacon", "ColumnBases", "LanternPosts", "Spire0", "GlassGardens/GlassTree", "LumenBazaar/Fountain", "StarfallGrove/Bridge", "LumenBazaar/Stalls", "StarfallGrove/StarTrees"]:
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


func _node_mesh_stats(root: Node) -> Vector2i:
	var count := 0
	var triangles := 0
	var stack: Array = [root]
	while not stack.is_empty():
		var node: Node = stack.pop_back()
		if node is MeshInstance3D:
			count += 1
			triangles += _mesh_triangles((node as MeshInstance3D).mesh)
		for child in node.get_children():
			stack.append(child)
	return Vector2i(count, triangles)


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
