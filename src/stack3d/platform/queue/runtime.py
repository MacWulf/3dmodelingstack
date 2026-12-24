"""Resource admission and cancellation of the exact claimed worker."""

import os
import time
from contextlib import contextmanager
from threading import Event, Thread

import psutil

from ...storage import atomic
from .. import catalog, flow

_gpu_cache = (0, [])


def capacity():
    global _gpu_cache
    if time.monotonic() - _gpu_cache[0] > 5 or not _gpu_cache[0]:
        _gpu_cache = (time.monotonic(), catalog.gpu())
    devices = _gpu_cache[1]
    memory = psutil.virtual_memory()
    return {
        "cpu": os.cpu_count() or 1,
        "ram_mib": memory.total // 2**20,
        "available": memory.available // 2**20,
        "gpu": int(bool(devices)),
        "vram_mib": devices[0]["total_mib"] if devices else 0,
        "free": devices[0]["free_mib"] if devices else 0,
    }


def shortage(request, active, limits):
    for k, v in request.items():
        if v + sum(a["resources"][k] for a in active) > limits[k]:
            return "waiting for " + k
    if request["ram_mib"] > limits["available"]:
        return "waiting for free RAM"
    if request["vram_mib"] > limits["free"]:
        return "waiting for free VRAM"


def interrupt(root, job, token):
    work = flow.folder(root, job)
    with flow.lock(work):
        s = flow.load(root, job)
        a = s["history"][-1]
        if s["status"] != "running" or a.get("queue_token") != token:
            return
        if not a.get("worker_entered"):
            flow.fail(s, "Cancelled before worker entry")
            atomic(work / "project.json", s)
            return
        try:
            proc = psutil.Process(a["pid"])
            if proc.create_time() != a["birth"]:
                return
            proc.suspend()
            try:
                children = proc.children(recursive=True)
                for child in reversed(children):
                    try:
                        child.kill()
                    except psutil.NoSuchProcess:
                        pass
                proc.kill()
            except Exception:
                proc.resume()
                raise
        except psutil.NoSuchProcess:
            return


@contextmanager
def heartbeat(directory):
    path = directory / "worker.heartbeat"
    stop = Event()

    def pulse():
        while not stop.wait(3):
            path.touch()

    path.touch()
    thread = Thread(target=pulse, daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join()
