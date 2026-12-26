"""Measure explicit project constraints on the delivered active-scene GLB.

A passing contract does not certify aesthetic quality, topology symmetry,
animation naturalness or anatomy. The existing visual review still applies.
"""
import math
import struct
from pathlib import Path

from .appearance import image_signature, primitives
from .glb_data import BinaryGLB, require, scene_nodes, triangle_count
from .symmetry_spec import METHOD, SAMPLES
from ..platform.requirements import CHECK_IDS, state_contract
from ..storage import digest, fingerprint

MAP_PATHS = {
    "base_color": ("pbrMetallicRoughness", "baseColorTexture"),
    "normal": ("normalTexture",),
    "metallic_roughness": ("pbrMetallicRoughness", "metallicRoughnessTexture"),
}


def _entry(items, index, label):
    require(type(index) is int and 0 <= index < len(items), f"Invalid {label} index")
    return items[index]


def _access(glb, index, kind, types, *, normalized=None):
    entry = _entry(glb.doc.get("accessors", []), index, "accessor")
    if normalized is not None:
        require(bool(entry.get("normalized")) == normalized, "Unexpected accessor normalization")
    return glb.accessor(index, kind, types)


def triangles(glb):
    count = 0
    for node, _, prim in primitives(glb.doc):
        require("EXT_mesh_gpu_instancing" not in node.get("extensions", {}),
                "Unsupported GPU-instanced triangle count")
        pos = _access(glb, prim["attributes"]["POSITION"], "VEC3", {5126}, normalized=False)
        if "indices" in prim:
            indices = _access(glb, prim["indices"], "SCALAR", {5121, 5123, 5125}, normalized=False)
            require(all(i[0] < len(pos) for i in indices), "Invalid triangle index")
            corners = len(indices)
        else:
            corners = len(pos)
        count += triangle_count(prim.get("mode", 4), corners)
    require(count > 0, "Empty active-scene geometry")
    return count


def texture(glb, spec):
    # Decode each embedded image once, only when used by a required map.
    images = {}
    measurements = []
    missing = []
    tested = 0
    for node, _, prim in primitives(glb.doc):
        attrs = prim["attributes"]
        count = len(_access(glb, attrs["POSITION"], "VEC3", {5126}, normalized=False))
        material_index = prim.get("material")
        slots = {}
        if material_index is not None:
            _entry(glb.doc.get("materials", []), material_index, "material")
            slots = glb.texture_slots(material_index)
        for key in spec["required_maps"]:
            tested += 1
            slot = slots.get(MAP_PATHS[key])
            if not isinstance(slot, dict):
                if len(missing) < 20:
                    missing.append({"node": node.get("name"), "map": key, "reason": "map absent"})
                continue
            # Reuse the GLB texture binding and actual image decoding checks.
            glb.sampler(slot)
            tex = _entry(glb.doc.get("textures", []), slot["index"], "texture")
            image = tex["source"]
            _entry(glb.doc.get("images", []), image, "image")
            uv = slot.get("extensions", {}).get("KHR_texture_transform", {}).get("texCoord", slot.get("texCoord", 0))
            require(type(uv) is int and uv >= 0, "Invalid texture coordinate")
            uv_attr = f"TEXCOORD_{uv}"
            if uv_attr not in attrs:
                if len(missing) < 20:
                    missing.append({"node": node.get("name"), "map": key, "reason": f"missing {uv_attr}"})
                continue
            uv_index = attrs[uv_attr]
            entry = _entry(glb.doc.get("accessors", []), uv_index, "UV")
            uvs = _access(glb, uv_index, "VEC2", {5126, 5121, 5123},
                          normalized=entry["componentType"] != 5126)
            require(len(uvs) == count, "UV count mismatch")
            if image not in images:
                images[image] = image_signature(glb, image)[0]
            measurements.append((key, image))
    sizes = [images[i] for i in sorted(images)]
    minimum, maximum = spec.get("min_size_px", 1), spec.get("max_size_px")
    passed = tested > 0 and len(measurements) == tested and all(
        min(size) >= minimum and (maximum is None or max(size) <= maximum) for size in sizes
    )
    return passed, dict(required_bindings=tested, valid_bindings=len(measurements),
                        images=[{"image": i, "size_px": list(images[i])} for i in sorted(images)],
                        missing_examples=missing)


def rig(glb):
    skins = glb.doc.get("skins", [])
    nodes = glb.doc.get("nodes", [])
    reachable = {index for index, _ in scene_nodes(glb.doc)}
    skinned, vertices, unweighted = 0, 0, 0
    used = set()
    for node, _, prim in primitives(glb.doc):
        if "skin" not in node:
            continue  # Rigid attachments need not be skinned.
        skin = _entry(skins, node["skin"], "skin")
        joints = skin["joints"]
        require(joints and len(set(joints)) == len(joints), "Missing or duplicate skin joints")
        for joint in joints:
            _entry(nodes, joint, "joint")
            require(joint in reachable, "Skin joint is not in the active scene")
        if node["skin"] not in used and "inverseBindMatrices" in skin:
            matrices = _access(glb, skin["inverseBindMatrices"], "MAT4", {5126}, normalized=False)
            require(len(matrices) >= len(joints), "Skin has fewer inverse bind matrices than joints")
            # A zero-filled sparse row is not an affine inverse bind matrix.
            require(all(abs(row[15]-1) <= 1e-5 and all(abs(row[i]) <= 1e-5 for i in (3,7,11))
                        for row in matrices[:len(joints)]), "Invalid inverse bind matrix affine row")
        attrs = prim["attributes"]
        count = len(_access(glb, attrs["POSITION"], "VEC3", {5126}, normalized=False))
        groups = [0]
        if "JOINTS_1" in attrs or "WEIGHTS_1" in attrs:
            groups.append(1)
        require(not any(k.startswith(("JOINTS_", "WEIGHTS_")) and k not in
                        {"JOINTS_0", "WEIGHTS_0", "JOINTS_1", "WEIGHTS_1"} for k in attrs),
                "Unsupported extra joint influence sets")
        combined = [0.0] * count
        tolerance = 0.001
        for group in groups:
            js = _access(glb, attrs[f"JOINTS_{group}"], "VEC4", {5121, 5123}, normalized=False)
            wi = attrs[f"WEIGHTS_{group}"]
            encoding = _entry(glb.doc["accessors"], wi, "weight")["componentType"]
            ws = _access(glb, wi, "VEC4", {5121, 5123, 5126}, normalized=encoding != 5126)
            require(len(js) == len(ws) == count, "Skin weight count mismatch")
            require(all(0 <= j < len(joints) for row in js for j in row), "Invalid skin joint index")
            require(all(0 <= w <= 1 for row in ws for w in row), "Invalid skin weight")
            if encoding != 5126:
                tolerance += 4 / (255 if encoding == 5121 else 65535)
            for i, weights in enumerate(ws):
                combined[i] += sum(weights)
        unweighted += sum(abs(total - 1) > tolerance for total in combined)
        vertices += count
        skinned += 1
        used.add(node["skin"])
    return skinned > 0 and vertices > 0 and unweighted == 0, dict(
        skinned_primitives=skinned, skins=len(used), vertices=vertices,
        invalid_weight_vertices=unweighted)


def _clip(glb, clip, reachable):
    channels = clip.get("channels", [])
    require(bool(channels), "Missing animation channels")
    targets = set()
    duration = 0.0
    has_span = False
    active_channels = 0
    for ch in channels:
        s = _entry(clip.get("samplers", []), ch["sampler"], "animation sampler")
        target = ch["target"]
        node = _entry(glb.doc.get("nodes", []), target["node"], "animation target node")
        path = target["path"]
        require(path in ("translation", "rotation", "scale", "weights"), "Unsupported animation channel")
        key = (target["node"], path)
        require(key not in targets, "Duplicate animation target")
        targets.add(key)
        time = _access(glb, s["input"], "SCALAR", {5126}, normalized=False)
        times = [row[0] for row in time]
        require(times[0] >= 0 and all(a < b for a, b in zip(times, times[1:])),
                "Invalid animation times")
        if target["node"] in reachable:
            active_channels += 1
            duration = max(duration, times[-1])
            has_span |= times[-1] > times[0]
        interpolation = s.get("interpolation", "LINEAR")
        require(interpolation in ("LINEAR", "STEP", "CUBICSPLINE"), "Unsupported interpolation")
        factor = 3 if interpolation == "CUBICSPLINE" else 1
        shape = "VEC4" if path == "rotation" else "VEC3"
        if path == "weights":
            shape = "SCALAR"
            mesh = _entry(glb.doc.get("meshes", []), node["mesh"], "animated mesh")
            counts = {len(p.get("targets", [])) for p in mesh["primitives"]}
            require(len(counts) == 1 and next(iter(counts)) > 0, "Invalid animated morph targets")
            factor *= next(iter(counts))
        values = _access(glb, s["output"], shape, {5126}, normalized=False)
        require(len(values) == len(times) * factor, "Animation sampler size mismatch")
        if path == "rotation":
            rotations = values[1::3] if interpolation == "CUBICSPLINE" else values
            require(all(abs(math.hypot(*v) - 1) <= 0.01 for v in rotations), "Invalid rotation key")
    return {"name": clip.get("name"), "duration_s": duration, "channels": len(channels),
            "active_channels": active_channels, "active_span": has_span and duration > 0}


def animation(glb, spec):
    clips = glb.doc.get("animations", [])
    names = spec.get("required_clips", [])
    if names:
        selected = []
        for name in names:
            matches = [clip for clip in clips if clip.get("name") == name]
            if len(matches) != 1:
                return False, {"reason": "Required clip missing or ambiguous", "clip": name}
            selected.append(matches[0])
    else:
        selected = clips
    reachable = {index for index, _ in scene_nodes(glb.doc)}
    measured = [_clip(glb, clip, reachable) for clip in selected]
    active = [clip for clip in measured if clip["active_span"]]
    passed = bool(active) and (not names or len(active) == len(measured))
    return passed, {"clips": measured, **({} if passed else {"reason": "Required animation has no positive keyframe span in the active scene"})}


def _symmetry_check(spec, measured, asset_sha, triangle_count):
    require(isinstance(measured, dict) and measured.get("method") == METHOD,
            "Missing surface symmetry measurement")
    require(measured.get("spec") == spec, "Symmetry measurement does not match the project plane")
    require(measured.get("status") == "measured", measured.get("reason", "Unverified surface"))
    require(measured.get("asset_sha256") == asset_sha, "Surface measurement is for a different asset")
    require(measured.get("triangles") == triangle_count, "Measured surface differs from active GLB geometry")
    omitted = measured.get("degenerate_triangles", 0)
    require(type(omitted) is int and 0 <= omitted < triangle_count, "Invalid degenerate triangle count")
    counts = measured.get("sample_counts", {})
    require(isinstance(counts, dict) and set(counts) == {"positive", "negative", "plane"}
            and all(type(n) is int and n >= 0 for n in counts.values())
            and sum(counts.values()) == measured.get("samples") == SAMPLES,
            "Incomplete surface sample counts")
    extent = measured.get("extent")
    require(type(extent) in (float, int) and math.isfinite(extent) and extent > 0, "Invalid surface extent")
    coverage = [measured.get("negative_coverage"), measured.get("positive_coverage")]
    require(all(type(x) in (float, int) and math.isfinite(x) and 0 <= x <= 1 for x in coverage),
            "Invalid surface coverage")
    return min(coverage) >= spec["min_coverage"], measured


def evaluate(asset, requirements, symmetry=None):
    """Evaluate every requested check; malformed or unavailable evidence fails closed."""
    asset = Path(asset)
    try:
        glb = BinaryGLB(asset)
        load_error = None
    except (OSError, ValueError, TypeError, KeyError, IndexError, struct.error) as exc:
        glb, load_error = None, str(exc)
    asset_sha = digest(asset)
    checks = []
    for key in CHECK_IDS:
        if key not in requirements:
            continue
        spec = requirements[key]
        try:
            require(glb is not None, load_error)
            if key == "max_triangles":
                actual = triangles(glb)
                passed = actual <= spec
            elif key == "texture":
                passed, actual = texture(glb, spec)
            elif key == "rig":
                passed, actual = rig(glb)
            elif key == "animation":
                passed, actual = animation(glb, spec)
            else:
                passed, actual = _symmetry_check(spec, symmetry, asset_sha, triangles(glb))
            row = dict(id=key, status="passed" if passed else "failed", expected=spec, actual=actual)
        except (OSError, ValueError, TypeError, KeyError, IndexError, struct.error, OverflowError) as exc:
            row = dict(id=key, status="unverified", expected=spec, reason=str(exc)[:500])
        checks.append(row)
    states = {c["status"] for c in checks}
    status = "failed" if "failed" in states else "unverified" if "unverified" in states else "passed"
    return dict(schema_version=1, requirements_digest=fingerprint(requirements), asset_sha256=asset_sha,
                status=status, checks=checks)


def require_pass(state, report, asset):
    """Shared manual/queue/export gate. No free-text approval can waive a contract."""
    req = state_contract(state)
    if req is None:
        return
    evidence = report.get("requirements") if isinstance(report, dict) else None
    require(isinstance(evidence, dict) and evidence.get("schema_version") == 1,
            "Missing project requirement verification")
    require(evidence.get("requirements_digest") == state["requirements_digest"],
            "Requirement evidence is for a different contract")
    require(evidence.get("asset_sha256") == digest(Path(asset)), "Requirement evidence is for a different asset")
    rows = evidence.get("checks")
    require(isinstance(rows, list) and all(isinstance(row, dict) for row in rows),
            "Incomplete project requirement evidence")
    keys = [row.get("id") for row in rows]
    expected = [k for k in CHECK_IDS if k in req]
    require(keys == expected, "Incomplete or duplicate project requirement checks")
    for row in rows:
        key = row["id"]
        require(row.get("expected") == req[key], f"Requirement evidence mismatch: {key}")
        require(row.get("status") == "passed" and "actual" in row,
                f"Project requirement not verified: {key} ({row.get('status')})")
    require(evidence.get("status") == "passed", "Project requirements did not pass")
