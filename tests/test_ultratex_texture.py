import copy
from pathlib import Path
import struct
import tempfile
import unittest

from scripts.apply_ultratex import apply, glb_bytes, load_glb, surface_signature
from scripts.run_ultratex import graph


class UltraTexTextureTests(unittest.TestCase):
    def fixture(self):
        points = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
        uv = struct.pack("<6f", 0, 0, 1, 0, 0, 1)
        faces = bytes((0, 1, 2))
        color = b"fixture-color"
        data = points + uv + faces + color
        doc = {"asset": {"version": "2.0"}, "buffers": [{"byteLength": len(data)}],
               "bufferViews": [{"buffer": 0, "byteOffset": offset, "byteLength": length}
                               for offset, length in [(0, 36), (36, 24), (60, 3), (63, len(color))]],
               "accessors": [{"bufferView": i, "componentType": t, "type": kind, "count": 3}
                             for i, t, kind in [(0, 5126, "VEC3"), (1, 5126, "VEC2"), (2, 5121, "SCALAR")]],
               "meshes": [{"primitives": [{"attributes": {"POSITION": 0, "TEXCOORD_0": 1},
                                            "indices": 2, "material": 0}]}],
               "textures": [{"source": 0}],
               "images": [{"bufferView": 3, "mimeType": "image/png"}],
               "materials": [{"pbrMetallicRoughness": {"baseColorTexture": {"index": 0},
                                                        "metallicRoughnessTexture": {"index": 0}},
                              "normalTexture": {"index": 0}}],
               "animations": [{"name": "Idle"}, {"name": "Walk"}, {"name": "Run"}],
               "skins": [{"joints": [0]}]}
        return doc, data

    def test_only_base_color_changes_and_original_binary_is_reused(self):
        target, payload = self.fixture()
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / name for name in ("target.glb", "painted.glb", "result.glb")]
            for path in paths[:2]:
                path.write_bytes(glb_bytes(target, payload))
            result = apply(*paths)
            doc, edited = load_glb(paths[-1])
            self.assertEqual(result["animations"], ["Idle", "Walk", "Run"])
            self.assertEqual(result["triangles"], 1)
            self.assertEqual(doc["skins"], target["skins"])
            self.assertEqual(doc["accessors"], target["accessors"])
            self.assertEqual(doc["materials"][0]["normalTexture"], {"index": 0})
            self.assertEqual(doc["materials"][0]["pbrMetallicRoughness"]["metallicRoughnessTexture"], {"index": 0})
            self.assertEqual(doc["materials"][0]["pbrMetallicRoughness"]["baseColorTexture"], {"index": 1})
            self.assertTrue(edited.startswith(load_glb(paths[0])[1]))
            with self.assertRaises(FileExistsError):
                apply(*paths)

    def test_signature_rejects_changed_uv_coordinates(self):
        doc, binary = self.fixture()
        moved = bytearray(binary)
        struct.pack_into("<f", moved, 36, .12)
        self.assertNotEqual(surface_signature(doc, binary), surface_signature(copy.deepcopy(doc), moved))

    def test_published_graph_preserves_uv_and_has_two_texture_branches(self):
        nodes = graph("unchanged.glb", "reference.jpg", 7)
        self.assertEqual(nodes["uv"]["inputs"]["uv_mode"], "keep_existing")
        self.assertEqual(nodes["albedo"]["inputs"]["view_count"], 12)
        self.assertEqual(nodes["mr"]["inputs"]["view_count"], 6)
        self.assertEqual(nodes["albedo"]["inputs"]["seed"], nodes["mr"]["inputs"]["seed"])
        self.assertEqual(nodes["bake"]["inputs"]["upscale_mode"], "sharp_anchor_v2")
