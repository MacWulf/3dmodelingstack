"""Check authored animation destinations and values in a newly written GLB."""

from bisect import bisect_right
from math import isclose

from .glb_data import require, scene_meshes


def check_clip(glb, bones, expressions, fps, count=None):
    doc = glb.doc
    animations = doc.get("animations", [])
    require(len(animations) == 1 and animations[0].get("channels"), "Expected one synchronized clip")
    animation = animations[0]
    nodes = doc["nodes"]
    joints = {i for skin in doc.get("skins", []) for i in skin["joints"]}
    meshes = [node for node, _, _ in scene_meshes(doc)]
    tracks = {}
    for channel in animation["channels"]:
        target = channel["target"]
        node = target["node"]
        require(0 <= node < len(nodes) and channel["sampler"] >= 0, "Invalid channel reference")
        path = target["path"]
        if path == "rotation" and node not in joints:
            continue
        key = (nodes[node].get("name"), path)
        require(key not in tracks, f"Ambiguous animation channel {key}")
        sampler = animation["samplers"][channel["sampler"]]
        times = [t for (t,) in glb.accessor(sampler["input"], "SCALAR", {5126})]
        require(all(a < b for a, b in zip(times, times[1:])), "Non-increasing animation clock")
        if count is not None:
            require(
                abs(times[0]) < 0.0001 and abs(times[-1] - (count - 1) / fps) < 0.0001,
                f"Source timing changed for {key}",
            )
        tracks[key] = nodes[node], sampler, times

    for bone in bones:
        require((bone, "rotation") in tracks, f"Missing rotation for joint {bone}")
        _, sampler, times = tracks[bone, "rotation"]
        rotations = glb.accessor(sampler["output"], "VEC4", {5126})
        require(len(rotations) == len(times), f"Invalid rotation samples for {bone}")

    weights = {}
    checked = set()
    for row in expressions:
        obj, name = row["object"], row["name"]
        require((obj, name) not in checked, f"Duplicate morph request {obj}.{name}")
        checked.add((obj, name))
        if obj not in weights:
            require((obj, "weights") in tracks, f"Missing weights for {obj}")
            node, sampler, times = tracks[obj, "weights"]
            matches = [m for m in meshes if m.get("name") == obj]
            require(len(matches) == 1 and matches[0] is node, f"Missing or ambiguous mesh {obj}")
            mesh = doc["meshes"][node["mesh"]]
            names = mesh["extras"]["targetNames"]
            values = [v for (v,) in glb.accessor(sampler["output"], "SCALAR", {5126})]
            require(
                sampler.get("interpolation", "LINEAR") == "LINEAR"
                and len(values) == len(names) * len(times),
                f"Invalid packed morph samples for {obj}",
            )
            weights[obj] = names, times, values
        names, times, values = weights[obj]
        require(names.count(name) == 1, f"Missing or ambiguous morph {obj}.{name}")
        column = names.index(name)
        for frame, expected in row["keys"]:
            t = frame / fps
            require(
                times[0] - 0.0001 <= t <= times[-1] + 0.0001, f"Missing morph coverage for {obj}.{name}"
            )
            left = max(0, bisect_right(times, t) - 1)
            right = min(left + 1, len(times) - 1)
            a = values[left * len(names) + column]
            b = values[right * len(names) + column]
            ratio = (t - times[left]) / (times[right] - times[left]) if right != left else 0
            require(
                isclose(a + (b - a) * ratio, expected, abs_tol=0.0001),
                f"Changed morph {obj}.{name} at frame {frame}",
            )
    return {"rotations": sorted(bones), "morphs": sorted(checked)}


def check_capture(glb, layers, fps, count):
    nodes = glb.doc["nodes"]
    parents = {child: i for i, n in enumerate(nodes) for child in n.get("children", [])}
    joints = {i for skin in glb.doc.get("skins", []) for i in skin["joints"]}
    bones, expressions = set(), []
    for row in layers:
        target = row["target"]
        name = target["name"]
        if target["kind"] == "morph":
            expressions.append(dict(object=target["mesh"], name=name, keys=enumerate(row["values"])))
        else:
            matches = [i for i in joints if nodes[i].get("name") == name]
            require(len(matches) == 1, f"Missing or ambiguous joint {name}")
            i = matches[0]
            for _ in range(target.get("chain") or 1):
                require(i in joints, f"Missing parent joint for {name}")
                bones.add(nodes[i]["name"])
                i = parents.get(i)
    return check_clip(glb, bones, expressions, fps, count)
