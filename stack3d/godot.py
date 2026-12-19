"""Optional actual Godot importer smoke test on an isolated generated project."""
from pathlib import Path
import tempfile
import shutil
import subprocess
import time

CHECK = '''extends SceneTree
func _initialize():
    var scene = load("res://asset.glb")
    if not scene is PackedScene:
        printerr("GLB did not import as PackedScene")
        quit(1)
        return
    var node = scene.instantiate()
    var count = count_meshes(node)
    root.add_child.call_deferred(node)
    call_deferred("test_instance", node, count)

func test_instance(node: Node, count: int):
    var required = REQUIRE_ANIMATION
    var valid = count > 0
    if required:
        var players = node.find_children("*", "AnimationPlayer", true, false)
        var skeletons = node.find_children("*", "Skeleton3D", true, false)
        valid = valid and players.size() == 1 and skeletons.size() == 1
        if valid:
            var player: AnimationPlayer = players[0]
            var skeleton: Skeleton3D = skeletons[0]
            valid = skeleton.get_bone_count() > 0
            for clip in ["Idle", "Walk", "Run"]:
                if not player.has_animation(clip):
                    valid = false
                    continue
                player.play(clip)
                player.advance(0.0)
                var start = []
                for index in skeleton.get_bone_count():
                    start.append(skeleton.get_bone_pose_rotation(index))
                player.advance(player.get_animation(clip).length * 0.25)
                var moved = false
                for index in skeleton.get_bone_count():
                    if start[index].angle_to(skeleton.get_bone_pose_rotation(index)) > 0.001:
                        moved = true
                valid = valid and moved
            print("GODOT_BONES=", skeleton.get_bone_count(), " CLIPS=", player.get_animation_list())
    node.free()
    print("GODOT_MESHES=", count)
    quit(0 if valid else 1)

func count_meshes(node: Node) -> int:
    var count = 1 if node is MeshInstance3D and node.mesh != null else 0
    for child in node.get_children():
        count += count_meshes(child)
    return count
'''

def verify(source, executable="godot", timeout=120, animated=False):
    deadline = time.monotonic() + timeout
    with tempfile.TemporaryDirectory(prefix="asset-godot-") as tmp:
        project=Path(tmp)
        shutil.copyfile(source,project/"asset.glb")
        (project/"project.godot").write_text('config_version=5\n[application]\nconfig/name="Asset verification"\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n',encoding="utf-8")
        (project/"check.gd").write_text(CHECK.replace("REQUIRE_ANIMATION", str(animated).lower()),encoding="utf-8")
        logs=[]
        for args in (["--editor","--import"],["--script","res://check.gd"]):
            result=subprocess.run([executable,"--headless","--path",str(project),*args],
                                  stdin=subprocess.DEVNULL,text=True,capture_output=True,
                                  timeout=max(.01, deadline - time.monotonic()))
            logs.append(result.stdout+result.stderr)
            if result.returncode:
                raise RuntimeError("Godot import check failed: "+"\n".join(logs)[-4000:])
        return "\n".join(logs)
