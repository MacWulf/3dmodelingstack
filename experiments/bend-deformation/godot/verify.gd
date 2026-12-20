extends SceneTree
func _initialize():
    call_deferred("_run")
func reject(message):
    push_error(message)
    quit(2)
func fetch(name_):
    var doc=GLTFDocument.new()
    var state=GLTFState.new()
    assert(doc.append_from_file(ProjectSettings.globalize_path("res://"+name_+".glb"),state) == OK)
    var scene=doc.generate_scene(state,24.0,false,false)
    root.add_child(scene)
    return [scene.find_children("*","MeshInstance3D",true,false)[0],scene.find_children("*","AnimationPlayer",true,false)[0],scene.find_children("*","Skeleton3D",true,false)]
func choose(p:AnimationPlayer,target: String):
    for name_ in p.get_animation_list():
        var a=p.get_animation(name_)
        for i in a.get_track_count():
            if str(a.track_get_path(i)).contains(target):
                return name_
    return ""
func _run():
    var elbow=fetch("elbow")
    var pel:AnimationPlayer=elbow[1]
    var el:MeshInstance3D=elbow[0]
    var direct=fetch("tube-direct")
    var baked=fetch("tube-baked")
    var t:MeshInstance3D=baked[0]
    var pt:AnimationPlayer=baked[1]
    var elbow_clip=choose(pel,"Elbow correct 90")
    var tube_clip=choose(pt,"At frame 19")
    if elbow_clip=="" or tube_clip=="" or direct[0].get_blend_shape_count()!=0:
        reject("Expected tracks not found")
        return
    pel.play(elbow_clip)
    pt.play(tube_clip)
    var rows=[]
    for f in [1,10,19,25]:
        pel.seek(f/24.0,true)
        var a:Skeleton3D=elbow[2][0]
        var q:Quaternion=a.get_bone_pose_rotation(a.find_bone("fore"))
        var deg=rad_to_deg(2*atan2(Vector3(q.x,q.y,q.z).length(),absf(q.w)))
        pt.seek(f/24.0,true)
        rows.push_back([f,deg,el.get_blend_shape_value(0),t.get_blend_shape_value(5)])
    print("GODOT_TEST ",JSON.stringify(rows))
    if absf(rows[2][1]-90)>.05 or absf(rows[1][2]-.5)>.01 or absf(rows[2][2]-1)>.01 or absf(rows[2][3]-1)>.01:
        reject("Curve or animation did not survive")
        return
    quit()
