class_name WorldState
extends RefCounted

## Pure game state for the first 3D slice.
##
## Game currency ("Sparks") is earned only through play. Cash is not part of
## this state, cannot fund an item here, and cannot unlock an area. The rules
## in docs/WORLD.md are enforced by keeping one game wallet with its own
## append-only ledger and by unlocking areas only from play progress.
##
## The save also records the last character session: position, facing, camera
## angle, play time and save sequence. Saved values are checked against the
## play rules so a damaged or edited file cannot grant extra progress.

const SAVE_VERSION := 2
const LEGACY_SAVE_VERSION := 1
const WALLET_GAME := "game"
const MAX_LEDGER := 200
const MAX_SPARKS := 999999
const MAX_PLAY_SECONDS := 31536000.0
const MAX_ITEM_WEIGHT_KG := 200.0
const MAX_COMBAT_SECONDS := 31536000.0
const MAX_SAVE_SEQUENCE := 1000000000
const WORLD_XY_LIMIT := 46.0
const MIN_POSITION_Y := -0.5
const MAX_POSITION_Y := 20.0
const MIN_ELEVATION := 0.12
const MAX_ELEVATION := 0.95

const AREA_PLAZA := "arrival_plaza"
const AREA_GARDENS := "glass_gardens"
const AREAS := [AREA_PLAZA, AREA_GARDENS]

const PYLONS := ["dawn", "noon", "dusk"]
const RESIDENTS := ["ari", "nia"]
const DOOR_GATE := "north_gate"
const DOORS := [DOOR_GATE, "dawn_house", "dusk_house"]

const ITEM_HALO := "gilded_halo"
const ITEMS := {
	"gilded_halo": {
		"name": "Gilded Halo",
		"wallet": WALLET_GAME,
		"price": 20,
		"slot": "accessory",
		"weight_kg": 1.2,
	},
}

const REWARDS := {
	"pylon": 10,
	"resident": 5,
	"area": 25,
}

var sparks := 0
var activated_pylons: Array = []
var met_residents: Array = []
var unlocked_areas: Array = [AREA_PLAZA]
var open_doors: Array = []
var owned_items: Array = []
var equipped_accessory := ""
var ledger: Array = []
var has_character := false
var character_profile: Dictionary = {}
var combat_seconds := 0.0
var character_position := Vector3(0.0, 0.06, 11.5)
var character_yaw := 0.0
var character_elevation := 0.38
var play_seconds := 0.0
var save_sequence := 0
var last_saved_unix := 0
var _claimed_events := {}


static func game_wallet_can_fund(wallet_name: String) -> bool:
	## Only the game wallet can pay for a game item in this client.
	return wallet_name == WALLET_GAME


func pylons_awake() -> int:
	return activated_pylons.size()


func is_pylon_active(pylon_id: String) -> bool:
	return activated_pylons.has(pylon_id)


func is_resident_met(resident_id: String) -> bool:
	return met_residents.has(resident_id)


func is_area_unlocked(area_id: String) -> bool:
	return unlocked_areas.has(area_id)


func is_door_open(door_id: String) -> bool:
	return open_doors.has(door_id)


func set_door_open(door_id: String, open: bool) -> Dictionary:
	## Doors stay in the same world. The gate cannot open before its area.
	if not DOORS.has(door_id):
		return {"ok": false, "reason": "unknown_door", "open": is_door_open(door_id)}
	if open and door_id == DOOR_GATE and not is_area_unlocked(AREA_GARDENS):
		return {"ok": false, "reason": "locked", "open": false}
	if open:
		if not open_doors.has(door_id):
			open_doors.append(door_id)
	else:
		open_doors.erase(door_id)
	return {"ok": true, "reason": "", "open": open}


func create_character(profile) -> Dictionary:
	## One character slot only. A second creation is refused.
	if has_character:
		return {"ok": false, "reason": "slot_full"}
	if not (profile is Dictionary):
		return {"ok": false, "reason": "bad_profile"}
	has_character = true
	character_profile = CharacterProfile.sanitize(profile)
	combat_seconds = 0.0
	return {"ok": true, "reason": ""}


func update_character(profile) -> Dictionary:
	## Changes the look of the one saved character. Progress stays.
	if not has_character:
		return {"ok": false, "reason": "no_character"}
	if not (profile is Dictionary):
		return {"ok": false, "reason": "bad_profile"}
	character_profile = CharacterProfile.sanitize(profile)
	return {"ok": true, "reason": ""}


func record_combat(seconds: float) -> Dictionary:
	## Adds combat time for the saved character. Growth itself is derived and
	## always stops at the CharacterProfile cap, even if more hours are earned.
	if not has_character:
		return {"ok": false, "reason": "no_character", "added": 0.0, "combat_seconds": combat_seconds}
	if not is_finite(seconds) or seconds <= 0.0:
		return {"ok": false, "reason": "bad_amount", "added": 0.0, "combat_seconds": combat_seconds}
	var added := minf(seconds, MAX_COMBAT_SECONDS - combat_seconds)
	if added <= 0.0:
		return {"ok": false, "reason": "cap", "added": 0.0, "combat_seconds": combat_seconds}
	combat_seconds += added
	return {"ok": true, "reason": "", "added": added, "combat_seconds": combat_seconds}


func record_combat_hours(hours: float) -> Dictionary:
	if not is_finite(hours):
		return {"ok": false, "reason": "bad_amount", "added": 0.0, "combat_seconds": combat_seconds}
	return record_combat(hours * 3600.0)


func combat_hours() -> float:
	return combat_seconds / 3600.0


func combat_hours_to_growth_cap() -> float:
	return maxf(0.0, CharacterProfile.COMBAT_HOURS_CAP - combat_hours())


func owns_item(item_id: String) -> bool:
	return owned_items.has(item_id)


static func item_weight_kg(item_id: String) -> float:
	## Gear weight comes from the item listing. Bad values count as zero.
	if not ITEMS.has(item_id):
		return 0.0
	var value = ITEMS[item_id].get("weight_kg", 0.0)
	if typeof(value) != TYPE_INT and typeof(value) != TYPE_FLOAT:
		return 0.0
	var weight := float(value)
	if not is_finite(weight):
		return 0.0
	return clampf(weight, 0.0, MAX_ITEM_WEIGHT_KG)


func equipment_weight_kg() -> float:
	## Only equipped gear adds carry weight to the character.
	var total := 0.0
	if equipped_accessory != "" and owned_items.has(equipped_accessory):
		total += item_weight_kg(equipped_accessory)
	return total


func area_id() -> String:
	if character_position.z < -13.0 and is_area_unlocked(AREA_GARDENS):
		return AREA_GARDENS
	return AREA_PLAZA


func record_character(position: Vector3, yaw_value: float, elevation_value: float) -> bool:
	## Stores the latest play instance. Returns true only when something moved.
	var safe_position := _sanitize_position(position)
	var safe_yaw := wrapf(yaw_value, -PI, PI) if is_finite(yaw_value) else 0.0
	var safe_elevation := clampf(elevation_value, MIN_ELEVATION, MAX_ELEVATION) if is_finite(elevation_value) else 0.38
	var changed := (
		safe_position.distance_to(character_position) > 0.02
		or absf(wrapf(character_yaw - safe_yaw, -PI, PI)) > 0.02
		or absf(character_elevation - safe_elevation) > 0.02
	)
	character_position = safe_position
	character_yaw = safe_yaw
	character_elevation = safe_elevation
	return changed


func activate_pylon(pylon_id: String) -> Dictionary:
	if not PYLONS.has(pylon_id):
		return {"ok": false, "reason": "unknown_pylon", "earned": 0, "unlocked_area": ""}
	if activated_pylons.has(pylon_id):
		return {"ok": false, "reason": "already_active", "earned": 0, "unlocked_area": ""}
	activated_pylons.append(pylon_id)
	var earned := _credit("pylon:" + pylon_id, int(REWARDS["pylon"]), "pylon")
	var result := {
		"ok": true,
		"reason": "",
		"earned": earned,
		"unlocked_area": "",
	}
	if activated_pylons.size() == PYLONS.size() and not unlocked_areas.has(AREA_GARDENS):
		unlocked_areas.append(AREA_GARDENS)
		if not open_doors.has(DOOR_GATE):
			open_doors.append(DOOR_GATE)
		var area_earned := _credit("area:" + AREA_GARDENS, int(REWARDS["area"]), "area_unlock")
		earned += area_earned
		result["earned"] = earned
		result["unlocked_area"] = AREA_GARDENS
	return result


func meet_resident(resident_id: String) -> Dictionary:
	if not RESIDENTS.has(resident_id):
		return {"ok": false, "reason": "unknown_resident", "earned": 0}
	if met_residents.has(resident_id):
		return {"ok": false, "reason": "already_met", "earned": 0}
	met_residents.append(resident_id)
	var earned := _credit("resident:" + resident_id, int(REWARDS["resident"]), "meet_resident")
	return {"ok": true, "reason": "", "earned": earned}


func buy_item(item_id: String) -> Dictionary:
	if not ITEMS.has(item_id):
		return {"ok": false, "reason": "unknown_item", "earned": 0, "item_id": item_id}
	var item: Dictionary = ITEMS[item_id]
	if owned_items.has(item_id):
		return {"ok": false, "reason": "already_owned", "earned": 0, "item_id": item_id}
	if not game_wallet_can_fund(str(item.get("wallet", ""))):
		return {"ok": false, "reason": "wallet_not_allowed", "earned": 0, "item_id": item_id}
	var price := int(item.get("price", 0))
	if price <= 0:
		return {"ok": false, "reason": "bad_price", "earned": 0, "item_id": item_id}
	if sparks < price:
		return {"ok": false, "reason": "not_enough_sparks", "earned": 0, "item_id": item_id}
	if not _spend("buy:" + item_id, price, "item:" + item_id):
		return {"ok": false, "reason": "spend_refused", "earned": 0, "item_id": item_id}
	owned_items.append(item_id)
	return {"ok": true, "reason": "", "earned": -price, "item_id": item_id}


func equip_item(item_id: String) -> Dictionary:
	if not ITEMS.has(item_id):
		return {"ok": false, "reason": "unknown_item"}
	var item: Dictionary = ITEMS[item_id]
	if str(item.get("slot", "")) != "accessory":
		return {"ok": false, "reason": "not_an_accessory"}
	if not owned_items.has(item_id):
		return {"ok": false, "reason": "not_owned"}
	equipped_accessory = item_id
	return {"ok": true, "reason": ""}


func unequip_item() -> Dictionary:
	equipped_accessory = ""
	return {"ok": true, "reason": ""}


func to_save_dict() -> Dictionary:
	return {
		"version": SAVE_VERSION,
		"sparks": sparks,
		"activated_pylons": activated_pylons.duplicate(),
		"met_residents": met_residents.duplicate(),
		"unlocked_areas": unlocked_areas.duplicate(),
		"open_doors": open_doors.duplicate(),
		"owned_items": owned_items.duplicate(),
		"equipped_accessory": equipped_accessory,
		"ledger": ledger.duplicate(true),
		"avatar": {
			"exists": has_character,
			"profile": character_profile.duplicate(true),
			"combat_seconds": combat_seconds,
		},
		"character": {
			"position": [character_position.x, character_position.y, character_position.z],
			"yaw": character_yaw,
			"elevation": character_elevation,
			"area": area_id(),
		},
		"session": {
			"play_seconds": play_seconds,
			"save_sequence": save_sequence,
			"last_saved_unix": last_saved_unix,
		},
	}


static func from_save_dict(data) -> WorldState:
	var state := WorldState.new()
	if not (data is Dictionary):
		return state
	var version := int(data.get("version", 0))
	if version != SAVE_VERSION and version != LEGACY_SAVE_VERSION:
		return state

	var saved_pylons = data.get("activated_pylons", [])
	if saved_pylons is Array:
		for pylon_id in PYLONS:
			if saved_pylons.has(pylon_id):
				state.activated_pylons.append(pylon_id)
		for pylon_id in state.activated_pylons:
			state._claimed_events["pylon:" + pylon_id] = true

	var saved_residents = data.get("met_residents", [])
	if saved_residents is Array:
		for resident_id in RESIDENTS:
			if saved_residents.has(resident_id):
				state.met_residents.append(resident_id)
		for resident_id in state.met_residents:
			state._claimed_events["resident:" + resident_id] = true

	state.unlocked_areas = [AREA_PLAZA]
	if state.activated_pylons.size() == PYLONS.size():
		state.unlocked_areas.append(AREA_GARDENS)
		state._claimed_events["area:" + AREA_GARDENS] = true

	# Doors keep only known ids. The gate needs its unlocked area. Older saves
	# without door data open the gate when the gardens are already unlocked.
	state.open_doors = []
	var saved_doors = data.get("open_doors", null)
	if saved_doors is Array:
		for door_id in DOORS:
			if saved_doors.has(door_id):
				state.open_doors.append(door_id)
	elif state.is_area_unlocked(AREA_GARDENS):
		state.open_doors.append(DOOR_GATE)
	if not state.is_area_unlocked(AREA_GARDENS):
		state.open_doors.erase(DOOR_GATE)

	# Items are kept only when the earned Sparks can pay for them in order.
	var available_sparks := state._earned_total()
	var saved_items = data.get("owned_items", [])
	if saved_items is Array:
		for item_id in ITEMS:
			if not saved_items.has(item_id):
				continue
			if not game_wallet_can_fund(str(ITEMS[item_id].get("wallet", ""))):
				continue
			var price := int(ITEMS[item_id].get("price", 0))
			if price <= 0 or available_sparks < price:
				continue
			state.owned_items.append(item_id)
			available_sparks -= price

	var saved_equipped := str(data.get("equipped_accessory", ""))
	if state.owned_items.has(saved_equipped):
		state.equipped_accessory = saved_equipped

	# Saved Sparks cannot exceed what the kept progress could earn and keep.
	state.sparks = clampi(int(data.get("sparks", 0)), 0, mini(MAX_SPARKS, maxi(0, available_sparks)))

	var saved_ledger = data.get("ledger", [])
	var sanitized_ledger: Array = []
	var ledger_sum := 0
	var seen_events := {}
	if saved_ledger is Array:
		for entry in saved_ledger:
			if sanitized_ledger.size() >= MAX_LEDGER:
				break
			if not (entry is Dictionary):
				continue
			if str(entry.get("wallet", "")) != WALLET_GAME:
				continue
			var event_id := str(entry.get("event_id", ""))
			var amount := int(entry.get("amount", 0))
			var reason := str(entry.get("reason", ""))
			if seen_events.has(event_id):
				continue
			if not _valid_ledger_entry(state, event_id, amount, reason):
				continue
			seen_events[event_id] = true
			sanitized_ledger.append({
				"event_id": event_id,
				"wallet": WALLET_GAME,
				"amount": amount,
				"reason": reason,
			})
			ledger_sum += amount
	if ledger_sum == state.sparks:
		state.ledger = sanitized_ledger

	# One character slot. A save without avatar data is from the older single
	# fixed avatar and keeps that character with the default look.
	var saved_avatar = data.get("avatar", null)
	if saved_avatar is Dictionary:
		var exists_value = saved_avatar.get("exists", false)
		if typeof(exists_value) == TYPE_BOOL and bool(exists_value):
			state.has_character = true
			state.character_profile = CharacterProfile.sanitize(saved_avatar.get("profile", {}))
			state.combat_seconds = clampf(_safe_number(saved_avatar.get("combat_seconds", 0.0), 0.0), 0.0, MAX_COMBAT_SECONDS)
		else:
			state.has_character = false
			state.character_profile = {}
			state.combat_seconds = 0.0
	else:
		state.has_character = true
		state.character_profile = CharacterProfile.default_profile()
		state.combat_seconds = 0.0

	var saved_character = data.get("character", {})
	if saved_character is Dictionary:
		var saved_position = saved_character.get("position", [])
		if saved_position is Array and saved_position.size() == 3:
			var px := _safe_number(saved_position[0], 0.0)
			var py := _safe_number(saved_position[1], 0.06)
			var pz := _safe_number(saved_position[2], 11.5)
			state.character_position = state._sanitize_position(Vector3(px, py, pz))
		var saved_yaw := _safe_number(saved_character.get("yaw", 0.0), 0.0)
		state.character_yaw = wrapf(saved_yaw, -PI, PI)
		var saved_elevation := _safe_number(saved_character.get("elevation", 0.38), 0.38)
		state.character_elevation = clampf(saved_elevation, MIN_ELEVATION, MAX_ELEVATION)

	var saved_session = data.get("session", {})
	if saved_session is Dictionary:
		state.play_seconds = clampf(_safe_number(saved_session.get("play_seconds", 0.0), 0.0), 0.0, MAX_PLAY_SECONDS)
		state.save_sequence = clampi(int(_safe_number(saved_session.get("save_sequence", 0.0), 0.0)), 0, MAX_SAVE_SEQUENCE)
		state.last_saved_unix = clampi(int(_safe_number(saved_session.get("last_saved_unix", 0.0), 0.0)), 0, 4102444800)
	return state


func _sanitize_position(position: Vector3) -> Vector3:
	if not (is_finite(position.x) and is_finite(position.y) and is_finite(position.z)):
		return Vector3(0.0, 0.06, 11.5)
	if absf(position.x) > WORLD_XY_LIMIT or absf(position.z) > WORLD_XY_LIMIT:
		return Vector3(0.0, 0.06, 11.5)
	if position.y < MIN_POSITION_Y or position.y > MAX_POSITION_Y:
		return Vector3(0.0, 0.06, 11.5)
	if position.z < -13.0 and not is_area_unlocked(AREA_GARDENS):
		return Vector3(0.0, 0.06, 11.5)
	return position


func _earned_total() -> int:
	var earned := 0
	for pylon_id in PYLONS:
		if activated_pylons.has(pylon_id):
			earned += int(REWARDS["pylon"])
	if activated_pylons.size() == PYLONS.size():
		earned += int(REWARDS["area"])
	for resident_id in RESIDENTS:
		if met_residents.has(resident_id):
			earned += int(REWARDS["resident"])
	return earned


static func _safe_number(value, fallback: float) -> float:
	if typeof(value) == TYPE_INT or typeof(value) == TYPE_FLOAT:
		var number := float(value)
		if is_finite(number):
			return number
	return fallback


static func _valid_ledger_entry(state: WorldState, event_id: String, amount: int, reason: String) -> bool:
	if event_id.begins_with("pylon:"):
		var pylon_id := event_id.substr(6)
		return state.activated_pylons.has(pylon_id) and amount == int(REWARDS["pylon"]) and reason == "pylon"
	if event_id.begins_with("area:"):
		return (
			event_id == "area:" + AREA_GARDENS
			and state.unlocked_areas.has(AREA_GARDENS)
			and amount == int(REWARDS["area"])
			and reason == "area_unlock"
		)
	if event_id.begins_with("resident:"):
		var resident_id := event_id.substr(9)
		return state.met_residents.has(resident_id) and amount == int(REWARDS["resident"]) and reason == "meet_resident"
	if event_id.begins_with("buy:"):
		var item_id := event_id.substr(4)
		if not ITEMS.has(item_id) or not state.owned_items.has(item_id):
			return false
		return amount == -int(ITEMS[item_id].get("price", 0)) and reason == "item:" + item_id
	return false


func _credit(event_id: String, amount: int, reason: String) -> int:
	if amount <= 0 or _claimed_events.has(event_id):
		return 0
	_claimed_events[event_id] = true
	var added := mini(amount, MAX_SPARKS - sparks)
	if added <= 0:
		return 0
	sparks += added
	_append_ledger(event_id, added, reason)
	return added


func _spend(event_id: String, amount: int, reason: String) -> bool:
	if amount <= 0 or _claimed_events.has(event_id) or sparks < amount:
		return false
	_claimed_events[event_id] = true
	sparks -= amount
	_append_ledger(event_id, -amount, reason)
	return true


func _append_ledger(event_id: String, amount: int, reason: String) -> void:
	ledger.append({
		"event_id": event_id,
		"wallet": WALLET_GAME,
		"amount": amount,
		"reason": reason,
	})
	while ledger.size() > MAX_LEDGER:
		ledger.pop_front()
