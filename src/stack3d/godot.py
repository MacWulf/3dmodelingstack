"""Optional actual Godot importer smoke test on an isolated generated project."""
from pathlib import Path

from .process import hidden_run
import tempfile
import shutil
import subprocess

CHECK = '''extends SceneTree
func _initialize():
    var scene = load("res://asset.glb")
    if not scene is PackedScene:
        printerr("GLB did not import as PackedScene")
        quit(1)
        return
    var node = scene.instantiate()
    var count = count_meshes(node)
    node.free()
    print("GODOT_MESHES=", count)
    quit(0 if count > 0 else 1)

func count_meshes(node: Node) -> int:
    var count = 1 if node is MeshInstance3D and node.mesh != null else 0
    for child in node.get_children():
        count += count_meshes(child)
    return count
'''

def verify(source, executable="godot", timeout=120):
    with tempfile.TemporaryDirectory(prefix="asset-godot-") as tmp:
        project=Path(tmp)
        shutil.copyfile(source,project/"asset.glb")
        (project/"project.godot").write_text('config_version=5\n[application]\nconfig/name="Asset verification"\n[rendering]\nrenderer/rendering_method="gl_compatibility"\n',encoding="utf-8")
        (project/"check.gd").write_text(CHECK,encoding="utf-8")
        logs=[]
        for args in (["--editor","--import"],["--script","res://check.gd"]):
            result=hidden_run([executable,"--headless","--path",str(project),*args],
                                  text=True,capture_output=True,timeout=timeout,stdin=subprocess.DEVNULL)
            logs.append(result.stdout+result.stderr)
            if result.returncode:
                raise RuntimeError("Godot import check failed: "+"\n".join(logs)[-4000:])
        return "\n".join(logs)
