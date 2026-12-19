"""Apply UltraTex color to an existing rigged GLB after checking geometry/UV correspondence."""
import argparse
from collections import Counter
import json
from pathlib import Path
import struct


def load_glb(path):
    data = path.read_bytes()
    if len(data) < 28 or struct.unpack_from("<4sII", data) != (b"glTF", 2, len(data)):
        raise ValueError(f"{path}: expected a binary glTF 2.0 file")
    chunks = {}
    offset = 12
    while offset < len(data):
        size, kind = struct.unpack_from("<I4s", data, offset)
        offset += 8
        chunks[kind] = data[offset:offset+size]
        offset += size
    if offset != len(data) or chunks.keys() != {b"JSON", b"BIN\0"}:
        raise ValueError(f"{path}: expected one JSON chunk and one BIN chunk")
    return json.loads(chunks[b"JSON"]), chunks[b"BIN\0"]


def glb_bytes(doc, binary):
    parts = []
    for kind, body, pad in ((b"JSON", json.dumps(doc, separators=(",", ":"), allow_nan=False).encode(), b" "),
                            (b"BIN\0", binary, b"\0")):
        body += pad * (-len(body) % 4)
        parts.append(struct.pack("<I4s", len(body), kind) + body)
    body = b"".join(parts)
    return struct.pack("<4sII", b"glTF", 2, len(body)+12) + body


def accessor(doc, binary, index):
    info = doc["accessors"][index]
    components = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[info["type"]]
    if "sparse" in info or info.get("normalized"):
        raise ValueError("This transfer expects dense non-normalized mesh attributes")
    fmt = struct.Struct("<"+{5121:"B", 5123:"H", 5125:"I", 5126:"f"}[info["componentType"]]*components)
    view = doc["bufferViews"][info["bufferView"]]
    start = view.get("byteOffset", 0) + info.get("byteOffset", 0)
    stride = view.get("byteStride", fmt.size)
    return [fmt.unpack_from(binary, start+i*stride) for i in range(info["count"])]


def primitive(doc):
    prims = [p for mesh in doc["meshes"] for p in mesh["primitives"]]
    if len(prims) != 1 or prims[0].get("mode", 4) != 4:
        raise ValueError("Expected one indexed, triangulated character primitive")
    return prims[0]


def surface_signature(doc, binary):
    """Match UVs to the same corners, allowing uniform centering/scaling by UltraTex."""
    p = primitive(doc)
    positions = accessor(doc, binary, p["attributes"]["POSITION"])
    uv = accessor(doc, binary, p["attributes"]["TEXCOORD_0"])
    components = list(zip(*positions))
    lo = [min(values) for values in components]
    extent = max(max(values)-low for low, values in zip(lo, components))
    if extent <= 0 or len(positions) != len(uv):
        raise ValueError("Invalid positions or UV array")
    corners = [tuple(round((x-base)/extent, 4) for x, base in zip(pos, lo)) +
               tuple(round(t, 5) for t in tex) for pos, tex in zip(positions, uv)]
    indices = [i for i, in accessor(doc, binary, p["indices"])]
    if not indices or len(indices) % 3:
        raise ValueError("Expected triangles")
    return Counter(tuple(sorted(corners[index] for index in indices[k:k+3]))
                   for k in range(0, len(indices), 3))


def base_texture(doc):
    material = doc["materials"][primitive(doc)["material"]]["pbrMetallicRoughness"]
    slot = material["baseColorTexture"]
    if slot.get("texCoord", 0) != 0 or slot.get("extensions"):
        raise ValueError("Expected untransformed TEXCOORD_0 for Base Color")
    return material, slot


def embed_color(doc, binary, image, mime):
    material, slot = base_texture(doc)
    previous = doc["textures"][slot["index"]]
    offset = len(binary) + (-len(binary) % 4)
    buffer_view = len(doc["bufferViews"])
    doc["bufferViews"].append({"buffer": 0, "byteOffset": offset, "byteLength": len(image)})
    images = doc["images"]
    texture = {"source": len(images)}
    if "sampler" in previous:
        texture["sampler"] = previous["sampler"]
    images.append({"bufferView": buffer_view, "mimeType": mime, "name": "UltraTex Base Color"})
    slot["index"] = len(doc["textures"])
    doc["textures"].append(texture)
    binary = binary + b"\0" * (offset-len(binary)) + image
    doc["buffers"][0]["byteLength"] = len(binary)
    return binary


def apply(target_path, material_path, output_path):
    target, payload = load_glb(target_path)
    painted, paint_payload = load_glb(material_path)
    reference = surface_signature(target, payload)
    candidate = surface_signature(painted, paint_payload)
    if reference != candidate:
        raise ValueError(f"Geometry/UV correspondence differs for {sum((reference-candidate).values())} triangles")
    _, slot = base_texture(painted)
    image = painted["images"][painted["textures"][slot["index"]]["source"]]
    mime = image["mimeType"]
    if mime not in ("image/png", "image/jpeg"):
        raise ValueError(f"Unsupported image encoding {mime}")
    view = painted["bufferViews"][image["bufferView"]]
    offset = view.get("byteOffset", 0)
    texture = paint_payload[offset:offset+view["byteLength"]]
    updated = embed_color(target, payload, texture, mime)
    with output_path.open("xb") as file:
        file.write(glb_bytes(target, updated))
    return {"triangles": sum(reference.values()), "animations": [a["name"] for a in target.get("animations", [])],
            "replaced": "baseColorTexture", "texture_bytes": len(texture)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("target", "painted", "output"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    print(json.dumps(apply(args.target, args.painted, args.output), indent=2))


if __name__ == "__main__":
    main()
