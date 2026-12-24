"""Dispatch attempts outside the Windows MCP client's kill-on-close Job Object."""

import os
import re
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path


def _task_name(token):
    if not isinstance(token, str) or not re.fullmatch(r"[a-f0-9]{32}", token):
        raise ValueError("Invalid worker task identifier")
    return "Stack3D-Worker-" + token


def _scheduler():
    from win32com.client import Dispatch

    service = Dispatch("Schedule.Service")
    service.Connect()
    return service, service.GetFolder("\\")


@contextmanager
def _com():
    # Tool handlers may call COM from a non-main thread.
    import pythoncom

    pythoncom.CoInitialize()
    try:
        yield
    finally:
        pythoncom.CoUninitialize()


def _scheduler_hresult(exc):
    # COM Dispatch may nest the underlying error in EXCEPINFO.
    info = getattr(exc, "excepinfo", None)
    return (info and info[-1]) or getattr(exc, "hresult", None)


def _remove_task(name, stop):
    from pywintypes import com_error

    _, tasks = _scheduler()
    try:
        if stop:
            # An interrupted task can already have exited or disappeared.
            try:
                tasks.GetTask(name).Stop(0)
            except com_error:
                pass
        tasks.DeleteTask(name, 0)
    except com_error as exc:
        error = _scheduler_hresult(exc)
        if error != -2147024894:  # HRESULT_FROM_WIN32(ERROR_FILE_NOT_FOUND)
            raise


def discard(token, *, stop=False):
    """Clean up this app's single-use task, never an arbitrary PID."""
    if os.name != "nt" or not token:
        return True
    try:
        with _com():
            _remove_task(_task_name(token), stop)
    except Exception:  # noqa: BLE001 - retry transient cleanup errors on the next read.
        return False
    return True


def _run_task(root, exe, args, name, token):
    import win32api

    user = win32api.GetUserNameEx(2)  # NameSamCompatible
    service, tasks = _scheduler()
    definition = service.NewTask(0)
    definition.Principal.UserId = user
    definition.Principal.LogonType = 3  # Interactive token; no stored credentials.
    definition.Settings.DisallowStartIfOnBatteries = False
    definition.Settings.StopIfGoingOnBatteries = False
    definition.Settings.ExecutionTimeLimit = "PT0S" if "stack3d.platform.queue.scheduler" in args else "PT10H"
    definition.Settings.MultipleInstances = 2  # Do not start a duplicate instance.
    action = definition.Actions.Create(0)  # Exec only; no triggers or shell.
    action.Path = str(exe)
    action.WorkingDirectory = str(root)
    action.Arguments = subprocess.list2cmdline([*args, token])
    task = tasks.RegisterTaskDefinition(name, definition, 2, user, None, 3)
    try:
        task.Run(None)
    except Exception:
        _remove_task(name, stop=True)
        raise


def launch(root, job, attempt, log, token=None):
    args = ["-I", "-m", "stack3d.platform.worker", str(root), job, str(attempt)]
    return background(root,args,log,token)


def background(root,args,log,token):
    if os.name != "nt":
        with open(log, "wb") as stream:
            return subprocess.Popen(
                [sys.executable, *args],
                stdin=subprocess.DEVNULL,
                stdout=stream,
                stderr=subprocess.STDOUT,
                start_new_session=True,
            ).pid

    # Task Scheduler expands environment references in ExecAction fields.
    exe = Path(sys.executable).with_name("pythonw.exe")
    if not exe.is_file() or "%" in str(exe) or "%" in str(root):
        raise OSError(
            "Windows worker requires pythonw.exe and paths without percent signs"
        )
    name = _task_name(token)
    try:
        with _com():
            _run_task(root, exe, args, name, token)
    except Exception as exc:
        detail = "Access denied (0x80070005)" if _scheduler_hresult(exc) == -2147024891 else str(exc)
        raise OSError(
            f"Could not start the Windows worker via Task Scheduler: {detail}"
        ) from exc
    return None
