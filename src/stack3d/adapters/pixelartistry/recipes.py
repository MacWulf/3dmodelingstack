"""Shared recipe identifiers for the MCP planner and the isolated model venv."""

# Body uses the reviewed 19k triangle budget; separate parts have their own budgets.
BUDGETS = {
    "body": 19000,
    "head": 4500,
    "loincloth": 2000,
    "arm": 2200,
    "leg": 2200,
    "glasses": 1600,
    "hand": 2400,
    "foot": 1800,
    "hair": 2800,
    "garment": 3000,
    "accessory": 1500,
}
PROFILES = {
    "preview": (4, 1024),
    "standard": (12, 2048),
    "high": (25, 2048),
    "production": (25, 4096),
}


def quality(name, gpus):
    # This runtime uses CUDA device 0. Free memory is a planning hint, not a reservation.
    free = gpus[0]["free_mib"] if gpus else 0
    if name == "auto":
        name = "high" if free >= 10240 else "standard" if free >= 7168 else "preview"
    if name not in PROFILES:
        raise ValueError("Unknown quality preset")
    steps, atlas = PROFILES[name]
    return {
        "name": name,
        "steps": steps,
        "atlas": atlas,
        "profile": "body-1536"
        if free >= 14336 and name in ("high", "production")
        else "body-1024",
    }


def apply_texture(graph, preset, variation=0):
    if type(variation) is not int or not 0 <= variation <= 9999:
        raise ValueError("Invalid variation")
    if variation:
        for node in graph.values():
            if node["class_type"] in ("KSampler", "UTXGenerateTextureViewsV23"):
                node["inputs"]["seed"] += variation
    steps, size = PROFILES[preset]
    for key, kind, field, value in [
        ("358", "UTXGenerateTextureViewsV23", "steps", steps),
        ("364", "UTXGenerateTextureViewsV23", "steps", steps),
        ("374", "UTXUnwrapMeshUVV25", "atlas_size", size),
        ("377", "UTXFastSurfaceTextureBaker", "texture_size", size),
    ]:
        node = graph[key]
        if node["class_type"] != kind or not isinstance(node["inputs"].get(field), int):
            raise ValueError(f"Unexpected workflow 08 binding for {kind}.{field}")
        node["inputs"][field] = value
