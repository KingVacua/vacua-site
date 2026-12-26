extends Node

## Autoload that owns the single 3D prototype game state and its local save.
## It holds the game wallet only. Cash never enters this node.

signal state_changed
signal area_unlocked(area_id: String)
signal item_changed(item_id: String)
signal notice(text: String)

var state: WorldState = WorldState.new()
var persistence_enabled := true
var save_path := "user://save.json"


func _ready() -> void:
	if persistence_enabled:
		load_state()


func reset_for_tests(path: String = "", persist: bool = false) -> void:
	## Tests use this to start clean without touching a real save.
	persistence_enabled = persist
	if path != "":
		save_path = path
	state = WorldState.new()
	state_changed.emit()


func load_state() -> void:
	if not FileAccess.file_exists(save_path):
		state = WorldState.new()
		state_changed.emit()
		return
	var file := FileAccess.open(save_path, FileAccess.READ)
	if file == null:
		state = WorldState.new()
		state_changed.emit()
		return
	var text := file.get_as_text()
	file.close()
	var parsed = JSON.parse_string(text)
	if parsed is Dictionary:
		state = WorldState.from_save_dict(parsed)
	else:
		state = WorldState.new()
	state_changed.emit()


func save_state() -> void:
	if not persistence_enabled:
		return
	var file := FileAccess.open(save_path, FileAccess.WRITE)
	if file == null:
		return
	file.store_string(JSON.stringify(state.to_save_dict()))
	file.close()


func activate_pylon(pylon_id: String) -> Dictionary:
	var result: Dictionary = state.activate_pylon(pylon_id)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
		var unlocked := str(result.get("unlocked_area", ""))
		if unlocked != "":
			area_unlocked.emit(unlocked)
	return result


func meet_resident(resident_id: String) -> Dictionary:
	var result: Dictionary = state.meet_resident(resident_id)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
	return result


func buy_item(item_id: String) -> Dictionary:
	var result: Dictionary = state.buy_item(item_id)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
		item_changed.emit(item_id)
	return result


func toggle_accessory(item_id: String) -> Dictionary:
	if not state.owns_item(item_id):
		return {"ok": false, "reason": "not_owned", "equipped": false}
	if state.equipped_accessory == item_id:
		state.unequip_item()
		save_state()
		state_changed.emit()
		item_changed.emit(item_id)
		return {"ok": true, "reason": "", "equipped": false}
	var equipped := state.equip_item(item_id)
	if bool(equipped.get("ok", false)):
		save_state()
		state_changed.emit()
		item_changed.emit(item_id)
	return {"ok": bool(equipped.get("ok", false)), "reason": str(equipped.get("reason", "")), "equipped": bool(equipped.get("ok", false))}


func notify(text: String) -> void:
	notice.emit(text)
