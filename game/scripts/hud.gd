extends CanvasLayer

## Builds the 2D interface in code so it stays responsive on phone screens.
## Text is kept plain and true: the world is a prototype and Sparks are game
## currency earned only by taking part.

const GOLD := Color(0.93, 0.75, 0.42)
const SOFT_GOLD := Color(0.8, 0.63, 0.36)
const TEXT := Color(0.94, 0.93, 0.9)
const DIM_TEXT := Color(0.72, 0.74, 0.8)

var joystick: Control
var area_label: Label
var objective_label: Label
var movement_label: Label
var sparks_label: Label
var currency_label: Label
var fps_label: Label
var quality_label: Label
var prompt_panel: PanelContainer
var prompt_label: Label
var toast_panel: PanelContainer
var toast_label: Label
var interact_button: Button
var help_button: Button
var help_panel: PanelContainer

var _toast_time := 0.0
var _fps_timer := 0.0
var _status_timer := 0.0
var _interact_requested := false
var _help_open := false
var _player: Node = null


func _ready() -> void:
	layer = 10
	_build_ui()
	if not GameState.state_changed.is_connected(_refresh):
		GameState.state_changed.connect(_refresh)
	if not GameState.notice.is_connected(show_toast):
		GameState.notice.connect(show_toast)
	_refresh()


func bind_player(player: Node) -> void:
	_player = player
	if player != null and player.has_signal("prompt_changed"):
		if not player.prompt_changed.is_connected(set_prompt):
			player.prompt_changed.connect(set_prompt)
		if player.has_method("get_current_prompt"):
			set_prompt(str(player.get_current_prompt()))
	update_movement_status()


func update_movement_status() -> void:
	if movement_label == null:
		return
	if _player != null and _player.has_method("get_movement_status_text"):
		movement_label.text = str(_player.get_movement_status_text())
	else:
		movement_label.text = ""


func get_move_vector() -> Vector2:
	if joystick != null and joystick.get("axis") != null:
		return joystick.axis
	return Vector2.ZERO


func consume_interact() -> bool:
	var requested := _interact_requested
	_interact_requested = false
	return requested


func set_prompt(text: String) -> void:
	if prompt_panel == null or prompt_label == null:
		return
	prompt_label.text = text
	prompt_panel.visible = text != ""


func set_area_name(area_name: String) -> void:
	if area_label != null:
		area_label.text = area_name


func set_quality_label(level_name: String) -> void:
	if quality_label != null:
		quality_label.text = "Quality: %s" % level_name


func show_toast(text: String) -> void:
	if toast_panel == null or toast_label == null:
		return
	toast_label.text = text
	toast_panel.visible = true
	toast_panel.modulate.a = 1.0
	_toast_time = 3.2


func toggle_help(open: bool = true) -> void:
	if help_panel == null:
		return
	_help_open = open
	help_panel.visible = _help_open
	if _help_open and Input.mouse_mode == Input.MOUSE_MODE_CAPTURED:
		Input.mouse_mode = Input.MOUSE_MODE_VISIBLE


func _process(delta: float) -> void:
	if _toast_time > 0.0 and toast_panel != null:
		_toast_time -= delta
		if _toast_time <= 0.0:
			toast_panel.visible = false
		elif _toast_time < 0.5:
			toast_panel.modulate.a = clampf(_toast_time / 0.5, 0.0, 1.0)
	_fps_timer += delta
	if _fps_timer >= 0.25:
		_fps_timer = 0.0
		if fps_label != null:
			var fps := roundi(Engine.get_frames_per_second())
			fps_label.text = "FPS: %d" % fps
	_status_timer += delta
	if _status_timer >= 0.15:
		_status_timer = 0.0
		update_movement_status()


func _unhandled_key_input(event: InputEvent) -> void:
	if event is InputEventKey and event.pressed and not event.echo:
		if event.keycode == KEY_H:
			toggle_help(not _help_open)
			get_viewport().set_input_as_handled()
		elif event.keycode == KEY_ESCAPE and _help_open:
			toggle_help(false)
			get_viewport().set_input_as_handled()


func _refresh() -> void:
	if sparks_label != null:
		sparks_label.text = "Sparks: %d" % GameState.state.sparks
	if objective_label != null:
		objective_label.text = _objective_text()
	update_movement_status()


func _objective_text() -> String:
	var state: WorldState = GameState.state
	if not state.is_area_unlocked(WorldState.AREA_GARDENS):
		return "Wake the signal pylons around the plaza. %d / 3 awake." % state.pylons_awake()
	if state.owns_item(WorldState.ITEM_HALO):
		if state.equipped_accessory == WorldState.ITEM_HALO:
			return "You wear the Gilded Halo. Explore the Glass Gardens and meet Nia."
		return "Visit the Lumen Tailor to wear the Gilded Halo."
	var price := int(WorldState.ITEMS[WorldState.ITEM_HALO]["price"])
	if state.sparks < price:
		return "Earn %d more Sparks. Meet Nia in the Glass Gardens." % (price - state.sparks)
	return "Visit the Lumen Tailor in the Glass Gardens and unlock the Gilded Halo."


func _build_ui() -> void:
	var root := Control.new()
	root.name = "HudRoot"
	root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_IGNORE
	add_child(root)

	var brand := Label.new()
	brand.name = "Brand"
	brand.text = "VACUAINTERVAL"
	brand.position = Vector2(24, 18)
	_style_label(brand, 14, GOLD, 4)
	root.add_child(brand)

	area_label = Label.new()
	area_label.name = "AreaLabel"
	area_label.text = "Arrival Plaza"
	area_label.position = Vector2(24, 36)
	_style_label(area_label, 30, TEXT, 7)
	root.add_child(area_label)

	objective_label = Label.new()
	objective_label.name = "ObjectiveLabel"
	objective_label.anchor_left = 0.0
	objective_label.anchor_right = 0.58
	objective_label.anchor_top = 0.0
	objective_label.anchor_bottom = 0.0
	objective_label.offset_left = 24
	objective_label.offset_top = 78
	objective_label.offset_right = 0
	objective_label.offset_bottom = 148
	objective_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_style_label(objective_label, 16, TEXT, 5)
	root.add_child(objective_label)

	movement_label = Label.new()
	movement_label.name = "MovementLabel"
	movement_label.anchor_left = 0.0
	movement_label.anchor_right = 0.58
	movement_label.anchor_top = 0.0
	movement_label.anchor_bottom = 0.0
	movement_label.offset_left = 24
	movement_label.offset_top = 152
	movement_label.offset_right = 0
	movement_label.offset_bottom = 210
	movement_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_style_label(movement_label, 14, SOFT_GOLD, 4)
	root.add_child(movement_label)

	sparks_label = Label.new()
	sparks_label.name = "SparksLabel"
	sparks_label.anchor_left = 1.0
	sparks_label.anchor_right = 1.0
	sparks_label.anchor_top = 0.0
	sparks_label.anchor_bottom = 0.0
	sparks_label.offset_left = -310
	sparks_label.offset_right = -24
	sparks_label.offset_top = 18
	sparks_label.offset_bottom = 48
	sparks_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_style_label(sparks_label, 22, GOLD, 6)
	root.add_child(sparks_label)

	currency_label = Label.new()
	currency_label.name = "CurrencyLabel"
	currency_label.text = "game currency"
	currency_label.anchor_left = 1.0
	currency_label.anchor_right = 1.0
	currency_label.anchor_top = 0.0
	currency_label.anchor_bottom = 0.0
	currency_label.offset_left = -310
	currency_label.offset_right = -24
	currency_label.offset_top = 46
	currency_label.offset_bottom = 66
	currency_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_style_label(currency_label, 12, DIM_TEXT, 4)
	root.add_child(currency_label)

	fps_label = Label.new()
	fps_label.name = "FpsLabel"
	fps_label.text = "FPS: --"
	fps_label.anchor_left = 1.0
	fps_label.anchor_right = 1.0
	fps_label.anchor_top = 0.0
	fps_label.anchor_bottom = 0.0
	fps_label.offset_left = -310
	fps_label.offset_right = -24
	fps_label.offset_top = 68
	fps_label.offset_bottom = 86
	fps_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_style_label(fps_label, 12, DIM_TEXT, 4)
	root.add_child(fps_label)

	quality_label = Label.new()
	quality_label.name = "QualityLabel"
	quality_label.text = "Quality: High"
	quality_label.anchor_left = 1.0
	quality_label.anchor_right = 1.0
	quality_label.anchor_top = 0.0
	quality_label.anchor_bottom = 0.0
	quality_label.offset_left = -310
	quality_label.offset_right = -24
	quality_label.offset_top = 86
	quality_label.offset_bottom = 104
	quality_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_style_label(quality_label, 12, DIM_TEXT, 4)
	root.add_child(quality_label)

	prompt_panel = PanelContainer.new()
	prompt_panel.name = "PromptPanel"
	prompt_panel.anchor_left = 0.16
	prompt_panel.anchor_right = 0.84
	prompt_panel.anchor_top = 1.0
	prompt_panel.anchor_bottom = 1.0
	prompt_panel.offset_top = -204
	prompt_panel.offset_bottom = -142
	prompt_panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	prompt_panel.add_theme_stylebox_override("panel", _panel_style(Color(0.02, 0.03, 0.05, 0.78), GOLD, 1.5, 12, 14))
	root.add_child(prompt_panel)

	prompt_label = Label.new()
	prompt_label.name = "PromptLabel"
	prompt_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	prompt_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	prompt_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_style_label(prompt_label, 17, TEXT, 0)
	prompt_panel.add_child(prompt_label)
	prompt_panel.visible = false

	toast_panel = PanelContainer.new()
	toast_panel.name = "ToastPanel"
	toast_panel.anchor_left = 0.15
	toast_panel.anchor_right = 0.85
	toast_panel.anchor_top = 0.0
	toast_panel.anchor_bottom = 0.0
	toast_panel.offset_top = 118
	toast_panel.offset_bottom = 166
	toast_panel.mouse_filter = Control.MOUSE_FILTER_IGNORE
	toast_panel.add_theme_stylebox_override("panel", _panel_style(Color(0.02, 0.03, 0.05, 0.76), SOFT_GOLD, 1.0, 12, 14))
	root.add_child(toast_panel)

	toast_label = Label.new()
	toast_label.name = "ToastLabel"
	toast_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	toast_label.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	toast_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_style_label(toast_label, 16, TEXT, 0)
	toast_panel.add_child(toast_label)
	toast_panel.visible = false

	joystick = preload("res://scripts/virtual_joystick.gd").new()
	joystick.name = "MoveJoystick"
	joystick.anchor_left = 0.0
	joystick.anchor_right = 0.0
	joystick.anchor_top = 1.0
	joystick.anchor_bottom = 1.0
	joystick.offset_left = 22
	joystick.offset_right = 158
	joystick.offset_top = -158
	joystick.offset_bottom = -22
	root.add_child(joystick)

	interact_button = Button.new()
	interact_button.name = "InteractButton"
	interact_button.text = "Interact"
	interact_button.focus_mode = Control.FOCUS_NONE
	interact_button.anchor_left = 1.0
	interact_button.anchor_right = 1.0
	interact_button.anchor_top = 1.0
	interact_button.anchor_bottom = 1.0
	interact_button.offset_left = -146
	interact_button.offset_right = -24
	interact_button.offset_top = -146
	interact_button.offset_bottom = -24
	_style_button(interact_button)
	interact_button.pressed.connect(_on_interact_pressed)
	root.add_child(interact_button)

	help_button = Button.new()
	help_button.name = "HelpButton"
	help_button.text = "Help"
	help_button.focus_mode = Control.FOCUS_NONE
	help_button.anchor_left = 1.0
	help_button.anchor_right = 1.0
	help_button.anchor_top = 1.0
	help_button.anchor_bottom = 1.0
	help_button.offset_left = -146
	help_button.offset_right = -24
	help_button.offset_top = -200
	help_button.offset_bottom = -158
	_style_button(help_button, 15)
	help_button.pressed.connect(func() -> void: toggle_help(not _help_open))
	root.add_child(help_button)

	help_panel = PanelContainer.new()
	help_panel.name = "HelpPanel"
	help_panel.anchor_left = 0.5
	help_panel.anchor_right = 0.5
	help_panel.anchor_top = 0.5
	help_panel.anchor_bottom = 0.5
	help_panel.offset_left = -340
	help_panel.offset_right = 340
	help_panel.offset_top = -220
	help_panel.offset_bottom = 200
	help_panel.add_theme_stylebox_override("panel", _panel_style(Color(0.03, 0.04, 0.065, 0.96), GOLD, 1.5, 16, 24))
	root.add_child(help_panel)

	var help_box := VBoxContainer.new()
	help_box.name = "HelpBox"
	help_box.add_theme_constant_override("separation", 14)
	help_panel.add_child(help_box)

	var help_title := Label.new()
	help_title.text = "How to play"
	help_title.add_theme_font_size_override("font_size", 26)
	help_title.add_theme_color_override("font_color", GOLD)
	help_box.add_child(help_title)

	var help_text := Label.new()
	help_text.name = "HelpText"
	help_text.text = (
		"Move: WASD or arrow keys, or the left stick.\n" +
		"Run: hold Shift while moving.\n" +
		"Look: move the mouse, drag on screen, or drag the open view.\n" +
		"Interact: E, or the Interact button.\n" +
		"Stamina: moving spends stamina. Body weight and equipped gear raise effort, drain stamina faster and slow you down. Stand still to recover.\n" +
		"Doors: press Interact near a door to open or close it. Doors stay in the same world with no loading screen.\n\n" +
		"Wake the three signal pylons to open the Glass Gardens. Meet residents and explore to earn Sparks. Sparks are game currency earned by taking part. They cannot be bought or turned into cash.\n\n" +
		"This is a first 3D prototype. Online play, accounts and more areas are still being built."
	)
	help_text.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	help_text.size_flags_vertical = Control.SIZE_EXPAND_FILL
	_style_label(help_text, 17, TEXT, 0)
	help_box.add_child(help_text)

	var close_button := Button.new()
	close_button.name = "CloseHelpButton"
	close_button.text = "Close"
	close_button.focus_mode = Control.FOCUS_NONE
	close_button.custom_minimum_size = Vector2(140, 46)
	_style_button(close_button, 17)
	close_button.pressed.connect(func() -> void: toggle_help(false))
	help_box.add_child(close_button)
	help_panel.visible = false


func _on_interact_pressed() -> void:
	_interact_requested = true


func _style_label(label: Label, font_size: int, color: Color, outline: int) -> void:
	label.add_theme_font_size_override("font_size", font_size)
	label.add_theme_color_override("font_color", color)
	if outline > 0:
		label.add_theme_color_override("font_outline_color", Color(0.01, 0.01, 0.02, 0.85))
		label.add_theme_constant_override("outline_size", outline)
	label.mouse_filter = Control.MOUSE_FILTER_IGNORE


func _style_button(button: Button, font_size: int = 19) -> void:
	button.add_theme_font_size_override("font_size", font_size)
	button.add_theme_color_override("font_color", TEXT)
	button.add_theme_color_override("font_hover_color", Color(1.0, 0.94, 0.78))
	button.add_theme_color_override("font_pressed_color", Color(1.0, 0.88, 0.6))
	button.add_theme_color_override("font_focus_color", TEXT)
	button.add_theme_stylebox_override("normal", _panel_style(Color(0.05, 0.07, 0.1, 0.85), SOFT_GOLD, 1.5, 14, 10))
	button.add_theme_stylebox_override("hover", _panel_style(Color(0.1, 0.12, 0.16, 0.92), GOLD, 2.0, 14, 10))
	button.add_theme_stylebox_override("pressed", _panel_style(Color(0.18, 0.14, 0.08, 0.95), GOLD, 2.0, 14, 10))
	button.add_theme_stylebox_override("focus", _panel_style(Color(0, 0, 0, 0), GOLD, 2.0, 14, 10))


func _panel_style(bg: Color, border: Color, border_width: float, radius: int, padding: int) -> StyleBoxFlat:
	var style := StyleBoxFlat.new()
	style.bg_color = bg
	style.border_color = border
	style.set_border_width_all(int(border_width))
	style.set_corner_radius_all(radius)
	style.content_margin_left = padding
	style.content_margin_right = padding
	style.content_margin_top = padding * 0.6
	style.content_margin_bottom = padding * 0.6
	return style
