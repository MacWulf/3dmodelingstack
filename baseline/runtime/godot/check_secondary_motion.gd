extends SceneTree
## Report-only paired runtime preview. Use an isolated review scene, not a game scene with side effects.
var output := ""
var review_scene: PackedScene

func _initialize() -> void:
	call_deferred("_run")

func _fail(reason: String) -> void:
	printerr(reason)
	quit(2)

func _run() -> void:
	var args := OS.get_cmdline_user_args()
	if args.size() != 3 or not args[0].begins_with("res://") or FileAccess.file_exists(args[1]) or not args[2] in ["60", "120"]:
		_fail("Usage: -- res://review.tscn NEW_REPORT.json 60|120")
		return
	output = args[1]
	var hz := int(args[2])
	Engine.physics_ticks_per_second = hz
	review_scene = load(args[0]) as PackedScene
	if review_scene == null:
		_fail("Review scene not found.")
		return
	var control: Dictionary = await _trial(false, hz)
	if control.has("error"):
		_fail(control.error)
		return
	var active: Dictionary = await _trial(true, hz)
	if active.has("error"):
		_fail(active.error)
		return
	if active.anchors.size() != control.anchors.size() or active.tips.size() != control.tips.size():
		_fail("A/B sample counts disagree.")
		return
	var motion_changed := false
	for i in active.anchors.size():
		if not active.anchors[i].is_equal_approx(control.anchors[i]):
			motion_changed = true
			break
	if motion_changed:
		_fail("The recorded contact drivers differ between A/B runs.")
		return
	var n_spr: int = active.get("spring_chains", 0)
	var peak := []
	var late := []
	for i in n_spr:
		var max_delta := 0.0
		var final_delta := 0.0
		for j in active.tips.size():
			var delta: float = active.tips[j][i].distance_to(control.tips[j][i])
			max_delta = maxf(max_delta, delta)
			if j >= active.tips.size() - hz / 4.0:
				final_delta = maxf(final_delta, delta)
		peak.append(max_delta)
		late.append(final_delta)
	var warnings: Array[String] = ["A geometry report cannot approve the look or contact outside the configured spheres."]
	if active.has("contact"):
		if active.contact.peak_pin_error_m > 0.001:
			warnings.append("Cloth pin positions diverge by more than 1 mm.")
		if active.contact.frames_over_threshold > 0:
			warnings.append("Cloth exceeds the configured penetration threshold.")
		if active.contact.hem_rms_after_stop_m_s > active.hem_warning:
			warnings.append("Cloth is still moving above the configured speed near the end of the clip.")
		if control.contact.frames_over_threshold == 0:
			warnings.append("The control never exceeded the threshold; a stronger contact stress test may be needed.")
	if n_spr > 0 and peak.max() < 0.001:
		warnings.append("Spring motion was not meaningfully exercised; verify the driver and center.")
	var result := {
		"status": "review", "clip": active.clip, "samples_per_trial": active.tips.size(),
		"simulation_hz": hz, "godot": Engine.get_version_info().string,
		"physics_engine": ProjectSettings.get_setting("physics/3d/physics_engine"),
		"spring_tip_peak_delta_m": peak, "spring_tip_late_delta_m": late, "warnings": warnings
	}
	if active.has("contact"):
		result["control"] = control.contact
		result["enabled"] = active.contact
	var f := FileAccess.open(output, FileAccess.WRITE)
	if f == null:
		_fail("Cannot write report: " + output)
		return
	f.store_string(JSON.stringify(result, "\t") + "\n")
	f.close()
	print("REVIEW ONLY: ", output)
	quit(0)

func _trial(enabled: bool, hz: int) -> Dictionary:
	var fixture := review_scene.instantiate()
	var adapter = fixture.get_node_or_null("SecondaryMotion")
	if adapter == null or not adapter.has_method("prepare"):
		fixture.free()
		return {"error": "The review scene needs a direct SecondaryMotion adapter child."}
	if adapter.enable_on_ready:
		fixture.free()
		return {"error": "Leave enable_on_ready off in the isolated review scene."}
	root.add_child(fixture)
	var problem: String = adapter.resolve_review()
	if not problem.is_empty():
		fixture.queue_free()
		return {"error": problem}
	adapter.pause_automatic_updates()
	var player: AnimationPlayer = adapter.player
	var clip: StringName = adapter.clip
	var length := player.get_animation(clip).length
	var samples := ceili(length * hz) + 1
	if samples < 2 or samples > 7200:
		fixture.queue_free()
		return {"error": "Invalid clip length for preview (2 to 7200 sampled poses)."}
	player.callback_mode_process = AnimationMixer.ANIMATION_CALLBACK_MODE_PROCESS_MANUAL
	player.play(clip)
	player.seek(0, true, true)
	problem = adapter.prepare()
	if not problem.is_empty() or not adapter.is_prepared():
		fixture.queue_free()
		return {"error": problem if not problem.is_empty() else "Adapter preparation did not finish."}
	if adapter.skeleton != null:
		adapter.skeleton.modifier_callback_mode_process = Skeleton3D.MODIFIER_CALLBACK_MODE_PROCESS_MANUAL
	adapter.set_effects(enabled)
	var tips := []
	var anchors := PackedVector3Array()
	var peak_depth := 0.0
	var peak_pin_error := 0.0
	var first_pin_error := 0.0
	var over := 0
	var sum_speed := 0.0
	var n_speed := 0
	var previous := PackedVector3Array()
	var first_hem := PackedVector3Array()
	var hem_peak_travel := 0.0
	var pre_roll := maxi(2, roundi(adapter.pre_roll_seconds * hz))
	var tail_start := maxf(adapter.stop_seconds, length - 0.25)
	for step in range(-pre_roll, samples):
		await physics_frame
		if step > -pre_roll:
			if step >= 0:
				if adapter.skeleton == null:
					tips.append(PackedVector3Array())
				elif enabled:
					tips.append(adapter.last_tips.duplicate())
				else:
					tips.append(adapter.authored_tip_positions())
				if tips.back().size() != adapter.tail_bones.size():
					fixture.queue_free()
					return {"error": "Spring modifier did not produce the configured sample."}
				for p in tips.back():
					if not p.is_finite():
						fixture.queue_free()
						return {"error": "Non-finite spring sample."}
				if adapter.cloth != null:
					var sample := _cloth_sample(adapter)
					if sample.is_empty():
						fixture.queue_free()
						return {"error": "Non-finite cloth sample."}
					anchors.append_array(sample.centers)
					peak_depth = maxf(peak_depth, sample.depth)
					peak_pin_error = maxf(peak_pin_error, sample.pin_error)
					if step == 0:
						first_pin_error = sample.first_pose_error
						first_hem = sample.hem
					for j in first_hem.size():
						hem_peak_travel = maxf(hem_peak_travel, first_hem[j].distance_to(sample.hem[j]))
					if sample.depth > adapter.contact_threshold_m:
						over += 1
					if float(step - 1) / hz >= tail_start and not previous.is_empty():
						for i in sample.hem.size():
							sum_speed += sample.hem[i].distance_squared_to(previous[i]) * hz * hz
							n_speed += 1
					previous = sample.hem
		if step < samples - 1:
			player.seek(minf(length, float(maxi(step + 1, 0)) / hz), true, true)
			if adapter.skeleton != null:
				adapter.skeleton.advance(1.0 / hz)
			adapter.update_pins()
			await process_frame
	var r := {"clip": String(clip), "anchors": anchors, "tips": tips, "spring_chains": adapter.tail_bones.size()}
	if adapter.cloth != null:
		r["contact"] = {"peak_penetration_m": peak_depth, "frames_over_threshold": over,
			"threshold_m": adapter.contact_threshold_m, "peak_pin_error_m": peak_pin_error, "first_pose_pin_shift_m": first_pin_error,
			"hem_peak_travel_m": hem_peak_travel, "hem_rms_after_stop_m_s": sqrt(sum_speed / maxi(1,n_speed)), "hem_speed_samples": n_speed}
		r["hem_warning"] = adapter.hem_speed_warning_m_s
	fixture.queue_free()
	await process_frame
	return r

func _cloth_sample(adapter) -> Dictionary:
	var centers := PackedVector3Array()
	var verts := PackedVector3Array()
	var rid: RID = adapter.cloth.get_physics_rid()
	for i in adapter.vertices.size():
		var p := PhysicsServer3D.soft_body_get_point_global_position(rid, i)
		if not p.is_finite():
			return {}
		verts.append(p)
	var hem := PackedVector3Array()
	for i in adapter.hem_ids:
		hem.append(verts[i])
	var pin_error := 0.0
	var first_pose_error := 0.0
	for i in adapter.pin_ids.size():
		var expected: Vector3 = adapter.pin_target(i)
		first_pose_error = maxf(first_pose_error, verts[adapter.pin_ids[i]].distance_to(adapter.vertices[adapter.pin_ids[i]]))
		centers.append(expected)
		pin_error = maxf(pin_error, expected.distance_to(verts[adapter.pin_ids[i]]))
	var depth := 0.0
	for collider in adapter.colliders:
		var body := collider.get_parent() as AnimatableBody3D
		var tr: Transform3D = PhysicsServer3D.body_get_state(body.get_rid(), PhysicsServer3D.BODY_STATE_TRANSFORM)
		var center: Vector3 = tr * collider.position
		if not center.is_finite():
			return {}
		centers.append(center)
		var radius: float = collider.shape.radius
		var nearest := radius
		for j in range(0, adapter.triangles.size(), 3):
			var a: Vector3 = verts[adapter.triangles[j]]
			var b: Vector3 = verts[adapter.triangles[j + 1]]
			var c: Vector3 = verts[adapter.triangles[j + 2]]
			nearest = minf(nearest, center.distance_to(_closest(center, a, b, c)))
		depth = maxf(depth, radius - nearest)
	return {"depth": depth, "hem": hem, "centers": centers, "pin_error": pin_error, "first_pose_error": first_pose_error}

func _closest(p: Vector3, a: Vector3, b: Vector3, c: Vector3) -> Vector3:
	# Projection onto a nondegenerate face, otherwise onto its nearest edge.
	var u := b - a
	var v := c - a
	var w := p - a
	var d := u.cross(v).length_squared()
	if d > 1e-20:
		var uu := u.dot(u)
		var vv := v.dot(v)
		var uv := u.dot(v)
		var s := (u.dot(w) * vv - v.dot(w) * uv) / d
		var t := (v.dot(w) * uu - u.dot(w) * uv) / d
		if s >= 0 and t >= 0 and s + t <= 1:
			return a + s * u + t * v
	var best := a
	for edge in [[a,b],[b,c],[c,a]]:
		var q := Geometry3D.get_closest_point_to_segment(p,edge[0],edge[1])
		if q.distance_squared_to(p) < best.distance_squared_to(p):
			best = q
	return best
