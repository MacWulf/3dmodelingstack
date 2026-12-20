"""Bake normals onto an aligned low-resolution mesh, producing a separate GLB."""
import argparse
from pathlib import Path
import math
import sys
import bpy


def import_mesh(path):
    before=set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=str(path),merge_vertices=True)
    created=set(bpy.data.objects)-before
    meshes=[obj for obj in created if obj.type=="MESH"]
    if len(meshes)!=1 or any(obj.type=="ARMATURE" for obj in created):
        raise ValueError(f"{path}: provide one aligned, unrigged mesh")
    return meshes[0]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("high",type=Path)
    parser.add_argument("low",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--size",type=int,choices=(256,512,1024,2048,4096),default=1024)
    parser.add_argument("--ray-distance",type=float,required=True,help="Reviewed positive projection distance in Blender world units")
    args=parser.parse_args(sys.argv[sys.argv.index("--")+1:])
    if args.output.exists() or args.output.suffix.lower()!=".glb":
        raise ValueError("A new GLB output path is required")
    if not math.isfinite(args.ray_distance) or args.ray_distance<=0:
        raise ValueError("Positive finite projection distance required")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    high,low=import_mesh(args.high),import_mesh(args.low)
    if not low.data.uv_layers.active or len(low.data.materials)!=1 or low.active_material is None:
        raise ValueError("The target needs an active UV map and exactly one material; bake multiple materials separately")
    material=low.active_material
    material.use_nodes=True
    nodes=material.node_tree.nodes
    shader=next((node for node in nodes if node.type=="BSDF_PRINCIPLED"),None)
    if shader is None:
        raise ValueError("A Principled BSDF material is required")
    image=bpy.data.images.new("Projected tangent-space normals",width=args.size,height=args.size)
    image.colorspace_settings.name="Non-Color"
    tex=nodes.new("ShaderNodeTexImage")
    tex.image=image
    nodes.active=tex
    bpy.ops.object.select_all(action="DESELECT")
    high.select_set(True);low.select_set(True)
    bpy.context.view_layer.objects.active=low
    scene=bpy.context.scene
    scene.render.engine="CYCLES"
    scene.cycles.device="CPU"
    scene.cycles.samples=1
    bpy.ops.object.bake(type="NORMAL",normal_space="TANGENT",use_selected_to_active=True,
                        max_ray_distance=args.ray_distance,cage_extrusion=args.ray_distance*.25,margin=8)
    image.pack()
    normal=nodes.new("ShaderNodeNormalMap")
    normal.uv_map=low.data.uv_layers.active.name
    material.node_tree.links.new(tex.outputs["Color"],normal.inputs["Color"])
    material.node_tree.links.new(normal.outputs["Normal"],shader.inputs["Normal"])
    high.select_set(False)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    bpy.ops.export_scene.gltf(filepath=str(args.output),use_selection=True,
                              export_format="GLB",export_animations=False,export_tangents=True)


if __name__=="__main__":
    main()
