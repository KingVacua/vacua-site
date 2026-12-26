extends Node

## Autoload that owns the single 3D prototype game state and its local save.
## It holds the game wallet only. Cash never enters this node.
##
## Saves are automatic: progress changes save at once, the last character
## position saves every few seconds, and focus loss, pause, tab hide and close
## save immediately. Each save is checksummed and written through a temp file,
## with the previous good save kept as a backup. Loading picks the newest
## intact save and repairs a damaged main file from it.

signal state_changed
signal area_unlocked(area_id: String)
signal item_changed(item_id: String)
signal notice(text: String)

const SAVE_FORMAT := 2
const AUTOSAVE_INTERVAL := 3.0
const HEARTBEAT_INTERVAL := 12.0
const SAVE_BACKUP_SUFFIX := ".bak"
const SAVE_TEMP_SUFFIX := ".tmp"

var state: WorldState = WorldState.new()
var persistence_enabled := true
var autosave_enabled := true
var save_path := "user://save.json"

var _dirty := false
var _autosave_elapsed := 0.0
var _heartbeat_elapsed := 0.0
var _last_loaded_from := "none"
var _started := false
var _web_bound := false
var _web_callbacks: Array = []


func _ready() -> void:
	process_mode = Node.PROCESS_MODE_ALWAYS
	if persistence_enabled:
		load_state()
	_started = true
	_bind_web_lifecycle()


func _process(delta: float) -> void:
	autosave_tick(delta)


func _notification(what: int) -> void:
	if not _started or not persistence_enabled or state == null:
		return
	if what in [
		NOTIFICATION_WM_CLOSE_REQUEST,
		NOTIFICATION_WM_WINDOW_FOCUS_OUT,
		NOTIFICATION_WM_GO_BACK_REQUEST,
		NOTIFICATION_APPLICATION_PAUSED,
		NOTIFICATION_APPLICATION_FOCUS_OUT,
	]:
		save_state()


func reset_for_tests(path: String = "", persist: bool = false) -> void:
	## Tests use this to start clean without touching a real save.
	persistence_enabled = persist
	if path != "":
		save_path = path
	state = WorldState.new()
	_dirty = false
	_autosave_elapsed = 0.0
	_heartbeat_elapsed = 0.0
	_last_loaded_from = "none"
	state_changed.emit()


func get_last_load_source() -> String:
	## One of primary, backup, temp, legacy, new or none.
	return _last_loaded_from


func autosave_tick(delta: float) -> bool:
	## Called each frame and directly by tests. Writes only when due.
	if not persistence_enabled or not autosave_enabled or state == null:
		return false
	var step := maxf(0.0, delta)
	state.play_seconds = clampf(state.play_seconds + step, 0.0, WorldState.MAX_PLAY_SECONDS)
	_autosave_elapsed += step
	_heartbeat_elapsed += step
	if _autosave_elapsed >= AUTOSAVE_INTERVAL and (_dirty or _heartbeat_elapsed >= HEARTBEAT_INTERVAL):
		return save_state()
	return false


func record_character_state(position: Vector3, yaw_value: float, elevation_value: float) -> bool:
	if state == null:
		return false
	var changed := state.record_character(position, yaw_value, elevation_value)
	if changed:
		_dirty = true
	return changed


func load_state() -> bool:
	_last_loaded_from = "new"
	var candidates := [
		{"path": save_path, "source": "primary", "allow_legacy": true},
		{"path": save_path + SAVE_BACKUP_SUFFIX, "source": "backup", "allow_legacy": false},
		{"path": save_path + SAVE_TEMP_SUFFIX, "source": "temp", "allow_legacy": false},
	]
	var best_payload: Dictionary = {}
	var best_text := ""
	var best_source := ""
	var best_sequence := -1
	for candidate in candidates:
		var text := _read_text_file(str(candidate["path"]))
		if text == "":
			continue
		var payload := _decode_envelope(text)
		var source := str(candidate["source"])
		if payload.is_empty() and bool(candidate["allow_legacy"]):
			payload = _decode_legacy(text)
			if not payload.is_empty():
				source = "legacy"
		if payload.is_empty():
			continue
		var sequence := _payload_sequence(payload)
		if sequence > best_sequence:
			best_payload = payload
			best_text = text
			best_source = source
			best_sequence = sequence
	if best_payload.is_empty():
		state = WorldState.new()
		_reset_timers()
		state_changed.emit()
		return false
	state = WorldState.from_save_dict(best_payload)
	_last_loaded_from = best_source
	_reset_timers()
	if best_source != "primary":
		_write_durable(save_path, best_text, false)
	state_changed.emit()
	return true


func save_state() -> bool:
	if not persistence_enabled or state == null:
		return false
	_capture_scene_character()
	var previous_sequence := state.save_sequence
	state.save_sequence = mini(WorldState.MAX_SAVE_SEQUENCE, previous_sequence + 1)
	state.last_saved_unix = int(Time.get_unix_time_from_system())
	var payload_text := JSON.stringify(state.to_save_dict())
	var envelope_text := _make_envelope(payload_text)
	if not _write_durable(save_path, envelope_text, true):
		state.save_sequence = previous_sequence
		_dirty = true
		return false
	_dirty = false
	_autosave_elapsed = 0.0
	_heartbeat_elapsed = 0.0
	return true


func _reset_timers() -> void:
	_dirty = false
	_autosave_elapsed = 0.0
	_heartbeat_elapsed = 0.0


func _capture_scene_character() -> void:
	if not is_inside_tree():
		return
	var tree := get_tree()
	if tree == null:
		return
	var player := tree.get_first_node_in_group("player")
	if player == null or not player.has_method("get_session_snapshot"):
		return
	var snapshot = player.get_session_snapshot()
	if snapshot is Dictionary and snapshot.has("position"):
		state.record_character(
			snapshot["position"],
			float(snapshot.get("yaw", 0.0)),
			float(snapshot.get("elevation", 0.38))
		)


func _make_envelope(payload_text: String) -> String:
	return JSON.stringify({
		"format": SAVE_FORMAT,
		"checksum": _sha256(payload_text),
		"payload": payload_text,
	})


func _decode_envelope(text: String) -> Dictionary:
	var parsed = _parse_json(text)
	if not (parsed is Dictionary):
		return {}
	if int(parsed.get("format", 0)) != SAVE_FORMAT:
		return {}
	var payload_text = parsed.get("payload", "")
	if not (payload_text is String) or str(payload_text) == "":
		return {}
	if _sha256(str(payload_text)) != str(parsed.get("checksum", "")):
		return {}
	var payload = _parse_json(str(payload_text))
	if not (payload is Dictionary):
		return {}
	return payload


func _decode_legacy(text: String) -> Dictionary:
	var parsed = _parse_json(text)
	if not (parsed is Dictionary):
		return {}
	var version := int(parsed.get("version", 0))
	if version != WorldState.LEGACY_SAVE_VERSION and version != WorldState.SAVE_VERSION:
		return {}
	return parsed


func _parse_json(text: String):
	if text == "":
		return null
	var parser := JSON.new()
	if parser.parse(text) != OK:
		return null
	return parser.data


func _payload_sequence(payload: Dictionary) -> int:
	var session = payload.get("session", {})
	if not (session is Dictionary):
		return 0
	return clampi(int(session.get("save_sequence", 0)), 0, WorldState.MAX_SAVE_SEQUENCE)


func _is_known_save_text(text: String) -> bool:
	return not _decode_envelope(text).is_empty() or not _decode_legacy(text).is_empty()


func _write_durable(target_path: String, text: String, keep_backup: bool) -> bool:
	var temp_path := target_path + SAVE_TEMP_SUFFIX
	if not _write_text_exact(temp_path, text):
		return false
	if _read_text_file(temp_path) != text:
		_remove_file(temp_path)
		return false
	if keep_backup:
		var current := _read_text_file(target_path)
		if current != "" and _is_known_save_text(current):
			_write_durable(target_path + SAVE_BACKUP_SUFFIX, current, false)
	var renamed := DirAccess.rename_absolute(_absolute_path(temp_path), _absolute_path(target_path))
	if renamed != OK:
		if not _write_text_exact(target_path, text):
			_remove_file(temp_path)
			return false
		_remove_file(temp_path)
	return _read_text_file(target_path) == text


func _write_text_exact(path: String, text: String) -> bool:
	var file := FileAccess.open(path, FileAccess.WRITE)
	if file == null:
		return false
	file.store_string(text)
	file.flush()
	file.close()
	return true


func _read_text_file(path: String) -> String:
	if path == "" or not FileAccess.file_exists(path):
		return ""
	var file := FileAccess.open(path, FileAccess.READ)
	if file == null:
		return ""
	var text := file.get_as_text()
	file.close()
	return text


func _remove_file(path: String) -> void:
	if FileAccess.file_exists(path):
		DirAccess.remove_absolute(_absolute_path(path))


func _absolute_path(path: String) -> String:
	if path.begins_with("user://") or path.begins_with("res://"):
		return ProjectSettings.globalize_path(path)
	if path.is_absolute_path():
		return path
	return ProjectSettings.globalize_path("user://" + path)


func _sha256(text: String) -> String:
	var context := HashingContext.new()
	context.start(HashingContext.HASH_SHA256)
	context.update(text.to_utf8_buffer())
	return context.finish().hex_encode()


func _bind_web_lifecycle() -> void:
	if _web_bound or not OS.has_feature("web"):
		return
	if not Engine.has_singleton("JavaScriptBridge"):
		return
	var bridge = Engine.get_singleton("JavaScriptBridge")
	if bridge == null:
		return
	_web_bound = true
	var window = bridge.get_interface("window")
	if window != null:
		var pagehide: Variant = bridge.create_callback(_on_web_pagehide)
		_web_callbacks.append(pagehide)
		window.addEventListener("pagehide", pagehide)
	var document = bridge.get_interface("document")
	if document != null:
		var visibility: Variant = bridge.create_callback(_on_web_visibility)
		_web_callbacks.append(visibility)
		document.addEventListener("visibilitychange", visibility)


func _on_web_pagehide(_args: Array = []) -> void:
	if _started and persistence_enabled and state != null:
		save_state()


func _on_web_visibility(_args: Array = []) -> void:
	if _started and persistence_enabled and state != null:
		save_state()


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


func set_door_open(door_id: String, open: bool) -> Dictionary:
	var result: Dictionary = state.set_door_open(door_id, open)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
	return result


func create_character(profile: Dictionary) -> Dictionary:
	var result: Dictionary = state.create_character(profile)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
	return result


func update_character(profile: Dictionary) -> Dictionary:
	var result: Dictionary = state.update_character(profile)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
	return result


func record_combat_seconds(seconds: float) -> Dictionary:
	var result: Dictionary = state.record_combat(seconds)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
	return result


func record_combat_hours(hours: float) -> Dictionary:
	var result: Dictionary = state.record_combat_hours(hours)
	if bool(result.get("ok", false)):
		save_state()
		state_changed.emit()
	return result


func notify(text: String) -> void:
	notice.emit(text)
