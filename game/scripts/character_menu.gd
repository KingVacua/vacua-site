extends CanvasLayer

## Character selection and creation screen.
## It opens at game start until a real login screen exists; when login is
## added, call open_for_state() after login succeeds. One character slot only.
## The 3D preview lives in its own small viewport so the gameplay camera stays
## untouched and the world stays in the same scene.

signal create_requested(profile: Dictionary)
signal update_requested(profile: Dictionary)
signal enter_requested

const GOLD := Color(0.93, 0.75, 0.42)
const SOFT_GOLD := Color(0.8, 0.63, 0.36)
const TEXT := Color(0.94, 0.93, 0.9)
const DIM_TEXT := Color(0.72, 0.74, 0.8)
const ERROR_TEXT := Color(0.96, 0.5, 0.42)
const FIELD_CATEGORIES := {
	"Head": ["eyes", "eye_color", "brows", "mouth", "cheeks", "jaw", "head_width", "head_height"],
	"Torso": ["sex", "build"],
	"Limbs": ["leg_length", "leg_shape", "arm_width", "arm_shape"],
	"Style": ["skin", "hair", "hair_color"],
}
const FIELD_LABELS := {
	"eyes": "Eyes",
	"eye_color": "Eye color",
	"brows": "Brows",
	"mouth": "Mouth",
	"cheeks": "Cheeks",
	"jaw": "Jaw line",
	"head_width": "Head width",
	"head_height": "Head height",
	"sex": "Body",
	"build": "Torso shape",
	"leg_length": "Leg length",
	"leg_shape": "Leg shape",
	"arm_width": "Arm width",
	"arm_shape": "Arm shape",
	"skin": "Skin tone",
	"hair": "Hair style",
	"hair_color": "Hair color",
}

var title_label: Label
var subtitle_label: Label
var slot_label: Label
var slot_details: Label
var error_label: Label
var preset_row: HBoxContainer
var preset_option: OptionButton
var tabs: TabContainer
var slot_card: PanelContainer
var growth_note: Label
var primary_button: Button
var secondary_button: Button
var random_button: Button
var option_buttons: Dictionary = {}
var preview_container: SubViewportContainer
var preview_viewport: SubViewport
var preview_root: Node3D
var preview_camera: Camera3D
var preview_parts: Dictionary = {}

var _draft: Dictionary = {}
var _saved_profile: Dictionary = {}
var _saved_combat_seconds := 0.0
var _has_character := false
var _editing := true
var _option_keys: Dictionary = {}
var _preset_ids: Array = []
var _preview_time := 0.0


func _ready() -> void:
	layer = 20
	_build_ui()
	visible = false


func _process(delta: float) -> void:
	if visible and preview_root != null:
		_preview_time += delta
		preview_root.rotation.y = sin(_preview_time * 0.65) * 0.24


func bind_player(_player: Node) -> void:
	## Kept for parity with HUD binding. The preview is self-contained.
	pass


func open_for_state() -> void:
	if GameState.state != null and GameState.state.has_character:
		open_slot(GameState.state.character_profile, GameState.state.combat_seconds)
	else:
		open_create()


func open_create() -> void:
	_has_character = false
	_editing = true
	_saved_profile = {}
	_saved_combat_seconds = 0.0
	_draft = CharacterProfile.preset_profile("plaza_local")
	error_label.text = ""
	visible = true
	_sync_controls()
	_refresh_ui()
	_refresh_preview()


func open_slot(profile: Dictionary, combat_seconds: float = 0.0) -> void:
	_has_character = true
	_editing = false
	_saved_profile = CharacterProfile.sanitize(profile)
	_saved_combat_seconds = maxf(0.0, combat_seconds)
	_draft = _saved_profile.duplicate(true)
	error_label.text = ""
	visible = true
	_sync_controls()
	_refresh_ui()
	_refresh_preview()


func close_menu() -> void:
	visible = false
	error_label.text = ""


func is_open() -> bool:
	return visible


func get_draft_profile() -> Dictionary:
	return CharacterProfile.sanitize(_draft)


func select_preset(preset_id: String) -> void:
	if preset_id == "":
		return
	_draft = CharacterProfile.preset_profile(preset_id)
	error_label.text = ""
	_sync_controls()
	_refresh_preview()


func set_option(field: String, value: String) -> void:
	if not CharacterProfile.OPTIONS.has(field) or not CharacterProfile.OPTIONS[field].has(value):
		return
	_draft[field] = value
	_draft = CharacterProfile.sanitize(_draft)
	error_label.text = ""
	_sync_controls()
	_refresh_preview()


func start_edit() -> void:
	if not _has_character or not visible:
		return
	_editing = true
	_draft = _saved_profile.duplicate(true)
	error_label.text = ""
	_sync_controls()
	_refresh_ui()
	_refresh_preview()


func cancel_edit() -> void:
	if not _has_character:
		return
	open_slot(_saved_profile, _saved_combat_seconds)


func confirm_primary() -> void:
	if not visible:
		return
	if not _editing:
		enter_requested.emit()
		return
	var clean := CharacterProfile.sanitize(_draft)
	if _has_character:
		update_requested.emit(clean)
	else:
		create_requested.emit(clean)


func show_error(message: String) -> void:
	error_label.text = message


func _on_secondary_pressed() -> void:
	if not _has_character:
		return
	if _editing:
		cancel_edit()
	else:
		start_edit()


func _on_random_pressed() -> void:
	_draft = CharacterProfile.random_profile()
	error_label.text = ""
	_sync_controls()
	_refresh_preview()


func _combat_seconds() -> float:
	return _saved_combat_seconds if _has_character else 0.0


func _refresh_ui() -> void:
	if not _editing:
		title_label.text = "Character Selection"
		subtitle_label.text = "One character slot. Select your saved character to enter the world."
		slot_label.text = "Slot 1 of 1: saved character"
		slot_card.visible = true
		preset_row.visible = false
		tabs.visible = false
		growth_note.visible = false
		random_button.visible = false
		primary_button.text = "Enter World"
		secondary_button.text = "Change Appearance"
		secondary_button.visible = true
		slot_details.text = (
			"Slot 1 of 1 is in use.\n\n" +
			CharacterProfile.summary(_saved_profile, _saved_combat_seconds) + "\n" +
			CharacterProfile.growth_summary(_saved_profile, _saved_combat_seconds) + "\n\n" +
			"One character only. Combat hours never change the face, height or limb length."
		)
	elif _has_character:
		title_label.text = "Edit Character"
		subtitle_label.text = "Change the look of your one character. Progress and combat hours stay."
		slot_label.text = "Slot 1 of 1: editing"
		slot_card.visible = false
		preset_row.visible = true
		tabs.visible = true
		growth_note.visible = true
		random_button.visible = true
		primary_button.text = "Save and Enter"
		secondary_button.text = "Cancel"
		secondary_button.visible = true
	else:
		title_label.text = "Create Character"
		subtitle_label.text = "Build your character. You can make one character for this save."
		slot_label.text = "Slot 1 of 1: new character"
		slot_card.visible = false
		preset_row.visible = true
		tabs.visible = true
		growth_note.visible = true
		random_button.visible = true
		primary_button.text = "Create and Enter"
		secondary_button.visible = false


func _sync_controls() -> void:
	var preset_id := CharacterProfile.preset_id_for(_draft)
	var preset_index := _preset_ids.find(preset_id)
	if preset_index < 0:
		preset_index = _preset_ids.size() - 1
	preset_option.select(preset_index)
	for field in option_buttons.keys():
		var button := option_buttons[field] as OptionButton
		var keys: Array = _option_keys[field]
		var index := keys.find(str(_draft.get(field, "")))
		if index >= 0:
			button.select(index)


func _refresh_preview() -> void:
	if preview_root == null:
		return
	var old_model := preview_root.get_node_or_null("Model")
	if old_model != null:
		preview_root.remove_child(old_model)
		old_model.queue_free()
	preview_parts = AvatarFactory.build(
		preview_root,
		AvatarFactory.player_palette(),
		CharacterProfile.sanitize(_draft),
		_combat_seconds()
	)
	var res := CharacterProfile.resolve(_draft, _combat_seconds())
	var center_y := float(res["height"]) * 0.52
	var height := float(res["height"])
	preview_camera.position = Vector3(0.52, center_y + height * 0.04, -height * 1.92)
	preview_camera.look_at(Vector3(0, center_y, 0), Vector3.UP)
	preview_root.rotation.y = 0.0


func _on_preset_selected(index: int) -> void:
	if index < 0 or index >= _preset_ids.size():
		return
	var preset_id := str(_preset_ids[index])
	if preset_id == "":
		return
	select_preset(preset_id)


func _on_option_selected(index: int, field: String) -> void:
	var keys: Array = _option_keys[field]
	if index < 0 or index >= keys.size():
		return
	set_option(field, str(keys[index]))


func _build_ui() -> void:
	var root := Control.new()
	root.name = "CharacterMenuRoot"
	root.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	root.mouse_filter = Control.MOUSE_FILTER_STOP
	add_child(root)

	var shade := ColorRect.new()
	shade.name = "Shade"
	shade.color = Color(0.01, 0.015, 0.03, 0.72)
	shade.set_anchors_and_offsets_preset(Control.PRESET_FULL_RECT)
	shade.mouse_filter = Control.MOUSE_FILTER_STOP
	root.add_child(shade)

	var panel := PanelContainer.new()
	panel.name = "Panel"
	panel.anchor_left = 0.05
	panel.anchor_right = 0.95
	panel.anchor_top = 0.03
	panel.anchor_bottom = 0.97
	panel.offset_left = 0
	panel.offset_right = 0
	panel.offset_top = 0
	panel.offset_bottom = 0
	panel.add_theme_stylebox_override("panel", _panel_style(Color(0.03, 0.045, 0.075, 0.97), GOLD, 1.5, 16, 24))
	root.add_child(panel)

	var margin := MarginContainer.new()
	margin.name = "Margin"
	margin.add_theme_constant_override("margin_left", 18)
	margin.add_theme_constant_override("margin_right", 18)
	margin.add_theme_constant_override("margin_top", 14)
	margin.add_theme_constant_override("margin_bottom", 14)
	panel.add_child(margin)

	var layout := VBoxContainer.new()
	layout.name = "Layout"
	layout.add_theme_constant_override("separation", 10)
	margin.add_child(layout)

	var header := HBoxContainer.new()
	header.name = "Header"
	header.add_theme_constant_override("separation", 12)
	layout.add_child(header)

	var title_box := VBoxContainer.new()
	title_box.name = "TitleBox"
	title_box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	title_box.add_theme_constant_override("separation", 2)
	header.add_child(title_box)

	title_label = Label.new()
	title_label.name = "TitleLabel"
	title_label.text = "Character Selection"
	_style_label(title_label, 28, GOLD, 6)
	title_box.add_child(title_label)

	subtitle_label = Label.new()
	subtitle_label.name = "SubtitleLabel"
	subtitle_label.text = "One character slot. Select your saved character to enter the world."
	subtitle_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_style_label(subtitle_label, 14, DIM_TEXT, 0)
	title_box.add_child(subtitle_label)

	slot_label = Label.new()
	slot_label.name = "SlotLabel"
	slot_label.text = "Slot 1 of 1"
	slot_label.horizontal_alignment = HORIZONTAL_ALIGNMENT_RIGHT
	_style_label(slot_label, 14, SOFT_GOLD, 3)
	header.add_child(slot_label)

	var content := HBoxContainer.new()
	content.name = "Content"
	content.size_flags_vertical = Control.SIZE_EXPAND_FILL
	content.add_theme_constant_override("separation", 18)
	layout.add_child(content)

	var left := VBoxContainer.new()
	left.name = "Left"
	left.custom_minimum_size = Vector2(520, 0)
	left.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	left.size_flags_vertical = Control.SIZE_EXPAND_FILL
	left.add_theme_constant_override("separation", 8)
	content.add_child(left)

	preset_row = HBoxContainer.new()
	preset_row.name = "PresetRow"
	preset_row.add_theme_constant_override("separation", 10)
	left.add_child(preset_row)

	var preset_label := Label.new()
	preset_label.text = "Start from a preset"
	preset_label.custom_minimum_size = Vector2(150, 0)
	_style_label(preset_label, 15, TEXT, 2)
	preset_row.add_child(preset_label)

	preset_option = OptionButton.new()
	preset_option.name = "PresetOption"
	preset_option.focus_mode = Control.FOCUS_NONE
	preset_option.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	_style_option_button(preset_option)
	for preset in CharacterProfile.PRESETS:
		preset_option.add_item(str(preset["name"]))
		_preset_ids.append(str(preset["id"]))
	preset_option.add_item("Custom")
	_preset_ids.append("")
	preset_option.item_selected.connect(_on_preset_selected)
	preset_row.add_child(preset_option)

	tabs = TabContainer.new()
	tabs.name = "Tabs"
	tabs.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	tabs.size_flags_vertical = Control.SIZE_EXPAND_FILL
	tabs.custom_minimum_size = Vector2(0, 330)
	tabs.add_theme_color_override("font_selected_color", GOLD)
	tabs.add_theme_color_override("font_unselected_color", DIM_TEXT)
	left.add_child(tabs)

	for category in FIELD_CATEGORIES.keys():
		var scroll := ScrollContainer.new()
		scroll.name = str(category)
		scroll.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		scroll.size_flags_vertical = Control.SIZE_EXPAND_FILL
		tabs.add_child(scroll)

		var box := VBoxContainer.new()
		box.name = "Rows"
		box.size_flags_horizontal = Control.SIZE_EXPAND_FILL
		box.add_theme_constant_override("separation", 7)
		scroll.add_child(box)

		for field in FIELD_CATEGORIES[category]:
			_add_option_row(box, str(field), str(FIELD_LABELS[field]))

		if str(category) == "Torso":
			growth_note = Label.new()
			growth_note.name = "GrowthNote"
			growth_note.text = (
				"Body and torso shape set your frame and how combat hours tone it. Men reach their growth cap at 300 combat hours. " +
				"Women reach a gentler cap about half as large. Face, height and limb length never change. " +
				"Every option stays inside natural human limits."
			)
			growth_note.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
			growth_note.custom_minimum_size = Vector2(0, 110)
			_style_label(growth_note, 14, DIM_TEXT, 0)
			box.add_child(growth_note)

	slot_card = PanelContainer.new()
	slot_card.name = "SlotCard"
	slot_card.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	slot_card.size_flags_vertical = Control.SIZE_EXPAND_FILL
	slot_card.add_theme_stylebox_override("panel", _panel_style(Color(0.05, 0.07, 0.11, 0.85), SOFT_GOLD, 1.0, 12, 18))
	left.add_child(slot_card)

	slot_details = Label.new()
	slot_details.name = "SlotDetails"
	slot_details.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	slot_details.vertical_alignment = VERTICAL_ALIGNMENT_CENTER
	_style_label(slot_details, 18, TEXT, 0)
	slot_card.add_child(slot_details)

	var right := VBoxContainer.new()
	right.name = "Right"
	right.custom_minimum_size = Vector2(330, 0)
	right.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	right.size_flags_vertical = Control.SIZE_EXPAND_FILL
	right.add_theme_constant_override("separation", 6)
	content.add_child(right)

	preview_container = SubViewportContainer.new()
	preview_container.name = "Preview"
	preview_container.stretch = true
	preview_container.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	preview_container.size_flags_vertical = Control.SIZE_EXPAND_FILL
	preview_container.custom_minimum_size = Vector2(330, 420)
	preview_container.mouse_filter = Control.MOUSE_FILTER_STOP
	right.add_child(preview_container)

	preview_viewport = SubViewport.new()
	preview_viewport.name = "PreviewViewport"
	preview_viewport.own_world_3d = true
	preview_viewport.transparent_bg = false
	preview_viewport.size = Vector2i(360, 460)
	preview_viewport.render_target_update_mode = SubViewport.UPDATE_ALWAYS
	preview_container.add_child(preview_viewport)

	var env := Environment.new()
	env.background_mode = Environment.BG_COLOR
	env.background_color = Color(0.035, 0.052, 0.085)
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.72, 0.78, 0.92)
	env.ambient_light_energy = 0.65
	var env_node := WorldEnvironment.new()
	env_node.name = "PreviewEnvironment"
	env_node.environment = env
	preview_viewport.add_child(env_node)

	var light := DirectionalLight3D.new()
	light.name = "PreviewLight"
	light.rotation_degrees = Vector3(-28, -32, 0)
	light.light_color = Color(1.0, 0.94, 0.84)
	light.light_energy = 1.35
	light.shadow_enabled = false
	preview_viewport.add_child(light)

	preview_camera = Camera3D.new()
	preview_camera.name = "PreviewCamera"
	preview_camera.fov = 32.0
	preview_camera.near = 0.05
	preview_camera.far = 30.0
	preview_camera.current = true
	preview_viewport.add_child(preview_camera)

	preview_root = Node3D.new()
	preview_root.name = "PreviewRoot"
	preview_viewport.add_child(preview_root)

	var preview_caption := Label.new()
	preview_caption.name = "PreviewCaption"
	preview_caption.text = "Live preview"
	preview_caption.horizontal_alignment = HORIZONTAL_ALIGNMENT_CENTER
	_style_label(preview_caption, 13, DIM_TEXT, 0)
	right.add_child(preview_caption)

	error_label = Label.new()
	error_label.name = "ErrorLabel"
	error_label.text = ""
	error_label.autowrap_mode = TextServer.AUTOWRAP_WORD_SMART
	_style_label(error_label, 14, ERROR_TEXT, 0)
	layout.add_child(error_label)

	var footer := HBoxContainer.new()
	footer.name = "Footer"
	footer.add_theme_constant_override("separation", 10)
	layout.add_child(footer)

	random_button = Button.new()
	random_button.name = "RandomButton"
	random_button.text = "Randomize"
	random_button.focus_mode = Control.FOCUS_NONE
	random_button.custom_minimum_size = Vector2(130, 46)
	_style_button(random_button, 17)
	random_button.pressed.connect(_on_random_pressed)
	footer.add_child(random_button)

	var spacer := Control.new()
	spacer.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	spacer.mouse_filter = Control.MOUSE_FILTER_IGNORE
	footer.add_child(spacer)

	secondary_button = Button.new()
	secondary_button.name = "SecondaryButton"
	secondary_button.text = "Change Appearance"
	secondary_button.focus_mode = Control.FOCUS_NONE
	secondary_button.custom_minimum_size = Vector2(190, 46)
	_style_button(secondary_button, 17)
	secondary_button.pressed.connect(_on_secondary_pressed)
	footer.add_child(secondary_button)

	primary_button = Button.new()
	primary_button.name = "PrimaryButton"
	primary_button.text = "Enter World"
	primary_button.focus_mode = Control.FOCUS_NONE
	primary_button.custom_minimum_size = Vector2(210, 46)
	_style_button(primary_button, 18)
	primary_button.pressed.connect(confirm_primary)
	footer.add_child(primary_button)


func _add_option_row(parent: VBoxContainer, field: String, label_text: String) -> void:
	var row := HBoxContainer.new()
	row.name = "Row_" + field
	row.add_theme_constant_override("separation", 10)
	parent.add_child(row)

	var label := Label.new()
	label.text = label_text
	label.custom_minimum_size = Vector2(150, 0)
	_style_label(label, 15, TEXT, 1)
	row.add_child(label)

	var button := OptionButton.new()
	button.name = "Option_" + field
	button.focus_mode = Control.FOCUS_NONE
	button.size_flags_horizontal = Control.SIZE_EXPAND_FILL
	button.custom_minimum_size = Vector2(0, 34)
	_style_option_button(button)
	var keys: Array = CharacterProfile.OPTIONS[field].keys()
	_option_keys[field] = keys
	for key in keys:
		button.add_item(str(CharacterProfile.OPTIONS[field][key]))
	button.item_selected.connect(_on_option_selected.bind(field))
	row.add_child(button)
	option_buttons[field] = button


func _style_option_button(button: OptionButton) -> void:
	button.add_theme_font_size_override("font_size", 15)
	button.add_theme_color_override("font_color", TEXT)
	button.add_theme_color_override("font_hover_color", Color(1.0, 0.94, 0.78))
	button.add_theme_color_override("font_pressed_color", Color(1.0, 0.88, 0.6))
	button.add_theme_stylebox_override("normal", _panel_style(Color(0.055, 0.075, 0.11, 0.9), SOFT_GOLD, 1.2, 10, 8))
	button.add_theme_stylebox_override("hover", _panel_style(Color(0.09, 0.11, 0.16, 0.95), GOLD, 1.5, 10, 8))
	button.add_theme_stylebox_override("pressed", _panel_style(Color(0.16, 0.13, 0.08, 0.96), GOLD, 1.5, 10, 8))
	button.add_theme_stylebox_override("focus", _panel_style(Color(0, 0, 0, 0), GOLD, 1.5, 10, 8))


func _style_label(label: Label, font_size: int, color: Color, outline: int) -> void:
	label.add_theme_font_size_override("font_size", font_size)
	label.add_theme_color_override("font_color", color)
	if outline > 0:
		label.add_theme_color_override("font_outline_color", Color(0.01, 0.01, 0.02, 0.85))
		label.add_theme_constant_override("outline_size", outline)
	label.mouse_filter = Control.MOUSE_FILTER_IGNORE


func _style_button(button: Button, font_size: int = 18) -> void:
	button.add_theme_font_size_override("font_size", font_size)
	button.add_theme_color_override("font_color", TEXT)
	button.add_theme_color_override("font_hover_color", Color(1.0, 0.94, 0.78))
	button.add_theme_color_override("font_pressed_color", Color(1.0, 0.88, 0.6))
	button.add_theme_stylebox_override("normal", _panel_style(Color(0.05, 0.07, 0.1, 0.88), SOFT_GOLD, 1.5, 12, 10))
	button.add_theme_stylebox_override("hover", _panel_style(Color(0.1, 0.12, 0.16, 0.95), GOLD, 2.0, 12, 10))
	button.add_theme_stylebox_override("pressed", _panel_style(Color(0.18, 0.14, 0.08, 0.96), GOLD, 2.0, 12, 10))
	button.add_theme_stylebox_override("focus", _panel_style(Color(0, 0, 0, 0), GOLD, 2.0, 12, 10))


func _panel_style(bg: Color, border: Color, border_width: float, radius: int, padding: int) -> StyleBoxFlat:
	var style := StyleBoxFlat.new()
	style.bg_color = bg
	style.border_color = border
	style.set_border_width_all(int(border_width))
	style.set_corner_radius_all(radius)
	style.content_margin_left = padding
	style.content_margin_right = padding
	style.content_margin_top = padding * 0.55
	style.content_margin_bottom = padding * 0.55
	return style
