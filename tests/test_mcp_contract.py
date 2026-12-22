"""Exercise the published MCP surface offline, rather than only function names.

The protocol and persistence are real. Inference, Godot and remote provider I/O
are controlled fixtures; their separate native/integration suites remain needed.
"""

import base64
from contextlib import asynccontextmanager
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from mcp.shared.memory import create_connected_server_and_client_session

from stack3d import server
from stack3d.platform import cli, flow
from stack3d.remote import Remote
from test_platform import fixture
from test_remote import FakeSession
from test_workflow import FakeBlender

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jR2QAAAAASUVORK5CYII="
)


class Renderer(FakeBlender):
    def process(self, source, folder, options):
        shutil.copyfile(source, folder / "asset.glb")
        (folder / "front.png").write_bytes(PNG)
        return super().process(source, folder, options)

    def repair(self, source, folder, options, geometry=None):
        return self.process(source, folder, options)


class MCPContract(unittest.IsolatedAsyncioTestCase):
    async def test_published_tools_and_behaviour(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "workspace"
            cli.init(root)
            (root / "imports/ref.png").write_bytes(PNG)
            fixture(root / "imports/mesh.glb")
            provider = FakeSession()

            @asynccontextmanager
            async def connect(_provider):
                yield provider

            remote = Remote(Path(directory) / "remote", connector=connect)

            async def download(_provider, _url, dest):
                shutil.copyfile(root / "imports/mesh.glb", dest)
                return dest

            with (
                patch.object(server, "Blender", return_value=Renderer()),
                patch.object(server, "Remote", return_value=remote),
                patch.object(server, "download", side_effect=download),
                patch("stack3d.orchestrator.verify", return_value="GODOT_MESHES=1"),
            ):
                async with create_connected_server_and_client_session(
                    server.build(root)
                ) as client:
                    tools = {t.name: t for t in (await client.list_tools()).tools}
                    covered = set()
                    readonly = {
                        "asset_status",
                        "eligible_providers",
                        "remote_operation_status",
                        "remote_operation_result",
                        "remote_artifact_links",
                        "get_preview",
                        "get_reference",
                        "get_capabilities",
                        "check_environment",
                        "list_components",
                        "get_guidance",
                        "plan_workflow",
                        "get_evidence",
                        "measure_landmarks",
                        "compare_versions",
                        "export_project",
                        "compare_components",
                    }
                    opens_network = {
                        "remote_provider_tools",
                        "remote_provider_read",
                        "execute_remote_operation",
                        "remote_asset_read",
                        "download_remote_version",
                    }
                    for name, tool in tools.items():
                        with self.subTest(tool=name):
                            a = tool.annotations
                            self.assertIsNotNone(a)
                            for field in (
                                "readOnlyHint",
                                "destructiveHint",
                                "idempotentHint",
                                "openWorldHint",
                            ):
                                self.assertIs(
                                    type(getattr(a, field)), bool, (name, field)
                                )
                            self.assertEqual(a.readOnlyHint, name in readonly)
                            self.assertEqual(a.openWorldHint, name in opens_network)
                            if a.readOnlyHint:
                                self.assertFalse(a.destructiveHint)
                                self.assertTrue(a.idempotentHint)
                    for name in (
                        "list_projects",
                        "get_status",
                        "recover_project",
                        "run_next_step",
                        "repair_asset",
                        "remote_provider_tools",
                        "remote_provider_read",
                        "remote_asset_read",
                        "recover_interrupted",
                        "rollback_component",
                        "set_default_component",
                        "execute_remote_operation",
                    ):
                        self.assertTrue(tools[name].annotations.destructiveHint)
                    self.assertFalse(
                        tools["execute_remote_operation"].annotations.idempotentHint
                    )

                    async def call(name, args=None, *, reject=None, image=False):
                        covered.add(name)
                        response = await client.call_tool(name, args or {})
                        if reject:
                            self.assertTrue(response.isError, name)
                            self.assertIn(
                                reject.lower(), response.content[0].text.lower(), name
                            )
                            return
                        self.assertFalse(response.isError, (name, response.content))
                        if image:
                            self.assertEqual(response.content[0].type, "image")
                            return response.content[0].data
                        if response.structuredContent is not None:
                            value = response.structuredContent
                            return value.get("result", value)
                        texts = [c.text for c in response.content]

                        def decode(value):
                            try:
                                return json.loads(value)
                            except ValueError:
                                return value

                        values = [decode(t) for t in texts]
                        if (
                            tools[name].outputSchema
                            and tools[name]
                            .outputSchema.get("properties", {})
                            .get("result", {})
                            .get("type")
                            == "array"
                        ):
                            return values
                        return values[0] if len(values) == 1 else values

                    async def new_asset():
                        return (
                            await call(
                                "create_asset",
                                {
                                    "description": "fixture",
                                    "kind": "prop",
                                    "criteria": ["shape"],
                                    "references": ["ref.png"],
                                },
                            )
                        )["id"]

                    job = await new_asset()
                    self.assertEqual(
                        (await call("asset_status", {"job": job}))["status"], "draft"
                    )
                    self.assertIn(
                        "import", await call("eligible_providers", {"job": job})
                    )
                    self.assertEqual(
                        await call(
                            "get_reference", {"job": job, "index": 0}, image=True
                        ),
                        base64.b64encode(PNG).decode(),
                    )
                    await call(
                        "generate_version",
                        {"job": job, "source": "mesh.glb"},
                        reject="not ready",
                    )
                    self.assertEqual(
                        (await call("approve_asset", {"job": job}))["status"], "ready"
                    )
                    self.assertEqual(
                        (
                            await call(
                                "generate_version", {"job": job, "source": "mesh.glb"}
                            )
                        )["status"],
                        "review",
                    )
                    self.assertEqual(
                        await call(
                            "get_preview",
                            {"job": job, "version": 1, "view": "front"},
                            image=True,
                        ),
                        base64.b64encode(PNG).decode(),
                    )
                    self.assertEqual(
                        (await call("verify_godot_import", {"job": job, "version": 1}))[
                            "status"
                        ],
                        "pass",
                    )
                    self.assertEqual(
                        (
                            await call(
                                "submit_review",
                                {
                                    "job": job,
                                    "scores": {"shape": 70},
                                    "findings": "revise",
                                },
                            )
                        )["status"],
                        "revise",
                    )
                    self.assertEqual(
                        (
                            await call(
                                "repair_asset_version",
                                {
                                    "job": job,
                                    "source_version": 1,
                                    "notes": "repair",
                                    "options": {},
                                },
                            )
                        )["status"],
                        "review",
                    )
                    self.assertEqual(
                        (await call("recover_interrupted", {"job": job}))["status"],
                        "review",
                    )

                    remote_job = await new_asset()
                    await call("approve_asset", {"job": remote_job})
                    catalog = await call("remote_provider_tools", {"provider": "meshy"})
                    self.assertEqual(
                        next(t for t in catalog if t["name"] == "purchase_credits")[
                            "access"
                        ],
                        "denied",
                    )
                    await call(
                        "remote_provider_read",
                        {
                            "provider": "tripo",
                            "tool": "tripo_get_model_task",
                            "arguments": {},
                        },
                    )
                    await call(
                        "remote_provider_read",
                        {
                            "provider": "meshy",
                            "tool": "purchase_credits",
                            "arguments": {},
                        },
                        reject="Not an allowlisted read tool",
                    )
                    op = (
                        await call(
                            "stage_remote_operation",
                            {
                                "job": remote_job,
                                "provider": "meshy",
                                "tool": "image_to_3d",
                                "arguments": {"prompt": "fixture"},
                            },
                        )
                    )["id"]
                    self.assertEqual(
                        (await call("remote_operation_status", {"operation": op}))[
                            "state"
                        ],
                        "awaiting_approval",
                    )
                    await call(
                        "execute_remote_operation",
                        {"operation": op},
                        reject="Fresh local credit approval",
                    )
                    remote.approve(op, 1, 10, "fixture", True)
                    self.assertEqual(
                        (await call("execute_remote_operation", {"operation": op}))[
                            "state"
                        ],
                        "submitted",
                    )
                    await call(
                        "execute_remote_operation",
                        {"operation": op},
                        reject="Fresh local credit approval",
                    )
                    self.assertEqual(
                        sum(name == "image_to_3d" for name, _ in provider.calls), 1
                    )
                    self.assertIn(
                        "content",
                        await call("remote_operation_result", {"operation": op}),
                    )
                    self.assertEqual(
                        await call("remote_artifact_links", {"operation": op}),
                        [{"index": 0, "host": "assets.meshy.ai"}],
                    )
                    self.assertEqual(
                        (
                            await call(
                                "remote_asset_read",
                                {
                                    "job": remote_job,
                                    "provider": "tripo",
                                    "tool": "tripo_get_model_task",
                                    "arguments": {},
                                },
                            )
                        )["state"],
                        "submitted",
                    )
                    self.assertEqual(
                        (
                            await call(
                                "download_remote_version",
                                {
                                    "job": remote_job,
                                    "operation": op,
                                    "link_index": 0,
                                    "license": "fixture",
                                },
                            )
                        )["status"],
                        "review",
                    )
                    await call(
                        "submit_review",
                        {
                            "job": remote_job,
                            "scores": {"shape": 70},
                            "findings": "revise",
                        },
                    )
                    self.assertEqual(
                        (
                            await call(
                                "import_remote_version",
                                {
                                    "job": remote_job,
                                    "operation": op,
                                    "source": "mesh.glb",
                                    "license": "fixture",
                                    "notes": "revision fixture",
                                },
                            )
                        )["status"],
                        "review",
                    )

                    self.assertIn("image", (await call("get_capabilities"))["sources"])
                    self.assertIn("components", await call("check_environment"))
                    self.assertTrue(await call("list_components"))
                    self.assertIn(
                        "3d-modeling",
                        await call("get_guidance", {"topic": "3d-modeling"}),
                    )
                    self.assertTrue(
                        await call(
                            "plan_workflow", {"source": "mesh", "target": "animated"}
                        )
                    )
                    p = (
                        await call(
                            "create_project",
                            {"brief": "fixture", "source_file": "ref.png"},
                        )
                    )["id"]
                    self.assertIn(p, [x["id"] for x in await call("list_projects")])
                    self.assertEqual(
                        (await call("get_status", {"job": p}))["status"], "draft"
                    )
                    self.assertEqual(
                        await call(
                            "get_evidence", {"job": p, "key": "reference"}, image=True
                        ),
                        base64.b64encode(PNG).decode(),
                    )
                    await call("run_next_step", {"job": p}, reject="Check get_status")
                    await call(
                        "repair_asset",
                        {"job": p, "options": {}},
                        reject="Check get_status",
                    )
                    await call(
                        "measure_landmarks",
                        {"job": p, "attempt": 1, "pixels": [[0, 0, 0]]},
                        reject="Invalid attempt",
                    )
                    await call(
                        "compare_versions",
                        {"job": p, "attempts": [1]},
                        reject="Invalid attempt",
                    )
                    await call(
                        "review_step",
                        {
                            "job": p,
                            "attempt": 1,
                            "decision": "approve",
                            "findings": "fixture",
                        },
                        reject="review",
                    )
                    await call(
                        "score_candidate",
                        {"job": p, "attempt": 1, "scores": {}, "findings": "fixture"},
                        reject="review",
                    )
                    await call(
                        "revisit_part",
                        {"job": p, "attempt": 1, "part": "head", "findings": "fixture"},
                        reject="Revisit",
                    )
                    await call(
                        "recover_project", {"job": p}, reject="Only abandoned workers"
                    )
                    await call(
                        "export_project",
                        {"job": p},
                        reject="Finish export verification",
                    )
                    await call(
                        "compare_components",
                        {"trial_jobs": [p]},
                        reject="2 to 10 distinct",
                    )
                    await call(
                        "set_default_component",
                        {"component": "pixelartistry", "trial_job": p},
                        reject="First run and review",
                    )
                    await call("rollback_component", reject="No previous selection")
                    self.assertEqual(
                        (await call("approve_project", {"job": p}))["status"], "ready"
                    )
                    # Positive protocol-to-worker path: a self-contained synthetic mesh,
                    # verified in-process to avoid spawning a Windows scheduled task.
                    mesh_project = (
                        await call(
                            "create_project",
                            {
                                "brief": "verify mesh",
                                "source_file": "mesh.glb",
                                "source": "mesh",
                                "target": "mesh",
                            },
                        )
                    )["id"]
                    await call("approve_project", {"job": mesh_project})
                    original_start = flow.start
                    with patch.object(
                        flow,
                        "start",
                        side_effect=lambda *a, **kw: original_start(
                            *a, **kw, sync=True
                        ),
                    ):
                        self.assertEqual(
                            (await call("run_next_step", {"job": mesh_project}))[
                                "status"
                            ],
                            "review",
                        )
                    self.assertEqual(
                        len(
                            await call(
                                "compare_versions",
                                {"job": mesh_project, "attempts": [1]},
                            )
                        ),
                        1,
                    )
                    self.assertIsInstance(
                        await call(
                            "get_evidence", {"job": mesh_project, "key": "verify"}
                        ),
                        dict,
                    )
                    self.assertEqual(
                        (
                            await call(
                                "review_step",
                                {
                                    "job": mesh_project,
                                    "attempt": 1,
                                    "decision": "approve",
                                    "findings": "synthetic verification fixture",
                                },
                            )
                        )["status"],
                        "complete",
                    )
                    self.assertTrue(
                        Path(
                            (await call("export_project", {"job": mesh_project}))[
                                "asset"
                            ]
                        ).is_file()
                    )
                    self.assertEqual(
                        covered,
                        set(tools),
                        "Every published tool needs a behavioural protocol test",
                    )
