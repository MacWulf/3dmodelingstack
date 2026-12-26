"""Local motion capture. Models are provisioned only for selected channels."""

from . import v2
from .models import MODELS, capabilities, metadata, model_path, provision
from .pipeline import VIDEO, capture, execute
from .schema import MAX_FRAMES, Motion, Request, compose

__all__ = [
    "MODELS", "VIDEO", "MAX_FRAMES", "Motion", "Request", "capabilities",
    "capture", "compose", "execute", "metadata", "model_path", "provision", "v2",
]
