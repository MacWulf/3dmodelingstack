"""Run the pinned UniRig stages with native Windows Python and CUDA, without Bash."""
import argparse
import hashlib
import importlib
import os
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[2] / "process.py"))
hidden_run = _process_policy["hidden_run"]
hidden_check_output = _process_policy["hidden_check_output"]
import runpy
import shutil
import subprocess
import sys
import tempfile

CHECKPOINTS = {
    "skeleton/articulation-xl_quantization_256/model.ckpt": "d8cf9b42d56e7bc316d293597ecf8c4c39a8631cdd44a261ecf388242fabd0f4",
    "skin/articulation-xl/model.ckpt": "9d40cf42fb9d4c10d8b373d9f4f557c6fbbc5ebacae7ae6b3dce5a0d8a18bc33",
}
PIN = "6793c6640ff01c8fb389f3993434124bb43d2933"
MODEL_PIN = "36842e2b5947e9e60f89275b83208c8e74071c63"
OPT_PIN = "08ab08cc4b72ff5593870b5d527cf4230323703c"
SUFFIXES = "obj,fbx,FBX,dae,glb,gltf,vrm"


def bootstrap_prepare(repo):
    # Both attention configs follow the approach discussed in upstream PR #70.
    # Do not use its unsafe checkpoint deserialization workaround.
    edits = {
        "configs/transform/inference_skin_transform.yaml":
            ("backend: pyrender", "backend: open3d"),
        "configs/model/unirig_ar_350m_1024_81920_float32.yaml":
            ("  pretrained_model_name_or_path: facebook/opt-350m",
             f"  pretrained_model_name_or_path: facebook/opt-350m\n  revision: {OPT_PIN}"),
        "configs/model/unirig_skin.yaml":
            ("  enable_qknorm: True", "  enable_qknorm: True\n  enable_flash: False"),
        "src/model/unirig_skin.py":
            ("from flash_attn.modules.mha import MHA", "from stack3d_windows_attention import MHA"),
    }
    for rel, (old, new) in edits.items():
        p = repo / rel
        s = p.read_text(encoding="utf-8")
        if new not in s:
            if s.count(old) != 1:
                raise RuntimeError(f"Unexpected pinned UniRig source: {rel}")
            p.write_text(s.replace(old, new), encoding="utf-8")
    arch = repo / "configs/model/unirig_ar_350m_1024_81920_float32.yaml"
    config = arch.read_text(encoding="utf-8")
    config = config.replace("_attn_implementation: flash_attention_2", "_attn_implementation: sdpa")
    if "_attn_implementation: sdpa" not in config:
        raise RuntimeError("Unexpected UniRig OPT attention configuration")
    arch.write_text(config, encoding="utf-8")
    shutil.copyfile(Path(__file__).with_name("windows-unirig-attention.py"),
                    repo / "stack3d_windows_attention.py")


def configure():
    os.environ.update(PYTHONUNBUFFERED="1", WANDB_MODE="offline", HF_HUB_OFFLINE="1",
                      TORCH_FORCE_WEIGHTS_ONLY_LOAD="1", OMP_NUM_THREADS="4",
                      OPENBLAS_NUM_THREADS="4", NUMEXPR_MAX_THREADS="4")
    os.environ.pop("PYOPENGL_PLATFORM", None)
    # Cold installs put the pinned OPT config beside this runtime. Older
    # already-provisioned 0.6.1 installs may still use the user's HF cache.
    cache = Path.cwd().parent / "hf-cache"
    if cache.is_dir():
        os.environ["HF_HOME"] = str(cache)
    packages = Path(sys.prefix) / "Lib/site-packages"
    dirs = [packages / "torch/lib"]
    for folder in (packages / "nvidia").glob("*"):
        dirs.extend((folder / "bin", folder / "lib"))
    return [os.add_dll_directory(str(d)) for d in dirs if d.is_dir()]


def execute(mode, args):
    handles = configure()  # Keep handles alive for extension DLL loading.
    if mode == "preflight":
        import bpy, torch, torch_cluster, torch_scatter, spconv.pytorch, open3d
        from src.model.unirig_skin import MHA
        assert torch.cuda.is_available(), "UniRig needs a working NVIDIA CUDA runtime"
        points = torch.rand((8, 3), device="cuda")
        assert torch_cluster.fps(points, ratio=0.5).is_cuda
        ptr = torch.tensor([0, 4, 8], device="cuda")
        assert torch_scatter.segment_csr(points, ptr).is_cuda
        features = torch.rand(3, 4, device="cuda")
        indices = torch.tensor([[0, 0, 0, 0], [0, 1, 1, 1], [0, 2, 2, 2]], device="cuda", dtype=torch.int32)
        grid = spconv.pytorch.SparseConvTensor(features, indices, [4, 4, 4], 1)
        op = spconv.pytorch.SubMConv3d(4, 4, 3, padding=1).cuda()
        assert op(grid).features.is_cuda
        print("Native UniRig CUDA preflight:", torch.cuda.get_device_name())
        return
    sys.argv[1:] = args
    if mode == "infer":
        import torch
        from box import Box
        # The upstream helper searches the Hub cache before its local file.
        # The native runner must use the exact checkpoint installed locally.
        def pinned_checkpoint(name):
            allowed = {"experiments/" + rel: digest for rel, digest in CHECKPOINTS.items()}
            if name not in allowed:
                raise RuntimeError("Unexpected native UniRig checkpoint request")
            with Path(name).open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != allowed[name]:
                    raise RuntimeError("Native UniRig checkpoint was modified")
            return name

        importlib.import_module("src.inference.download").download = pinned_checkpoint
        with torch.serialization.safe_globals([Box]):
            runpy.run_path("run.py", run_name="__main__")
    else:
        runpy.run_module({"extract": "src.data.extract", "merge": "src.inference.merge"}[mode],
                         run_name="__main__", alter_sys=True)


def required(path):
    if not path.is_file() or path.stat().st_size == 0:
        raise RuntimeError(f"UniRig did not produce {path.name}")


def rig(home, source, dest, edit, review):
    if source.suffix.lower() != ".glb" or not source.is_file():
        raise ValueError("Use a self-contained GLB file")
    repo = home / "code"
    stamp = home / "native-ready"
    if not stamp.is_file() or stamp.read_text(encoding="ascii").strip() != PIN:
        raise RuntimeError("Run provision unirig for this native Windows install first")
    dest.mkdir(parents=True, exist_ok=True)
    predicted = dest / "01-predicted-skeleton.fbx"
    skin = dest / "02-predicted-skin.fbx"
    final = dest / "03-unirig-native.glb"
    if final.exists():
        raise ValueError("A finished rig is already available")
    if review and edit is not None:
        raise ValueError("Inspect the predicted skeleton before supplying an edited FBX")

    def call(mode, *args):
        hidden_run([sys.executable, "-u", str(Path(__file__).resolve()), mode,
                        *map(str, args)], cwd=repo, check=True)

    def extract(path, cache):
        call("extract", "--config=configs/data/quick_inference.yaml",
             "--require_suffix=" + SUFFIXES, "--force_override=true", "--num_runs=1", "--id=0",
             "--time=2026-12-20", "--faces_target_count=50000",
             "--input=" + path.as_posix(), "--output_dir=" + cache.as_posix())

    # Stage local names for upstream's comma-delimited input parser. The actual
    # destination and user source can contain spaces or Unicode.
    scratch = home / "scratch"
    scratch.mkdir(exist_ok=True)
    if "," in str(scratch):
        raise ValueError("Use a UniRig install path without commas")
    with tempfile.TemporaryDirectory(prefix="rig-", dir=scratch) as tmp:
        stage = Path(tmp)
        local_source = stage / "body.glb"
        local_skeleton = stage / "bones.fbx"
        local_skin = stage / "skin.fbx"
        local_final = stage / "rig.glb"
        cache = stage / "cache"
        cache.mkdir()
        shutil.copyfile(source, local_source)
        if edit is None and not predicted.is_file():
            extract(local_source, cache)
            call("infer", "--task=configs/task/quick_inference_skeleton_articulationxl_ar_256.yaml",
                 "--seed=12345", "--input=" + local_source.as_posix(),
                 "--output=" + local_skeleton.as_posix(), "--npz_dir=" + cache.as_posix())
            required(local_skeleton)
            shutil.copyfile(local_skeleton, predicted)
        if review:
            required(predicted)
            print(f"REVIEW: inspect {predicted} before weight prediction")
            return
        shutil.copyfile(edit if edit is not None else predicted, local_skeleton)
        extract(local_skeleton, cache)
        call("infer", "--task=configs/task/quick_inference_unirig_skin.yaml",
             "--seed=12345", "--input=" + local_skeleton.as_posix(),
             "--output=" + local_skin.as_posix(), "--npz_dir=" + cache.as_posix(),
             "--data_name=raw_data.npz")
        required(local_skin)
        call("merge", "--require_suffix=" + SUFFIXES, "--num_runs=1", "--id=0",
             "--source=" + local_skin.as_posix(), "--target=" + local_source.as_posix(),
             "--output=" + local_final.as_posix())
        required(local_final)
        shutil.copyfile(local_skin, skin)
        shutil.copyfile(local_final, final)


def main():
    mode, *args = sys.argv[1:]
    if mode in {"extract", "infer", "merge", "preflight"}:
        sys.path.insert(0, os.getcwd())
        execute(mode, args)
    elif mode == "prepare":
        repo = Path(args[0]).resolve(strict=True)
        if hidden_check_output(["git", "-C", str(repo), "rev-parse", "HEAD"], text=True).strip() != PIN:
            raise RuntimeError("Unexpected UniRig revision")
        bootstrap_prepare(repo)
    elif mode == "models":
        repo = Path(args[0]).resolve(strict=True)
        def digest(file):
            with file.open("rb") as stream:
                return hashlib.file_digest(stream, "sha256").hexdigest()
        for rel, expected in CHECKPOINTS.items():
            dest = repo / "experiments" / rel
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.is_file():
                temp = dest.with_suffix(".part")
                hidden_run(["curl.exe", "-fL", "--retry", "3",
                                f"https://huggingface.co/VAST-AI/UniRig/resolve/{MODEL_PIN}/{rel}",
                                "-o", str(temp)], check=True)
                if digest(temp) != expected:
                    raise RuntimeError(f"Checkpoint digest mismatch: {rel}")
                temp.replace(dest)
            if digest(dest) != expected:
                raise RuntimeError(f"Checkpoint digest mismatch: {rel}")
    elif mode == "rig":
        parser = argparse.ArgumentParser()
        for arg in ("home", "source", "dest"):
            parser.add_argument(arg, type=lambda s: Path(s).resolve())
        parser.add_argument("--edit", type=lambda s: Path(s).resolve(strict=True))
        parser.add_argument("--review", action="store_true")
        rig(**vars(parser.parse_args(args)))
    else:
        raise ValueError(f"Unknown UniRig mode: {mode}")


if __name__ == "__main__":
    main()
