extends SceneTree
# Generates a spring chain and cloth rectangle in a disposable Godot test project.
func _initialize() -> void:
	call_deferred("_build")

func _build() -> void:
	var scene := Node3D.new()
	scene.name = "Fixture"
	root.add_child(scene)
	var zero_gravity := "gravity" in OS.get_cmdline_user_args()
	if zero_gravity:
		add_gravity_area(scene)
	var skeleton := Skeleton3D.new()
	skeleton.name = "Skeleton"
	if "scaled" in OS.get_cmdline_user_args():
		skeleton.scale = Vector3.ONE * 0.25
	scene.add_child(skeleton)
	skeleton.owner = scene
	for i in 3:
		skeleton.add_bone(["base", "joint", "tip"][i])
		skeleton.set_bone_parent(i, i - 1)
		skeleton.set_bone_rest(i, Transform3D(Basis.IDENTITY, Vector3(0, 0.19 if i else 0, 0)))
	skeleton.add_bone("waist")
	skeleton.reset_bone_poses()
	var anchor := BoneAttachment3D.new()
	anchor.name = "Anchor"
	anchor.bone_name = "waist"
	skeleton.add_child(anchor)
	anchor.owner = scene
	var p := PackedVector3Array()
	var ix := PackedInt32Array()
	for y in 11:
		for x in 11:
			p.append(Vector3(-0.4 + x * 0.08, 1.0 - y * 0.08, 0))
	for y in 10:
		for x in 10:
			var j := y * 11 + x
			ix.append_array([j,j+11,j+1,j+1,j+11,j+12])
	var arr := []
	arr.resize(Mesh.ARRAY_MAX)
	arr[Mesh.ARRAY_VERTEX] = p
	arr[Mesh.ARRAY_INDEX] = ix
	var mesh := ArrayMesh.new()
	mesh.add_surface_from_arrays(Mesh.PRIMITIVE_TRIANGLES,arr)
	var cloth := SoftBody3D.new()
	cloth.name = "Panel"
	cloth.top_level = true
	cloth.mesh = mesh
	cloth.collision_layer = 1
	cloth.collision_mask = 0
	cloth.simulation_precision = 16
	cloth.linear_stiffness = 0.78
	cloth.damping_coefficient = 0.92
	scene.add_child(cloth)
	cloth.owner = scene
	var driver := AnimatableBody3D.new()
	driver.name = "Driver"
	driver.collision_layer = 2
	driver.sync_to_physics = false
	driver.position = Vector3(0,0.5,0.43)
	scene.add_child(driver)
	driver.owner = scene
	var shape := CollisionShape3D.new()
	shape.name = "Sphere"
	var r := SphereShape3D.new()
	r.radius = .168
	shape.shape = r
	driver.add_child(shape)
	shape.owner = scene
	var adapter := Node.new()
	adapter.name = "SecondaryMotion"
	adapter.set_script(load("res://secondary_motion.gd"))
	adapter.profile_path = "res://spec.json"
	scene.add_child(adapter)
	adapter.owner = scene
	var player := AnimationPlayer.new()
	player.name = "Player"
	scene.add_child(player)
	player.owner = scene
	var animation := Animation.new()
	animation.length = 3.3
	var t := animation.add_track(Animation.TYPE_POSITION_3D)
	animation.track_set_path(t, NodePath("Driver"))
	for k in [[0., .43], [.75, .43], [1.32, -.14], [1.44, -.14], [1.86, .43], [3.3, .43]]:
		animation.position_track_insert_key(t,k[0],Vector3(0, .51, .43 if zero_gravity else k[1]))
	t = animation.add_track(Animation.TYPE_POSITION_3D)
	animation.track_set_path(t, NodePath("Skeleton:waist"))
	for k in [[0., .12], [.55, .12], [1.02, .22], [1.5, .01], [1.86, .12], [3.3, .12]]:
		animation.position_track_insert_key(t,k[0],Vector3(.12 if zero_gravity else k[1],0,0))
	t = animation.add_track(Animation.TYPE_POSITION_3D)
	animation.track_set_path(t, NodePath("Skeleton:base"))
	for k in [[0., 0.], [.5, 0.], [1.0, .32], [1.35, .29], [1.86, .10], [3.3, .10]]:
		animation.position_track_insert_key(t,k[0],Vector3(k[1],0,0))
	var lib := AnimationLibrary.new()
	lib.add_animation("stress",animation)
	player.add_animation_library("",lib)
	var profile := {
		"version": 1, "skeleton": "../Skeleton",
		"springs": [{"root":"base","tip":"tip","stiffness":0.55,"drag":0.38}],
		"cloth": {"node":"../Panel", "pins":[{"anchor":"../Skeleton/Anchor","vertices":range(0,11)}],
			"collision_shapes":["../Driver/Sphere"],"hem":range(110,121)},
		"review": {"player":"../Player", "clip":"stress","stop_seconds":1.90}
	}
	var f := FileAccess.open("res://spec.json", FileAccess.WRITE)
	f.store_string(JSON.stringify(profile))
	f.close()
	var pack := PackedScene.new()
	assert(pack.pack(scene) == OK)
	assert(ResourceSaver.save(pack,"res://fixture.tscn") == OK)
	if "scaled" in OS.get_cmdline_user_args():
		assert(adapter.prepare() == "")
		var tips: PackedVector3Array = adapter.authored_tip_positions()
		assert(tips[0].is_equal_approx(Vector3(0, .095, 0)))
		print("Scaled skeleton authored tip sampled in world meters")
	quit()


func add_gravity_area(scene: Node3D) -> void:
	var field := Area3D.new()
	field.name = "GravityField"
	field.collision_layer = 0
	field.collision_mask = 1
	field.gravity_space_override = Area3D.SPACE_OVERRIDE_REPLACE
	field.gravity = 0.0
	scene.add_child(field)
	field.owner = scene
	var volume := CollisionShape3D.new()
	volume.name = "Volume"
	var box := BoxShape3D.new()
	box.size = Vector3(8, 8, 8)
	volume.shape = box
	field.add_child(volume)
	volume.owner = scene
