"""Run only the pinned WTiVo native subprocess with bounded retries."""
import json
import os
from pathlib import Path

import runpy
_process_policy = runpy.run_path(str(Path(__file__).resolve().parents[2] / "process.py"))
hidden_run = _process_policy["hidden_run"]
hidden_popen = _process_policy["hidden_popen"]
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import uuid

TIMEOUT_SECONDS = 180
STANDARD_POINTS = 6_000_000
FALLBACK_POINTS = 2_000_000


def stop_tree(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        # Tree termination can be denied even when we own the native process.
        # Use the original process handle as a fallback, never a second PID lookup.
        try:
            taskkill = Path(os.environ["SystemRoot"]) / "System32" / "taskkill.exe"
            hidden_run(
                [str(taskkill), "/PID", str(process.pid), "/T", "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15, check=True, leaf=True,
            )
        except (KeyError, OSError, subprocess.SubprocessError) as exc:
            print(f"[Stack3D WTiVo] taskkill failed: {exc}", flush=True)
        if process.poll() is None:
            process.kill()
    else:
        os.killpg(process.pid, signal.SIGKILL)
    process.wait(timeout=15)


def run_native(command, evidence, *, timeout=TIMEOUT_SECONDS, cpu_limit=None):
    """Retry timeouts only. Preserve the exact input and other tuning knobs."""
    command = list(command)
    point_index = command.index("--proxy_points") + 1
    original = int(command[point_index])
    schedule = (original, original, FALLBACK_POINTS) if original == STANDARD_POINTS else (original,)
    destinations = [
        (command.index(flag) + 1)
        for flag in ("--output-vertices-npy", "--output-faces-npy")
    ]
    evidence = Path(evidence)
    evidence.mkdir(parents=True, exist_ok=True)
    env = {**os.environ, "PYTHONIOENCODING": "utf-8:replace"}
    for index, points in enumerate(schedule, 1):
        args = command.copy()
        args[point_index] = str(points)
        log_path = evidence / f"attempt-{index}.log"
        print(f"[Stack3D WTiVo] attempt={index}/{len(schedule)} proxy_points={points} timeout_seconds={timeout}", flush=True)
        started = time.monotonic()
        with tempfile.TemporaryDirectory(prefix="stack3d-native-", dir=Path(command[destinations[0]]).parent) as scratch:
            for i in destinations:
                args[i] = str(Path(scratch) / Path(command[i]).name)
            with log_path.open("wb") as stream:
                worker = args if cpu_limit is None else [args[0], "-u", str(Path(__file__).with_name("wtivo_affinity.py")), str(cpu_limit), *args[1:]]
                process = hidden_popen(
                    worker, env=env, stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                    start_new_session=(os.name != "nt"),
                )
                try:
                    code = process.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    status = "timeout"
                    try:
                        stop_tree(process)
                    except (OSError, subprocess.SubprocessError) as exc:
                        print(f"[Stack3D WTiVo] cleanup failed: {exc}", flush=True)
                        status = "cleanup_failed"
                else:
                    status = "success" if code == 0 else "native_error"
                    if code == 0 and not all(Path(args[i]).is_file() and Path(args[i]).stat().st_size for i in destinations):
                        status = "missing_output"
            if status == "success":
                for i in destinations:
                    os.replace(args[i], command[i])
            row = {
                "attempt": index, "proxy_points": points, "timeout_seconds": timeout,
                "elapsed_seconds": round(time.monotonic() - started, 2), "status": status,
                "native_log": log_path.name, "logical_cpu_limit": cpu_limit,
            }
            with (evidence / "attempts.jsonl").open("a", encoding="utf-8") as events:
                events.write(json.dumps(row) + "\n")
            print(f"[Stack3D WTiVo] {json.dumps(row)}", flush=True)
            if status != "timeout" or index == len(schedule):
                # The upstream adapter parses FINAL from stdout. Never forward a
                # rejected attempt's final summary into a successful retry.
                outfile = getattr(sys.stdout, "buffer", None)
                if outfile:
                    with log_path.open("rb") as source:
                        shutil.copyfileobj(source, outfile)
                    outfile.flush()
                else:
                    print(log_path.read_text(encoding="utf-8", errors="replace"), end="")
                return 0 if status == "success" else 124 if status == "timeout" else 1
    raise AssertionError("unreachable")


def main():
    directory = Path(os.environ["STACK3D_WTIVO_LOG_DIR"])
    return run_native(sys.argv[1:], directory / uuid.uuid4().hex, cpu_limit=int(os.environ.get("STACK3D_WTIVO_THREADS", "8")))


if __name__ == "__main__":
    raise SystemExit(main())
