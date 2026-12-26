"""Isolated adapter for the pinned upstream Video2Pose2Rot model."""

import json
from pathlib import Path
import sys


def features(v2, video, device):
    # The upstream CLI's prepare_image hardcodes .cuda(). Keep the same
    # foreground model, white crop and DINO encoder on the selected device.
    import cv2
    import torch
    from PIL import Image
    from torchvision.transforms import functional as tf

    matte = v2.BriaRMBG.from_pretrained("briaai/RMBG-1.4").to(device).eval()
    pipe = v2.DinoPipe(device, dtype=torch.float32)
    embeddings = []
    cap = cv2.VideoCapture(str(video), cv2.CAP_FFMPEG)
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
            image = tf.to_tensor(rgb).to(device)
            mask = matte((tf.resize(image, [1024, 1024]) - 0.5).unsqueeze(0))[0][0]
            mask = tf.resize(mask[0], list(rgb.shape[:2]))[0].cpu().numpy()
            gray = cv2.normalize(mask, None, 0, 255, cv2.NORM_MINMAX, cv2.CV_8U)
            _, binary = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
            contours, _ = cv2.findContours(binary, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
            if not contours:
                raise ValueError(f"No foreground at frame {len(embeddings)}")
            x, y, w, h = cv2.boundingRect(max(contours, key=cv2.contourArea))
            rgb[binary == 0] = 255
            crop = Image.fromarray(rgb[y:y+h, x:x+w])
            side = round(max(w, h) * 1.2)
            padded = Image.new("RGB", (side, side), "white")
            padded.paste(crop, ((side-w)//2, (side-h)//2))
            pixels = pipe.feature_extractor_dinov2(padded, return_tensors="pt").pixel_values
            embeddings.append(pipe.image_encoder_dinov2(pixels.to(device)).last_hidden_state.cpu())
    finally:
        cap.release()
    return torch.cat(embeddings).numpy()


def main():
    config, temporary, reference = sys.argv[1:]
    sys.path.insert(0, str(Path.cwd()))
    import numpy as np
    import torch
    from inference import video2pose2rot as v2

    work = Path(temporary)
    cfg = v2.load_yaml_config(config)
    v2.set_seed(cfg["runtime"]["seed"])
    device = torch.device(cfg["runtime"]["device"] if torch.cuda.is_available() else "cpu")
    runtime = {"torch": torch.__version__, "device": str(device)}
    (work / "runtime.json").write_text(json.dumps(runtime), encoding="utf-8")
    cfg["data"].update(wild_flag=True, retarget=dict(toggle=True, ref_seq=reference, ref_idx=0))
    with torch.no_grad():
        embeds = features(v2, next((work / "inputs").iterdir()), device)
        batch = v2.build_inference_batch(cfg, embeds)
        model = v2.instantiate_from_config(cfg["model"])
        checkpoint = torch.load("checkpoints/video2pos2rot_epoch60.pt", map_location="cpu", weights_only=True)
        state = next((checkpoint[k] for k in ("model_state", "model", "model_state_dict", "state_dict")
                      if k in checkpoint), checkpoint)
        model.load_state_dict({k.removeprefix("module."): value for k, value in state.items()})
        model.to(device).eval()
        result = model(batch, attention_kwargs=cfg["model"]["attention_kwargs"])
        output = work / "output" / "capture_rot6d_pred.npy"
        output.parent.mkdir()
        np.save(output, result["pred_rot6d"].squeeze(0).cpu().numpy())
        v2.convert_npy_to_bvh(str(output), cfg["data"]["character_dir"], batch["species"][0])


if __name__ == "__main__":
    main()
