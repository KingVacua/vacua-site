extends Control

## On-screen movement stick for touch screens and mouse use.

var axis := Vector2.ZERO
var _active := false
var _touch_index := -1
var _mouse_active := false


func _ready() -> void:
	mouse_filter = Control.MOUSE_FILTER_STOP
	focus_mode = Control.FOCUS_NONE
	custom_minimum_size = Vector2(136, 136)
	size = custom_minimum_size


func _gui_input(event: InputEvent) -> void:
	if event is InputEventMouseButton and event.button_index == MOUSE_BUTTON_LEFT:
		if event.pressed:
			_mouse_active = true
			_active = true
			_update_axis(event.position)
		elif _mouse_active:
			_release()
		accept_event()
	elif event is InputEventMouseMotion and _mouse_active:
		_update_axis(event.position)
		accept_event()
	elif event is InputEventScreenTouch:
		if event.pressed and not _active:
			_active = true
			_touch_index = event.index
			_update_axis(event.position)
		elif not event.pressed and event.index == _touch_index:
			_release()
		accept_event()
	elif event is InputEventScreenDrag and _active and event.index == _touch_index:
		_update_axis(event.position)
		accept_event()


func _update_axis(local_position: Vector2) -> void:
	var center := size * 0.5
	var limit := minf(size.x, size.y) * 0.32
	var offset := local_position - center
	if offset.length() > limit:
		offset = offset.normalized() * limit
	axis = offset / limit
	if axis.length() < 0.14:
		axis = Vector2.ZERO
	queue_redraw()


func _release() -> void:
	_active = false
	_mouse_active = false
	_touch_index = -1
	axis = Vector2.ZERO
	queue_redraw()


func _draw() -> void:
	var center := size * 0.5
	var radius := minf(size.x, size.y) * 0.42
	draw_circle(center, radius, Color(0.02, 0.03, 0.05, 0.55))
	draw_arc(center, radius, 0.0, TAU, 48, Color(0.88, 0.68, 0.34, 0.8), 2.0, true)
	var knob := center + axis * (minf(size.x, size.y) * 0.32)
	draw_circle(knob, minf(size.x, size.y) * 0.17, Color(0.9, 0.7, 0.36, 0.9))
	draw_arc(knob, minf(size.x, size.y) * 0.17, 0.0, TAU, 32, Color(1.0, 0.9, 0.68, 0.9), 1.5, true)
