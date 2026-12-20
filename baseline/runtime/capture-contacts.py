"""Capture explicitly annotated contact markers on a Blender-imported GLB."""
import argparse
import json
import math
from pathlib import Path
import sys
import bpy
from mathutils import Vector


def number(value):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value):
        raise ValueError("A finite numeric value is required")
    return float(value)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("asset",type=Path)
    parser.add_argument("annotations",type=Path)
    parser.add_argument("output",type=Path)
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    cfg=json.loads(args.annotations.read_text(encoding="utf-8-sig"))
    clip=cfg["clip"]
    fps=number(cfg.get("sample_fps",30))
    if not 1<=fps<=120:
        raise ValueError("sample_fps must be 1..120")
    floor=number(cfg["floor_z"])
    if cfg.get("space")!="actual_world_travel":
        raise ValueError("Use actual world travel; stationary in-place playback cannot measure ground-relative sliding")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.gltf(filepath=str(args.asset),merge_vertices=True)
    scene=bpy.context.scene
    rigs=[obj for obj in scene.objects if obj.type=="ARMATURE" and obj.animation_data]
    if len(rigs)!=1:
        raise ValueError("Exactly one animated armature is required")
    rig=rigs[0]
    action=rig.animation_data.action
    if not action or action.name!=clip:
        raise ValueError("The reviewed clip must be the imported active action")
    f0,f1=action.frame_range
    frame_rate=scene.render.fps/scene.render.fps_base
    windows=[]
    for marker in cfg["windows"]:
        bone=rig.pose.bones.get(marker["bone"])
        if bone is None:
            raise ValueError(f"Unknown joint: {marker['bone']}")
        offset=Vector(list(map(number,marker["offset"])))
        start,end=map(number,marker["seconds"])
        if len(offset)!=3 or not 0<=start<end<=(f1-f0)/frame_rate+1e-6:
            raise ValueError("Contact offset/window is outside the clip")
        steps=max(1,math.ceil((end-start)*fps))
        samples=[]
        for i in range(steps+1):
            t=start+(end-start)*i/steps
            frame=f0+t*frame_rate
            scene.frame_set(math.floor(frame),subframe=frame%1)
            world=rig.matrix_world @ bone.matrix @ offset
            samples.append([t,world.x,world.z,-world.y])
        windows.append({"contact":marker["contact"],"floor_y":floor,"samples":samples})
    evidence={"contacts":{"surface":"flat","limits":cfg["limits"],"windows":windows}}
    args.output.write_text(json.dumps(evidence,indent=2,allow_nan=False)+"\n",encoding="utf-8")


if __name__=="__main__":
    main()
