"""Public stdio CPU exercise, using private footage in a disposable workspace."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import sys
import uuid

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def binding(source, bone, axis, **params):
    target = dict(kind="rotation", name=bone, axis=axis)
    if "chain" in params:
        target.update(kind="ik", chain=params.pop("chain"))
    return dict(source=source, target=target, **params)


def check_godot(asset, godot):
    """Corrupt only the second packed weight. The rig and first morph stay intact."""
    from stack3d.quality.export_quality import compare_files
    from stack3d.quality.glb_data import BinaryGLB

    glb = BinaryGLB(asset)
    clip, = glb.doc["animations"]
    channel, = [c for c in clip["channels"] if c["target"]["path"] == "weights"]
    output = clip["samplers"][channel["sampler"]]["output"]
    with tempfile.TemporaryDirectory() as tmp:
        candidate = Path(tmp) / "changed.glb"
        for i in range(1, glb.doc["accessors"][output]["count"], 2):
            offset, fmt = glb.location(output, i)
            struct.pack_into(fmt, glb.data, offset, 0.)
        candidate.write_bytes(glb.data)
        report = compare_files(asset, candidate, godot, {"morph_difference": .0001})
        row, = report["clips"]
        assert row["morph_tracks"] == 2 and row["failed_metrics"] == ["morph_difference"], report
        print("Godot rejected lost second morph", row)


async def main(args):
    workspace = args.workspace.resolve()
    fixture = uuid.uuid4().hex + ".glb"
    blender = [args.blender, "-b", "--factory-startup", "--disable-autoexec", "--python-exit-code",
               "1", "--python", str(Path(__file__).with_name("capture_fixture.py")), "--"]
    subprocess.run([*blender, "create", workspace / "imports" / fixture], check=True)
    params = StdioServerParameters(command=sys.executable, args=["-m", "stack3d.server"],
                                   env={"ASSET_WORKSPACE": str(workspace), "OMP_NUM_THREADS": "4",
                                        **{k: os.environ[k] for k in ("HTTPS_PROXY", "SSL_CERT_FILE", "NO_PROXY")
                                           if args.download_missing and k in os.environ}})
    request = dict(video_file=args.video, target_file=fixture, origin=args.origin,
                   license=args.license, download_missing=args.download_missing)
    if args.v2_profile or args.v2_bvh:
        request.update(v2_profile=args.v2_profile, v2_bvh=args.v2_bvh, tracks=[
            binding("v2.BN_Wing_L_01.x", "Vane", "x"),
            binding("v2.Bip01_Head.y", "Claw", "y"),
            binding("v2.Hips.z", "Fin", "z"),
        ])
    else:
        request.update(tracks=[
            dict(source="face.jawOpen", target=dict(kind="morph", name="Pulse", mesh="Shell")),
            dict(source="face.mouthPucker", target=dict(kind="morph", name="Fold", mesh="Shell")),
            binding("head.x", "Vane", "x"),
        ])
        if not args.face_only:
            request["tracks"].extend([
                binding("hand.Left.6.bend", "Claw", "z", gain=.3),
                binding("hand.Right.6.bend", "Fin", "z", gain=.3),
                binding("pose.11.x", "Rod", "x", chain=2, gain=.5),
                binding("pose.15.y", "Rod", "z", chain=2, gain=-.5),
            ])
    async with stdio_client(params) as (r, w), ClientSession(r, w) as client:
        await client.initialize()
        assert "motion_capture" in {t.name for t in (await client.list_tools()).tools}
        for name, kwargs in [
            ("get_capabilities", {}), ("check_environment", {}),
            ("recommend_tools", dict(goal="motion-capture", source_file=args.video)),
            ("get_guidance", dict(topic="motion-capture-guide")),
            ("motion_capture", {"request": request}),
        ]:
            response = await client.call_tool(name, kwargs)
            assert not response.isError, response.content
        result = response.structuredContent or json.loads(response.content[0].text)
        print(json.dumps(result, indent=2), flush=True)
        subprocess.run([*blender, "verify", result["directory"]], check=True)
        if args.godot and result["channels"]["morphs"]:
            check_godot(result["asset"], args.godot)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("workspace", type=Path)
    parser.add_argument("video", help="relative to workspace/imports")
    parser.add_argument("--origin", required=True)
    parser.add_argument("--license", required=True)
    parser.add_argument("--blender", default="blender")
    parser.add_argument("--godot", help="Also verify detection of a lost blend shape in Godot 4")
    parser.add_argument("--download-missing", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--face-only", action="store_true")
    mode.add_argument("--v2-profile")
    mode.add_argument("--v2-bvh")
    asyncio.run(main(parser.parse_args()))
