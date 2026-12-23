"""Constrained procedural recipes. Never accept executable code through MCP."""

import io
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..storage import atomic
from . import three
from .catalog import BASE

Coord = Annotated[float, Field(ge=-10000, le=10000, allow_inf_nan=False)]
Vector = tuple[Coord, Coord, Coord]
Size = Annotated[float, Field(gt=0, le=100, allow_inf_nan=False)]


class RecipeModel(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Primitive(RecipeModel):
    shape: Literal["box", "sphere", "torus", "cylinder", "tube", "lathe", "extrude"]
    size: tuple[Size, Size, Size] = (1, 1, 1)
    center: Vector = (0, 0, 0)
    rotation: Vector = (0, 0, 0)
    points: list[Vector] = Field(default_factory=list, max_length=32)
    profile: list[tuple[Coord, Coord]] = Field(default_factory=list, max_length=32)
    mirror: bool = False

    @model_validator(mode="after")
    def profile_size(self):
        if self.shape in {"lathe", "extrude"} and len(set(self.profile)) < 3:
            raise ValueError("Provide at least three distinct profile points")
        if self.shape == "lathe" and any(x < 0 for x, _ in self.profile):
            raise ValueError("Lathe radii must be non-negative")
        return self


class Recipe(RecipeModel):
    label: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,30}$")
    generator: Literal["glasses", "button", "ring", "buckle", "ornament", "custom"]
    host: str = Field(min_length=1, max_length=100)
    bone: str = Field(min_length=1, max_length=60)
    anchor: tuple[Coord, Coord]
    width: Size
    resolution: Literal["standard", "high"] = "standard"
    count: int = Field(default=1, ge=1, le=24)
    step: tuple[Coord, Coord] = (0, 0)
    color: str = Field(default="#523323", pattern="^#[0-9a-fA-F]{6}$")
    metallic: float = Field(default=0.15, ge=0, le=1)
    rotation: Vector = (0, 0, 0)
    clearance: float = Field(default=0, ge=0, le=0.2)
    height: float = Field(default=0.36, ge=0.12, le=1)
    thickness: float = Field(default=0.018, ge=0.005, le=0.045)
    temple: float = Field(default=0.78, ge=0.15, le=2)
    petals: int = Field(default=6, ge=3, le=16)
    primitives: list[Primitive] = Field(default_factory=list, max_length=24)

    @model_validator(mode="after")
    def consistent(self):
        if self.count > 1 and self.step == (0, 0):
            raise ValueError("Repeated parts need spacing")
        if (self.generator == "custom") != bool(self.primitives):
            raise ValueError("Only custom designs require primitives")
        if any(p.shape == "tube" and len(set(p.points)) < 2 for p in self.primitives):
            raise ValueError("A tube requires two distinct points")
        return self


def validate(items, design):
    if not isinstance(items, list) or not 1 <= len(items) <= 32:
        raise ValueError("Expected 1 to 32 ornament recipes")
    rows = [Recipe.model_validate(item).model_dump(mode="json") for item in items]
    if (
        len({r["label"] for r in rows}) != len(rows)
        or sum(r["count"] for r in rows) > 48
    ):
        raise ValueError("Require unique labels and at most 48 instances")
    if design and design["recipes"] != [
        {k: r[k] for k in ("label", "generator", "count")} for r in rows
    ]:
        raise ValueError("Match approved component labels, generators and counts")
    return rows


def build(stage, source):
    rows = validate(stage.inputs["ornaments"], stage.state.get("components"))
    path = stage.path
    recipe = path / "recipes.json"
    atomic(recipe, rows)
    data = three.verified((stage.root / three.ARCHIVE).read_bytes())
    with (
        tempfile.TemporaryDirectory() as tmp,
        tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as archive,
    ):
        script = Path(tmp) / "generate.mjs"
        shutil.copyfile(BASE / "engines/three/generate.mjs", script)
        (Path(tmp) / "core.mjs").write_bytes(
            archive.extractfile("package/build/three.core.min.js").read()
        )
        geometry = Path(tmp) / "geometry.json"
        subprocess.run(
            ["node", "--max-old-space-size=512", script, recipe, geometry],
            check=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        stage.blender("ornaments.py", source, recipe, geometry, path)
    return {
        "asset": path / "fitted.glb",
        "assembly_scene": path / "fitted.blend",
        "ornaments": path / "fit.json",
        "recipes": recipe,
    }
