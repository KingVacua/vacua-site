class_name WorldState
extends RefCounted

## Pure game state for the first 3D slice.
##
## Game currency ("Sparks") is earned only through play. Cash is not part of
## this state, cannot fund an item here, and cannot unlock an area. The rules
## in docs/WORLD.md are enforced by keeping one game wallet with its own
## append-only ledger and by unlocking areas only from play progress.

const SAVE_VERSION := 1
const WALLET_GAME := "game"
const MAX_LEDGER := 200
const MAX_SPARKS := 999999

const AREA_PLAZA := "arrival_plaza"
const AREA_GARDENS := "glass_gardens"
const AREAS := [AREA_PLAZA, AREA_GARDENS]

const PYLONS := ["dawn", "noon", "dusk"]
const RESIDENTS := ["ari", "nia"]

const ITEM_HALO := "gilded_halo"
const ITEMS := {
	"gilded_halo": {
		"name": "Gilded Halo",
		"wallet": WALLET_GAME,
		"price": 20,
		"slot": "accessory",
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
var owned_items: Array = []
var equipped_accessory := ""
var ledger: Array = []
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


func owns_item(item_id: String) -> bool:
	return owned_items.has(item_id)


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
		"owned_items": owned_items.duplicate(),
		"equipped_accessory": equipped_accessory,
		"ledger": ledger.duplicate(true),
	}


static func from_save_dict(data) -> WorldState:
	var state := WorldState.new()
	if not (data is Dictionary):
		return state
	if int(data.get("version", 0)) != SAVE_VERSION:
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

	var saved_items = data.get("owned_items", [])
	if saved_items is Array:
		for item_id in ITEMS:
			if saved_items.has(item_id) and game_wallet_can_fund(str(ITEMS[item_id].get("wallet", ""))):
				state.owned_items.append(item_id)

	var saved_equipped = str(data.get("equipped_accessory", ""))
	if state.owned_items.has(saved_equipped):
		state.equipped_accessory = saved_equipped

	state.sparks = clampi(int(data.get("sparks", 0)), 0, MAX_SPARKS)

	var saved_ledger = data.get("ledger", [])
	if saved_ledger is Array:
		for entry in saved_ledger:
			if state.ledger.size() >= MAX_LEDGER:
				break
			if not (entry is Dictionary):
				continue
			if str(entry.get("wallet", "")) != WALLET_GAME:
				continue
			state.ledger.append({
				"event_id": str(entry.get("event_id", "")),
				"wallet": WALLET_GAME,
				"amount": int(entry.get("amount", 0)),
				"reason": str(entry.get("reason", "")),
			})
	return state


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
