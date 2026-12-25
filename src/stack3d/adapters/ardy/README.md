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
needed for this adapter. This is the tested import/inference dependency set;
an isolated fresh-machine dependency resolution still needs release validation.

Use the Hugging Face CLI, after reviewing licensing and download size, to
fetch the selected checkpoint revision into a directory named exactly
ARDY-SOMA-RP-30FPS-Horizon60 under your chosen local checkpoint parent.
No automatic fallback to remote models: generate.py enables offline mode
and requires an existing checkpoint directory.

Use the pinned Kimodo.cpp kmd-encode utility and the same exact prompt text
to generate the 4096-float LLM2Vec input if the shared encoder is available.
Native Windows may require adding its GGML build bin directory and compiler
runtime DLL directory to the process PATH. Configure KIMODO_THREADS to
avoid unnecessary CPU saturation. This route was tested on Windows with
the Q8 GGUF; no Kimodo motion-model weights are loaded by kmd-encode.

Call generate.py in the selected runtime, then the native Blender SOMA
adapter and existing custom clip retarget stage as described in
get_guidance("motion-design-guide"). Ground contact is the review-gated
optional ground stage. Do not apply ARDY directly to an animal skeleton.
