"""Reuse the upstream TripoSR CLI, using local weights only. No API billing."""
import argparse
import json
import os
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[1] / "process.py"))
hidden_run = _process_policy["hidden_run"]
import struct
import subprocess
import sys
import tempfile

if __package__:
    from ..quality.glb_data import parse_glb_header
else:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "quality"))
    from glb_data import parse_glb_header

def normalize_glb(source, output):
    """Convert TripoSR's Z-up/-X-front coordinates into glTF Y-up/+Z-front.

    Vertex colors are retained and assigned an explicit neutral material so
    importers can display and rebake them. No texture map is manufactured here.
    """
    data = Path(source).read_bytes()
    total, length = parse_glb_header(data[:20])
    if total != len(data):
        raise ValueError("Invalid upstream GLB")
    if length > len(data) - 20:
        raise ValueError("Invalid upstream GLB JSON")
    doc = json.loads(data[20:20 + length])
    nodes = doc["nodes"]
    # Column-major rotation: (x, y, z) -> (-y, z, -x), determinant +1.
    for scene in doc["scenes"]:
        index = len(nodes)
        nodes.append({"name": "TripoSR coordinate conversion", "children": scene["nodes"],
                      "matrix": [0,0,-1,0, -1,0,0,0, 0,1,0,0, 0,0,0,1]})
        scene["nodes"] = [index]
    material = None
    for mesh in doc["meshes"]:
        for primitive in mesh["primitives"]:
            if "COLOR_0" not in primitive.get("attributes", {}) or "material" in primitive:
                continue
            if material is None:
                material = len(doc.setdefault("materials", []))
                doc["materials"].append({"name": "TripoSR vertex colour", "pbrMetallicRoughness": {
                    "baseColorFactor": [1,1,1,1], "metallicFactor": 0, "roughnessFactor": 1}})
            primitive["material"] = material
    encoded = json.dumps(doc, separators=(",", ":")).encode("utf-8")
    encoded += b" " * (-len(encoded) % 4)
    binary = data[20 + length:]
    Path(output).write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(encoded) + len(binary),
                                        len(encoded), b"JSON") + encoded + binary)


def run(repo, weights, brief, output, device):
    repo,weights=Path(repo).resolve(),Path(weights).resolve()
    for path in (repo/"run.py",weights/"config.yaml",weights/"model.ckpt"):
        if not path.is_file():
            raise FileNotFoundError(path)
    refs=json.loads(Path(brief).read_text(encoding="utf-8"))["references"]
    if len(refs)!=1:
        raise ValueError("TripoSR adapter needs one foreground reference image")
    with tempfile.TemporaryDirectory() as tmp:
        # Upstream creates the per-image directory only during background removal.
        # Our offline path disables it, so create the directory before export.
        (Path(tmp) / "0").mkdir()
        env={**os.environ,"HF_HUB_OFFLINE":"1","TRANSFORMERS_OFFLINE":"1"}
        # Upstream bake-texture path may output non-GLB data; use vertex colors.
        hidden_run([os.sys.executable,str(repo/"run.py"),str(Path(refs[0]).resolve()),
            "--pretrained-model-name-or-path",str(weights),"--device",device,
            "--output-dir",tmp,"--model-save-format","glb","--no-remove-bg"],
            cwd=repo,env=env,check=True)
        normalize_glb(Path(tmp)/"0"/"mesh.glb", output)

def main():
    p=argparse.ArgumentParser()
    for arg in ("repo","weights","brief","output"):
        p.add_argument("--"+arg,required=True)
    p.add_argument("--device",default="cuda:0")
    a=p.parse_args()
    run(a.repo,a.weights,a.brief,a.output,a.device)
if __name__=="__main__":main()
