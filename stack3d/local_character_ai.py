"""Loopback ComfyUI reference generation and OpenAI-compatible vision review."""
import argparse
import base64
import json
import mimetypes
from pathlib import Path
import struct
import time

import httpx
from .adapters.trellis2 import validate_graph
from .character_pipeline import CRITERIA, visual_review


def client(port, timeout=30):
    if not 1 <= port <= 65535:
        raise ValueError("Invalid local service port")
    return httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=timeout, trust_env=False,
                        follow_redirects=False)


def vision(port, model, instruction, paths):
    content = [{"type": "text", "text": instruction}]
    for path in paths:
        path = Path(path)
        if path.stat().st_size > 12_000_000:
            raise ValueError(f"Oversized vision input: {path.name}")
        media = mimetypes.guess_type(path)[0]
        if media not in ("image/png", "image/jpeg", "image/webp"):
            raise ValueError(f"Unexpected image format: {path.name}")
        encoded = base64.b64encode(path.read_bytes()).decode("ascii")
        content.extend(({"type": "text", "text": path.name}, {
            "type": "image_url", "image_url": {"url": f"data:{media};base64,{encoded}"}}))
    with client(port, 180) as session:
        response = session.post("/v1/chat/completions", json={
            "model": model, "temperature": 0, "max_tokens": 1300,
            "messages": [{"role": "user", "content": content}],
            "response_format": {"type": "json_object"},
        })
        response.raise_for_status()
        return json.loads(response.json()["choices"][0]["message"]["content"])


def download_reference(session, graph, output_id, path, deadline):
    queued = session.post("/prompt", json={"prompt": graph})
    queued.raise_for_status()
    prompt_id = queued.json()["prompt_id"]
    while time.monotonic() < deadline:
        status = session.get(f"/history/{prompt_id}")
        status.raise_for_status()
        completed = status.json().get(prompt_id)
        if completed:
            if completed["status"]["status_str"] != "success":
                raise RuntimeError(f"Local reference inference failed: {completed['status']['messages']}")
            images = completed["outputs"][output_id]["images"]
            if len(images) != 1:
                raise ValueError("Reference graph must save exactly one image per view")
            rendered = session.get("/view", params=images[0])
            rendered.raise_for_status()
            image = rendered.content
            if len(image) < 33 or not image.startswith(b"\x89PNG\r\n\x1a\n") or image[12:16] != b"IHDR":
                raise ValueError("ComfyUI reference must be a PNG")
            width, height = struct.unpack(">II", image[16:24])
            if not (384 <= width <= 4096 and 384 <= height <= 4096):
                raise ValueError("Reference dimensions must be between 384 and 4096 pixels")
            path.write_bytes(image)
            return
        time.sleep(1)
    raise TimeoutError("Local reference inference timed out")


def references(request, args):
    """Run an operator-supplied native ComfyUI graph with explicit front-view conditioning."""
    config = json.loads(args.graph.read_text(encoding="utf-8-sig"))
    front, alternate = config["front"], config["alternate"]
    folder = Path(request["output_directory"])
    deadline = time.monotonic() + args.seconds
    paths = []
    seed = int(config.get("seed", 2026)) + request["attempt"] - 1
    with client(args.comfy_port) as session:
        schemas = session.get("/object_info")
        schemas.raise_for_status()
        schemas = schemas.json()
        for view in request["requested_views"]:
            mode = front if view == "front" else alternate
            prompt = (f"{request['description']}. Full body, {request['pose']}-pose, "
                      f"orthographic {view} view, neutral background, clean readable silhouette.")
            if request.get("feedback"):
                prompt += "\nCorrect these observed defects: " + request["feedback"]
            graph = json.loads(json.dumps(mode["graph"]).replace('"{prompt}"', json.dumps(prompt))
                               .replace('"{seed}"', str(seed)))
            if view != "front":
                if "{front_image}" not in json.dumps(graph):
                    raise ValueError("Alternate view graph requires a {front_image} input")
                graph = json.loads(json.dumps(graph).replace('"{front_image}"', json.dumps(upload_name)))
            validate_graph(graph, schemas)
            path = folder / f"reference-{request['attempt']}-{view}.png"
            download_reference(session, graph, str(mode["output"]), path, deadline)
            paths.append(path)
            if view == "front":
                response = session.post("/upload/image", files={"image": (path.name, path.read_bytes(), "image/png")})
                response.raise_for_status()
                locator = response.json()
                upload_name = "/".join(filter(None, (locator.get("subfolder"), locator["name"])))
    review = vision(args.vision_port, args.model, (
        "Review these front, side and rear character references as one set. Check the same identity, "
        "outfit, colors, visible arms, legs, head and hands, matching proportions, full body and requested angle. "
        "Return a JSON object with approved (boolean) and findings (string with specific problems). "
        "Reject repeated camera angles and images with ambiguous or missing limbs. Brief: " + request["description"]
    ), paths)
    return {"approved": review["approved"] is True, "findings": str(review["findings"]),
            "views": [path.name for path in paths]}


def review(request, args):
    folder, rig = Path(request["directory"]), Path(request["rig_directory"])
    paths = [Path(path) for path in request["references"]]
    paths.extend(folder / f"{view}.png" for view in ("front", "side", "back", "threequarter", "geometry-mask"))
    previous = request.get("previous_best_directory")
    if previous:
        paths.append(Path(previous) / "threequarter.png")
    paths.extend(rig / f"{clip}-{sample}.png" for clip in ("idle", "walk", "run") for sample in (1, 2))
    names = [str(path.relative_to(folder.parent)) if path.is_relative_to(folder.parent) else path.name
             for path in paths]
    return visual_review(vision(args.vision_port, args.model, (
        "You are evaluating a stylized game character. Inspect the reference images, the candidate views, "
        "the geometry mask, any earlier candidate and visible deformation. Reject missing limbs, major paint "
        "bleed, intersections or body distortion. Do not equate style with anatomy errors. "
        "Return a single JSON object with scores (0 to 100 for each key listed), findings (specific defects "
        "and regions), and evidence (list of relevant image names). Judge only these supplied data. "
        f"Criteria: {', '.join(CRITERIA)}. Brief: {request['description']}. "
        f"Mechanical check results: {json.dumps(request['metrics'])}. Image order: {names}."
    ), paths))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage", choices=("references", "review"))
    parser.add_argument("--request", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--model", required=True)
    parser.add_argument("--vision-port", type=int, default=11434)
    parser.add_argument("--comfy-port", type=int, default=8188)
    parser.add_argument("--seconds", type=float, default=300)
    parser.add_argument("--graph", type=Path)
    args = parser.parse_args()
    request = json.loads(args.request.read_text(encoding="utf-8"))
    if args.stage == "references" and not args.graph:
        parser.error("--graph is required for reference generation")
    result = references(request, args) if args.stage == "references" else review(request, args)
    args.result.write_text(json.dumps(result, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
