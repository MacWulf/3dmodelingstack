"""Offline Blender roundtrip. Run with the installed package and Blender available."""

import sys
from pathlib import Path


def fixture(folder, tangent_glasses=False):
    import bpy

    bpy.ops.wm.read_factory_settings(use_empty=True)
    m = bpy.data.materials.new("test")
    m.use_nodes = True
    t = m.node_tree.nodes.new("ShaderNodeTexImage")
    t.image = bpy.data.images.new("swatch", width=8, height=8)
    t.image.pack()
    m.node_tree.links.new(
        t.outputs["Color"],
        m.node_tree.nodes.get("Principled BSDF").inputs["Base Color"],
    )

    def ball(x, y, z, a, b, c):
        bpy.ops.mesh.primitive_uv_sphere_add(
            segments=16, ring_count=12, location=(x, y, z)
        )
        o = bpy.context.object
        o.scale = (a, b, c)
        o.data.materials.append(m)

    def save(name):
        bpy.ops.object.select_all(action="SELECT")
        bpy.ops.object.join()
        bpy.context.object.name = name
        if name == "glasses" and tangent_glasses:
            # Native generation exports baked positions and explicit tangents
            # plus a normal texture. Reproduce this contract in the queue.
            bpy.ops.object.transform_apply(location=False, rotation=False, scale=True)
            material=m.copy()
            bpy.context.object.data.materials[0]=material
            tex=material.node_tree.nodes.new('ShaderNodeTexImage')
            tex.image=bpy.data.images.new('normal',width=4,height=4)
            tex.image.generated_color=(.2,.8,.6,1); tex.image.colorspace_settings.name='Non-Color'; tex.image.pack()
            n=material.node_tree.nodes.new('ShaderNodeNormalMap')
            material.node_tree.links.new(tex.outputs['Color'],n.inputs['Color'])
            material.node_tree.links.new(n.outputs['Normal'],material.node_tree.nodes.get('Principled BSDF').inputs['Normal'])
        bpy.ops.export_scene.gltf(
            filepath=str(folder / (name + ".glb")), export_format="GLB", export_tangents=name=="glasses" and tangent_glasses
        )
        bpy.ops.object.delete()

    ball(0, 0, 1.8, 0.14, 0.12, 0.19)
    ball(0, 0, 1.36, 0.21, 0.17, 0.4)
    for s in (-1, 1):
        ball(0.4 * s, 0, 1.21, 0.06, 0.065, 0.30)
        ball(0.12 * s, 0, 0.53, 0.075, 0.08, 0.53)
    save("body")
    ball(0, 0, 0, 0.45, 0.34, 0.65)
    save("hand")
    ball(0, 0, 0, 0.5, 0.09, 0.16)
    save("glasses")
    bpy.ops.mesh.primitive_cylinder_add(
        vertices=24,
        radius=0.23,
        depth=0.5,
        end_fill_type="NOTHING",
        location=(0, 0, 1.04),
    )
    bpy.context.object.data.materials.append(m)
    save("garment")


def smoke(folder):
    import subprocess

    from stack3d.orchestrator import atomic
    from stack3d.platform import catalog, cli, flow

    cli.init(folder)
    cfg = catalog.tools(folder)
    cfg["previews"] = False
    atomic(folder / "settings.json", cfg)
    subprocess.run(
        [
            cfg["blender"],
            "-b",
            "--factory-startup",
            "--python-exit-code",
            "1",
            "--python",
            str(Path(__file__).resolve()),
            "--",
            str(folder / "imports"),
        ],
        check=True,
    )
    state = flow.create(
        folder,
        "Synthetic assembly",
        "body.glb",
        source="mesh",
        target="animated",
        parts=["glasses", "hand", "garment"],
        extras=["finish", "cloth"],
    )
    job = state["id"]
    flow.approve(folder, job)

    def run(stage, **inputs):
        s = flow.start(folder, job, inputs, sync=True)
        a = s["last_attempt"]
        assert s["status"] == "review" and a["stage"] == stage, a
        flow.review(folder, job, a["attempt"], "approve", "Synthetic contract check")
        return a["files"]

    for part in ["glasses", "hand", "garment"]:
        run("part", file=part + ".glb")
    fit = catalog.read(catalog.BASE / "resources/templates/fit.template.json")
    fit["placements"]["glasses"]["target"] = [
        [-0.07, -0.12, 1.8],
        [0.07, -0.12, 1.8],
        [0, -0.12, 1.828],
    ]
    anchors = [[0, 0, 1], [0.2, 0, 1], [0, 0, 1.3]]
    fit["placements"]["garment"] = {
        "mode": "overlay",
        "join": "waist",
        "tolerance": 0.065,
        "local": anchors,
        "target": anchors,
    }
    assembly = run("assemble", fit=fit)
    report = catalog.read(Path(assembly["alignment"]))
    assert (
        len(report["cuts"]) == 2
        and report["parts"]["glasses"]["glasses"]["nearest"] < 0.005
    )
    opt = catalog.read(catalog.BASE / "resources/templates/finish.template.json")
    opt["morphs"][0]["object"] = "body"
    opt["morphs"][0]["fields"][0].update(
        center=[0.04, -0.11, 1.8], radius=[0.09, 0.07, 0.07]
    )
    edits = run("finish", finish=opt)
    assert len(catalog.read(Path(edits["metrics"]))["edits"]) == 3
    run("rig", humanoid=catalog.read(catalog.BASE / "resources/templates/humanoid.template.json"))
    animation = run(
        "animate",
        expressions=[
            {"object": "body", "name": "Blink_L", "keys": [[0, 0], [4, 1], [7, 0]]}
        ],
    )
    deformation = catalog.read(Path(animation["deformation"]))
    assert deformation["samples"] == 33 and not deformation["warnings"], deformation
    cloth = run(
        "cloth", cloth=catalog.read(catalog.BASE / "resources/templates/cloth.template.json")
    )
    sim = catalog.read(Path(cloth["simulation"]))
    assert (
        sim["peak_hem_delta"] > 0 and sim["pins"] > 1 and sim["peak_pin_delta"] < 0.001
    )
    report = catalog.read(Path(run("verify")["verify"]))
    doc = flow.validate_glb(Path(flow.export(folder, job)["asset"]))
    assert report["skinned_primitives"] >= 4 and report["animations"]
    assert any(
        c["target"]["path"] == "weights"
        for a in doc["animations"]
        for c in a["channels"]
    )
    assert any("targets" in p for m in doc["meshes"] for p in m["primitives"])
    assert "index_01_l" in {n.get("name") for n in doc["nodes"]}
    print(
        "Assembly, mirrored cuts, morph, materials, fallback and motion OK",
        report["triangles"],
    )


if __name__ == "__main__":
    if "--" in sys.argv:
        fixture(Path(sys.argv[-1]), tangent_glasses="tangent-glasses" in sys.argv)
    else:
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            smoke(Path(d))
