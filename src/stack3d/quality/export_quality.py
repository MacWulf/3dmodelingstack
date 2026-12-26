"""Report normal-map prerequisites and verify preserved clips in native Godot."""
import json
import math
from pathlib import Path
import struct
import subprocess
import tempfile


def glb_document(path):
    path = Path(path)
    with path.open("rb") as stream:
        header = stream.read(20)
        if len(header) != 20:
            raise ValueError(f"{path}: truncated GLB header")
        magic, version, total, length, kind = struct.unpack("<4sIII4s", header)
        if (magic, version, total, kind) != (b"glTF", 2, path.stat().st_size, b"JSON"):
            raise ValueError(f"{path}: invalid GLB header")
        if length < 4 or length % 4 or length + 20 > total:
            raise ValueError(f"{path}: invalid GLB JSON chunk")
        return json.loads(stream.read(length))


def normal_map_check(doc):
    from stack3d.quality.glb_data import scene_meshes

    materials = doc.get("materials", [])
    affected, warnings = 0, []
    for _, mesh_index, mesh in scene_meshes(doc):
        for primitive_index, primitive in enumerate(mesh.get("primitives", [])):
            material = primitive.get("material")
            if material is None or "normalTexture" not in materials[material]:
                continue
            affected += 1
            if "TANGENT" not in primitive.get("attributes", {}):
                warnings.append(f"Mesh {mesh_index}, primitive {primitive_index}: normal map without explicit tangents")
    status = "not_applicable" if not affected else "warning" if warnings else "needs_visual_review"
    return {"status": status, "affected_primitives": affected, "warnings": warnings,
            "visual_review": "Check bake orientation under fixed directional lighting." if affected else None}


def clip_names(doc):
    names = [entry.get("name") for entry in doc.get("animations", []) if entry.get("channels")]
    if not names or any(not isinstance(n, str) or not n for n in names) or len(set(names)) != len(names):
        raise ValueError("Reference must contain nonempty unique names for its animated clips")
    return set(names)


def compare_files(reference, candidate, godot, limits):
    for limit in limits.values():
        if isinstance(limit, bool) or not math.isfinite(limit) or limit < 0:
            raise ValueError("Pose limits must be finite and nonnegative")
    ref, cand = glb_document(reference), glb_document(candidate)
    names = clip_names(ref)
    if names != clip_names(cand):
        raise ValueError("Candidate and reference clip identities differ")
    godot_files = Path(__file__).resolve().parents[1] / "engines/godot"
    result = []
    with tempfile.TemporaryDirectory(prefix="3d-pose-") as directory:
        project = Path(directory)
        for name in ("project.godot", "compare_pose.gd"):
            (project / name).write_bytes((godot_files / name).read_bytes())
        for name in sorted(names):
            output = project / "pose.json"
            output.unlink(missing_ok=True)
            command = [godot, "--headless", "--path", str(project), "--script", "compare_pose.gd", "--",
                       str(Path(reference).resolve()), str(Path(candidate).resolve()), name, str(output)]
            run = subprocess.run(command, capture_output=True, text=True, timeout=120)
            if run.returncode or not output.is_file():
                raise ValueError(f"Native Godot pose check failed for {name}: {(run.stderr or run.stdout)[-2000:]}")
            row = json.loads(output.read_text(encoding="utf-8"))
            row["failed_metrics"] = [key for key, limit in limits.items() if not math.isfinite(row[key]) or row[key] > limit]
            result.append(row)
    return {"status": "failed" if any(r["failed_metrics"] for r in result) else "passed",
            "limits": limits, "clips": result}
