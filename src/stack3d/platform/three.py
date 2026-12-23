"""Portable offline Three.js inspection. Only the operator CLI can download code."""

import base64
import hashlib
import io
import json
import tarfile
import tempfile
import urllib.request
from pathlib import Path

from . import flow

VERSION = "0.180.0"
ARCHIVE = f"three-{VERSION}.tgz"
SHA256 = "ad66d724565ee29a2467277fa84daa5ed0211d6b8d446e9ef29f6bae0cd14144"
TEMPLATE = Path(__file__).parents[1] / "engines/three/viewer.html"


def verified(data):
    if hashlib.sha256(data).hexdigest() != SHA256:
        raise ValueError("Three.js archive checksum mismatch")
    return data


def provision(root):
    url = "https://registry.npmjs.org/three/-/" + ARCHIVE
    with urllib.request.urlopen(url, timeout=60) as response:
        data = verified(response.read(32 << 20))
    with tempfile.NamedTemporaryFile(dir=root, delete=False) as tmp:
        tmp.write(data)
    Path(tmp.name).replace(root / ARCHIVE)
    return status(root)


def status(root):
    try:
        verified((root / ARCHIVE).read_bytes())
        missing = []
    except (OSError, ValueError):
        missing = ["Run stack3d provision threejs on the host"]
    return {
        "id": "threejs",
        "version": VERSION,
        "stage": "preview",
        "default": True,
        "missing": missing,
    }


def encode(data):
    return base64.b64encode(data).decode("ascii")


def modules(data):
    with tarfile.open(fileobj=io.BytesIO(verified(data)), mode="r:gz") as archive:

        def read(name):
            return archive.extractfile("package/" + name).read()

        files = {
            "core": read("build/three.core.min.js"),
            "three": read("build/three.module.min.js").replace(
                b"./three.core.min.js", b"core"
            ),
            "utils": read("examples/jsm/utils/BufferGeometryUtils.js"),
            "loader": read("examples/jsm/loaders/GLTFLoader.js").replace(
                b"../utils/BufferGeometryUtils.js", b"utils"
            ),
            "orbit": read("examples/jsm/controls/OrbitControls.js"),
        }
        imports = {
            key: "data:text/javascript;base64," + encode(value)
            for key, value in files.items()
        }
        return json.dumps({"imports": imports}), read("LICENSE").decode()


def inspect(path):
    doc = flow.validate_glb(path)
    unsupported = set(doc.get("extensionsRequired", [])) & {
        "KHR_draco_mesh_compression",
        "EXT_meshopt_compression",
        "KHR_texture_basisu",
    }
    if unsupported:
        raise ValueError(
            "Export uncompressed GLB for preview: " + str(sorted(unsupported))
        )
    return doc


def preview(root, source_file=None, job=None):
    if bool(source_file) == bool(job):
        raise ValueError("Choose one import or completed project")
    path = (
        Path(flow.export(root, job)["asset"])
        if job
        else flow.incoming(root, source_file, {".glb"})
    )
    doc = inspect(path)
    try:
        imports, license_text = modules((root / ARCHIVE).read_bytes())
    except (OSError, ValueError) as error:
        raise ValueError("Run stack3d provision threejs on the host") from error
    folder = root / "previews"
    folder.mkdir(exist_ok=True)
    if folder.resolve().parent != root.resolve():
        raise ValueError("Preview directory must be inside workspace")
    template = TEMPLATE.read_text(encoding="utf-8")
    before, after = template.split("__MODEL__")
    with tempfile.NamedTemporaryFile(dir=folder, suffix=".html", delete=False) as out:
        out.write(
            before.replace("__IMPORTS__", imports)
            .replace("__LICENSE__", license_text)
            .encode()
        )
        with path.open("rb") as stream:
            while chunk := stream.read(3 * 1024 * 1024):
                out.write(base64.b64encode(chunk))
        out.write(after.encode())
    return {
        "html": out.name,
        "clips": len(doc.get("animations", [])),
        "note": "Contains the entire model. Inspect locally in a WebGL2 browser. No review recorded.",
    }
