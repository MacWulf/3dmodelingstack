"""Compare the rendered triangles of a rig before and after animation export."""

from collections import defaultdict
import copy
import hashlib
from io import BytesIO
import math

from PIL import Image

from ..engines.blender.scope_match import pair_faces
from .glb_data import BinaryGLB, require, scene_meshes


def primitives(doc):
    for node, _, mesh in scene_meshes(doc):
        for prim in mesh["primitives"]:
            yield node, mesh, prim


def canonical(value):
    if isinstance(value, dict):
        return tuple(sorted((k, canonical(v)) for k, v in value.items() if k != "extras"))
    if isinstance(value, (tuple, list)):
        return tuple(map(canonical, value))
    if isinstance(value, float):
        require(math.isfinite(value), "Invalid material factor")
        return round(value, 5)
    return value


def image_signature(glb, index):
    image = glb.doc["images"][index]
    require(image["bufferView"] >= 0, "Invalid image reference")
    view = glb.doc["bufferViews"][image["bufferView"]]
    offset = view.get("byteOffset", 0)
    end = offset + view["byteLength"]
    require(view.get("buffer", 0) == 0 and 0 <= offset < end <= glb.bin_length, "Invalid embedded image")
    with Image.open(BytesIO(glb.data[glb.bin + offset : glb.bin + end])) as pixels:
        return pixels.size, hashlib.sha256(pixels.convert("RGBA").tobytes()).digest()


def material(glb, index, images):
    require(index is None or index >= 0, "Invalid material reference")
    values = copy.deepcopy(glb.doc["materials"][index]) if index is not None else {}
    values.pop("name", None)
    values.setdefault("emissiveFactor", [0, 0, 0])
    values.setdefault("doubleSided", False)
    if values.setdefault("alphaMode", "OPAQUE") == "MASK":
        values.setdefault("alphaCutoff", 0.5)
    pbr = values.setdefault("pbrMetallicRoughness", {})
    pbr.setdefault("baseColorFactor", [1, 1, 1, 1])
    pbr.setdefault("roughnessFactor", 1)
    pbr.setdefault("metallicFactor", 1)
    coordinates = set()
    slots = glb.texture_slots(index)
    for path, semantic, sampler in glb.texture_signature(index):
        uv = (
            semantic.get("extensions", {})
            .get("KHR_texture_transform", {})
            .get("texCoord", semantic["texCoord"])
        )
        require(type(uv) is int and uv >= 0, "Invalid texture coordinate set")
        coordinates.add(f"TEXCOORD_{uv}")
        image = glb.doc["textures"][slots[path]["index"]]["source"]
        if image not in images:
            images[image] = image_signature(glb, image)
        parent = values
        for key in path[:-1]:
            parent = parent[key]
        parent[path[-1]] = (semantic, sampler, images[image])
    normal = any(path[-1] in {"normalTexture", "clearcoatNormalTexture"} for path in slots)
    return canonical(values), sorted(coordinates), normal


def check_basis(glb, attributes, count, label):
    require({"TANGENT", "NORMAL"} <= attributes.keys(), f"{label}: Normal map requires NORMAL and TANGENT")
    normals = glb.accessor(attributes["NORMAL"], "VEC3", {5126})
    tangents = glb.accessor(attributes["TANGENT"], "VEC4", {5126})
    require(len(normals) == len(tangents) == count, f"{label}: Tangent count mismatch")
    invalid, examples = 0, []
    for i, (n, t) in enumerate(zip(normals, tangents)):
        if not (
            abs(math.hypot(*t[:3]) - 1) < 0.001
            and abs(math.hypot(*n) - 1) < 0.001
            and abs(abs(t[3]) - 1) < 0.00001
            and abs(sum(a * b for a, b in zip(n, t))) < 0.001
        ):
            invalid += 1
            if len(examples) < 16:
                examples.append(i)
    require(not invalid, f"{label}: Invalid tangent basis on {invalid}/{count} vertices; "
            f"sample indices {examples}. Inspect the incident geometry and UVs before re-export.")


def checked_primitives(glb, strict):
    materials, images = {}, {}
    for node, mesh, prim in primitives(glb.doc):
        require(prim.get("mode", 4) == 4, "Expected triangle primitives")
        index = prim.get("material")
        if index not in materials:
            materials[index] = material(glb, index, images)
        signature, coordinates, normal = materials[index]
        attrs = prim["attributes"]
        if "skin" in node:
            require({"JOINTS_0", "WEIGHTS_0"} <= attrs.keys(), "Missing skin attributes")
            require(0 <= node["skin"] < len(glb.doc.get("skins", [])), "Missing skin")
        positions = glb.accessor(attrs["POSITION"], "VEC3", {5126})
        if normal and strict:
            label = f"{node.get('name', '<unnamed>')} POSITION accessor {attrs['POSITION']}"
            check_basis(glb, attrs, len(positions), label)
        uvs = {}
        for key in coordinates:
            require(key in attrs, f"Missing {key} for texture binding")
            uvs[key] = glb.accessor(attrs[key], "VEC2", {5126, 5121, 5123})
            require(len(uvs[key]) == len(positions), "UV count mismatch")
        yield node, mesh, prim, signature, positions, uvs


def surface(glb, strict):
    """Group by actual material assignment, independent of vertex/primitive order."""
    faces = defaultdict(list)
    for node, mesh, prim, signature, positions, uvs in checked_primitives(glb, strict):
        attrs = prim["attributes"]
        names = mesh.get("extras", {}).get("targetNames", [])
        targets = prim.get("targets", [])
        require(len(names) == len(targets) == len(set(names)), "Missing or ambiguous morph names")
        attributes = {}
        if "COLOR_0" in attrs:
            colors = glb.accessor(attrs["COLOR_0"], None, {5126, 5121, 5123})
            attributes["COLOR_0"] = [(*v, 1.0) if len(v) == 3 else v for v in colors]
        for name, target in zip(names, targets):
            require("POSITION" in target, "Missing morph displacement")
            attributes["morph:" + name] = glb.accessor(target["POSITION"], "VEC3", {5126}, morph=True)
        require(all(len(a) == len(positions) for a in attributes.values()), "Attribute count mismatch")
        vertices = [
            (
                pos,
                tuple((k, v[i]) for k, v in uvs.items()),
                None,
                tuple((k, v[i]) for k, v in attributes.items()),
            )
            for i, pos in enumerate(positions)
        ]
        indices = range(len(vertices))
        if "indices" in prim:
            indices = [i for (i,) in glb.accessor(prim["indices"], "SCALAR", {5121, 5123, 5125})]
        require(len(indices) % 3 == 0 and max(indices) < len(vertices), "Invalid triangle indices")
        binding = (node.get("name"), "skin" in node, tuple(names), signature)
        for offset in range(0, len(indices), 3):
            a, b, c = (vertices[i] for i in indices[offset : offset + 3])
            faces[binding].append((a, b, c))
    require(faces, "No rendered triangles")
    return faces


def verify_appearance(reference, candidate):
    before = surface(BinaryGLB(reference), strict=False)
    after = surface(candidate, strict=True)
    for binding, triangles in before.items():
        require(binding in after, f"Material, skin or morph binding changed on {binding[0]}")
        # Use the same oriented, tolerance-aware correspondence as patch audits.
        for _ in pair_faces(
            triangles, after[binding], lambda corner: corner, lambda face: face, allow_degenerate=True
        ):
            pass
    require(before.keys() == after.keys(), "Unexpected surface binding")
    return {"status": "passed", "triangles": sum(map(len, before.values()))}
