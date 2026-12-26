"""Run in the selected video Python. No optional imports at MCP startup."""

from contextlib import ExitStack
import json
import math
from pathlib import Path
import sys

import cv2


def detectors(stack, models):
    import mediapipe as mp
    from mediapipe.tasks.python import vision

    options = {
        "face": (vision.FaceLandmarker, vision.FaceLandmarkerOptions,
                 dict(output_face_blendshapes=True, output_facial_transformation_matrixes=True)),
        "hand": (vision.HandLandmarker, vision.HandLandmarkerOptions, dict(num_hands=2)),
        "pose": (vision.PoseLandmarker, vision.PoseLandmarkerOptions, {}),
    }
    active = {}
    for name, path in models.items():
        cls, config, extra = options[name]
        base = mp.tasks.BaseOptions(model_asset_path=path, delegate=mp.tasks.BaseOptions.Delegate.CPU)
        opts = config(base_options=base, running_mode=vision.RunningMode.VIDEO, **extra)
        active[name] = stack.enter_context(cls.create_from_options(opts))

    def detect(frame, timestamp):
        image = mp.Image(image_format=mp.ImageFormat.SRGB, data=cv2.cvtColor(frame, cv2.COLOR_BGR2RGB))
        return {key: obj.detect_for_video(image, timestamp) for key, obj in active.items()}

    return detect, mp.__version__


def landmarks(points, prefix, score=None):
    for i, p in enumerate(points):
        confidence = p.visibility if score is None else score
        for axis in "xyz":
            yield f"{prefix}.{i}.{axis}", (getattr(p, axis), confidence)


def signals(results):
    face = results.get("face")
    if face and face.face_landmarks:
        for category in face.face_blendshapes[0]:
            yield "face." + category.category_name, (category.score, 1)
        m = face.facial_transformation_matrixes[0]
        # R = Rz Ry Rx. Translation and uniform scale do not affect these angles.
        yield "head.x", (math.atan2(m[2, 1], m[2, 2]), 1)
        yield "head.y", (math.atan2(-m[2, 0], math.hypot(m[2, 1], m[2, 2])), 1)
        yield "head.z", (math.atan2(m[1, 0], m[0, 0]), 1)
    pose = results.get("pose")
    if pose and pose.pose_landmarks:
        yield from landmarks(pose.pose_landmarks[0], "pose")
    hand = results.get("hand")
    if hand:
        seen = set()
        for labels, points, world in sorted(
            zip(hand.handedness, hand.hand_landmarks, hand.hand_world_landmarks),
            key=lambda row: -row[0][0].score,
        ):
            label = labels[0]
            prefix = "hand." + label.category_name
            if prefix in seen:
                continue
            seen.add(prefix)
            yield from landmarks(points, prefix, label.score)
            for i in (2, 3, 6, 7, 10, 11, 14, 15, 18, 19):
                a, b, c = [[getattr(p, k) for k in "xyz"] for p in world[i-1:i+2]]
                u, v = math.dist(a, b), math.dist(b, c)
                if u * v > 1e-10:
                    cosine = (math.dist(a, c)**2 - u*u - v*v) / (2*u*v)
                    yield f"{prefix}.{i}.bend", (math.acos(max(-1., min(1., cosine))), label.score)


def decode(video, models, names, limit):
    with ExitStack() as stack:
        cap = cv2.VideoCapture(video, cv2.CAP_FFMPEG)
        stack.callback(cap.release)
        fps = cap.get(cv2.CAP_PROP_FPS)
        count = round(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if not (1 <= fps <= 120 and 2 <= count <= limit):
            raise ValueError(f"Expected a readable CFR video, 1-120 fps and 2-{limit} frames")
        detect, version = detectors(stack, models) if models else (None, None)
        channels = {name: [] for name in names}
        timestamps = []
        for i in range(count):
            ok, frame = cap.read()
            if not ok:
                raise ValueError("Incomplete video decode")
            pts = cap.get(cv2.CAP_PROP_POS_MSEC)
            if i == 0:
                start = pts
            ms = round(i * 1000 / fps)
            if not math.isclose(pts - start, ms, abs_tol=1.5):
                raise ValueError("Re-encode to constant frame rate and reset timestamps")
            timestamps.append(ms)
            if detect:
                values = dict(signals(detect(frame, ms)))
                for name, samples in channels.items():
                    samples.append(values.get(name))
        if cap.grab():
            raise ValueError("Unexpected extra frame")
        return {"fps": fps, "timestamps_ms": timestamps, "channels": channels,
                "versions": {"opencv": cv2.__version__, "mediapipe": version}}


if __name__ == "__main__":
    config, out = map(Path, sys.argv[1:])
    result = decode(**json.loads(config.read_text(encoding="utf-8")))
    out.write_text(json.dumps(result, allow_nan=False), encoding="utf-8")
