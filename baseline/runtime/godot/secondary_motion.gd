extends Node
## Opt-in adapter for a reviewed Godot scene. The imported GLB is never saved.
@export_file("*.json") var profile_path: String
@export var enable_on_ready := false

var simulator: SpringBoneSimulator3D
var skeleton: Skeleton3D
var cloth: SoftBody3D
var player: AnimationPlayer
var clip: StringName
var stop_seconds := 0.0
var pre_roll_seconds := 0.5
var contact_threshold_m := 0.005
var hem_speed_warning_m_s := 0.12
var tail_bones: Array[int] = []
var pin_ids: Array[int] = []
var pin_nodes: Array[Node3D] = []
var pin_offsets: Array[Vector3] = []
var colliders: Array[CollisionShape3D] = []
var hem_ids: Array[int] = []
var triangles := PackedInt32Array()
var vertices := PackedVector3Array()
var last_tips := PackedVector3Array()
var _contact_mask := 0
var _control_exceptions: Array[PhysicsBody3D] = []
var _ready_config := false

func pause_automatic_updates() -> void:
	set_physics_process(false)

func _ready() -> void:
	set_physics_process(false)
	if enable_on_ready:
		var problem := prepare()
		if not problem.is_empty():
			push_error(problem)
			return
		set_effects(true)
		set_physics_process(true)

func _physics_process(_dt: float) -> void:
	update_pins()

func _node(value: Variant) -> Node:
	if not value is String or value.is_empty():
		return null
	var path := NodePath(value)
	return get_node_or_null(path) if not path.is_absolute() else null

func _number(value: Variant, lo: float, hi: float) -> bool:
	return (value is float or value is int) and is_finite(float(value)) and value >= lo and value <= hi

func _index(value: Variant) -> bool:
	return _number(value, 0, vertices.size() - 1) and float(int(value)) == float(value)

func is_prepared() -> bool:
	return _ready_config

func resolve_review() -> String:
	if not FileAccess.file_exists(profile_path):
		return "Missing secondary-motion profile: " + profile_path
	var profile: Variant = JSON.parse_string(FileAccess.get_file_as_string(profile_path))
	if not profile is Dictionary or profile.get("version") != 1:
		return "Expected a version 1 secondary-motion profile."
	var review: Variant = profile.get("review")
	if not review is Dictionary:
		return "Expected a review object."
	player = _node(review.get("player")) as AnimationPlayer
	if player == null or not review.get("clip") is String or not player.has_animation(review.clip):
		return "Review must identify an existing AnimationPlayer and clip."
	clip = StringName(review.clip)
	var length := player.get_animation(clip).length
	var stop: Variant = review.get("stop_seconds")
	var preroll: Variant = review.get("pre_roll_seconds", 0.5)
	var depth: Variant = review.get("contact_threshold_m", 0.005)
	var speed: Variant = review.get("hem_speed_warning_m_s", 0.12)
	if not _number(stop, 0, length - 0.25) or not _number(preroll, 0, 5) or not _number(depth, 0.0001, 0.05) or not _number(speed, 0.001, 5):
		return "Invalid review limits. Leave at least 0.25 s of still pose after stop_seconds."
	stop_seconds = stop
	pre_roll_seconds = preroll
	contact_threshold_m = depth
	hem_speed_warning_m_s = speed
	return ""

func prepare() -> String:
	if _ready_config:
		return ""
	var problem := resolve_review()
	if not problem.is_empty():
		return problem
	var profile: Dictionary = JSON.parse_string(FileAccess.get_file_as_string(profile_path))
	var springs: Variant = profile.get("springs", [])
	var material: Variant = profile.get("cloth", {})
	if not springs is Array or not material is Dictionary:
		return "Expected springs array and cloth object."
	if springs.is_empty() and material.is_empty():
		return "Configure at least one effect."
	var chains: Array[Vector2i] = []
	var claimed := {}
	if not springs.is_empty():
		skeleton = _node(profile.get("skeleton")) as Skeleton3D
		if skeleton == null:
			return "Map the Skeleton3D for the spring chains."
		for sibling in skeleton.get_children():
			if sibling is SpringBoneSimulator3D:
				return "Use the adapter or an existing SpringBoneSimulator3D, not both."
		for entry in springs:
			if not entry is Dictionary or not entry.get("root") is String or not entry.get("tip") is String:
				return "Each spring must map root and tip bone names."
			var b := skeleton.find_bone(entry.root)
			var tip := skeleton.find_bone(entry.tip)
			if b < 0 or tip < 0 or b == tip or not _descends(tip, b):
				return "Spring tip must descend from its root: " + str(entry)
			var j := tip
			while j >= 0:
				if claimed.has(j):
					return "Spring chains must not share bones."
				claimed[j] = true
				if j == b:
					break
				j = skeleton.get_bone_parent(j)
			if not _number(entry.get("stiffness"), 0, 4) or not _number(entry.get("drag"), 0, 1) or not _number(entry.get("gravity", 0), 0, 4):
				return "Spring stiffness/drag/gravity out of profile range."
			chains.append(Vector2i(b, tip))
	if not material.is_empty():
		problem = _prepare_cloth(material)
		if not problem.is_empty():
			_clear_cloth()
			return problem
	if not chains.is_empty():
		simulator = SpringBoneSimulator3D.new()
		simulator.name = "SecondaryMotionSprings"
		simulator.influence = 0
		add_spring_chains(chains, springs)
		skeleton.add_child(simulator)
		simulator.modification_processed.connect(_sample_springs)
	_ready_config = true
	return ""

func _descends(tip: int, ancestor: int) -> bool:
	var bone := skeleton.get_bone_parent(tip)
	while bone >= 0:
		if bone == ancestor:
			return true
		bone = skeleton.get_bone_parent(bone)
	return false

func add_spring_chains(chains: Array[Vector2i], specs: Array) -> void:
	simulator.setting_count = chains.size()
	for i in chains.size():
		simulator.set_root_bone(i, chains[i].x)
		simulator.set_end_bone(i, chains[i].y)
		simulator.set_stiffness(i, specs[i].stiffness)
		simulator.set_drag(i, specs[i].drag)
		simulator.set_gravity(i, specs[i].get("gravity", 0))
		tail_bones.append(chains[i].y)

func _clear_cloth() -> void:
	cloth = null
	vertices.clear()
	triangles.clear()
	pin_ids.clear()
	pin_nodes.clear()
	pin_offsets.clear()
	colliders.clear()
	hem_ids.clear()

func _prepare_cloth(spec: Dictionary) -> String:
	if ProjectSettings.get_setting("physics/3d/physics_engine") != "Jolt Physics":
		return "Cloth requires the tested Jolt Physics backend."
	cloth = _node(spec.get("node")) as SoftBody3D
	if cloth == null or cloth.mesh == null or cloth.mesh.get_surface_count() != 1 or cloth.mesh.surface_get_primitive_type(0) != Mesh.PRIMITIVE_TRIANGLES:
		return "Map one SoftBody3D with a single triangulated surface."
	if not cloth.global_transform.is_equal_approx(Transform3D.IDENTITY) or not cloth.top_level:
		return "SoftBody3D must be top_level with identity world transform. Move the pins, not the mesh node."
	if not cloth.pinned_points.is_empty():
		return "Remove editor pins; the profile owns the pin setup."
	var surface := cloth.mesh.surface_get_arrays(0)
	if not surface[Mesh.ARRAY_VERTEX] is PackedVector3Array or not surface[Mesh.ARRAY_INDEX] is PackedInt32Array:
		return "Cloth requires indexed triangle data."
	vertices = surface[Mesh.ARRAY_VERTEX]
	triangles = surface[Mesh.ARRAY_INDEX]
	if triangles.size() < 3 or triangles.size() % 3 != 0:
		return "Invalid cloth triangle array."
	for i in triangles:
		if i < 0 or i >= vertices.size():
			return "Cloth index outside the surface."
	var pins: Variant = spec.get("pins")
	var bodies: Variant = spec.get("collision_shapes")
	var hem: Variant = spec.get("hem")
	if not pins is Array or pins.is_empty() or not bodies is Array or bodies.is_empty() or not hem is Array or hem.is_empty():
		return "Specify pins, collision_shapes, and free hem vertex IDs."
	for pin in pins:
		var anchor := _node(pin.get("anchor")) as Node3D if pin is Dictionary else null
		if anchor == null or not pin.get("vertices") is Array or pin.vertices.is_empty():
			return "Each pin group needs an anchor and a nonempty vertex list."
		if anchor is BoneAttachment3D:
			var attachment := anchor as BoneAttachment3D
			var rig := attachment.get_skeleton()
			if attachment.override_pose or rig == null or attachment.bone_idx < 0:
				return "Use a following BoneAttachment3D with a valid bone, not an overriding attachment."
		for id in pin.vertices:
			if not _index(id) or pin_ids.has(int(id)):
				return "Pin indices must be valid and unique."
			pin_ids.append(int(id))
			pin_nodes.append(anchor)
			pin_offsets.append(_anchor_world(anchor).affine_inverse() * vertices[int(id)])
	for id in hem:
		if not _index(id) or pin_ids.has(int(id)) or hem_ids.has(int(id)):
			return "Hem indices must be free, valid and unique."
		hem_ids.append(int(id))
	_contact_mask = 0
	for path in bodies:
		var shape := _node(path) as CollisionShape3D
		if shape == null or shape.disabled or not shape.shape is SphereShape3D or not shape.get_parent() is AnimatableBody3D:
			return "Cloth contact evidence accepts enabled spherical shapes on AnimatableBody3D."
		var body := shape.get_parent() as AnimatableBody3D
		if cloth.get_collision_exceptions().has(body):
			return "A configured cloth collider already has a collision exception."
		if body.sync_to_physics or body.collision_layer == 0 or not shape.global_basis.get_scale().is_equal_approx(Vector3.ONE) or colliders.has(shape):
			return "Spheres require unique shapes, unit scale, a dedicated layer and sync_to_physics off."
		_contact_mask |= body.collision_layer
		colliders.append(shape)
	for id in pin_ids:
		cloth.set_point_pinned(id, true)
	return ""

func set_effects(enabled: bool) -> void:
	assert(_ready_config)
	if simulator != null:
		simulator.active = enabled
		simulator.influence = 1.0 if enabled else 0.0
		simulator.reset()
	if cloth != null:
		cloth.collision_mask = _contact_mask if enabled else 0
		if enabled:
			for body in _control_exceptions:
				if is_instance_valid(body):
					cloth.remove_collision_exception_with(body)
			_control_exceptions.clear()
		else:
			for shape in colliders:
				var body := shape.get_parent() as AnimatableBody3D
				if not _control_exceptions.has(body):
					cloth.add_collision_exception_with(body)
					_control_exceptions.append(body)

func update_pins() -> void:
	if cloth == null:
		return
	for i in pin_ids.size():
		PhysicsServer3D.soft_body_move_point(cloth.get_physics_rid(), pin_ids[i], pin_target(i))

func _anchor_world(anchor: Node3D) -> Transform3D:
	# A BoneAttachment3D node's cached transform may update after the pin write.
	# Compute its followed pose directly from the current animated skeleton instead.
	if anchor is BoneAttachment3D:
		var attachment := anchor as BoneAttachment3D
		var rig := attachment.get_skeleton()
		return rig.global_transform * rig.get_bone_global_pose(attachment.bone_idx)
	return anchor.global_transform

func pin_target(i: int) -> Vector3:
	return _anchor_world(pin_nodes[i]) * pin_offsets[i]

func authored_tip_positions() -> PackedVector3Array:
	var out := PackedVector3Array()
	for i in tail_bones:
		out.append(skeleton.to_global(skeleton.get_bone_global_pose(i).origin))
	return out

func _sample_springs() -> void:
	last_tips = authored_tip_positions()
