class_name AvatarFactory
extends RefCounted

## Builds the shared low-poly avatar model from primitives.
## Used at runtime for the player and by the world builder for residents.
## Kept small on purpose: one avatar stays under about 2,500 triangles.

static func build(parent: Node3D, palette: Dictionary) -> Dictionary:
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
