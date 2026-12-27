extends Node

## Builds res://scenes/world.tscn from code. Run with:
##   godot --headless --path game res://tools/build_world_scene.tscn
## The generated scene is committed so the game runs without this tool.
## Keep geometry inside game/config/performance_budget.json.

const OUT_PATH := "res://scenes/world.tscn"

var _materials := {}
var _meshes := {}
var _root: Node3D
var _terrain: StaticBody3D
var _mesh_count := 0
var _multimesh_count := 0
var _light_count := 0


func _ready() -> void:
	var err := _build()
	if err != OK:
		push_error("World scene build failed with code %d" % err)
		get_tree().quit(1)
		return
	print("WORLD SCENE SAVED: %s" % OUT_PATH)
	print("WORLD STATS: mesh_instances=%d multimesh_instances=%d lights=%d" % [_mesh_count, _multimesh_count, _light_count])
	if _root != null:
		_root.free()
		_root = null
	_materials.clear()
	_meshes.clear()
	get_tree().quit(0)


func _build() -> int:
	_root = Node3D.new()
	_root.name = "World"
	_root.set_script(load("res://scripts/world.gd"))
	_add_environment()
	_terrain = StaticBody3D.new()
	_terrain.name = "Terrain"
	_root.add_child(_terrain)
	_build_ground()
	_build_plaza()
	_build_beacon()
	_build_columns()
	_build_lanterns()
	_build_gate()
	_build_houses()
	_build_garden()
	_build_pylons()
	_build_residents()
	_build_tailor()
	_build_bazaar()
	_build_grove()
	_build_skyline()
	_build_motes()
	_own_children(_root, _root)
	var packed := PackedScene.new()
	var err := packed.pack(_root)
	if err != OK:
		return err
	DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path("res://scenes"))
	return ResourceSaver.save(packed, OUT_PATH)


func _own_children(node: Node, owner_root: Node) -> void:
	for child in node.get_children():
		child.owner = owner_root
		_own_children(child, owner_root)


func _mat(name: String, color: Color, metallic := 0.0, roughness := 0.8, emission := Color(0, 0, 0), energy := 0.0, transparent := false, unshaded := false) -> StandardMaterial3D:
	if _materials.has(name):
		return _materials[name]
	var mat := StandardMaterial3D.new()
	mat.resource_name = name
	mat.albedo_color = color
	mat.metallic = metallic
	mat.roughness = roughness
	if energy > 0.0:
		mat.emission_enabled = true
		mat.emission = emission
		mat.emission_energy_multiplier = energy
	if transparent:
		mat.transparency = BaseMaterial3D.TRANSPARENCY_ALPHA
	if unshaded:
		mat.shading_mode = BaseMaterial3D.SHADING_MODE_UNSHADED
	_materials[name] = mat
	return mat


func _stone_dark() -> StandardMaterial3D:
	return _mat("stone_dark", Color(0.06, 0.073, 0.105), 0.25, 0.8)


func _stone_mid() -> StandardMaterial3D:
	return _mat("stone_mid", Color(0.1, 0.12, 0.17), 0.2, 0.72)


func _stone_light() -> StandardMaterial3D:
	return _mat("stone_light", Color(0.17, 0.2, 0.25), 0.25, 0.62)


func _gold() -> StandardMaterial3D:
	return _mat("gold", Color(0.82, 0.58, 0.24), 0.85, 0.3)


func _gold_glow() -> StandardMaterial3D:
	return _mat("gold_glow", Color(1.0, 0.78, 0.38), 0.3, 0.35, Color(1.0, 0.68, 0.25), 2.0)


func _teal_glow() -> StandardMaterial3D:
	return _mat("teal_glow", Color(0.3, 0.88, 0.8), 0.2, 0.35, Color(0.22, 0.82, 0.78), 2.1)


func _door_wood() -> StandardMaterial3D:
	return _mat("door_wood", Color(0.24, 0.15, 0.09), 0.15, 0.7)


func _add_environment() -> void:
	var sky_mat := ProceduralSkyMaterial.new()
	sky_mat.sky_top_color = Color(0.02, 0.03, 0.085)
	sky_mat.sky_horizon_color = Color(0.32, 0.2, 0.15)
	sky_mat.sky_curve = 0.12
	sky_mat.ground_bottom_color = Color(0.012, 0.015, 0.024)
	sky_mat.ground_horizon_color = Color(0.2, 0.12, 0.1)
	sky_mat.ground_curve = 0.08
	sky_mat.sun_angle_max = 18.0
	sky_mat.sun_curve = 0.08
	var sky := Sky.new()
	sky.sky_material = sky_mat

	var env := Environment.new()
	env.background_mode = Environment.BG_SKY
	env.sky = sky
	env.ambient_light_source = Environment.AMBIENT_SOURCE_COLOR
	env.ambient_light_color = Color(0.3, 0.36, 0.52)
	env.ambient_light_energy = 0.55
	env.tonemap_mode = Environment.TONE_MAPPER_ACES
	env.tonemap_exposure = 1.05
	env.tonemap_white = 1.0
	env.fog_enabled = true
	env.fog_light_color = Color(0.14, 0.12, 0.17)
	env.fog_density = 0.007
	env.fog_sky_affect = 0.35
	env.fog_aerial_perspective = 0.3
	env.adjustment_enabled = true
	env.adjustment_brightness = 1.0
	env.adjustment_contrast = 1.06
	env.adjustment_saturation = 1.1

	var world_env := WorldEnvironment.new()
	world_env.name = "WorldEnvironment"
	world_env.environment = env
	_root.add_child(world_env)

	var sun := DirectionalLight3D.new()
	sun.name = "Sun"
	sun.rotation_degrees = Vector3(-48, -38, 0)
	sun.light_color = Color(1.0, 0.8, 0.58)
	sun.light_energy = 1.25
	sun.light_specular = 0.6
	sun.shadow_enabled = true
	sun.directional_shadow_max_distance = 45.0
	sun.shadow_bias = 0.05
	sun.shadow_normal_bias = 1.2
	sun.shadow_blur = 1.5
	_root.add_child(sun)
	_light_count += 1


func _add_mi(parent: Node3D, node_name: String, mesh: Mesh, pos: Vector3, rot_deg := Vector3.ZERO, cast_shadow := true) -> MeshInstance3D:
	var node := MeshInstance3D.new()
	if node_name != "":
		node.name = node_name
	node.mesh = mesh
	node.position = pos
	node.rotation_degrees = rot_deg
	node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_ON if cast_shadow else GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(node)
	_mesh_count += 1
	return node


func _box(parent: Node3D, node_name: String, size: Vector3, pos: Vector3, mat: Material, rot_deg := Vector3.ZERO, cache_key := "", cast_shadow := true) -> MeshInstance3D:
	var mesh: BoxMesh
	if cache_key != "" and _meshes.has(cache_key):
		mesh = _meshes[cache_key]
	else:
		mesh = BoxMesh.new()
		mesh.size = size
		mesh.material = mat
		if cache_key != "":
			_meshes[cache_key] = mesh
	return _add_mi(parent, node_name, mesh, pos, rot_deg, cast_shadow)


func _cylinder(parent: Node3D, node_name: String, top_radius: float, bottom_radius: float, height: float, pos: Vector3, mat: Material, segments := 12, rot_deg := Vector3.ZERO, cache_key := "", cast_shadow := true) -> MeshInstance3D:
	var mesh: CylinderMesh
	if cache_key != "" and _meshes.has(cache_key):
		mesh = _meshes[cache_key]
	else:
		mesh = CylinderMesh.new()
		mesh.top_radius = top_radius
		mesh.bottom_radius = bottom_radius
		mesh.height = height
		mesh.radial_segments = segments
		mesh.rings = 1
		mesh.material = mat
		if cache_key != "":
			_meshes[cache_key] = mesh
	return _add_mi(parent, node_name, mesh, pos, rot_deg, cast_shadow)


func _sphere(parent: Node3D, node_name: String, radius: float, pos: Vector3, mat: Material, radial_segments := 14, rings := 7, cache_key := "", cast_shadow := true) -> MeshInstance3D:
	var mesh: SphereMesh
	if cache_key != "" and _meshes.has(cache_key):
		mesh = _meshes[cache_key]
	else:
		mesh = SphereMesh.new()
		mesh.radius = radius
		mesh.height = radius * 2.0
		mesh.radial_segments = radial_segments
		mesh.rings = rings
		mesh.material = mat
		if cache_key != "":
			_meshes[cache_key] = mesh
	return _add_mi(parent, node_name, mesh, pos, Vector3.ZERO, cast_shadow)


func _torus(parent: Node3D, node_name: String, inner_radius: float, outer_radius: float, pos: Vector3, mat: Material, rings := 32, ring_segments := 5, rot_deg := Vector3.ZERO, cache_key := "", cast_shadow := false) -> MeshInstance3D:
	var mesh: TorusMesh
	if cache_key != "" and _meshes.has(cache_key):
		mesh = _meshes[cache_key]
	else:
		mesh = TorusMesh.new()
		mesh.inner_radius = inner_radius
		mesh.outer_radius = outer_radius
		mesh.rings = rings
		mesh.ring_segments = ring_segments
		mesh.material = mat
		if cache_key != "":
			_meshes[cache_key] = mesh
	return _add_mi(parent, node_name, mesh, pos, rot_deg, cast_shadow)


func _multimesh(parent: Node3D, node_name: String, mesh: Mesh, transforms: Array, cast_shadow := true) -> MultiMeshInstance3D:
	var mm := MultiMesh.new()
	mm.transform_format = MultiMesh.TRANSFORM_3D
	mm.mesh = mesh
	mm.instance_count = transforms.size()
	for index in range(transforms.size()):
		mm.set_instance_transform(index, transforms[index])
	var node := MultiMeshInstance3D.new()
	node.name = node_name
	node.multimesh = mm
	node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_ON if cast_shadow else GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	parent.add_child(node)
	_multimesh_count += 1
	return node


func _add_collision_box(body: StaticBody3D, node_name: String, size: Vector3, pos: Vector3, rot_y_deg := 0.0) -> CollisionShape3D:
	var shape := BoxShape3D.new()
	shape.size = size
	var collision := CollisionShape3D.new()
	if node_name != "":
		collision.name = node_name
	collision.shape = shape
	collision.position = pos
	collision.rotation_degrees = Vector3(0, rot_y_deg, 0)
	body.add_child(collision)
	return collision


func _add_collision_cylinder(body: StaticBody3D, node_name: String, radius: float, height: float, pos: Vector3) -> CollisionShape3D:
	var shape := CylinderShape3D.new()
	shape.radius = radius
	shape.height = height
	var collision := CollisionShape3D.new()
	if node_name != "":
		collision.name = node_name
	collision.shape = shape
	collision.position = pos
	body.add_child(collision)
	return collision


func _xf(pos: Vector3, rot_deg := Vector3.ZERO) -> Transform3D:
	var basis := Basis.from_euler(Vector3(deg_to_rad(rot_deg.x), deg_to_rad(rot_deg.y), deg_to_rad(rot_deg.z)))
	return Transform3D(basis, pos)


func _part_box(size: Vector3, pos: Vector3, mat: Material, rot_deg := Vector3.ZERO) -> Array:
	var mesh := BoxMesh.new()
	mesh.size = size
	mesh.material = mat
	return [mesh, _xf(pos, rot_deg)]


func _part_cyl(top_radius: float, bottom_radius: float, height: float, pos: Vector3, mat: Material, segments := 8, rot_deg := Vector3.ZERO) -> Array:
	var mesh := CylinderMesh.new()
	mesh.top_radius = top_radius
	mesh.bottom_radius = bottom_radius
	mesh.height = height
	mesh.radial_segments = segments
	mesh.rings = 1
	mesh.material = mat
	return [mesh, _xf(pos, rot_deg)]


func _part_sphere(radius: float, pos: Vector3, mat: Material, radial_segments := 8, rings := 4) -> Array:
	var mesh := SphereMesh.new()
	mesh.radius = radius
	mesh.height = radius * 2.0
	mesh.radial_segments = radial_segments
	mesh.rings = rings
	mesh.material = mat
	return [mesh, _xf(pos)]


func _part_torus(inner_radius: float, outer_radius: float, pos: Vector3, mat: Material, rings := 16, ring_segments := 5, rot_deg := Vector3.ZERO) -> Array:
	var mesh := TorusMesh.new()
	mesh.inner_radius = inner_radius
	mesh.outer_radius = outer_radius
	mesh.rings = rings
	mesh.ring_segments = ring_segments
	mesh.material = mat
	return [mesh, _xf(pos, rot_deg)]


func _merged_mesh(parts: Array, cache_key := "") -> ArrayMesh:
	if cache_key != "" and _meshes.has(cache_key):
		return _meshes[cache_key]
	var buckets := {}
	var order: Array = []
	for part in parts:
		var primitive: Mesh = part[0]
		var xform: Transform3D = part[1]
		var mat: Material = primitive.material
		var key := mat.get_instance_id()
		if not buckets.has(key):
			buckets[key] = {
				"material": mat,
				"vertices": PackedVector3Array(),
				"normals": PackedVector3Array(),
				"indices": PackedInt32Array(),
			}
			order.append(key)
		var bucket: Dictionary = buckets[key]
		var vertices: PackedVector3Array = bucket["vertices"]
		var normals: PackedVector3Array = bucket["normals"]
		var indices: PackedInt32Array = bucket["indices"]
		var arrays: Array = primitive.surface_get_arrays(0)
		var src_vertices: PackedVector3Array = arrays[Mesh.ARRAY_VERTEX]
		var src_normals: PackedVector3Array = arrays[Mesh.ARRAY_NORMAL]
		var src_indices = arrays[Mesh.ARRAY_INDEX]
		var base := vertices.size()
		for i in range(src_vertices.size()):
			vertices.append(xform * src_vertices[i])
			var normal := Vector3.UP
			if i < src_normals.size():
				normal = (xform.basis * src_normals[i]).normalized()
			normals.append(normal)
		if src_indices != null and src_indices.size() > 0:
			for index in src_indices:
				indices.append(base + int(index))
		else:
			for i in range(src_vertices.size()):
				indices.append(base + i)
		bucket["vertices"] = vertices
		bucket["normals"] = normals
		bucket["indices"] = indices
	var out := ArrayMesh.new()
	for key in order:
		var bucket: Dictionary = buckets[key]
		var surface: Array = []
		surface.resize(Mesh.ARRAY_MAX)
		surface[Mesh.ARRAY_VERTEX] = bucket["vertices"]
		surface[Mesh.ARRAY_NORMAL] = bucket["normals"]
		surface[Mesh.ARRAY_INDEX] = bucket["indices"]
		out.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES, surface)
		out.surface_set_material(out.get_surface_count() - 1, bucket["material"])
	if cache_key != "":
		_meshes[cache_key] = out
	return out


func _add_label(parent: Node3D, label_text: String, pos: Vector3, font_size := 44, pixel_size := 0.006) -> Label3D:
	var label := Label3D.new()
	label.name = "Label"
	label.text = label_text
	label.position = pos
	label.font_size = font_size
	label.pixel_size = pixel_size
	label.modulate = Color(1.0, 0.86, 0.56)
	label.outline_size = 10
	label.outline_modulate = Color(0.02, 0.02, 0.03, 0.9)
	label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	parent.add_child(label)
	return label


func _face_center_transform(pos: Vector3, center: Vector3, scale := 1.0) -> Transform3D:
	var direction := center - pos
	direction.y = 0.0
	var angle := atan2(direction.x, direction.z)
	var basis := Basis(Vector3.UP, angle).scaled(Vector3.ONE * scale)
	return Transform3D(basis, pos)


func _build_ground() -> void:
	var ground_mat := _mat("ground_dark", Color(0.035, 0.042, 0.06), 0.05, 0.95)
	_cylinder(_root, "OuterGround", 56.0, 56.0, 0.4, Vector3(0, -0.22, 0), ground_mat, 48, Vector3.ZERO, "outer_ground", false)
	_add_collision_box(_terrain, "GroundCollision", Vector3(120.0, 0.4, 120.0), Vector3(0, -0.18, 0))
	for spec in [
		[Vector3(0.8, 8.0, 96.0), Vector3(-48.0, 4.0, 0.0)],
		[Vector3(0.8, 8.0, 96.0), Vector3(48.0, 4.0, 0.0)],
		[Vector3(96.0, 8.0, 0.8), Vector3(0.0, 4.0, -48.0)],
		[Vector3(96.0, 8.0, 0.8), Vector3(0.0, 4.0, 48.0)],
	]:
		_add_collision_box(_terrain, "", spec[0], spec[1])


func _build_plaza() -> void:
	_cylinder(_root, "PlazaFloor", 13.0, 13.0, 0.08, Vector3(0, -0.02, 0), _stone_mid(), 48, Vector3.ZERO, "plaza_floor", false)
	_torus(_root, "PlazaRingOuter", 12.55, 12.86, Vector3(0, 0.025, 0), _gold(), 48, 6, Vector3.ZERO, "ring_outer", false)
	_torus(_root, "PlazaRingMid", 8.18, 8.34, Vector3(0, 0.026, 0), _teal_glow(), 40, 5, Vector3.ZERO, "ring_mid", false)
	_torus(_root, "PlazaRingInner", 3.58, 3.72, Vector3(0, 0.027, 0), _gold_glow(), 32, 5, Vector3.ZERO, "ring_inner", false)

	var inlay_mesh := BoxMesh.new()
	inlay_mesh.size = Vector3(0.09, 0.012, 8.4)
	inlay_mesh.material = _gold()
	var inlay_transforms: Array = []
	for index in range(8):
		var angle := float(index) * TAU / 8.0
		var basis := Basis(Vector3.UP, angle)
		inlay_transforms.append(Transform3D(basis, Vector3(sin(angle) * 8.1, 0.028, cos(angle) * 8.1)))
	_multimesh(_root, "PlazaInlays", inlay_mesh, inlay_transforms, false)


func _build_beacon() -> void:
	var beacon := Node3D.new()
	beacon.name = "Beacon"
	beacon.position = Vector3(0, 0, 0.5)
	_root.add_child(beacon)

	_cylinder(beacon, "Base", 2.0, 2.08, 0.22, Vector3(0, 0.11, 0), _stone_mid(), 24, Vector3.ZERO, "beacon_base", false)
	_cylinder(beacon, "Step", 1.55, 1.62, 0.28, Vector3(0, 0.36, 0), _stone_light(), 24, Vector3.ZERO, "beacon_step", false)
	_torus(beacon, "StepTrim", 1.42, 1.58, Vector3(0, 0.52, 0), _gold(), 32, 5, Vector3.ZERO, "beacon_trim", false)
	_cylinder(beacon, "Pedestal", 0.42, 0.56, 1.22, Vector3(0, 1.07, 0), _stone_dark(), 12, Vector3.ZERO, "beacon_pedestal", true)
	_torus(beacon, "PedestalRing", 0.5, 0.64, Vector3(0, 1.68, 0), _gold(), 24, 5, Vector3.ZERO, "beacon_predestal_ring", false)

	var orb := _sphere(beacon, "Orb", 0.62, Vector3(0, 2.05, 0), _gold_glow(), 20, 10, "beacon_orb", false)
	orb.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_torus(beacon, "OrbRing", 1.02, 1.11, Vector3(0, 2.05, 0), _gold_glow(), 32, 5, Vector3(72, 0, 0), "beacon_orb_ring", false)

	var beam_mat := _mat("beam", Color(1.0, 0.8, 0.4, 0.15), 0.0, 0.2, Color(1.0, 0.72, 0.3), 2.0, true, true)
	_cylinder(beacon, "Beam", 0.06, 0.14, 10.0, Vector3(0, 7.0, 0), beam_mat, 8, Vector3.ZERO, "beacon_beam", false)

	var light := OmniLight3D.new()
	light.name = "BeaconLight"
	light.position = Vector3(0, 2.35, 0)
	light.light_color = Color(1.0, 0.76, 0.4)
	light.light_energy = 1.4
	light.omni_range = 7.5
	light.omni_attenuation = 1.4
	light.shadow_enabled = false
	beacon.add_child(light)
	_light_count += 1

	_add_collision_cylinder(_terrain, "", 1.95, 0.55, Vector3(0, 0.28, 0.5))


func _build_columns() -> void:
	var base_mesh := CylinderMesh.new()
	base_mesh.top_radius = 0.56
	base_mesh.bottom_radius = 0.64
	base_mesh.height = 0.38
	base_mesh.radial_segments = 10
	base_mesh.rings = 1
	base_mesh.material = _stone_light()

	var shaft_mesh := CylinderMesh.new()
	shaft_mesh.top_radius = 0.32
	shaft_mesh.bottom_radius = 0.42
	shaft_mesh.height = 4.2
	shaft_mesh.radial_segments = 10
	shaft_mesh.rings = 1
	shaft_mesh.material = _stone_mid()

	var cap_mesh := CylinderMesh.new()
	cap_mesh.top_radius = 0.58
	cap_mesh.bottom_radius = 0.44
	cap_mesh.height = 0.22
	cap_mesh.radial_segments = 10
	cap_mesh.rings = 1
	cap_mesh.material = _gold()

	var base_transforms: Array = []
	var shaft_transforms: Array = []
	var cap_transforms: Array = []
	for index in range(8):
		var angle := deg_to_rad(22.5 + 45.0 * float(index))
		var radius := 15.2
		var x := sin(angle) * radius
		var z := cos(angle) * radius
		base_transforms.append(Transform3D(Basis.IDENTITY, Vector3(x, 0.17, z)))
		shaft_transforms.append(Transform3D(Basis.IDENTITY, Vector3(x, 2.46, z)))
		cap_transforms.append(Transform3D(Basis.IDENTITY, Vector3(x, 4.67, z)))
		_add_collision_cylinder(_terrain, "", 0.55, 4.5, Vector3(x, 2.25, z))
	_multimesh(_root, "ColumnBases", base_mesh, base_transforms, true)
	_multimesh(_root, "ColumnShafts", shaft_mesh, shaft_transforms, true)
	_multimesh(_root, "ColumnCaps", cap_mesh, cap_transforms, false)


func _build_lanterns() -> void:
	var post_mesh := BoxMesh.new()
	post_mesh.size = Vector3(0.1, 1.2, 0.1)
	post_mesh.material = _gold()
	var orb_mesh := SphereMesh.new()
	orb_mesh.radius = 0.15
	orb_mesh.height = 0.3
	orb_mesh.radial_segments = 10
	orb_mesh.rings = 5
	orb_mesh.material = _gold_glow()

	var post_transforms: Array = []
	var orb_transforms: Array = []
	for index in range(12):
		var angle := deg_to_rad(15.0 + 30.0 * float(index))
		var x := sin(angle) * 11.5
		var z := cos(angle) * 11.5
		post_transforms.append(Transform3D(Basis.IDENTITY, Vector3(x, 0.58, z)))
		orb_transforms.append(Transform3D(Basis.IDENTITY, Vector3(x, 1.3, z)))
		_add_collision_cylinder(_terrain, "", 0.2, 1.5, Vector3(x, 0.75, z))
	for z in [-15.2, -17.8, -20.4, -23.0]:
		for side in [-1.0, 1.0]:
			post_transforms.append(Transform3D(Basis.IDENTITY, Vector3(side * 2.2, 0.58, z)))
			orb_transforms.append(Transform3D(Basis.IDENTITY, Vector3(side * 2.2, 1.3, z)))
			_add_collision_cylinder(_terrain, "", 0.2, 1.5, Vector3(side * 2.2, 0.75, z))
	_multimesh(_root, "LanternPosts", post_mesh, post_transforms, true)
	_multimesh(_root, "LanternGlobes", orb_mesh, orb_transforms, false)


func _build_gate() -> void:
	var gate := Node3D.new()
	gate.name = "Gate"
	gate.position = Vector3(0, 0, -12.4)
	gate.set_script(load("res://scripts/gate.gd"))
	_root.add_child(gate)

	for side in [-1.0, 1.0]:
		var label := "L" if side < 0.0 else "R"
		_box(gate, "Tower" + label, Vector3(1.1, 4.8, 1.1), Vector3(side * 2.95, 2.4, 0), _stone_mid(), Vector3.ZERO, "gate_tower", true)
		_box(gate, "TowerCap" + label, Vector3(1.34, 0.26, 1.34), Vector3(side * 2.95, 4.9, 0), _gold(), Vector3.ZERO, "gate_cap", true)
		_box(gate, "TowerInlay" + label, Vector3(0.16, 3.2, 0.05), Vector3(side * 2.95, 2.3, 0.58), _gold(), Vector3.ZERO, "gate_inlay", false)
		_add_collision_box(_terrain, "", Vector3(1.1, 4.8, 1.1), Vector3(side * 2.95, 2.4, -12.4))
	_box(gate, "Lintel", Vector3(8.2, 0.72, 1.0), Vector3(0, 4.3, 0), _stone_mid(), Vector3.ZERO, "gate_lintel", true)
	_box(gate, "LintelTrim", Vector3(8.4, 0.16, 1.14), Vector3(0, 4.72, 0), _gold(), Vector3.ZERO, "gate_trim", true)

	var leaf_mat := _door_wood()
	for side in [-1.0, 1.0]:
		var label := "L" if side < 0.0 else "R"
		var hinge := Node3D.new()
		hinge.name = "HingeLeft" if side < 0.0 else "HingeRight"
		hinge.position = Vector3(side * 2.4, 0, 0)
		gate.add_child(hinge)
		var leaf_center_x := -float(side) * 1.16
		_box(hinge, "Leaf" + label, Vector3(2.32, 3.7, 0.16), Vector3(leaf_center_x, 1.9, 0), leaf_mat, Vector3.ZERO, "gate_leaf", true)
		_box(hinge, "BandTop" + label, Vector3(2.16, 0.16, 0.2), Vector3(leaf_center_x, 2.8, 0), _gold(), Vector3.ZERO, "gate_leaf_band", true)
		_box(hinge, "BandBottom" + label, Vector3(2.16, 0.16, 0.2), Vector3(leaf_center_x, 1.0, 0), _gold(), Vector3.ZERO, "gate_leaf_band", true)

	var doorway_body := StaticBody3D.new()
	doorway_body.name = "DoorwayBody"
	gate.add_child(doorway_body)
	_add_collision_box(doorway_body, "CollisionShape3D", Vector3(4.8, 3.8, 0.34), Vector3(0, 1.9, 0))

	var gate_lamp := _sphere(gate, "DoorLamp", 0.17, Vector3(0, 4.02, 0.62), _gold_glow(), 10, 5, "gate_lamp", false)
	gate_lamp.material_override = _gold_glow()

	var sign_label := Label3D.new()
	sign_label.name = "Label"
	sign_label.text = "GLASS GARDENS"
	sign_label.position = Vector3(0, 3.56, 0.56)
	sign_label.font_size = 64
	sign_label.pixel_size = 0.006
	sign_label.modulate = Color(1.0, 0.8, 0.4)
	sign_label.outline_size = 12
	sign_label.outline_modulate = Color(0.02, 0.02, 0.03, 0.9)
	gate.add_child(sign_label)


func _build_houses() -> void:
	_build_house("DawnHouse", "DawnHouseDoor", "dawn_house", "Dawn House", Vector3(-20.8, 0, 4.0), -1.0)
	_build_house("DuskHouse", "DuskHouseDoor", "dusk_house", "Dusk House", Vector3(20.8, 0, 4.0), 1.0)


func _build_house(house_name: String, door_name: String, door_id: String, display_name: String, pos: Vector3, plaza_sign: float) -> void:
	var house := Node3D.new()
	house.name = house_name
	house.position = pos
	_root.add_child(house)

	# plaza_sign is -1 for the west house and +1 for the east house. The front
	# wall faces the plaza and the room sits behind it in the same scene.
	var front_x := -plaza_sign * 2.8
	var back_x := plaza_sign * 2.8
	var outward_x := -plaza_sign
	var wall_mat := _stone_mid()
	var trim_mat := _gold()
	var floor_mat := _mat("house_floor", Color(0.1, 0.11, 0.14), 0.1, 0.85)
	var window_mat := _mat("window_warm", Color(0.95, 0.68, 0.32), 0.0, 0.4, Color(1.0, 0.63, 0.25), 0.9)

	_box(house, "Floor", Vector3(5.6, 0.03, 6.0), Vector3(0, 0.015, 0), floor_mat, Vector3.ZERO, "house_floor", false)
	_box(house, "Path", Vector3(4.0, 0.03, 2.0), Vector3(-plaza_sign * 4.9, 0.03, 0), _stone_light(), Vector3.ZERO, "house_path", false)

	_box(house, "FrontWallL", Vector3(0.25, 3.2, 2.25), Vector3(front_x, 1.6, 1.875), wall_mat, Vector3.ZERO, "house_wall_front", true)
	_box(house, "FrontWallR", Vector3(0.25, 3.2, 2.25), Vector3(front_x, 1.6, -1.875), wall_mat, Vector3.ZERO, "house_wall_front", true)
	_box(house, "DoorLintel", Vector3(0.25, 0.85, 1.5), Vector3(front_x, 2.775, 0), wall_mat, Vector3.ZERO, "house_lintel", true)
	_box(house, "BackWall", Vector3(0.25, 3.2, 6.0), Vector3(back_x, 1.6, 0), wall_mat, Vector3.ZERO, "house_wall_back", true)
	for side in [-1.0, 1.0]:
		var label := "L" if side < 0.0 else "R"
		_box(house, "SideWall" + label, Vector3(5.6, 3.2, 0.25), Vector3(0, 1.6, side * 3.0), wall_mat, Vector3.ZERO, "house_wall_side", true)
	_add_collision_box(_terrain, "", Vector3(0.3, 3.2, 2.25), Vector3(pos.x + front_x, 1.6, pos.z + 1.875))
	_add_collision_box(_terrain, "", Vector3(0.3, 3.2, 2.25), Vector3(pos.x + front_x, 1.6, pos.z - 1.875))
	_add_collision_box(_terrain, "", Vector3(0.3, 3.2, 6.0), Vector3(pos.x + back_x, 1.6, pos.z))
	_add_collision_box(_terrain, "", Vector3(5.6, 3.2, 0.3), Vector3(pos.x, 1.6, pos.z + 3.0))
	_add_collision_box(_terrain, "", Vector3(5.6, 3.2, 0.3), Vector3(pos.x, 1.6, pos.z - 3.0))

	_box(house, "Roof", Vector3(6.3, 0.22, 6.5), Vector3(0, 3.31, 0), _stone_dark(), Vector3.ZERO, "house_roof", true)
	_box(house, "FrontTrim", Vector3(0.32, 0.14, 6.2), Vector3(front_x, 3.18, 0), trim_mat, Vector3.ZERO, "house_front_trim", true)
	for side in [-1.0, 1.0]:
		var label := "L" if side < 0.0 else "R"
		_box(house, "Window" + label, Vector3(0.08, 1.0, 0.85), Vector3(front_x + outward_x * 0.14, 1.75, side * 1.875), window_mat, Vector3.ZERO, "house_window", false)
	_box(house, "Bench", Vector3(0.7, 0.9, 2.4), Vector3(back_x - plaza_sign * 0.65, 0.55, 0), _stone_dark(), Vector3.ZERO, "house_bench", true)
	_box(house, "InnerLamp", Vector3(0.08, 0.35, 0.7), Vector3(back_x + outward_x * 0.16, 2.2, 0), window_mat, Vector3.ZERO, "house_inner_lamp", false)

	var door := Node3D.new()
	door.name = door_name
	door.position = Vector3(front_x, 0, 0)
	door.rotation_degrees = Vector3(0, -plaza_sign * 90.0, 0)
	door.set_script(load("res://scripts/door.gd"))
	door.set("door_id", door_id)
	door.set("display_name", display_name)
	house.add_child(door)

	_box(door, "FrameLeft", Vector3(0.14, 2.5, 0.3), Vector3(-0.79, 1.25, 0.06), trim_mat, Vector3.ZERO, "house_door_frame_side", true)
	_box(door, "FrameRight", Vector3(0.14, 2.5, 0.3), Vector3(0.79, 1.25, 0.06), trim_mat, Vector3.ZERO, "house_door_frame_side", true)
	_box(door, "FrameTop", Vector3(1.72, 0.16, 0.32), Vector3(0, 2.58, 0.06), trim_mat, Vector3.ZERO, "house_door_frame_top", true)

	var hinge := Node3D.new()
	hinge.name = "HingeLeft"
	hinge.position = Vector3(-0.72, 0, 0)
	door.add_child(hinge)
	_box(hinge, "Leaf", Vector3(1.42, 2.4, 0.14), Vector3(0.71, 1.2, 0), _door_wood(), Vector3.ZERO, "house_leaf", true)
	_box(hinge, "BandTop", Vector3(1.28, 0.14, 0.18), Vector3(0.71, 1.95, 0), trim_mat, Vector3.ZERO, "house_leaf_band", true)
	_box(hinge, "BandBottom", Vector3(1.28, 0.14, 0.18), Vector3(0.71, 0.48, 0), trim_mat, Vector3.ZERO, "house_leaf_band", true)

	var doorway_body := StaticBody3D.new()
	doorway_body.name = "DoorwayBody"
	door.add_child(doorway_body)
	_add_collision_box(doorway_body, "CollisionShape3D", Vector3(1.5, 2.4, 0.22), Vector3(0, 1.2, 0))

	var door_lamp := _sphere(door, "DoorLamp", 0.13, Vector3(0, 2.95, 0.24), _gold_glow(), 10, 5, "house_door_lamp", false)
	door_lamp.material_override = _gold_glow()

	var sign_label := Label3D.new()
	sign_label.name = "Label"
	sign_label.text = display_name.to_upper()
	sign_label.position = Vector3(0, 3.36, 0.3)
	sign_label.font_size = 44
	sign_label.pixel_size = 0.005
	sign_label.modulate = Color(1.0, 0.86, 0.56)
	sign_label.outline_size = 10
	sign_label.outline_modulate = Color(0.02, 0.02, 0.03, 0.9)
	sign_label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	door.add_child(sign_label)


func _build_garden() -> void:
	var garden := Node3D.new()
	garden.name = "GlassGardens"
	_root.add_child(garden)

	var garden_mat := _mat("garden_floor", Color(0.035, 0.085, 0.075), 0.1, 0.88)
	_cylinder(garden, "GardenFloor", 8.8, 8.8, 0.08, Vector3(0, -0.02, -21.8), garden_mat, 40, Vector3.ZERO, "garden_floor", false)
	_torus(garden, "GardenRing", 8.35, 8.62, Vector3(0, 0.03, -21.8), _teal_glow(), 40, 6, Vector3.ZERO, "garden_ring", false)
	_box(garden, "GardenPath", Vector3(3.2, 0.018, 9.0), Vector3(0, 0.028, -17.4), _stone_light(), Vector3.ZERO, "garden_path", false)

	var wall_mat := _stone_mid()
	var cap_mat := _gold()
	# South wall, left and right of the gate.
	for side in [-1.0, 1.0]:
		var label := "L" if side < 0.0 else "R"
		_box(garden, "SouthWall" + label, Vector3(8.7, 3.4, 0.8), Vector3(side * 6.85, 1.7, -13.2), wall_mat, Vector3.ZERO, "garden_wall_south", true)
		_box(garden, "SouthCap" + label, Vector3(8.9, 0.18, 0.95), Vector3(side * 6.85, 3.45, -13.2), cap_mat, Vector3.ZERO, "garden_cap_south", true)
		_add_collision_box(_terrain, "", Vector3(8.7, 3.4, 0.8), Vector3(side * 6.85, 1.7, -13.2))
	# Side walls.
	for side in [-1.0, 1.0]:
		var label := "L" if side < 0.0 else "R"
		_box(garden, "SideWall" + label, Vector3(0.8, 3.4, 17.2), Vector3(side * 11.2, 1.7, -21.8), wall_mat, Vector3.ZERO, "garden_wall_side", true)
		_box(garden, "SideCap" + label, Vector3(0.95, 0.18, 17.4), Vector3(side * 11.2, 3.45, -21.8), cap_mat, Vector3.ZERO, "garden_cap_side", true)
		_add_collision_box(_terrain, "", Vector3(0.8, 3.4, 17.2), Vector3(side * 11.2, 1.7, -21.8))
	# North wall.
	_box(garden, "NorthWall", Vector3(23.2, 3.4, 0.8), Vector3(0, 1.7, -30.4), wall_mat, Vector3.ZERO, "garden_wall_north", true)
	_box(garden, "NorthCap", Vector3(23.5, 0.18, 0.95), Vector3(0, 3.45, -30.4), cap_mat, Vector3.ZERO, "garden_cap_north", true)
	_add_collision_box(_terrain, "", Vector3(23.2, 3.4, 0.8), Vector3(0, 1.7, -30.4))

	# Glass tree at the north end of the garden.
	var tree := Node3D.new()
	tree.name = "GlassTree"
	tree.position = Vector3(0, 0, -25.2)
	garden.add_child(tree)
	_cylinder(tree, "TreeBase", 1.65, 1.78, 0.3, Vector3(0, 0.15, 0), _stone_mid(), 20, Vector3.ZERO, "tree_base", false)
	_torus(tree, "TreeRing", 1.42, 1.58, Vector3(0, 0.34, 0), _gold(), 28, 5, Vector3.ZERO, "tree_ring", false)
	_cylinder(tree, "Trunk", 0.25, 0.38, 2.4, Vector3(0, 1.55, 0), _stone_light(), 8, Vector3.ZERO, "tree_trunk", true)
	var glass_mat := _mat("glass_teal", Color(0.2, 0.75, 0.72, 0.62), 0.15, 0.18, Color(0.15, 0.62, 0.62), 0.8, true, false)
	_cylinder(tree, "CanopyLower", 0.0, 1.6, 3.2, Vector3(0, 4.3, 0), glass_mat, 6, Vector3.ZERO, "tree_canopy_lower", false)
	_cylinder(tree, "CanopyUpper", 0.0, 1.05, 2.1, Vector3(0, 5.65, 0), _teal_glow(), 6, Vector3.ZERO, "tree_canopy_upper", false)
	_add_collision_cylinder(_terrain, "", 1.55, 0.5, Vector3(0, 0.27, -25.2))


func _build_pylons() -> void:
	var specs := [
		["PylonDawn", "dawn", "Dawn Pylon", Vector3(0, 0, 7.0)],
		["PylonNoon", "noon", "Noon Pylon", Vector3(-6.1, 0, -3.5)],
		["PylonDusk", "dusk", "Dusk Pylon", Vector3(6.1, 0, -3.5)],
	]
	var crystal_mat := _mat("crystal_idle", Color(0.16, 0.42, 0.48), 0.2, 0.25, Color(0.12, 0.45, 0.55), 0.9)
	var beam_mat := _mat("beam", Color(1.0, 0.8, 0.4, 0.15), 0.0, 0.2, Color(1.0, 0.72, 0.3), 2.0, true, true)
	for spec in specs:
		var pylon := Node3D.new()
		pylon.name = spec[0]
		pylon.position = spec[3]
		pylon.set_script(load("res://scripts/pylon.gd"))
		pylon.set("pylon_id", spec[1])
		pylon.set("display_name", spec[2])
		_root.add_child(pylon)

		_cylinder(pylon, "Base", 0.95, 1.05, 0.32, Vector3(0, 0.16, 0), _stone_dark(), 12, Vector3.ZERO, "pylon_base", true)
		_cylinder(pylon, "BaseTrim", 1.02, 1.02, 0.09, Vector3(0, 0.34, 0), _gold(), 12, Vector3.ZERO, "pylon_trim", true)
		_cylinder(pylon, "Column", 0.32, 0.42, 2.5, Vector3(0, 1.65, 0), _stone_mid(), 8, Vector3.ZERO, "pylon_column", true)
		_torus(pylon, "Ring", 0.62, 0.74, Vector3(0, 2.92, 0), _gold_glow(), 20, 5, Vector3.ZERO, "pylon_ring", false)

		var crystal_mesh := CylinderMesh.new()
		crystal_mesh.top_radius = 0.0
		crystal_mesh.bottom_radius = 0.42
		crystal_mesh.height = 1.2
		crystal_mesh.radial_segments = 6
		crystal_mesh.rings = 1
		crystal_mesh.material = crystal_mat
		var crystal := MeshInstance3D.new()
		crystal.name = "Crystal"
		crystal.mesh = crystal_mesh
		crystal.position = Vector3(0, 3.45, 0)
		crystal.material_override = crystal_mat
		crystal.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
		pylon.add_child(crystal)
		_mesh_count += 1

		var beam := _cylinder(pylon, "Beam", 0.07, 0.13, 8.0, Vector3(0, 6.4, 0), beam_mat, 8, Vector3.ZERO, "", false)
		beam.visible = false

		var label := Label3D.new()
		label.name = "Label"
		label.text = spec[2]
		label.position = Vector3(0, 4.55, 0)
		label.font_size = 44
		label.pixel_size = 0.006
		label.modulate = Color(1.0, 0.86, 0.56)
		label.outline_size = 10
		label.outline_modulate = Color(0.02, 0.02, 0.03, 0.9)
		label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
		pylon.add_child(label)

		var body := StaticBody3D.new()
		body.name = "Body"
		pylon.add_child(body)
		_add_collision_cylinder(body, "", 0.85, 3.0, Vector3(0, 1.5, 0))


func _build_residents() -> void:
	var specs := [
		{
			"node": "ResidentAri",
			"id": "ari",
			"display": "Ari",
			"pos": Vector3(3.4, 0, 5.0),
			"rot": 150.0,
			"greeting": "Welcome to the plaza. Wake the signal pylons and the gate will open.",
			"repeat": "Good to see you again.",
			"palette": {
				"primary": Color(0.34, 0.18, 0.2),
				"secondary": Color(0.12, 0.08, 0.1),
				"accent": Color(0.95, 0.68, 0.42),
				"skin": Color(0.74, 0.6, 0.5),
				"visor": Color(1.0, 0.72, 0.42),
			},
		},
		{
			"node": "ResidentNia",
			"id": "nia",
			"display": "Nia",
			"pos": Vector3(-4.4, 0, -20.4),
			"rot": -140.0,
			"greeting": "The Glass Gardens are awake again. Sparks come from taking part.",
			"repeat": "Enjoy the gardens.",
			"palette": {
				"primary": Color(0.08, 0.3, 0.3),
				"secondary": Color(0.04, 0.12, 0.13),
				"accent": Color(0.68, 0.9, 0.82),
				"skin": Color(0.62, 0.5, 0.42),
				"visor": Color(0.5, 1.0, 0.86),
			},
		},
	]
	for spec in specs:
		var resident := Node3D.new()
		resident.name = str(spec["node"])
		resident.position = spec["pos"]
		resident.rotation_degrees.y = float(spec["rot"])
		resident.set_script(load("res://scripts/resident.gd"))
		resident.set("resident_id", spec["id"])
		resident.set("display_name", spec["display"])
		resident.set("greeting", spec["greeting"])
		resident.set("repeat_line", spec["repeat"])
		_root.add_child(resident)
		AvatarFactory.build(resident, spec["palette"])

		var label := Label3D.new()
		label.name = "NameLabel"
		label.text = str(spec["display"])
		label.position = Vector3(0, 2.3, 0)
		label.font_size = 44
		label.pixel_size = 0.006
		label.modulate = Color(0.84, 0.92, 1.0)
		label.outline_size = 10
		label.outline_modulate = Color(0.02, 0.02, 0.03, 0.9)
		label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
		resident.add_child(label)

		var body := StaticBody3D.new()
		body.name = "Body"
		resident.add_child(body)
		_add_collision_cylinder(body, "CollisionShape3D", 0.45, 1.8, Vector3(0, 0.9, 0))


func _build_tailor() -> void:
	var kiosk := Node3D.new()
	kiosk.name = "TailorKiosk"
	kiosk.position = Vector3(4.6, 0, -21.4)
	kiosk.set_script(load("res://scripts/tailor.gd"))
	_root.add_child(kiosk)

	_cylinder(kiosk, "PedestalBase", 0.9, 1.0, 0.3, Vector3(0, 0.15, 0), _stone_mid(), 12, Vector3.ZERO, "kiosk_base", true)
	_cylinder(kiosk, "Pedestal", 0.42, 0.55, 1.05, Vector3(0, 0.82, 0), _stone_light(), 10, Vector3.ZERO, "kiosk_pedestal", true)
	_torus(kiosk, "PedestalRing", 0.55, 0.66, Vector3(0, 1.35, 0), _gold(), 20, 5, Vector3.ZERO, "kiosk_ring", false)

	var display := Node3D.new()
	display.name = "DisplayHalo"
	display.position = Vector3(0, 1.95, 0)
	kiosk.add_child(display)
	var halo_mesh := TorusMesh.new()
	halo_mesh.inner_radius = 0.26
	halo_mesh.outer_radius = 0.36
	halo_mesh.rings = 24
	halo_mesh.ring_segments = 6
	halo_mesh.material = _gold_glow()
	var halo_node := _add_mi(display, "Halo", halo_mesh, Vector3.ZERO, Vector3(90, 0, 0), false)
	halo_node.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF

	var label := Label3D.new()
	label.name = "Label"
	label.text = "LUMEN TAILOR"
	label.position = Vector3(0, 2.9, 0)
	label.font_size = 40
	label.pixel_size = 0.006
	label.modulate = Color(0.96, 0.8, 0.48)
	label.outline_size = 10
	label.outline_modulate = Color(0.02, 0.02, 0.03, 0.9)
	label.billboard = BaseMaterial3D.BILLBOARD_ENABLED
	kiosk.add_child(label)

	var light := OmniLight3D.new()
	light.name = "KioskLight"
	light.position = Vector3(0, 2.35, 0)
	light.light_color = Color(0.45, 0.9, 0.82)
	light.light_energy = 1.0
	light.omni_range = 5.5
	light.omni_attenuation = 1.4
	light.shadow_enabled = false
	kiosk.add_child(light)
	_light_count += 1

	_add_collision_cylinder(_terrain, "", 0.8, 2.6, Vector3(4.6, 1.3, -21.4))


func _stall_mesh() -> ArrayMesh:
	var wood := _door_wood()
	var warm := _mat("wood_warm", Color(0.36, 0.23, 0.13), 0.1, 0.78)
	var fabric := _mat("fabric_red", Color(0.58, 0.17, 0.13), 0.0, 0.9)
	var cream := _mat("fabric_cream", Color(0.82, 0.7, 0.48), 0.0, 0.88)
	var parts: Array = []
	for x in [-1.45, 1.45]:
		for z in [-0.72, 0.72]:
			parts.append(_part_box(Vector3(0.16, 2.2, 0.16), Vector3(x, 1.1, z), wood))
	parts.append(_part_box(Vector3(3.1, 0.92, 0.78), Vector3(0, 0.46, 0.42), warm))
	parts.append(_part_box(Vector3(3.25, 0.12, 0.95), Vector3(0, 0.98, 0.42), cream))
	parts.append(_part_box(Vector3(3.05, 1.95, 0.12), Vector3(0, 1.18, -0.78), fabric))
	parts.append(_part_box(Vector3(3.55, 0.18, 2.0), Vector3(0, 2.38, 0), fabric))
	parts.append(_part_box(Vector3(3.55, 0.34, 0.08), Vector3(0, 2.13, 1.0), cream))
	parts.append(_part_box(Vector3(3.6, 0.16, 0.09), Vector3(0, 2.54, 1.0), cream))
	var goods := [_teal_glow(), _gold_glow(), fabric]
	for index in range(3):
		var gx := -0.9 + float(index) * 0.9
		parts.append(_part_box(Vector3(0.42, 0.26, 0.34), Vector3(gx, 1.17, 0.42), goods[index]))
	parts.append(_part_sphere(0.16, Vector3(0, 2.05, 0.95), _gold_glow(), 8, 4))
	return _merged_mesh(parts, "stall_model")


func _arch_mesh() -> ArrayMesh:
	var parts: Array = []
	for x in [-1.68, 1.68]:
		parts.append(_part_box(Vector3(0.62, 0.24, 0.62), Vector3(x, 0.12, 0), _stone_mid()))
		parts.append(_part_cyl(0.2, 0.27, 3.1, Vector3(x, 1.72, 0), _stone_light(), 8))
		parts.append(_part_box(Vector3(0.56, 0.2, 0.56), Vector3(x, 3.35, 0), _gold()))
	parts.append(_part_box(Vector3(4.1, 0.5, 0.5), Vector3(0, 3.68, 0), _stone_mid()))
	parts.append(_part_box(Vector3(4.36, 0.14, 0.68), Vector3(0, 4.0, 0), _gold()))
	parts.append(_part_sphere(0.16, Vector3(0, 3.68, 0.34), _gold_glow(), 8, 4))
	return _merged_mesh(parts, "district_arch_model")


func _district_lantern_mesh() -> ArrayMesh:
	var parts: Array = [
		_part_cyl(0.32, 0.38, 0.16, Vector3(0, 0.08, 0), _stone_mid(), 8),
		_part_box(Vector3(0.13, 2.25, 0.13), Vector3(0, 1.25, 0), _gold()),
		_part_box(Vector3(0.34, 0.1, 0.34), Vector3(0, 2.4, 0), _gold()),
		_part_sphere(0.19, Vector3(0, 2.58, 0), _gold_glow(), 8, 4),
	]
	return _merged_mesh(parts, "district_lantern_model")


func _bench_mesh() -> ArrayMesh:
	var parts: Array = [
		_part_box(Vector3(0.6, 0.14, 1.85), Vector3(0, 0.55, 0), _stone_light()),
		_part_box(Vector3(0.14, 0.68, 1.85), Vector3(-0.32, 0.95, 0), _stone_light()),
		_part_box(Vector3(0.5, 0.48, 0.16), Vector3(0, 0.24, 0.7), _stone_dark()),
		_part_box(Vector3(0.5, 0.48, 0.16), Vector3(0, 0.24, -0.7), _stone_dark()),
	]
	return _merged_mesh(parts, "district_bench_model")


func _crate_mesh() -> ArrayMesh:
	var warm := _mat("wood_warm", Color(0.36, 0.23, 0.13), 0.1, 0.78)
	var parts: Array = [
		_part_box(Vector3(0.72, 0.72, 0.72), Vector3(0, 0.36, 0), warm),
		_part_box(Vector3(0.78, 0.1, 0.78), Vector3(0, 0.66, 0), _gold()),
		_part_box(Vector3(0.78, 0.1, 0.78), Vector3(0, 0.14, 0), _gold()),
		_part_box(Vector3(0.42, 0.42, 0.42), Vector3(0.16, 0.9, 0.1), _mat("fabric_red", Color(0.58, 0.17, 0.13), 0.0, 0.9), Vector3(0, 18, 0)),
	]
	return _merged_mesh(parts, "district_crate_model")


func _fountain_mesh() -> ArrayMesh:
	var stone := _stone_light()
	var water := _mat("fountain_water", Color(0.08, 0.3, 0.38, 0.85), 0.35, 0.12, Color(0.06, 0.3, 0.4), 0.5, true)
	var parts: Array = [
		_part_cyl(2.05, 2.15, 0.24, Vector3(0, 0.12, 0), _stone_mid(), 20),
		_part_torus(1.72, 2.05, Vector3(0, 0.36, 0), stone, 20, 5),
		_part_cyl(1.62, 1.62, 0.05, Vector3(0, 0.34, 0), water, 20),
		_part_cyl(0.52, 0.72, 1.25, Vector3(0, 0.95, 0), stone, 12),
		_part_torus(0.66, 0.94, Vector3(0, 1.58, 0), _gold(), 16, 5),
		_part_sphere(0.42, Vector3(0, 2.05, 0), _gold_glow(), 12, 6),
		_part_cyl(0.04, 0.08, 0.75, Vector3(0, 2.62, 0), _gold_glow(), 6),
	]
	return _merged_mesh(parts, "bazaar_fountain_model")


func _grove_tree_mesh() -> ArrayMesh:
	var leaf := _mat("grove_leaf", Color(0.06, 0.28, 0.25), 0.1, 0.82)
	var star := _mat("star_violet", Color(0.58, 0.46, 0.92), 0.2, 0.3, Color(0.48, 0.34, 0.92), 1.8)
	var parts: Array = [
		_part_cyl(0.19, 0.34, 2.2, Vector3(0, 1.1, 0), _stone_light(), 6),
		_part_cyl(0.0, 1.35, 2.35, Vector3(0, 3.05, 0), leaf, 6),
		_part_cyl(0.0, 0.86, 1.9, Vector3(0, 4.35, 0), _teal_glow(), 6),
		_part_cyl(0.0, 0.14, 0.78, Vector3(0.52, 2.55, 0.14), star, 5, Vector3(0, 0, -46)),
		_part_cyl(0.0, 0.12, 0.66, Vector3(-0.46, 3.25, -0.2), star, 5, Vector3(0, 0, 42)),
	]
	return _merged_mesh(parts, "grove_tree_model")


func _grove_pillar_mesh() -> ArrayMesh:
	var parts: Array = [
		_part_cyl(0.42, 0.52, 0.34, Vector3(0, 0.17, 0), _stone_mid(), 8),
		_part_box(Vector3(0.28, 1.15, 0.28), Vector3(0, 0.9, 0), _stone_light()),
		_part_box(Vector3(0.46, 0.12, 0.46), Vector3(0, 1.53, 0), _gold()),
		_part_sphere(0.14, Vector3(0, 1.74, 0), _teal_glow(), 8, 4),
	]
	return _merged_mesh(parts, "grove_pillar_model")


func _pond_mesh() -> ArrayMesh:
	var water := _mat("pond_water", Color(0.05, 0.24, 0.32, 0.84), 0.35, 0.1, Color(0.05, 0.3, 0.4), 0.45, true)
	var parts: Array = [
		_part_cyl(3.1, 3.1, 0.05, Vector3(0, 0.025, 0), water, 28),
		_part_torus(3.1, 3.42, Vector3(0, 0.055, 0), _stone_light(), 28, 5),
		_part_sphere(0.34, Vector3(-2.3, 0.18, 1.1), _stone_mid(), 6, 3),
		_part_sphere(0.26, Vector3(2.35, 0.14, -1.0), _stone_light(), 6, 3),
		_part_sphere(0.16, Vector3(1.5, 0.16, 1.35), _teal_glow(), 6, 3),
	]
	return _merged_mesh(parts, "grove_pond_model")


func _bridge_mesh() -> ArrayMesh:
	var warm := _mat("wood_warm", Color(0.36, 0.23, 0.13), 0.1, 0.78)
	var parts: Array = [
		_part_box(Vector3(1.15, 0.14, 1.5), Vector3(0, 0.4, 0), warm),
		_part_box(Vector3(1.2, 0.14, 1.5), Vector3(-1.12, 0.33, 0), warm, Vector3(0, 0, -13)),
		_part_box(Vector3(1.2, 0.14, 1.5), Vector3(1.12, 0.33, 0), warm, Vector3(0, 0, 13)),
	]
	for sx in [-1.32, 1.32]:
		for sz in [-0.7, 0.7]:
			parts.append(_part_box(Vector3(0.13, 0.95, 0.13), Vector3(sx, 0.52, sz), _stone_light()))
	for sz in [-0.72, 0.72]:
		parts.append(_part_box(Vector3(2.95, 0.09, 0.09), Vector3(0, 0.98, sz), _gold()))
	return _merged_mesh(parts, "grove_bridge_model")


func _platform_mesh() -> ArrayMesh:
	var parts: Array = [
		_part_cyl(3.5, 3.5, 0.18, Vector3(0, 0.09, 0), _stone_mid(), 24),
		_part_torus(3.15, 3.42, Vector3(0, 0.19, 0), _teal_glow(), 24, 5),
		_part_torus(1.15, 1.32, Vector3(0, 0.19, 0), _gold(), 18, 5),
	]
	return _merged_mesh(parts, "grove_platform_model")


func _armillary_mesh() -> ArrayMesh:
	var star := _mat("star_violet", Color(0.58, 0.46, 0.92), 0.2, 0.3, Color(0.48, 0.34, 0.92), 1.8)
	var parts: Array = [
		_part_cyl(0.95, 1.08, 0.24, Vector3(0, 0.12, 0), _stone_mid(), 12),
		_part_cyl(0.45, 0.58, 1.05, Vector3(0, 0.76, 0), _stone_light(), 10),
		_part_torus(0.78, 0.92, Vector3(0, 1.62, 0), _gold_glow(), 20, 5, Vector3(0, 0, 0)),
		_part_torus(0.78, 0.92, Vector3(0, 1.62, 0), _gold_glow(), 20, 5, Vector3(90, 0, 0)),
		_part_torus(0.78, 0.92, Vector3(0, 1.62, 0), _gold_glow(), 20, 5, Vector3(0, 0, 90)),
		_part_sphere(0.27, Vector3(0, 1.62, 0), star, 10, 5),
		_part_cyl(0.0, 0.12, 0.58, Vector3(0, 2.25, 0), _gold(), 6),
	]
	return _merged_mesh(parts, "grove_armillary_model")


func _build_bazaar() -> void:
	var center := Vector3(24.5, 0.0, -14.0)
	var bazaar := Node3D.new()
	bazaar.name = "LumenBazaar"
	_root.add_child(bazaar)
	var paving := _mat("bazaar_paving", Color(0.09, 0.075, 0.065), 0.12, 0.82)
	_cylinder(bazaar, "BazaarPaving", 10.4, 10.4, 0.07, Vector3(center.x, -0.015, center.z), paving, 36, Vector3.ZERO, "bazaar_paving", false)
	_torus(bazaar, "BazaarRing", 9.55, 9.78, Vector3(center.x, 0.028, center.z), _gold(), 36, 5, Vector3.ZERO, "bazaar_ring", false)
	_box(bazaar, "BazaarPath", Vector3(6.8, 0.03, 2.2), Vector3(13.4, 0.015, -8.5), _stone_light(), Vector3.ZERO, "bazaar_path", false)

	var stall_positions := [
		Vector3(19.0, 0.0, -18.6),
		Vector3(24.5, 0.0, -21.6),
		Vector3(30.2, 0.0, -18.2),
		Vector3(29.6, 0.0, -7.6),
	]
	var stall_transforms: Array = []
	for position in stall_positions:
		var transform := _face_center_transform(position, center)
		stall_transforms.append(transform)
		var angle := rad_to_deg(transform.basis.get_euler().y)
		_add_collision_box(_terrain, "", Vector3(3.45, 2.5, 1.9), position + Vector3(0, 1.25, 0), angle)
	_multimesh(bazaar, "Stalls", _stall_mesh(), stall_transforms, true)

	_add_mi(bazaar, "Fountain", _fountain_mesh(), center, Vector3.ZERO, true)
	_add_collision_cylinder(_terrain, "", 2.15, 1.35, Vector3(center.x, 0.68, center.z))

	var bench_specs := [
		[Vector3(22.0, 0.0, -6.2), -40.0],
		[Vector3(29.2, 0.0, -9.8), 62.0],
		[Vector3(27.8, 0.0, -20.6), 132.0],
	]
	var bench_mesh := _bench_mesh()
	for index in range(bench_specs.size()):
		var position: Vector3 = bench_specs[index][0]
		var angle: float = float(bench_specs[index][1])
		_add_mi(bazaar, "Bench%d" % index, bench_mesh, position, Vector3(0, angle, 0), true)
		_add_collision_box(_terrain, "", Vector3(0.8, 1.0, 1.9), position + Vector3(0, 0.5, 0), angle)
	var crate_mesh := _crate_mesh()
	for spec in [[Vector3(17.8, 0.0, -21.5), 18.0], [Vector3(31.3, 0.0, -20.6), -22.0]]:
		_add_mi(bazaar, "Crate", crate_mesh, spec[0], Vector3(0, float(spec[1]), 0), true)
		_add_collision_box(_terrain, "", Vector3(0.85, 1.2, 0.85), spec[0] + Vector3(0, 0.6, 0), float(spec[1]))

	var arch := _add_mi(bazaar, "EntryArch", _arch_mesh(), Vector3(16.8, 0, -8.5), Vector3(0, 90, 0), true)
	_add_label(arch, "LUMEN BAZAAR", Vector3(0, 4.62, 0), 44, 0.006)
	for side in [-1.0, 1.0]:
		_add_collision_cylinder(_terrain, "", 0.32, 3.4, Vector3(16.8, 1.7, -8.5 + side * 1.68))


func _build_grove() -> void:
	var center := Vector3(-24.5, 0.0, -14.0)
	var grove := Node3D.new()
	grove.name = "StarfallGrove"
	_root.add_child(grove)
	var floor_mat := _mat("grove_floor", Color(0.03, 0.07, 0.065), 0.08, 0.9)
	_cylinder(grove, "GroveFloor", 10.6, 10.6, 0.07, Vector3(center.x, -0.015, center.z), floor_mat, 36, Vector3.ZERO, "grove_floor", false)
	_torus(grove, "GroveRing", 9.75, 9.98, Vector3(center.x, 0.028, center.z), _teal_glow(), 36, 5, Vector3.ZERO, "grove_ring", false)
	_box(grove, "GrovePath", Vector3(6.6, 0.03, 2.0), Vector3(-13.5, 0.015, -8.5), _stone_light(), Vector3.ZERO, "grove_path", false)

	var pond_center := Vector3(-28.8, 0.0, -8.2)
	_add_mi(grove, "Pond", _pond_mesh(), pond_center, Vector3.ZERO, false)
	_add_mi(grove, "Bridge", _bridge_mesh(), pond_center + Vector3(0, 0, 0.2), Vector3.ZERO, true)

	_add_mi(grove, "ObservatoryPlatform", _platform_mesh(), center, Vector3.ZERO, true)
	_add_mi(grove, "Armillary", _armillary_mesh(), center + Vector3(0, 0.18, 0), Vector3.ZERO, true)
	_add_collision_cylinder(_terrain, "", 1.25, 2.8, Vector3(center.x, 1.55, center.z))

	var tree_positions := [
		Vector3(-19.2, 0.0, -20.2),
		Vector3(-21.2, 0.0, -6.0),
		Vector3(-28.8, 0.0, -19.6),
		Vector3(-32.2, 0.0, -12.0),
		Vector3(-17.6, 0.0, -13.6),
		Vector3(-24.5, 0.0, -24.0),
		Vector3(-30.5, 0.0, -16.2),
	]
	var scales := [1.0, 0.9, 1.16, 0.95, 1.06, 0.88, 1.02]
	var tree_transforms: Array = []
	for index in range(tree_positions.size()):
		var position: Vector3 = tree_positions[index]
		var basis := Basis(Vector3.UP, deg_to_rad(float(index) * 137.0 + 25.0)).scaled(Vector3.ONE * float(scales[index]))
		tree_transforms.append(Transform3D(basis, position))
		_add_collision_cylinder(_terrain, "", 0.42, 2.4, position + Vector3(0, 1.2, 0))
	_multimesh(grove, "StarTrees", _grove_tree_mesh(), tree_transforms, true)

	var pillar_positions := [
		Vector3(-20.3, 0.0, -10.5),
		Vector3(-28.7, 0.0, -10.5),
		Vector3(-20.3, 0.0, -17.5),
		Vector3(-28.7, 0.0, -17.5),
	]
	var pillar_transforms: Array = []
	for position in pillar_positions:
		pillar_transforms.append(Transform3D(Basis.IDENTITY, position))
		_add_collision_cylinder(_terrain, "", 0.38, 1.8, position + Vector3(0, 0.9, 0))
	_multimesh(grove, "StonePillars", _grove_pillar_mesh(), pillar_transforms, true)

	var arch := _add_mi(grove, "EntryArch", _arch_mesh(), Vector3(-16.8, 0, -8.5), Vector3(0, 90, 0), true)
	_add_label(arch, "STARFALL GROVE", Vector3(0, 4.62, 0), 44, 0.006)
	for side in [-1.0, 1.0]:
		_add_collision_cylinder(_terrain, "", 0.32, 3.4, Vector3(-16.8, 1.7, -8.5 + side * 1.68))

	var lantern_positions := [
		Vector3(18.0, 0.0, -13.4),
		Vector3(17.2, 0.0, -20.6),
		Vector3(27.4, 0.0, -24.0),
		Vector3(32.6, 0.0, -14.0),
		Vector3(26.5, 0.0, -4.8),
		Vector3(-17.4, 0.0, -13.6),
		Vector3(-19.5, 0.0, -4.9),
		Vector3(-28.5, 0.0, -21.8),
		Vector3(-33.0, 0.0, -13.5),
		Vector3(-24.5, 0.0, -4.0),
	]
	var lantern_transforms: Array = []
	for position in lantern_positions:
		lantern_transforms.append(Transform3D(Basis.IDENTITY, position))
		_add_collision_cylinder(_terrain, "", 0.17, 1.5, position + Vector3(0, 0.75, 0))
	_multimesh(_root, "DistrictLanterns", _district_lantern_mesh(), lantern_transforms, false)


func _build_skyline() -> void:
	var sky_mat := _mat("skyline", Color(0.025, 0.035, 0.06), 0.2, 0.95, Color(0.04, 0.06, 0.12), 0.3)
	var heights := [9.0, 13.0, 18.0]
	var radii := [1.6, 2.0, 2.6]
	var segments := [6, 6, 8]
	var meshes: Array = []
	for index in range(3):
		var mesh := CylinderMesh.new()
		mesh.top_radius = 0.0
		mesh.bottom_radius = radii[index]
		mesh.height = heights[index]
		mesh.radial_segments = segments[index]
		mesh.rings = 1
		mesh.material = sky_mat
		meshes.append(mesh)
	for index in range(14):
		var angle := deg_to_rad(float(index) * 360.0 / 14.0 + 8.0)
		var radius := 33.0 + float((index * 7) % 13)
		var x := sin(angle) * radius
		var z := cos(angle) * radius
		var variant := index % 3
		var spire_height := float(heights[variant])
		_add_mi(_root, "Spire%d" % index, meshes[variant], Vector3(x, spire_height * 0.5 - 0.02, z), Vector3.ZERO, false)
		_add_collision_cylinder(_terrain, "", float(radii[variant]), spire_height, Vector3(x, spire_height * 0.5 - 0.02, z))


func _build_motes() -> void:
	var mat := _mat("mote", Color(1.0, 0.82, 0.45), 0.1, 0.4, Color(1.0, 0.72, 0.32), 2.2)
	var sphere := SphereMesh.new()
	sphere.radius = 0.055
	sphere.height = 0.11
	sphere.radial_segments = 6
	sphere.rings = 3
	sphere.material = mat
	var particles := CPUParticles3D.new()
	particles.name = "PlazaMotes"
	particles.amount = 36
	particles.lifetime = 7.0
	particles.preprocess = 3.0
	particles.lifetime_randomness = 0.35
	particles.emission_shape = CPUParticles3D.EMISSION_SHAPE_SPHERE
	particles.emission_sphere_radius = 13.0
	particles.direction = Vector3.UP
	particles.spread = 25.0
	particles.gravity = Vector3(0, 0.04, 0)
	particles.initial_velocity_min = 0.05
	particles.initial_velocity_max = 0.22
	particles.scale_amount_min = 0.6
	particles.scale_amount_max = 1.5
	particles.mesh = sphere
	particles.position = Vector3(0, 0.9, 0)
	particles.cast_shadow = GeometryInstance3D.SHADOW_CASTING_SETTING_OFF
	_root.add_child(particles)
