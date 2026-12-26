"""Binary GLB access shared by offline verification and Blender patch audits."""

import json
import math
from pathlib import Path
import struct


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def parse_glb_header(header):
    """Decode the common glTF 2.0 JSON header; callers enforce their own scope."""
    require(len(header) == 20, "truncated GLB header")
    magic, version, total, length, kind = struct.unpack("<4sIII4s", header)
    require((magic, version, kind) == (b"glTF", 2, b"JSON"), "invalid GLB header")
    return total, length


def glb_document(path):
    """Read only the JSON chunk; do not allocate embedded images or BIN data."""
    path = Path(path)
    with path.open("rb") as stream:
        try:
            total, length = parse_glb_header(stream.read(20))
            require(total == path.stat().st_size, "invalid GLB header")
            require(length >= 4 and length % 4 == 0 and length + 20 <= total,
                    "invalid GLB JSON chunk")
        except ValueError as exc:
            raise ValueError(f"{path}: {exc}") from exc
        return json.loads(stream.read(length))


def scene_nodes(doc):
    """Yield reachable node indices and objects in the delivered scene."""
    nodes = doc.get("nodes", [])
    scenes = doc.get("scenes")
    if scenes:
        index = doc.get("scene", 0)
        require(type(index) is int and 0 <= index < len(scenes), "Invalid scene")
        pending = list(scenes[index].get("nodes", []))
    else:
        children = {i for node in nodes for i in node.get("children", [])}
        pending = list(set(range(len(nodes))) - children)
    visited = set()
    while pending:
        i = pending.pop()
        require(type(i) is int and 0 <= i < len(nodes) and i not in visited, "Invalid scene hierarchy")
        visited.add(i)
        node = nodes[i]
        pending.extend(node.get("children", []))
        yield i, node


def scene_meshes(doc):
    """Resolve each mesh instance in the active scene, ignoring unused definitions."""
    if not doc.get("nodes") and not doc.get("scenes"):
        for index, mesh in enumerate(doc.get("meshes", [])):
            yield {}, index, mesh
        return
    meshes = doc.get("meshes", [])
    for _, node in scene_nodes(doc):
        if "mesh" in node:
            index = node["mesh"]
            require(type(index) is int and 0 <= index < len(meshes), "Invalid mesh")
            yield node, index, meshes[index]


TRIANGLE_MODES = {4, 5, 6}


def triangle_count(mode, corners):
    """Count delivered triangle elements in glTF list, strip or fan topology."""
    require(type(mode) is int and mode in TRIANGLE_MODES, "Expected triangle-producing primitive")
    require(type(corners) is int and corners >= 3, "Invalid triangle corner count")
    if mode == 4:
        require(corners % 3 == 0, "Invalid triangle list corner count")
        return corners // 3
    return corners - 2


class BinaryGLB:
    def __init__(self, path):
        self.path = Path(path)
        self.data = bytearray(self.path.read_bytes())
        data = self.data
        require(len(data) >= 28, "Truncated GLB")
        total, length = parse_glb_header(data[:20])
        require(total == len(data), "Invalid GLB")
        require(length % 4 == 0 and 28 + length <= total, "Invalid GLB JSON")
        self.doc = doc = json.loads(data[20 : 20 + length])
        bin_length, kind = struct.unpack_from("<I4s", data, 20 + length)
        self.bin = 28 + length
        require(kind == b"BIN\0" and self.bin + bin_length == len(data), "Expected one GLB BIN chunk")
        require(
            len(doc.get("buffers", [])) == 1 and "uri" not in doc["buffers"][0],
            "Expected embedded geometry",
        )
        require(all("uri" not in image for image in doc.get("images", [])), "Expected embedded textures")
        self.bin_length = doc["buffers"][0]["byteLength"]
        require(0 <= self.bin_length <= bin_length, "Invalid buffer length")
        self._texture_signatures = {}

    def layout(self, entry, kind, component, count):
        require(entry["bufferView"] >= 0, "Invalid buffer view")
        view = self.doc["bufferViews"][entry["bufferView"]]
        width = {"SCALAR": 1, "VEC2": 2, "VEC3": 3, "VEC4": 4, "MAT4": 16}[kind]
        require(kind != "MAT4" or component == 5126, "Only floating-point MAT4 accessors are supported")
        fmt = struct.Struct("<" + {5121: "B", 5123: "H", 5125: "I", 5126: "f"}[component] * width)
        stride = view.get("byteStride", fmt.size)
        start = view.get("byteOffset", 0)
        offset = start + entry.get("byteOffset", 0)
        end = start + view["byteLength"]
        require(
            view.get("buffer", 0) == 0
            and stride >= fmt.size
            and 0 <= start <= offset
            and offset + (count - 1) * stride + fmt.size <= end <= self.bin_length,
            "Invalid accessor bounds",
        )
        return self.bin + offset, stride, fmt

    def location(self, index, i):
        a = self.doc["accessors"][index]
        require("sparse" not in a and 0 <= i < a["count"], "Expected dense writable accessor")
        start, stride, fmt = self.layout(a, a["type"], a["componentType"], a["count"])
        return start + i * stride, fmt.format

    def accessor(self, index, kind, types, *, morph=False):
        require(type(index) is int and index >= 0, "Invalid accessor reference")
        a = self.doc["accessors"][index]
        component, count = a["componentType"], a["count"]
        require((kind is None or a["type"] == kind) and component in types, "Unsupported accessor type")
        require(type(count) is int and 0 < count <= 10_000_000, "Invalid accessor count")

        def rows(entry, shape, encoding, size):
            start, stride, fmt = self.layout(entry, shape, encoding, size)
            for i in range(size):
                row = fmt.unpack_from(self.data, start + i * stride)
                require(all(map(math.isfinite, row)), "Nonfinite attribute")
                yield row

        # Sparse morph vectors and floating-point bind matrices share the
        # same zero-base/overlay decoding; other accessors remain conservative.
        sparse_width = 16 if kind == "MAT4" and component == 5126 else 3 if morph and kind == "VEC3" else 0
        if "bufferView" in a:
            result = list(rows(a, a["type"], component, count))
        else:
            require(sparse_width > 0, "Missing buffer view")
            result = [(0.0,) * sparse_width] * count
        if "sparse" in a:
            sparse = a["sparse"]
            size = sparse["count"]
            indices = sparse["indices"]
            encoding = indices["componentType"]
            require(
                sparse_width > 0 and 0 < size <= count and encoding in (5121, 5123, 5125), "Invalid sparse data"
            )
            previous = -1
            for (i,), value in zip(
                rows(indices, "SCALAR", encoding, size), rows(sparse["values"], kind, component, size)
            ):
                require(previous < i < count, "Invalid sparse index")
                result[i] = value
                previous = i
        if a.get("normalized"):
            require(kind != "SCALAR" and component in (5121, 5123), "Unsupported normalized accessor")
            maximum = 255 if component == 5121 else 65535
            result = [tuple(x / maximum for x in row) for row in result]
        return result

    def texture_slots(self, material):
        """Raw channel/UV and sampler properties that import may collapse."""
        result = {}
        if material is None:
            return result

        def visit(node, path=()):
            for k, v in node.items():
                if isinstance(v, dict):
                    if k.endswith("Texture") and "index" in v:
                        result[path + (k,)] = v
                    elif k not in ("extras",):
                        visit(v, path + (k,))

        visit(self.doc["materials"][material])
        return result

    def sampler(self, slot):
        require(slot["index"] >= 0, "Invalid texture reference")
        texture = self.doc["textures"][slot["index"]]
        require("source" in texture and not texture.get("extensions"), "Unsupported texture source")
        require(texture.get("sampler", 0) >= 0 and texture["source"] >= 0, "Invalid texture binding")
        sampler = self.doc["samplers"][texture["sampler"]] if "sampler" in texture else {}
        return {
            k: sampler.get(k, default)
            for k, default in (
                ("magFilter", None),
                ("minFilter", None),
                ("wrapS", 10497),
                ("wrapT", 10497),
            )
        }

    def texture_signature(self, material):
        if material in self._texture_signatures:
            return self._texture_signatures[material]
        result = []
        for path, slot in sorted(self.texture_slots(material).items()):
            # Index is a document-local pointer; decoded image content is
            # verified separately by the Blender shader fingerprint.
            semantic = {k: v for k, v in slot.items() if k not in ("index", "extras")}
            semantic.setdefault("texCoord", 0)
            if path[-1] == "normalTexture":
                semantic.setdefault("scale", 1)
            if path[-1] == "occlusionTexture":
                semantic.setdefault("strength", 1)
            result.append((path, semantic, self.sampler(slot)))
        self._texture_signatures[material] = result
        return result
