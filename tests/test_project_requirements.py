"""Contract, measurement and approval checks without external inference."""
import copy
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch

from test_glb_preservation import fixture

from stack3d.platform import capabilities, catalog, cli, flow, planning, routing
from stack3d.platform.queue import plan, scheduler, store
from stack3d.platform.queue.reports import passing_report
from stack3d.platform.requirements import normalize, state_contract
from stack3d.quality.glb_data import BinaryGLB
from stack3d.quality.requirements import evaluate, require_pass
from stack3d.storage import atomic, digest, fingerprint, read


def write_glb(path, doc, data):
    doc["buffers"] = [{"byteLength": len(data)}]
    data += bytes(-len(data) % 4)
    header = json.dumps(doc).encode()
    header += b" " * (-len(header) % 4)
    path.write_bytes(
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(header) + len(data), len(header), b"JSON")
        + header + struct.pack("<I4s", len(data), b"BIN\0") + data
    )


def append_accessor(doc, data, kind, component, count, payload):
    data.extend(bytes(-len(data) % 4))
    view = len(doc["bufferViews"])
    doc["bufferViews"].append({"buffer": 0, "byteOffset": len(data), "byteLength": len(payload)})
    data.extend(payload)
    index = len(doc["accessors"])
    doc["accessors"].append(dict(bufferView=view, componentType=component, count=count, type=kind))
    return index


class ContractTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        cli.init(self.root)
        atomic(self.root / "settings.json", {"previews": False})
        self.file = self.root / "imports" / "subject.glb"
        fixture(self.file)
        # Work only on workspace fixtures; all geometry and textures are in-memory.

    def test_strict_schema_and_target_conflicts(self):
        for req in (
            {"unknown": 1}, {"schema_version": True}, {"schema_version": 2},
            {"max_triangles": True}, {"max_triangles": 1.5}, {"max_triangles": -1},
            {"symmetry": {"axis": "X", "plane_offset": float("nan"), "max_distance_ratio": .005, "min_coverage": .98}},
            {"symmetry": {"axis": "W", "plane_offset": 0, "max_distance_ratio": .005, "min_coverage": .98}},
            {"texture": {"required_maps": ["base_color"], "min_size_px": 2048, "max_size_px": 1024}},
            {"texture": {"required_maps": ["normal", "normal"]}},
            {"animation": {"required_clips": ["Walk", "Walk"]}},
            {"animation": {"required": False, "required_clips": ["Walk"]}},
            {"rig": {"required": "yes"}},
        ):
            with self.subTest(req=req), self.assertRaises(ValueError):
                normalize(req, "animated")
        with self.assertRaisesRegex(ValueError, "target=animated"):
            normalize({"animation": {"required_clips": ["Walk"]}}, "mesh")
        with self.assertRaisesRegex(ValueError, "target=rigged"):
            normalize({"rig": {"required": True}}, "mesh")
        self.assertIsNone(normalize({}, "mesh"))
        self.assertIsNone(normalize({"rig": {"required": False}, "animation": {"required": False}}, "mesh"))

    def test_capability_catalog_is_projection_and_not_executable(self):
        adapter = self.root / "components" / "custom.json"
        atomic(adapter, {
            "id": "local-adapter", "version": "fixture", "stage": "generate",
            "argv": [str(self.root / "secret.exe"), "{brief}", "{output}"],
            "required_paths": [str(self.root / "private-model")],
            "network": False, "paid": False, "traits": ["local"],
        })
        result = capabilities.describe(self.root)
        self.assertEqual({row["id"] for row in result["components"]}, set(catalog.catalog(self.root)))
        custom = capabilities.describe(self.root, component="local-adapter")["components"][0]
        self.assertEqual(custom["traits"], ["local"])
        self.assertNotIn("argv", custom)
        self.assertNotIn("private-model", str(custom))
        self.assertNotIn("secret.exe", str(custom))
        self.assertEqual(capabilities.describe(self.root, "rig")["stages"][0]["stage"], "rig")
        animate = capabilities.describe(self.root, "animate")["stages"][0]["component_inputs"]
        self.assertEqual(animate["retarget"]["automatic_inputs"], ["bone_map"])
        self.assertIn("symmetry", result["conditional_dependencies"])
        for stage, expected in (("prepare", "pixelartistry"), ("isolate", "pixelartistry"), ("skeleton", "unirig")):
            discovered = capabilities.describe(self.root, stage)
            self.assertEqual([row["id"] for row in discovered["components"]], [expected])
            self.assertTrue(discovered["components"][0]["default"])
        with self.assertRaisesRegex(ValueError, "does not match"):
            capabilities.describe(self.root, "skeleton", "blender-humanoid")

        external = read(adapter)
        external.update(id="external-motion", stage="animate")
        atomic(self.root / "components" / "movement.json", external)
        selected = capabilities.describe(self.root, stage="animate", component="external-motion")
        self.assertEqual(selected["stages"][0]["component_inputs"], {
            "external-motion": {"required": [], "automatic_inputs": []}})

        with self.assertRaisesRegex(ValueError, "does not match"):
            capabilities.describe(self.root, stage="rig", component="local-adapter")

    def test_plan_and_routing_carry_contract_without_changing_old_shape(self):
        base = planning.plan(self.root, source="mesh", target="mesh")
        self.assertNotIn("requirements", base[-1])
        req = {"max_triangles": 4}
        glb = BinaryGLB(self.file)
        glb.doc.pop("animations")
        write_glb(self.file, glb.doc, glb.data[glb.bin:glb.bin+glb.bin_length])
        routed = routing.recommend(self.root, "mesh", "subject.glb", requirements=req)
        self.assertEqual(routed["arguments"]["requirements"], normalize(req, "mesh"))
        self.assertEqual(routed["steps"][-1]["requirements"], normalize(req, "mesh"))
        self.assertEqual(routed["steps"][:-1], base[:-1])
        with self.assertRaisesRegex(ValueError, "Project options"):
            routing.recommend(self.root, "preview", "subject.glb", requirements=req)

    def test_legacy_and_empty_projects_preserve_state_shape(self):
        old = flow.create(self.root, "legacy", "subject.glb", "mesh", "mesh")
        empty = flow.create(self.root, "empty", "subject.glb", "mesh", "mesh", requirements={})
        for result in (old, empty):
            self.assertNotIn("requirements", result)
            self.assertIsNone(state_contract(flow.load(self.root, result["id"])))
        job = flow.create(self.root, "budget", "subject.glb", "mesh", "mesh",
                          requirements={"max_triangles": 4})
        s = flow.load(self.root, job["id"])
        self.assertEqual(s["requirements_digest"], fingerprint(s["requirements"]))
        s["requirements"]["max_triangles"] = 400
        atomic(flow.folder(self.root, job["id"]) / "project.json", s)
        with self.assertRaisesRegex(ValueError, "changed"):
            flow.approve(self.root, job["id"])

    def test_budget_counts_active_instances_and_rejects_unsupported_geometry(self):
        req = normalize({"max_triangles": 4}, "mesh")
        report = evaluate(self.file, req)
        self.assertEqual(report["checks"][0]["actual"], 4)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(evaluate(self.file, normalize({"max_triangles": 3}, "mesh"))["status"], "failed")
        g = BinaryGLB(self.file)
        g.doc["nodes"][0]["extensions"] = {"EXT_mesh_gpu_instancing": {"attributes": {}}}
        write_glb(self.file, g.doc, g.data[g.bin:g.bin+g.bin_length])
        self.assertEqual(evaluate(self.file, req)["status"], "unverified")

    def test_triangle_lists_strips_fans_share_header_and_binary_count(self):
        import runpy
        from stack3d.quality import glb_data
        inspect = runpy.run_path(str(Path(glb_data.__file__).with_name("verify-glb.py")))["inspect"]
        g = BinaryGLB(self.file)
        data = bytearray(g.data[g.bin:g.bin+g.bin_length])
        second = g.doc["meshes"][0]["primitives"][1]
        second["attributes"]["POSITION"] = append_accessor(
            g.doc, data, "VEC3", 5126, 4, struct.pack("<12f", 0,0,0, 1,0,0, 0,1,0, 1,1,0))
        second["indices"] = append_accessor(g.doc, data, "SCALAR", 5121, 4, bytes([0,1,2,3]))
        for mode in (5, 6):
            second["mode"] = mode
            write_glb(self.file, g.doc, data)
            self.assertEqual(inspect(g.doc)["triangles"], 6)
            report = evaluate(self.file, normalize({"max_triangles": 6}, "mesh"))
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["checks"][0]["actual"], 6)
            self.assertEqual(evaluate(self.file, normalize({"max_triangles": 5}, "mesh"))["status"], "failed")
        second["mode"] = 4
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, normalize({"max_triangles": 6}, "mesh"))["status"], "unverified")

    def test_texture_all_used_materials_and_actual_uvs(self):
        req = normalize({"texture": {"required_maps": ["base_color", "normal"], "min_size_px": 1, "max_size_px": 1}}, "mesh")
        self.assertEqual(evaluate(self.file, req)["status"], "failed")  # second primitive is solid
        g = BinaryGLB(self.file)
        first, second = g.doc["meshes"][0]["primitives"]
        second["material"] = first["material"]
        second["attributes"]["TEXCOORD_0"] = first["attributes"]["TEXCOORD_0"]
        write_glb(self.file, g.doc, g.data[g.bin:g.bin+g.bin_length])
        report = evaluate(self.file, req)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["checks"][0]["actual"]["valid_bindings"], 8)
        bad = normalize({"texture": {"required_maps": ["base_color"], "min_size_px": 2}}, "mesh")
        self.assertEqual(evaluate(self.file, bad)["status"], "failed")
        g = BinaryGLB(self.file)
        del g.doc["meshes"][0]["primitives"][1]["attributes"]["TEXCOORD_0"]
        write_glb(self.file, g.doc, g.data[g.bin:g.bin+g.bin_length])
        self.assertEqual(evaluate(self.file, req)["status"], "failed")

    def test_active_skin_weights_and_joint_indices(self):
        req = normalize({"rig": {"required": True}}, "rigged")
        self.assertEqual(evaluate(self.file, req)["status"], "failed")
        g = BinaryGLB(self.file)
        data = bytearray(g.data[g.bin:g.bin+g.bin_length])
        g.doc["nodes"].append({"name": "joint"})
        g.doc["scenes"][0]["nodes"].append(2)
        g.doc["skins"] = [{"joints": [2]}]
        for node in g.doc["nodes"][:2]:
            node["skin"] = 0
        joints = append_accessor(g.doc, data, "VEC4", 5121, 3, bytes(12))
        weights = append_accessor(g.doc, data, "VEC4", 5126, 3, struct.pack("<12f", *([1,0,0,0]*3)))
        for p in g.doc["meshes"][0]["primitives"]:
            p["attributes"].update(JOINTS_0=joints, WEIGHTS_0=weights)
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "passed")  # absent bind matrices = identity
        g = BinaryGLB(self.file)
        data = bytearray(g.data[g.bin:g.bin+g.bin_length])
        g.doc["nodes"].append({"name": "joint2"})
        g.doc["scenes"][0]["nodes"].append(3)
        skin = g.doc["skins"][0]
        skin["joints"].append(3)
        matrix = [1.0 if i%5==0 else 0.0 for i in range(16)]
        skin["inverseBindMatrices"] = append_accessor(g.doc, data, "MAT4", 5126, 1, struct.pack("<16f", *matrix))
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "unverified")  # insufficient explicit matrices
        skin["inverseBindMatrices"] = append_accessor(g.doc, data, "MAT4", 5126, 2, struct.pack("<32f", *(matrix*2)))
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "passed")
        dense = skin["inverseBindMatrices"]
        idx = append_accessor(g.doc, data, "SCALAR", 5121, 1, bytes([1]))
        shifted = matrix.copy()
        shifted[12] = -.25
        replacement = append_accessor(g.doc, data, "MAT4", 5126, 1, struct.pack("<16f", *shifted))
        sparse = {"count": 1, "indices": {"bufferView": g.doc["accessors"][idx]["bufferView"], "componentType": 5121},
                  "values": {"bufferView": g.doc["accessors"][replacement]["bufferView"]}}
        g.doc["accessors"][dense]["sparse"] = sparse
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "passed")
        self.assertEqual(BinaryGLB(self.file).accessor(dense, "MAT4", {5126})[1][12], -.25)
        # A completely sparse MAT4 accessor has an implicit zero-filled base.
        idx2 = append_accessor(g.doc, data, "SCALAR", 5121, 2, bytes([0,1]))
        vals2 = append_accessor(g.doc, data, "MAT4", 5126, 2, struct.pack("<32f", *(matrix+shifted)))
        zero = len(g.doc["accessors"])
        g.doc["accessors"].append({"type":"MAT4","componentType":5126,"count":2,
            "sparse":{"count":2,"indices":{"bufferView":g.doc["accessors"][idx2]["bufferView"],"componentType":5121},
                      "values":{"bufferView":g.doc["accessors"][vals2]["bufferView"]}}})
        skin["inverseBindMatrices"] = zero
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "passed")
        self.assertEqual(BinaryGLB(self.file).accessor(zero, "MAT4", {5126})[0], tuple(matrix))
        # With one implicit zero row still unfilled, the matrix is not affine.
        g.doc["accessors"][zero]["sparse"] = sparse
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "unverified")
        # Restore dense case for independent non-finite data test below.
        skin["inverseBindMatrices"] = dense
        g.doc["accessors"][dense].pop("sparse")
        write_glb(self.file, g.doc, data)
        g = BinaryGLB(self.file)
        offset, fmt = g.location(skin["inverseBindMatrices"], 0)
        struct.pack_into(fmt, g.data, offset, float("nan"), *matrix[1:])
        self.file.write_bytes(g.data)
        self.assertEqual(evaluate(self.file, req)["status"], "unverified")
        write_glb(self.file, g.doc, data)
        g = BinaryGLB(self.file)
        offset, fmt = g.location(weights, 0)
        struct.pack_into(fmt, g.data, offset, 0,0,0,0)
        self.file.write_bytes(g.data)
        self.assertEqual(evaluate(self.file, req)["status"], "failed")
        g = BinaryGLB(self.file)
        offset, fmt = g.location(joints, 0)
        struct.pack_into(fmt, g.data, offset, 2,0,0,0)
        self.file.write_bytes(g.data)
        self.assertEqual(evaluate(self.file, req)["status"], "unverified")

    def test_animation_named_clip_and_invalid_time(self):
        req = normalize({"animation": {"required_clips": ["test"]}}, "animated")
        self.assertEqual(evaluate(self.file, req)["status"], "passed")
        other = normalize({"animation": {"required_clips": ["Walk"]}}, "animated")
        self.assertEqual(evaluate(self.file, other)["status"], "failed")
        g = BinaryGLB(self.file)
        accessor = g.doc["animations"][0]["samplers"][0]["input"]
        offset, fmt = g.location(accessor, 1)
        struct.pack_into(fmt, g.data, offset, 0)
        self.file.write_bytes(g.data)
        self.assertEqual(evaluate(self.file, req)["status"], "unverified")

    def test_animation_requires_active_scene_keyframe_span(self):
        req = normalize({"animation": {"required_clips": ["test"]}}, "animated")
        g = BinaryGLB(self.file)
        data = bytearray(g.data[g.bin:g.bin+g.bin_length])
        g.doc["scenes"] = [{"nodes": [0]}, {"nodes": [1]}]
        g.doc["scene"] = 0
        clip = g.doc["animations"][0]
        all_channels = clip["channels"]
        clip["channels"] = all_channels[1:]
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "failed")
        clip["channels"] = all_channels
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "passed")
        time = append_accessor(g.doc, data, "SCALAR", 5126, 1, struct.pack("<f", 0))
        output = append_accessor(g.doc, data, "SCALAR", 5126, 2, struct.pack("<2f", 0,0))
        clip["samplers"][0].update(input=time, output=output)
        write_glb(self.file, g.doc, data)
        self.assertEqual(evaluate(self.file, req)["status"], "failed") # only other scene has span

    def test_symmetry_unverified_or_failed_and_hash_binding(self):
        req = normalize({"symmetry": {"axis": "X", "plane_offset": 0, "max_distance_ratio": .005,
                                      "min_coverage": .98}}, "mesh")
        self.assertEqual(evaluate(self.file, req)["status"], "unverified")
        measured = dict(method="blender_surface_v1", status="measured", spec=req["symmetry"],
                        negative_coverage=.99, positive_coverage=.96, asset_sha256=digest(self.file),
                        triangles=4, samples=50000, sample_counts={"positive":25000,"negative":25000,"plane":0}, extent=1.0)
        self.assertEqual(evaluate(self.file, req, measured)["status"], "failed")
        measured["positive_coverage"] = .98
        report = {"requirements": evaluate(self.file, req, measured)}
        state = dict(target="mesh", requirements=req, requirements_digest=fingerprint(req))
        require_pass(state, report, self.file)
        broken = copy.deepcopy(report)
        broken["requirements"]["checks"] = []
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            require_pass(state, broken, self.file)
        broken = copy.deepcopy(report)
        broken["requirements"]["checks"][0]["status"] = "failed"
        with self.assertRaisesRegex(ValueError, "not verified"):
            require_pass(state, broken, self.file)
        broken = copy.deepcopy(report)
        broken["requirements"]["asset_sha256"] = "wrong"
        with self.assertRaisesRegex(ValueError, "different asset"):
            require_pass(state, broken, self.file)

    def create_budget_project(self, maximum):
        job = flow.create(self.root, "verify imported mesh", "subject.glb", "mesh", "mesh",
                          requirements={"max_triangles": maximum})["id"]
        flow.approve(self.root, job)
        return job

    def test_manual_review_and_export_enforce_requirement(self):
        job = self.create_budget_project(4)
        status = flow.start(self.root, job, sync=True)
        self.assertEqual(status["requirements_report"]["status"], "passed")
        flow.review(self.root, job, 1, "approve", "Measured fixture")
        result = flow.export(self.root, job)
        self.assertEqual(read(Path(result["report"]))["requirements"]["status"], "passed")
        failing = self.create_budget_project(3)
        status = flow.start(self.root, failing, sync=True)
        self.assertEqual(status["status"], "review")
        self.assertEqual(status["requirements_report"]["status"], "failed")
        self.assertIn("max_triangles", status["approval_blocked"])
        with self.assertRaisesRegex(ValueError, "max_triangles"):
            flow.review(self.root, failing, 1, "approve", "Cannot waive this")
        with self.assertRaises(ValueError):
            flow.export(self.root, failing)
        # A legacy/malformed terminal state cannot export unverified constraints.
        state = flow.load(self.root, failing)
        state["history"][-1]["decision"] = "approve"
        state["status"] = "complete"
        atomic(flow.folder(self.root, failing) / "project.json", state)
        with self.assertRaisesRegex(ValueError, "max_triangles"):
            flow.export(self.root, failing)

    def test_queue_requires_same_gate_but_other_job_progresses(self):
        g = BinaryGLB(self.file)
        first, second = g.doc["meshes"][0]["primitives"]
        second["material"] = first["material"]
        second["attributes"]["TEXCOORD_0"] = first["attributes"]["TEXCOORD_0"]
        write_glb(self.file, g.doc, g.data[g.bin:g.bin+g.bin_length])
        bad, good = self.create_budget_project(3), self.create_budget_project(4)
        plan.edit(self.root, "q", "create")
        plan.edit(self.root, "q", "add", items=plan.expand(self.root, bad, {}) + plan.expand(self.root, good, {}))
        plan.edit(self.root, "q", "resume")
        actual = scheduler.launch
        def sync(root, name, task):
            if task["stage"] == "export":
                return actual(root, name, task)
            flow.start(root, task["job"], task["inputs"], claim=task, sync=True)
        with patch.object(scheduler, "launch", side_effect=sync):
            for _ in range(8):
                scheduler.tick(self.root)
        tasks = store.status(self.root, "q")["queues"]["q"]["tasks"]
        self.assertEqual([task["state"] for task in tasks], ["review", "queued", "done", "done"])
        self.assertEqual(flow.load(self.root, bad)["status"], "review")
        self.assertEqual(flow.load(self.root, good)["status"], "complete")
