"""Prepare immutable input files for Blender's scoped static component repair."""

import shutil
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from ..storage import atomic, digest
from .catalog import BASE
from .flow import incoming, validate_glb

Point = tuple[float, float, float]


class Patch(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    method: Literal["patch", "import"]
    bounds: tuple[Point, Point]
    joins: list[Point] = Field(min_length=1)
    tolerance: float = Field(default=0.001, gt=0, le=0.01)
    file: str | None = None
    remove: bool = False
    smooth: int = Field(default=0, ge=0, le=20)
    color: tuple[float, float, float] | None = None


def execute(root, path, a, source, options, blender, run):
    spec = Patch.model_validate(options)
    if any(x >= y for x, y in zip(*spec.bounds)):
        raise ValueError("Invalid patch bounds")
    if spec.color and not all(0 <= c <= 1 for c in spec.color):
        raise ValueError("Expected RGB values in [0,1]")
    if spec.method == "import":
        if not spec.file or spec.remove or spec.smooth or spec.color:
            raise ValueError("Provide only file, bounds and joins for re-import")
        supplied = incoming(root, spec.file, {".glb"})
        replacement = path / "submitted.glb"
        shutil.copyfile(supplied, replacement)
        doc = validate_glb(replacement)
        if (
            doc.get("skins")
            or doc.get("animations")
            or any(p.get("targets") for m in doc["meshes"] for p in m["primitives"])
        ):
            raise ValueError("Only static parts may be imported")
    elif spec.file or not (spec.remove or spec.smooth or spec.color):
        raise ValueError("Choose local removal, smoothing or material repair")
    original = Path(source["files"]["piece"])
    req = path / "patch.json"
    atomic(
        req,
        dict(
            **spec.model_dump(),
            original=str(original),
            source_attempt=source["attempt"],
            source_digest=source["digests"]["piece"],
            budget=a["triangles"],
        ),
    )
    run(
        [
            blender,
            "-b",
            "--factory-startup",
            "--disable-autoexec",
            "--python-exit-code",
            "1",
            "--python",
            BASE / "engines/blender/patch_part.py",
            "--",
            req,
        ]
    )
    candidate = path / "piece.glb"
    audit = path / "patch_report.json"
    files = {"piece": candidate, "patch": req, "patch_report": audit}
    if spec.method == "import":
        files["submitted"] = replacement
    if digest(original) != source["digests"]["piece"]:
        raise ValueError("Original component changed during repair")
    return files
