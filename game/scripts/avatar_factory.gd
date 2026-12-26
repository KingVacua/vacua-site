class_name AvatarFactory
extends RefCounted

## Builds the shared low-poly avatar model from primitives.
## Residents keep the small original model so the world stays inside budget.
## The player uses the detailed human model driven by CharacterProfile.


static func player_palette() -> Dictionary:
	return {
		"primary": Color(0.12, 0.17, 0.3),
		"secondary": Color(0.06, 0.08, 0.13),
		"accent": Color(0.88, 0.68, 0.32),
		"skin": Color(0.7, 0.57, 0.48),
		"visor": Color(0.38, 0.95, 0.92),
	}


static func build(parent: Node3D, palette: Dictionary, profile = null, combat_seconds: float = 0.0) -> Dictionary:
	if profile is Dictionary:
		return _build_human(parent, palette, profile, combat_seconds)
	return _build_simple(parent, palette)


static func _build_simple(parent: Node3D, palette: Dictionary) -> Dictionary:
	var model := Node3D.new()
	model.name = "Model"
	parent.add_child(model)

	var primary := _mat(palette.get("primary", Color(0.12, 0.16, 0.27)), 0.65, 0.15)
	var secondary := _mat(palette.get("secondary", Color(0.07, 0.09, 0.14)), 0.8, 0.05)
	var accent := _mat(palette.get("accent", Color(0.86, 0.65, 0.3)), 0.3, 0.75)
	var skin := _mat(palette.get("skin", Color(0.68, 0.55, 0.46)), 0.7, 0.0)
	var visor := _mat(palette.get("visor", Color(0.4, 0.95, 0.92)), 0.2, 0.1, palette.get("visor", Color(0.4, 0.95, 0.92)), 2.6)
	var halo := _mat(Color(1.0, 0.8, 0.36), 0.25, 0.7, Color(1.0, 0.7, 0.25), 2.8)

	var torso_mesh := CapsuleMesh.new()
	torso_mesh.radius = 0.27
	torso_mesh.height = 0.82
	torso_mesh.radial_segments = 8
	torso_mesh.rings = 3
	torso_mesh.material = primary
	_add_mesh(model, "Torso", torso_mesh, Vector3(0, 1.08, 0))

	var belt_mesh := CylinderMesh.new()
	belt_mesh.top_radius = 0.285
	belt_mesh.bottom_radius = 0.295
	belt_mesh.height = 0.1
	belt_mesh.radial_segments = 10
	belt_mesh.rings = 0
	belt_mesh.material = accent
	_add_mesh(model, "Belt", belt_mesh, Vector3(0, 0.77, 0))

	var leg_mesh := CapsuleMesh.new()
	leg_mesh.radius = 0.11
	leg_mesh.height = 0.68
	leg_mesh.radial_segments = 6
	leg_mesh.rings = 2
	leg_mesh.material = secondary
	var leg_l := _limb(model, "LegL", Vector3(-0.15, 0.68, 0), leg_mesh)
	var leg_r := _limb(model, "LegR", Vector3(0.15, 0.68, 0), leg_mesh)

	var arm_mesh := CapsuleMesh.new()
	arm_mesh.radius = 0.085
	arm_mesh.height = 0.6
	arm_mesh.radial_segments = 6
	arm_mesh.rings = 2
	arm_mesh.material = primary
	var arm_l := _limb(model, "ArmL", Vector3(-0.34, 1.33, 0), arm_mesh)
	var arm_r := _limb(model, "ArmR", Vector3(0.34, 1.33, 0), arm_mesh)

	var head_mesh := SphereMesh.new()
	head_mesh.radius = 0.235
	head_mesh.height = 0.47
	head_mesh.radial_segments = 12
	head_mesh.rings = 6
	head_mesh.material = skin
	var head := _add_mesh(model, "Head", head_mesh, Vector3(0, 1.64, 0))

	var hair_mesh := SphereMesh.new()
	hair_mesh.radius = 0.248
	hair_mesh.height = 0.34
	hair_mesh.radial_segments = 12
	hair_mesh.rings = 4
	hair_mesh.material = secondary
	_add_mesh(model, "Hair", hair_mesh, Vector3(0, 1.73, 0.02))

	var visor_mesh := BoxMesh.new()
	visor_mesh.size = Vector3(0.31, 0.085, 0.13)
	visor_mesh.material = visor
	_add_mesh(model, "Visor", visor_mesh, Vector3(0, 1.665, -0.175))

	var collar_mesh := TorusMesh.new()
	collar_mesh.inner_radius = 0.19
	collar_mesh.outer_radius = 0.265
	collar_mesh.rings = 12
	collar_mesh.ring_segments = 6
	collar_mesh.material = accent
	_add_mesh(model, "Collar", collar_mesh, Vector3(0, 1.42, 0))

	var anchor := Node3D.new()
	anchor.name = "AccessoryAnchor"
	anchor.position = Vector3(0, 1.98, 0)
	model.add_child(anchor)

	var halo_mesh := TorusMesh.new()
	halo_mesh.inner_radius = 0.19
	halo_mesh.outer_radius = 0.255
	halo_mesh.rings = 20
	halo_mesh.ring_segments = 6
	halo_mesh.material = halo
	var halo_node := _add_mesh(anchor, "GildedHalo", halo_mesh, Vector3.ZERO)
	anchor.visible = false

	return {
		"model": model,
		"torso": torso_mesh,
		"head": head,
		"leg_l": leg_l,
		"leg_r": leg_r,
		"arm_l": arm_l,
		"arm_r": arm_r,
		"accessory_anchor": anchor,
		"accessory": halo_node,
	}


static func _build_human(parent: Node3D, palette: Dictionary, profile: Dictionary, combat_seconds: float) -> Dictionary:
	var clean := CharacterProfile.sanitize(profile)
	var res := CharacterProfile.resolve(clean, combat_seconds)

	var model := Node3D.new()
	model.name = "Model"
	parent.add_child(model)

	var primary := _mat(palette.get("primary", Color(0.12, 0.17, 0.3)), 0.65, 0.12)
	var secondary := _mat(palette.get("secondary", Color(0.06, 0.08, 0.13)), 0.8, 0.04)
	var accent := _mat(palette.get("accent", Color(0.88, 0.68, 0.32)), 0.3, 0.75)
	var skin_col := CharacterProfile.skin_color(str(clean["skin"]))
	var hair_col := CharacterProfile.hair_color(str(clean["hair_color"]))
	var eye_col := CharacterProfile.eye_color(str(clean["eye_color"]))
	var skin := _mat(skin_col, 0.65, 0.0)
	var skin_shade := _mat(skin_col.darkened(0.12), 0.7, 0.0)
	var cheek_mat := _mat(skin_col.lightened(0.04).lerp(Color(0.82, 0.45, 0.4), 0.12), 0.7, 0.0)
	var hair := _mat(hair_col, 0.78, 0.0)
	var brow_mat := _mat(hair_col.darkened(0.3), 0.8, 0.0)
	var lip_mat := _mat(skin_col.darkened(0.16).lerp(Color(0.5, 0.2, 0.2), 0.15), 0.55, 0.0)
	var eye_white := _mat(Color(0.93, 0.92, 0.88), 0.35, 0.0)
	var iris := _mat(eye_col, 0.3, 0.0)
	var halo := _mat(Color(1.0, 0.8, 0.36), 0.25, 0.7, Color(1.0, 0.7, 0.25), 2.8)

	var height := float(res["height"])
	var head_h := float(res["head_height"])
	var head_w := float(res["head_width"])
	var hip_y := float(res["leg_length"])
	var torso_h := float(res["torso_length"])
	var shoulder_y := hip_y + torso_h
	var neck_h := float(res["neck_height"])
	var neck_r := float(res["neck_radius"])
	var head_bottom := shoulder_y + neck_h
	var head_cy := head_bottom + head_h * 0.5
	var head_top := head_bottom + head_h

	# Torso: pelvis, waist and chest with natural width ratios.
	var pelvis_h := torso_h * 0.24
	var abdomen_h := torso_h * 0.36
	var chest_h := torso_h * 0.42
	var overlap := 0.012
	var pelvis_bottom := hip_y - 0.02
	_add_cylinder(model, "Hips", Vector3(0, pelvis_bottom + pelvis_h * 0.5, 0), Vector3(float(res["hip_width"]), pelvis_h, float(res["hip_depth"])), primary)

	var abdomen_bottom := pelvis_bottom + pelvis_h - overlap
	var abdomen_top_w := (float(res["waist_width"]) + float(res["chest_width"])) * 0.5
	var abdomen_top_d := (float(res["waist_depth"]) + float(res["chest_depth"])) * 0.5
	var abdomen_ratio := ((float(res["waist_width"]) / abdomen_top_w) + (float(res["waist_depth"]) / abdomen_top_d)) * 0.5
	_add_cylinder(model, "Abdomen", Vector3(0, abdomen_bottom + abdomen_h * 0.5, 0), Vector3(abdomen_top_w, abdomen_h, abdomen_top_d), primary, abdomen_ratio)

	var chest_bottom := abdomen_bottom + abdomen_h - overlap
	var chest_top_w := float(res["shoulder_width"]) * 0.93
	var chest_top_d := float(res["chest_depth"]) * 1.02
	var chest_ratio := ((float(res["chest_width"]) / chest_top_w) + (float(res["chest_depth"]) / chest_top_d)) * 0.5
	_add_cylinder(model, "Chest", Vector3(0, chest_bottom + chest_h * 0.5, 0), Vector3(chest_top_w, chest_h, chest_top_d), primary, chest_ratio)

	var belt_y := pelvis_bottom + pelvis_h + abdomen_h * 0.08
	_add_cylinder(model, "Belt", Vector3(0, belt_y, 0), Vector3(float(res["hip_width"]) * 0.97, 0.042, float(res["hip_depth"]) * 0.99), accent, 0.98, 10)

	_add_cylinder(model, "Neck", Vector3(0, shoulder_y + neck_h * 0.5 - 0.012, 0), Vector3(neck_r * 2.0, neck_h + 0.035, neck_r * 2.0), skin, 1.0, 8)
	_add_cylinder(model, "Collar", Vector3(0, shoulder_y - 0.002, 0), Vector3(neck_r * 2.9, 0.028, neck_r * 2.7), accent, 0.92, 10)

	var upper_r := float(res["upper_arm_radius"])
	var shoulder_x := float(res["shoulder_width"]) * 0.5 - upper_r * 0.15
	_add_sphere(model, "ShoulderL", Vector3(-shoulder_x, shoulder_y - upper_r * 0.6, 0), Vector3(upper_r * 2.4, upper_r * 2.1, upper_r * 2.4), primary, 8, 4)
	_add_sphere(model, "ShoulderR", Vector3(shoulder_x, shoulder_y - upper_r * 0.6, 0), Vector3(upper_r * 2.4, upper_r * 2.1, upper_r * 2.4), primary, 8, 4)

	var arm_l := _build_arm(model, "ArmL", -1.0, res, primary, skin, accent)
	var arm_r := _build_arm(model, "ArmR", 1.0, res, primary, skin, accent)
	var leg_l := _build_leg(model, "LegL", -1.0, res, secondary, accent)
	var leg_r := _build_leg(model, "LegR", 1.0, res, secondary, accent)

	# Head and face.
	var head := _add_sphere(model, "Head", Vector3(0, head_cy, 0), Vector3(head_w, head_h * 0.96, head_w * 1.06), skin, 12, 6)
	_add_sphere(model, "EarL", Vector3(-head_w * 0.49, head_cy - head_h * 0.02, head_w * 0.02), Vector3(head_w * 0.10, head_h * 0.20, head_w * 0.13), skin_shade, 6, 3)
	_add_sphere(model, "EarR", Vector3(head_w * 0.49, head_cy - head_h * 0.02, head_w * 0.02), Vector3(head_w * 0.10, head_h * 0.20, head_w * 0.13), skin_shade, 6, 3)

	var jaw_cfg: Dictionary = CharacterProfile.JAW_SHAPE[str(clean["jaw"])]
	_add_sphere(model, "Jaw", Vector3(0, head_cy - head_h * float(jaw_cfg["drop"]), -head_w * 0.05), Vector3(head_w * float(jaw_cfg["width"]), head_h * 0.48, head_w * 0.92 * float(jaw_cfg["depth"])), skin, 10, 5)

	var cheek_cfg: Dictionary = CharacterProfile.CHEEK_SHAPE[str(clean["cheeks"])]
	for side in [-1.0, 1.0]:
		_add_sphere(
			model,
			"CheekL" if side < 0.0 else "CheekR",
			Vector3(side * head_w * 0.22, head_cy - head_h * 0.09 + head_h * float(cheek_cfg["lift"]), -head_w * 0.42),
			Vector3(head_w * float(cheek_cfg["width"]), head_h * float(cheek_cfg["height"]), head_w * float(cheek_cfg["depth"])),
			cheek_mat, 8, 4
		)

	var eye_cfg: Dictionary = CharacterProfile.EYE_SHAPE[str(clean["eyes"])]
	var eye_w := head_w * float(eye_cfg["width"])
	var eye_h := head_h * float(eye_cfg["height"])
	for side in [-1.0, 1.0]:
		var eye_name := "EyeL" if side < 0.0 else "EyeR"
		var eye_center := Vector3(side * head_w * 0.20, head_cy + head_h * 0.07, -head_w * 0.455)
		_add_sphere(model, eye_name, eye_center, Vector3(eye_w, eye_h, head_w * 0.07), eye_white, 8, 4)
		_add_sphere(model, eye_name + "Iris", Vector3(eye_center.x, eye_center.y, -head_w * 0.492), Vector3(eye_w * 0.48, eye_h * 0.85, head_w * 0.04), iris, 8, 4)

	var brow_cfg: Dictionary = CharacterProfile.BROW_SHAPE[str(clean["brows"])]
	for side in [-1.0, 1.0]:
		var brow := _add_box(
			model,
			"BrowL" if side < 0.0 else "BrowR",
			Vector3(side * head_w * 0.20, head_cy + head_h * 0.175, -head_w * 0.485),
			Vector3(head_w * float(brow_cfg["width"]), head_h * float(brow_cfg["height"]), head_w * 0.035),
			brow_mat
		)
		brow.rotation.z = float(brow_cfg["tilt"]) * (1.0 if side > 0.0 else -1.0)

	var mouth_cfg: Dictionary = CharacterProfile.MOUTH_SHAPE[str(clean["mouth"])]
	_add_sphere(model, "Mouth", Vector3(0, head_cy - head_h * 0.245, -head_w * 0.495), Vector3(head_w * float(mouth_cfg["width"]), head_h * float(mouth_cfg["height"]), head_w * 0.035), lip_mat, 8, 4)

	_add_sphere(model, "Hair", Vector3(0, head_cy + head_h * 0.27, head_w * 0.06), Vector3(head_w * 1.06, head_h * 0.64, head_w * 1.08), hair, 12, 5)
	match str(clean["hair"]):
		"short":
			_add_box(model, "Fringe", Vector3(0, head_cy + head_h * 0.30, -head_w * 0.40), Vector3(head_w * 0.78, head_h * 0.12, head_w * 0.18), hair)
		"bob":
			_add_sphere(model, "HairBack", Vector3(0, head_cy - head_h * 0.06, head_w * 0.18), Vector3(head_w * 1.10, head_h * 0.92, head_w * 0.64), hair, 10, 5)
		"tied":
			_add_sphere(model, "HairBun", Vector3(0, head_cy + head_h * 0.26, head_w * 0.48), Vector3(head_w * 0.42, head_h * 0.40, head_w * 0.42), hair, 8, 4)
		"long":
			_add_sphere(model, "HairLong", Vector3(0, head_cy - head_h * 0.25, head_w * 0.18), Vector3(head_w * 1.10, head_h * 1.35, head_w * 0.70), hair, 10, 5)

	var anchor := Node3D.new()
	anchor.name = "AccessoryAnchor"
	anchor.position = Vector3(0, head_top + 0.14, 0)
	model.add_child(anchor)

	var halo_mesh := TorusMesh.new()
	halo_mesh.inner_radius = 0.19
	halo_mesh.outer_radius = 0.255
	halo_mesh.rings = 20
	halo_mesh.ring_segments = 6
	halo_mesh.material = halo
	var halo_node := _add_mesh(anchor, "GildedHalo", halo_mesh, Vector3.ZERO)
	anchor.visible = false

	return {
		"model": model,
		"torso": chest_top_w,
		"head": head,
		"leg_l": leg_l,
		"leg_r": leg_r,
		"arm_l": arm_l,
		"arm_r": arm_r,
		"accessory_anchor": anchor,
		"accessory": halo_node,
		"resolved": res,
		"height": height,
	}


static func _build_arm(parent: Node3D, node_name: String, side: float, res: Dictionary, sleeve: Material, skin: Material, cuff: Material) -> Node3D:
	var upper_r := float(res["upper_arm_radius"])
	var fore_r := float(res["forearm_radius"])
	var arm_len := float(res["arm_length"])
	var upper_len := arm_len * 0.52
	var fore_len := arm_len * 0.40
	var hand_r := maxf(fore_r * 0.92, 0.030)
	var pivot := Node3D.new()
	pivot.name = node_name
	pivot.position = Vector3(side * (float(res["shoulder_width"]) * 0.5 - upper_r * 0.15), float(res["leg_length"]) + float(res["torso_length"]) - upper_r * 0.45, 0)
	parent.add_child(pivot)
	_add_capsule(pivot, "UpperArm", Vector3(0, -upper_len * 0.5, 0), upper_r, upper_len, sleeve, 8, 3)
	_add_capsule(pivot, "Forearm", Vector3(0, -(upper_len + fore_len * 0.5), 0), fore_r, fore_len, skin, 8, 3)
	_add_cylinder(pivot, "Cuff", Vector3(0, -upper_len + 0.018, 0), Vector3(upper_r * 2.15, 0.036, upper_r * 2.15), cuff, 0.96, 8)
	_add_sphere(pivot, "Hand", Vector3(0, -(upper_len + fore_len + hand_r * 0.45), -0.004), Vector3(hand_r * 1.7, hand_r * 2.0, hand_r * 1.4), skin, 8, 4)
	return pivot


static func _build_leg(parent: Node3D, node_name: String, side: float, res: Dictionary, cloth: Material, shoe: Material) -> Node3D:
	var thigh_r := float(res["thigh_radius"])
	var calf_r := float(res["calf_radius"])
	var hip_y := float(res["leg_length"])
	var foot_h := maxf(0.06, float(res["height"]) * 0.036)
	var usable := hip_y - foot_h
	var thigh_len := usable * 0.53
	var calf_len := usable * 0.45
	var pivot := Node3D.new()
	pivot.name = node_name
	pivot.position = Vector3(side * maxf(thigh_r * 1.02, float(res["hip_width"]) * 0.25), hip_y, 0)
	parent.add_child(pivot)
	_add_capsule(pivot, "Thigh", Vector3(0, -thigh_len * 0.5, 0), thigh_r, thigh_len, cloth, 8, 3)
	_add_capsule(pivot, "Calf", Vector3(0, -(thigh_len + calf_len * 0.5), 0), calf_r, calf_len, cloth, 8, 3)
	_add_box(pivot, "Foot", Vector3(0, -(hip_y - foot_h * 0.5), -foot_h * 0.55), Vector3(maxf(thigh_r * 1.9, 0.085), foot_h, foot_h * 3.7), shoe)
	return pivot


static func _limb(parent: Node3D, node_name: String, pos: Vector3, mesh: Mesh) -> Node3D:
	var pivot := Node3D.new()
	pivot.name = node_name
	pivot.position = pos
	parent.add_child(pivot)
	_add_mesh(pivot, "Mesh", mesh, Vector3(0, -0.28, 0))
	return pivot


static func _add_mesh(parent: Node3D, node_name: String, mesh: Mesh, pos: Vector3) -> MeshInstance3D:
	var node := MeshInstance3D.new()
	node.name = node_name
	node.mesh = mesh
	node.position = pos
	parent.add_child(node)
	return node


static func _add_cylinder(parent: Node3D, node_name: String, pos: Vector3, size: Vector3, material: Material, bottom_ratio: float = 1.0, segments: int = 10) -> MeshInstance3D:
	var mesh := CylinderMesh.new()
	mesh.top_radius = 0.5
	mesh.bottom_radius = 0.5 * clampf(bottom_ratio, 0.35, 1.0)
	mesh.height = 1.0
	mesh.radial_segments = segments
	mesh.rings = 0
	mesh.material = material
	var node := _add_mesh(parent, node_name, mesh, pos)
	node.scale = size
	return node


static func _add_sphere(parent: Node3D, node_name: String, pos: Vector3, size: Vector3, material: Material, segments: int = 10, rings_count: int = 4) -> MeshInstance3D:
	var mesh := SphereMesh.new()
	mesh.radius = 0.5
	mesh.height = 1.0
	mesh.radial_segments = segments
	mesh.rings = rings_count
	mesh.material = material
	var node := _add_mesh(parent, node_name, mesh, pos)
	node.scale = size
	return node


static func _add_capsule(parent: Node3D, node_name: String, pos: Vector3, radius: float, length: float, material: Material, segments: int = 8, rings_count: int = 3) -> MeshInstance3D:
	var mesh := CapsuleMesh.new()
	mesh.radius = radius
	mesh.height = maxf(length, radius * 2.0 + 0.005)
	mesh.radial_segments = segments
	mesh.rings = rings_count
	mesh.material = material
	return _add_mesh(parent, node_name, mesh, pos)


static func _add_box(parent: Node3D, node_name: String, pos: Vector3, size: Vector3, material: Material) -> MeshInstance3D:
	var mesh := BoxMesh.new()
	mesh.size = Vector3.ONE
	mesh.material = material
	var node := _add_mesh(parent, node_name, mesh, pos)
	node.scale = size
	return node


static func _mat(color: Color, roughness: float, metallic: float, emission := Color(0, 0, 0), energy := 0.0) -> StandardMaterial3D:
	var mat := StandardMaterial3D.new()
	mat.albedo_color = color
	mat.roughness = roughness
	mat.metallic = metallic
	if energy > 0.0:
		mat.emission_enabled = true
		mat.emission = emission
		mat.emission_energy_multiplier = energy
	return mat
