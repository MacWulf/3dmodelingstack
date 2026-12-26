"""Optional, immutable acceptance requirements for character projects."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ..storage import fingerprint

PositiveInt = Annotated[int, Field(strict=True, gt=0)]
Coverage = Annotated[float, Field(strict=True, gt=0, le=1, allow_inf_nan=False)]
Name = Annotated[str, Field(min_length=1, max_length=150)]


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class TextureRequirements(Contract):
    required_maps: list[Literal["base_color", "normal", "metallic_roughness"]] = Field(min_length=1, max_length=3)
    min_size_px: PositiveInt | None = None
    max_size_px: PositiveInt | None = None

    @model_validator(mode="after")
    def check_range(self):
        if len(set(self.required_maps)) != len(self.required_maps):
            raise ValueError("Texture maps must be unique")
        if self.min_size_px is not None and self.max_size_px is not None and self.min_size_px > self.max_size_px:
            raise ValueError("Texture size limits are reversed")
        return self


class SymmetryRequirements(Contract):
    axis: Literal["X", "Y", "Z"]
    plane_offset: Annotated[float, Field(strict=True, allow_inf_nan=False)]
    max_distance_ratio: Coverage
    min_coverage: Coverage


class RigRequirements(Contract):
    required: bool = True


class AnimationRequirements(Contract):
    required: bool = Field(default=True, description="False disables this check and cannot be combined with mandatory clip names.")
    required_clips: list[Name] = Field(default_factory=list, max_length=128)

    @field_validator("required_clips")
    @classmethod
    def unique_clips(cls, values):
        if any(not x.strip() for x in values) or len(set(values)) != len(values):
            raise ValueError("Animation clip names must be nonempty and unique")
        return values

    @model_validator(mode="after")
    def explicit_clips_require_animation(self):
        if not self.required and self.required_clips:
            raise ValueError("required_clips needs animation.required=true")
        return self


class ProjectRequirements(Contract):
    schema_version: Literal[1] = 1
    max_triangles: PositiveInt | None = None
    texture: TextureRequirements | None = None
    symmetry: SymmetryRequirements | None = None
    rig: RigRequirements | None = None
    animation: AnimationRequirements | None = None

    @field_validator("schema_version", mode="before")
    @classmethod
    def version_is_integer(cls, value):
        if type(value) is not int:
            raise ValueError("Project requirements schema_version must be an integer")
        return value


CHECK_IDS = ("max_triangles", "texture", "symmetry", "rig", "animation")


def normalize(requirements, target):
    """Reject contradictions before allocating a project or changing a queue."""
    if requirements is None:
        return None
    obj = ProjectRequirements.model_validate(requirements)
    result = obj.model_dump(exclude_none=True)
    if obj.rig and not obj.rig.required:
        result.pop("rig")
    if obj.animation and not obj.animation.required:
        result.pop("animation")
    if "animation" in result and target != "animated":
        raise ValueError("Animation requirements need target=animated")
    if "rig" in result and target not in ("rigged", "animated"):
        raise ValueError("Rig requirements need target=rigged or animated")
    return result if any(key in result for key in CHECK_IDS) else None


def state_contract(state):
    """Load an intact pinned contract; a missing half must never disable a gate."""
    planned = [step["requirements"] for step in state.get("plan", []) if "requirements" in step]
    if "requirements" not in state and "requirements_digest" not in state and not planned:
        return None
    req = normalize(state.get("requirements"), state["target"])
    if req is None or req != state.get("requirements") or fingerprint(req) != state.get("requirements_digest"):
        raise ValueError("Project requirements changed; create a new draft")
    if "plan" in state and planned != [req]:
        raise ValueError("Project requirements changed in the approved plan; create a new draft")
    return req
