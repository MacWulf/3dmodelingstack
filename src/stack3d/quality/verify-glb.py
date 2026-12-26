"""Verify self-contained static/rigged/animated deliverables, independent of Blender."""

import argparse
import json
import struct
import subprocess
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from stack3d.quality.appearance import primitives, verify_appearance, checked_primitives
from stack3d.quality.glb_data import BinaryGLB, TRIANGLE_MODES, triangle_count
from stack3d.quality.export_quality import glb_document, normal_map_check, compare_files
from stack3d.quality.review_quality import review_evidence


def inspect(g):
    if any("uri" in b for b in g.get("buffers", [])):
        raise ValueError("External buffer")
    if any("uri" in i for i in g.get("images", [])):
        raise ValueError("External texture")
    access = g.get("accessors", [])
    prims = [p for _, _, p in primitives(g) if p.get("mode", 4) in TRIANGLE_MODES]
    triangles = sum(triangle_count(p.get("mode", 4), access[p.get("indices", p["attributes"]["POSITION"])]["count"]) for p in prims)
    skinned = sum({"JOINTS_0", "WEIGHTS_0"} <= p.get("attributes", {}).keys() for p in prims)
    used = {p["material"] for p in prims if "material" in p}
    if any(i < 0 for i in used):
        raise ValueError("Invalid material index")
    mats = [
        {
            "albedo": "baseColorTexture" in m.get("pbrMetallicRoughness", {}),
            "metal_rough": "metallicRoughnessTexture" in m.get("pbrMetallicRoughness", {}),
            "normal": "normalTexture" in m,
        }
        for m in (g["materials"][i] for i in sorted(used))
    ]
    return dict(
        triangles=triangles,
        materials=mats,
        skinned_primitives=skinned,
        skins=len(g.get("skins", [])),
        animations=[a.get("name", "(unnamed)") for a in g.get("animations", []) if a.get("channels")],
    )


def main():
    a = argparse.ArgumentParser()
    a.add_argument("asset", type=Path)
    a.add_argument("--rigged", action="store_true")
    a.add_argument("--animated", action="store_true")
    a.add_argument("--appearance-from", type=Path, help="Approved same-surface GLB before animation")
    a.add_argument("--strict-tangents", action="store_true", help="Check native normal-map export")
    mode = a.add_mutually_exclusive_group()
    mode.add_argument("--preserve-from", type=Path, help="Approved pre-export GLB, same rig and clips")
    mode.add_argument("--new-clip", action="store_true", help="New animation, no pre-export clip exists")
    a.add_argument("--godot", default="godot", help="Godot 4 executable for the preservation gate")
    a.add_argument("--max-rotation-deg", type=float, default=0.5)
    a.add_argument("--max-position", type=float, default=0.001)
    a.add_argument("--max-scale", type=float, default=0.001)
    a.add_argument("--max-duration", type=float, default=0.001)
    a.add_argument("--report", type=Path)
    a.add_argument(
        "--review-evidence", type=Path, help="Optional supplied reference and contact measurements"
    )
    q = a.parse_args()
    if q.animated and not (q.preserve_from or q.new_clip):
        a.error("Specify --preserve-from for existing motion or --new-clip for newly authored motion")
    if (q.preserve_from or q.new_clip) and not q.animated:
        a.error("Animation mode requires --animated")
    try:
        doc = glb_document(q.asset)
        d = inspect(doc)
        d["normal_maps"] = normal_map_check(doc)
        d["appearance"] = {
            "status": "unverified"
            if all(any(m.values()) for m in d["materials"])
            and all("material" in p for _, _, p in primitives(doc))
            else "review"
        }
        if q.appearance_from:
            d["appearance"] = verify_appearance(q.appearance_from, BinaryGLB(q.asset))
        elif q.strict_tangents:
            for _ in checked_primitives(BinaryGLB(q.asset), strict=True):
                pass
        try:
            evidence = (
                json.loads(q.review_evidence.read_text(encoding="utf-8-sig"))
                if q.review_evidence
                else {}
            )
            d["advisory_review"] = review_evidence(evidence)
        except (OSError, ValueError) as err:
            d["advisory_review"] = {"status": "not_assessed", "reason": str(err)}
        d["preservation"] = {
            "status": "not_applicable" if q.new_clip or not q.animated else "not_assessed"
        }
        if q.preserve_from:
            d["preservation"] = compare_files(
                q.preserve_from,
                q.asset,
                q.godot,
                {
                    "morph_difference": 0.0001,
                    "rotation_difference_deg": q.max_rotation_deg,
                    "position_difference": q.max_position,
                    "scale_difference": q.max_scale,
                    "duration_difference_s": q.max_duration,
                },
            )
    except (
        OSError,
        ValueError,
        TypeError,
        KeyError,
        IndexError,
        struct.error,
        subprocess.SubprocessError,
    ) as err:
        a.error(str(err))
    report = json.dumps(d, indent=2, allow_nan=False)
    if q.report:
        q.report.write_text(report + "\n", encoding="utf-8")
    print(report)
    if d["preservation"]["status"] == "failed":
        a.error("Preserved animation did not match the pre-export reference")
    if not d["triangles"] or not d["materials"]:
        a.error("Missing mesh or assigned materials")
    if (q.rigged or q.animated) and not (d["skins"] and d["skinned_primitives"]):
        a.error("Missing skin weights")
    if q.animated and not d["animations"]:
        a.error("Missing animation")


if __name__ == "__main__":
    main()
