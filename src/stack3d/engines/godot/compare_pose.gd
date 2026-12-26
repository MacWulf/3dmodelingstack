extends SceneTree
# Import both artifacts through the same native GLTFDocument path.
func _initialize():
    call_deferred("_run")

func fail(message: String):
    printerr(message)
    quit(2)

func read_asset(path: String, clip: String) -> Array:
    var doc := GLTFDocument.new()
    var state := GLTFState.new()
    if doc.append_from_file(path, state, GLTFDocument.IMPORT_FLAG_FORCE_DISABLE_MESH_COMPRESSION) != OK:
        return []
    var scene := doc.generate_scene(state, 120.0, false, false)
    if scene == null:
        return []
    root.add_child(scene)
    var skeletons := scene.find_children("*", "Skeleton3D", true, false)
    var players := scene.find_children("*", "AnimationPlayer", true, false).filter(func(p): return p.has_animation(clip))
    if skeletons.size() != 1 or players.size() != 1:
        return []
    return [skeletons[0], players[0]]

func angle(q: Quaternion, p: Quaternion) -> float:
    var d := q.normalized().inverse() * p.normalized()
    return rad_to_deg(2.0 * atan2(Vector3(d.x, d.y, d.z).length(), absf(d.w)))

func morph_tracks(player: AnimationPlayer, clip: String) -> Dictionary:
    var animation := player.get_animation(clip)
    var result := {}
    for i in animation.get_track_count():
        if animation.track_get_type(i) != Animation.TYPE_BLEND_SHAPE:
            continue
        var path := animation.track_get_path(i)
        var mesh := player.get_node(player.root_node).get_node_or_null(NodePath(String(path.get_concatenated_names()))) as MeshInstance3D
        if mesh == null or path.get_subname_count() != 1 or result.has(path):
            return {"error": true}
        var index := mesh.find_blend_shape_by_name(path.get_subname(0))
        if index < 0:
            return {"error": true}
        result[path] = [mesh, index]
    return result


func _run():
    var args := OS.get_cmdline_user_args()
    if args.size() != 4:
        fail("Expected: reference.glb candidate.glb clip report.json")
        return
    var a := read_asset(args[0], args[2])
    var b := read_asset(args[1], args[2])
    if a.is_empty() or b.is_empty():
        fail("Native import did not yield one skeleton and one player with the requested clip in each asset")
        return
    var sa: Skeleton3D = a[0]
    var sb: Skeleton3D = b[0]
    var pa: AnimationPlayer = a[1]
    var pb: AnimationPlayer = b[1]
    var ma := morph_tracks(pa, args[2])
    var mb := morph_tracks(pb, args[2])
    if ma.has("error") or mb.has("error") or ma.size() != mb.size() or not ma.has_all(mb.keys()):
        fail("Changed or unresolved blend shape tracks")
        return
    var max_morph := 0.0
    var la := pa.get_animation(args[2]).length
    var lb := pb.get_animation(args[2]).length
    if la <= 0 or lb <= 0 or sa.get_bone_count() == 0 or sa.get_bone_count() != sb.get_bone_count():
        fail("Non-empty matching rig and nonzero clip durations required")
        return
    var pairs: Array[int] = []
    for i in sa.get_bone_count():
        var name_a := sa.get_bone_name(i)
        var j := sb.find_bone(name_a)
        if j < 0:
            fail("Missing joint: " + name_a)
            return
        var parent_a := sa.get_bone_parent(i)
        var parent_b := sb.get_bone_parent(j)
        if (parent_a == -1) != (parent_b == -1) or (parent_a != -1 and sa.get_bone_name(parent_a) != sb.get_bone_name(parent_b)):
            fail("Different skeleton parent for joint: " + name_a)
            return
        if not sa.get_bone_rest(i).is_equal_approx(sb.get_bone_rest(j)):
            fail("Different bind rest transform for joint: " + name_a)
            return
        pairs.append(j)
    # Dense sampling plus endpoints. Cap runtime; report actual spacing.
    var intervals := clampi(ceili(maxf(la, lb) * 120.0), 16, 7200)
    var max_rotation := 0.0
    var max_position := 0.0
    var max_scale := 0.0
    var worst_rotation_joint := ""
    var worst_rotation_time := 0.0
    pa.play(args[2])
    pb.play(args[2])
    for step in range(intervals + 1):
        var phase := float(step) / intervals
        pa.seek(phase * la, true)
        pb.seek(phase * lb, true)
        for path in ma:
            var weight_a: float = ma[path][0].get_blend_shape_value(ma[path][1])
            var weight_b: float = mb[path][0].get_blend_shape_value(mb[path][1])
            if not is_finite(weight_a) or not is_finite(weight_b):
                fail("Non-finite blend shape weight")
                return
            max_morph = maxf(max_morph, absf(weight_a - weight_b))
        for i in sa.get_bone_count():
            var j := pairs[i]
            var rotation := angle(sa.get_bone_pose_rotation(i), sb.get_bone_pose_rotation(j))
            var position := sa.get_bone_pose_position(i).distance_to(sb.get_bone_pose_position(j))
            var scale := sa.get_bone_pose_scale(i).distance_to(sb.get_bone_pose_scale(j))
            if not is_finite(rotation) or not is_finite(position) or not is_finite(scale):
                fail("Non-finite pose for joint: " + sa.get_bone_name(i))
                return
            if rotation > max_rotation:
                max_rotation = rotation
                worst_rotation_joint = sa.get_bone_name(i)
                worst_rotation_time = phase * la
            max_position = maxf(max_position, position)
            max_scale = maxf(max_scale, scale)
    var f := FileAccess.open(args[3], FileAccess.WRITE)
    if f == null:
        fail("Cannot write pose report")
        return
    f.store_string(JSON.stringify({
        "clip": args[2], "reference_duration_s": la, "candidate_duration_s": lb,
        "morph_tracks": ma.size(), "morph_difference": max_morph,
        "duration_difference_s": absf(la-lb),
        "rotation_difference_deg": max_rotation, "position_difference": max_position,
        "scale_difference": max_scale, "worst_rotation_joint": worst_rotation_joint,
        "worst_rotation_time_s": worst_rotation_time, "joints": pairs.size(),
        "pose_samples": intervals + 1, "sample_gap_s": maxf(la,lb)/intervals
    }))
    f.close()
    quit()
