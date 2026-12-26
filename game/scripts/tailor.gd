extends Node3D

## Lumen Tailor kiosk. Sells one cosmetic item for game currency only.
const ITEM_ID := "gilded_halo"

@onready var display_halo: Node3D = get_node_or_null("DisplayHalo")

var _time := 0.0


func _ready() -> void:
	add_to_group("interactable")
	if not GameState.state_changed.is_connected(_sync):
		GameState.state_changed.connect(_sync)
	if not GameState.item_changed.is_connected(_on_item_changed):
		GameState.item_changed.connect(_on_item_changed)
	_sync()


func _process(delta: float) -> void:
	_time += delta
	if display_halo != null:
		display_halo.rotate_y(delta * 0.8)
		display_halo.position.y = 1.95 + sin(_time * 1.4) * 0.045


func can_interact() -> bool:
	return true


func get_prompt() -> String:
	var item: Dictionary = WorldState.ITEMS[ITEM_ID]
	if not GameState.state.owns_item(ITEM_ID):
		return "Lumen Tailor: unlock %s for %d Sparks (game currency)" % [str(item["name"]), int(item["price"])]
	if GameState.state.equipped_accessory == ITEM_ID:
		return "Lumen Tailor: take off %s" % str(item["name"])
	return "Lumen Tailor: wear %s" % str(item["name"])


func interact(_player: Node3D) -> void:
	var item: Dictionary = WorldState.ITEMS[ITEM_ID]
	var item_name := str(item["name"])
	if not GameState.state.owns_item(ITEM_ID):
		var result: Dictionary = GameState.buy_item(ITEM_ID)
		if bool(result.get("ok", false)):
			GameState.notify("%s unlocked with %d Sparks. Press again to wear it." % [item_name, int(item["price"])])
		elif str(result.get("reason", "")) == "not_enough_sparks":
			var missing := maxi(0, int(item["price"]) - GameState.state.sparks)
			GameState.notify("Need %d more Sparks. Sparks are earned by taking part, not bought." % missing)
		return
	var changed: Dictionary = GameState.toggle_accessory(ITEM_ID)
	if bool(changed.get("ok", false)):
		if bool(changed.get("equipped", false)):
			GameState.notify("%s equipped." % item_name)
		else:
			GameState.notify("%s removed." % item_name)


func _on_item_changed(_item_id: String) -> void:
	_sync()


func _sync() -> void:
	if display_halo != null:
		display_halo.visible = not GameState.state.owns_item(ITEM_ID)
