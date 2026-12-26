"""Run pinned Comfy with a WTiVo-only subprocess adapter, without editing upstream."""
import importlib.abc
from importlib.machinery import PathFinder
import os
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[2] / "process.py"))
hidden_popen = _process_policy["hidden_popen"]
import runpy
import subprocess
import sys


class NativeProcess:
    def __init__(self, expected_script):
        self.expected_script = expected_script

    def __getattr__(self, name):
        return getattr(subprocess, name)

    def Popen(self, cmd, *args, **kwargs):
        if not isinstance(cmd, (list, tuple)) or len(cmd) < 3 or Path(cmd[1]).resolve() != self.expected_script:
            raise RuntimeError("Pinned WTiVo command changed; refusing to run without the timeout")
        return hidden_popen(
            [sys.executable, "-u", str(Path(__file__).with_name("wtivo_retry.py")), *cmd],
            *args, **kwargs,
        )


class PinnedWTiVo(importlib.abc.MetaPathFinder):
    def __init__(self, node):
        self.node = node.resolve()

    def find_spec(self, fullname, path=None, target=None):
        if not fullname.endswith(".inprocess") or path is None or all(Path(x).resolve() != self.node for x in path):
            return None
        spec = PathFinder.find_spec(fullname, path, target)
        if not spec or Path(spec.origin).resolve() != self.node / "inprocess.py":
            raise ImportError("Pinned WTiVo subprocess adapter not found")
        loader = spec.loader
        execute = loader.exec_module

        def exec_module(module):
            execute(module)
            if not callable(getattr(module, "process_arrays", None)) or module.subprocess is not subprocess:
                raise ImportError("Pinned WTiVo subprocess adapter interface changed")
            module.subprocess = NativeProcess(self.node / "wtivo.py")
            print("[Stack3D WTiVo] bounded subprocess adapter active", flush=True)

        loader.exec_module = exec_module
        return spec


def main():
    comfy_main = Path(sys.argv.pop(1)).resolve(strict=True)
    sys.argv[0] = str(comfy_main)
    sys.path.insert(0, str(comfy_main.parent))
    sys.meta_path.insert(0, PinnedWTiVo(comfy_main.parent / "custom_nodes" / "WTiVo-WatertightVoxel-ComfyuiNode"))
    # WTiVo stdout is captured and printed by the upstream adapter.
    os.environ["PYTHONIOENCODING"] = "utf-8:replace"
    runpy.run_path(str(comfy_main), run_name="__main__")


if __name__ == "__main__":
    main()
