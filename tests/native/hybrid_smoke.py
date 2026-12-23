"""Reconstruct hands, fit procedural objects, bind, animate and verify in one project."""

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from stack3d.platform import catalog, cli, components, flow, three
from stack3d.storage import atomic, read


def run(root, archive):
    cli.init(root)
    shutil.copyfile(archive, root / three.ARCHIVE)
    atomic(root / "settings.json", {"previews": False})
    subprocess.run(
        [
            catalog.tools(root)["blender"],
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            Path(__file__).with_name("parts_smoke.py"),
            "--",
            root / "imports",
        ],
        check=True,
    )
    specs = read(catalog.BASE / "resources/templates/ornaments.template.json")
    specs[0]["host"] = "body"
    for i, kind in enumerate(["ornament", "buckle", "ring", "custom"]):
        specs.append(
            {
                "label": kind,
                "generator": kind,
                "host": "body",
                "bone": "spine_02",
                "anchor": [0.08, 1.42 - 0.065 * i],
                "width": 0.031,
            }
        )
    specs[-1]["primitives"] = [
        {
            "shape": "box",
            "size": [0.3, 0.3, 0.1],
            "center": [0.18, 0, 0.06],
            "mirror": True,
        },
        {
            "shape": "tube",
            "points": [[-0.15, 0, 0.08], [0, 0.1, 0.08], [0.15, 0, 0.08]],
        },
    ]
    specs[-1]["primitives"].extend(
        [
            {
                "shape": "lathe",
                "profile": [[0, -0.1], [0.08, 0], [0, 0.1]],
                "center": [0, 0, 0.12],
            },
            {
                "shape": "extrude",
                "profile": [[-0.12, 0], [0, -0.22], [0.12, 0]],
                "size": [1, 1, 0.05],
            },
        ]
    )
    specs[0]["resolution"] = "high"
    rows = [
        {
            "kind": "hand",
            "label": "hands",
            "detailed": True,
            "covered_seam": True,
            "count": 2,
            "evidence": "mirrored cuffs",
        }
    ]
    for item in specs:
        rows.append(
            {
                "kind": "accessory",
                "label": item["label"],
                "generator": item["generator"],
                "count": item.get("count", 1),
                "evidence": "synthetic test detail",
            }
        )
    plan = components.recommend(
        root, "body.glb", "animated", rows, [], "auto", None, None
    )
    assert not plan["missing"], plan["missing"]
    job = flow.create(root, "Synthetic assembly", **plan["arguments"])["id"]
    flow.approve(root, job)

    def step(stage, decision="approve", **inputs):
        s = flow.start(root, job, inputs, sync=True)
        a = s["last_attempt"]
        assert s["status"] == "review" and a["stage"] == stage, a
        flow.review(root, job, a["attempt"], decision, "Synthetic contract check")
        return a["files"]

    step("part", file="hand.glb")
    fit = read(catalog.BASE / "resources/templates/fit.template.json")
    del fit["placements"]["glasses"]
    step("assemble", fit=fit)
    first = step("ornaments", "revise", ornaments=specs)
    specs[1]["width"] *= 0.8
    second = step("ornaments", ornaments=specs)
    assert read(Path(first["recipes"])) != read(Path(second["recipes"]))
    report = read(Path(second["ornaments"]))
    assert len(report["objects"]) == 8 and report["rigid"]["fit_frames_01"] == "Head"
    assert all(
        o["triangle_pairs"] == 0 for n, o in report["objects"].items() if "buttons" in n
    )
    step("rig")
    motion = read(Path(step("animate")["deformation"]))
    assert motion["samples"] == 33 and set(report["rigid"]) <= motion["meshes"].keys()
    for name in report["rigid"]:
        obj = motion["meshes"][name]
        assert (
            obj["peak_bone_drift"] < 1e-5
            and not obj["unweighted"]
            and obj["max_stretch"] < 1.01
        ), obj
    step("verify")
    export = flow.export(root, job)
    assert Path(export["assembly_scene"]).is_file()
    doc = flow.validate_glb(Path(export["asset"]))
    assert doc["animations"] and any(
        m.get("alphaMode") == "BLEND" for m in doc["materials"]
    )
    print(
        "PASS: mirrored hands, 6 generators, 8 attachments, revision, rig, motion and export"
    )


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        run(Path(tmp).resolve(), sys.argv[1])
