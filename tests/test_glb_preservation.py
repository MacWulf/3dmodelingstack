"""Small in-memory GLBs. No model downloads or checked-in assets."""

from io import BytesIO
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

from PIL import Image

from stack3d.platform.queue.reports import passing_report
from stack3d.quality.animation import check_capture
from stack3d.quality.appearance import verify_appearance
from stack3d.quality.glb_data import BinaryGLB


def fixture(path):
    data, views, accessors = bytearray(), [], []

    def view(payload):
        data.extend(bytes(-len(data) % 4))
        views.append(dict(buffer=0, byteOffset=len(data), byteLength=len(payload)))
        data.extend(payload)
        return len(views) - 1

    def floats(width, values):
        payload = struct.pack(f"<{len(values)}f", *values)
        accessors.append(
            dict(
                bufferView=view(payload),
                componentType=5126,
                count=len(values) // width,
                type="SCALAR" if width == 1 else f"VEC{width}",
            )
        )
        return len(accessors) - 1

    images = []
    for rgb in ((255, 0, 0), (128, 128, 255)):
        png = BytesIO()
        Image.new("RGB", (1, 1), rgb).save(png, "PNG")
        images.append(dict(bufferView=view(png.getvalue()), mimeType="image/png"))
    painted = dict(
        pbrMetallicRoughness=dict(baseColorTexture=dict(index=0)), normalTexture=dict(index=1)
    )
    solid = dict(pbrMetallicRoughness=dict(roughnessFactor=0.4))
    attrs = dict(
        POSITION=floats(3, [0, 0, 0, 1, 0, 0, 0, 1, 0]),
        NORMAL=floats(3, [0, 0, 1] * 3),
        TANGENT=floats(4, [1, 0, 0, 1] * 3),
        TEXCOORD_0=floats(2, [0, 0, 1, 0, 0, 1]),
    )
    targets = [dict(POSITION=floats(3, [x, 0, 0] * 3)) for x in (0.1, 0.2)]
    prims = [
        dict(material=0, attributes=attrs, targets=targets),
        dict(
            material=1, attributes=dict(POSITION=floats(3, [0, 0, 1, 1, 0, 1, 0, 1, 1])), targets=targets
        ),
    ]
    nodes = [dict(name=name, mesh=0) for name in ("A", "B")]
    time = floats(1, [0, 1])
    channels, samplers = [], []
    for i in range(2):
        channels.append(dict(target=dict(node=i, path="weights"), sampler=i))
        samplers.append(dict(input=time, output=floats(1, [0, 0, 1, 0.25 + i * 0.25])))
    doc = dict(
        asset=dict(version="2.0"),
        nodes=nodes,
        scenes=[dict(nodes=[0, 1])],
        meshes=[dict(primitives=prims, extras=dict(targetNames=["Open", "Smile"]))],
        animations=[dict(name="test", channels=channels, samplers=samplers)],
        images=images,
        textures=[dict(source=0), dict(source=1)],
        materials=[painted, solid, {}],
        bufferViews=views,
        accessors=accessors,
        buffers=[dict(byteLength=len(data))],
    )
    header = json.dumps(doc).encode()
    header += b" " * (-len(header) % 4)
    path.write_bytes(
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + len(data), len(header), b"JSON")
        + header
        + struct.pack("<I4s", len(data), b"BIN\0")
        + data
    )


class PreservationTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "reference.glb"
        fixture(self.path)

    def test_reindex_and_ignore_unused(self):
        glb = BinaryGLB(self.path)
        d = glb.doc
        d["materials"].reverse()
        d["materials"][0] = {"normalTexture": {"index": 999}}
        prims = d["meshes"][0]["primitives"]
        prims[0]["material"] = 2
        prims.reverse()
        d["images"].reverse()
        d["textures"].reverse()
        for i, tex in enumerate(d["textures"]):
            tex["source"] = i
        d["materials"][2]["normalTexture"].update(index=0, scale=1)
        d["materials"][2]["pbrMetallicRoughness"]["baseColorTexture"]["index"] = 1
        self.assertEqual(verify_appearance(self.path, glb)["triangles"], 4)

    def test_reject_single_binding_or_attribute_loss(self):
        for case in (
            "albedo",
            "normal",
            "sampler",
            "image",
            "uv_set",
            "missing_uv",
            "uv_value",
            "solid",
            "assignment",
            "missing_tangent",
            "shape",
            "count",
            "nan",
            "parallel",
            "handedness",
            "delta",
        ):
            with self.subTest(case=case), self.assertRaises(ValueError):
                glb = BinaryGLB(self.path)
                d = glb.doc
                painted, solid, _ = d["materials"]
                prim = d["meshes"][0]["primitives"][0]
                attrs = prim["attributes"]
                tangent = d["accessors"][attrs["TANGENT"]]

                def change(index, *values):
                    pos, fmt = glb.location(index, 0)
                    struct.pack_into(fmt, glb.data, pos, *values)

                match case:
                    case "albedo":
                        del painted["pbrMetallicRoughness"]["baseColorTexture"]
                    case "normal":
                        del painted["normalTexture"]
                    case "sampler":
                        d["samplers"] = [dict(wrapT=33071)]
                        d["textures"][0]["sampler"] = 0
                    case "image":
                        d["textures"][0]["source"] = 1
                    case "uv_set":
                        attrs["TEXCOORD_1"] = attrs["TEXCOORD_0"]
                        painted["normalTexture"]["texCoord"] = 1
                    case "missing_uv":
                        del attrs["TEXCOORD_0"]
                    case "uv_value":
                        change(attrs["TEXCOORD_0"], 0.5, 0)
                    case "solid":
                        solid["pbrMetallicRoughness"]["roughnessFactor"] = 1
                    case "assignment":
                        prim["material"] = 1
                    case "missing_tangent":
                        del attrs["TANGENT"]
                    case "shape":
                        tangent["type"] = "VEC3"
                    case "count":
                        tangent["count"] = 2
                    case "nan":
                        change(attrs["TANGENT"], float("nan"), 0, 0, 1)
                    case "parallel":
                        change(attrs["TANGENT"], 0, 0, 1, 1)
                    case "handedness":
                        change(attrs["TANGENT"], 1, 0, 0, 0)
                    case "delta":
                        change(prim["targets"][1]["POSITION"], 0, 0, 0)
                verify_appearance(self.path, glb)

    def test_tangent_failure_reports_surface_and_indices(self):
        glb = BinaryGLB(self.path)
        attrs = glb.doc["meshes"][0]["primitives"][0]["attributes"]
        for vertex in (0, 2):
            pos, fmt = glb.location(attrs["TANGENT"], vertex)
            struct.pack_into(fmt, glb.data, pos, 0, 0, 0, 1)
        with self.assertRaisesRegex(
            ValueError, r"[AB] POSITION accessor \d+: Invalid tangent basis on 2/3 vertices; sample indices \[0, 2\]"
        ):
            verify_appearance(self.path, glb)

    def test_each_requested_morph_on_each_object(self):
        layers = [
            dict(target=dict(kind="morph", mesh=obj, name=name), values=[0, value])
            for obj, smile in [("A", 0.25), ("B", 0.5)]
            for name, value in [("Open", 1), ("Smile", smile)]
        ]

        def check(glb):
            return check_capture(glb, layers, 1, 2)

        self.assertEqual(len(check(BinaryGLB(self.path))["morphs"]), 4)
        for case in ("object", "hidden", "column", "weight", "clock", "joint"):
            with self.subTest(case=case), self.assertRaises(ValueError):
                glb = BinaryGLB(self.path)
                anim = glb.doc["animations"][0]
                sampler = anim["samplers"][1]
                match case:
                    case "object":
                        anim["channels"].pop()
                    case "hidden":
                        glb.doc["scenes"][0]["nodes"].pop()
                    case "column":
                        glb.doc["meshes"][0]["extras"]["targetNames"].reverse()
                    case "weight":
                        struct.pack_into("<f", glb.data, glb.location(sampler["output"], 3)[0], 0.25)
                    case "clock":
                        struct.pack_into("<f", glb.data, glb.location(sampler["input"], 1)[0], 0.9)
                    case "joint":
                        layers.append(dict(target=dict(kind="rotation", name="lost")))
                check(glb)

    def test_mixed_without_reference_requires_review(self):
        script = Path(__file__).resolve().parents[1] / "src/stack3d/quality/verify-glb.py"

        def report(*args):
            return json.loads(subprocess.check_output([sys.executable, script, self.path, *args]))

        unverified = report()
        self.assertEqual(len(unverified["materials"]), 2)
        state = {"history": []}
        self.assertIsNone(passing_report(state, "verify", unverified))
        verified = report("--appearance-from", self.path)
        self.assertIsNotNone(passing_report(state, "verify", verified))
