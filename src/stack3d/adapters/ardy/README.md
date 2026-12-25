# Optional ARDY-SOMA30 runtime

Select this only for reviewed humanoid motion. No automatic download.
Pinned upstream code: https://github.com/nv-tlabs/ardy at e706e27acc88070918308a10922b8f7174d0825e.
Checkpoint: https://huggingface.co/nvidia/ARDY-SOMA-RP-30FPS-Horizon60 at
244215084b22fcd29ab743017330e87411fe168a (769 MB; NVIDIA Open Model license).
Upstream code Apache 2.0. Shared LLM2Vec text encoder is separate and may
already exist; Q8 encoder approximately 8.14 GB plus tokenizer. Do not fetch
Kimodo motion-model weights if only the encoder is needed.

## Native setup

Create an isolated Python 3.11 virtual environment and select matching
PyTorch for the target hardware (on RTX 4080 Laptop, torch 2.7.1 / torchvision
0.22.1 cu128 worked). Install the adjacent requirements-windows.txt.
Clone the pinned upstream code and set PYTHONPATH to that checkout for the
adapter process. The adapter imports upstream Python inference only; the
upstream optional C++ motion-correction extension, demo and TensorRT are not
needed for this adapter. Use OmegaConf 2.3.0 because Hydra 1.3.2 requires a version below 2.4.
Verify the isolated environment with `python -m pip check` or `uv pip check`.

Use the Hugging Face CLI, after reviewing licensing and download size, to
fetch the selected checkpoint revision into a directory named exactly
ARDY-SOMA-RP-30FPS-Horizon60 under your chosen local checkpoint parent.
No automatic fallback to remote models: generate.py enables offline mode
and requires an existing checkpoint directory.

Use [Kimodo.cpp](https://github.com/localai-org/kimodo.cpp/tree/75ed52d2d3ec767a9bac79d11060b65d99f61a89)
and its default [Q8_0 encoder](https://huggingface.co/LocalAI-io/Llama-3-Kimodo-GGML)
with tokenizer.gguf beside Llama-3-Kimodo-Q8_0.gguf. Check the encoder license
separately. Pass --encoder <kmd-encode> and --encoder-model <GGUF> to generate.py.
This avoids stale prompt embeddings. Reuse --embedding only for the exact text.
Native Windows may require adding its GGML build bin directory and compiler
runtime DLL directory to the process PATH. Configure KIMODO_THREADS to
avoid unnecessary CPU saturation. This route was tested on Windows with
the Q8 GGUF; no Kimodo motion-model weights are loaded by kmd-encode.

Call generate.py in the selected runtime, then the native Blender SOMA
adapter and existing custom clip retarget stage as described in
get_guidance("motion-design-guide"). Ground contact is the review-gated
optional ground stage. Do not apply ARDY directly to an animal skeleton.
