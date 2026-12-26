"""One native background process policy for interactive Windows hosts.

A hidden inherited console for backend process trees avoids a visible console
when a third-party backend starts its own console children. Short leaf probes
do not need any console. POSIX process/session settings are unchanged.
"""
import os
import subprocess
import warnings


def background_options(options=None, *, leaf=False):
    result = dict(options or {})
    if not hasattr(subprocess, "STARTUPINFO"):
        return result
    flags = result.pop("creationflags", 0)
    # DETACHED_PROCESS/CREATE_NO_WINDOW are incompatible with a new console.
    flags &= ~(subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_CONSOLE | subprocess.CREATE_NO_WINDOW)
    flags |= subprocess.CREATE_NO_WINDOW if leaf else subprocess.CREATE_NEW_CONSOLE
    startup = result.get("startupinfo") or subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    result.update(creationflags=flags, startupinfo=startup)
    return result


class _WindowsJob:
    """Track descendants across separate consoles for synchronous owned calls."""
    def __init__(self, process):
        import ctypes
        from ctypes import wintypes

        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        for name, args, restype in (
            ("CreateJobObjectW", [ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            ("AssignProcessToJobObject", [wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            ("TerminateJobObject", [wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            ("CloseHandle", [wintypes.HANDLE], wintypes.BOOL),
        ):
            fn = getattr(self.kernel, name)
            fn.argtypes, fn.restype = args, restype
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if self.handle and not self.kernel.AssignProcessToJobObject(self.handle, int(process._handle)):
            self.close()

    def terminate(self):
        return bool(self.handle and self.kernel.TerminateJobObject(self.handle, 1))

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def _cancel_windows_tree(process, job):
    # Handle-based job termination survives parent exit and separate consoles.
    # taskkill also covers children spawned before the assignment, or a host
    # whose existing job restrictions prevent nesting.
    if process.poll() is None:
        try:
            taskkill = os.path.join(os.environ["SystemRoot"], "System32", "taskkill.exe")
            result = subprocess.run(
                [taskkill, "/PID", str(process.pid), "/T", "/F"],
                **background_options({"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL,
                                      "timeout": 15}, leaf=True),
            )
            tree_stopped = result.returncode == 0
        except (KeyError, OSError, subprocess.SubprocessError):
            tree_stopped = False
    else:
        tree_stopped = False
    if job is not None and job.terminate():
        tree_stopped = True
    if process.poll() is None:
        process.kill()
    if not tree_stopped:
        warnings.warn("Could not confirm termination of the Windows backend process tree", RuntimeWarning)


def _windows_tree_run(*args, input=None, capture_output=False, timeout=None, check=False, **kwargs):
    # Match subprocess.run's public contract, but clean up descendants before
    # killing the direct child on interruption or timeout.
    if input is not None:
        if kwargs.get("stdin") is not None:
            raise ValueError("stdin and input arguments may not both be used.")
        kwargs["stdin"] = subprocess.PIPE
    if capture_output:
        if kwargs.get("stdout") is not None or kwargs.get("stderr") is not None:
            raise ValueError("stdout and stderr arguments may not be used with capture_output.")
        kwargs["stdout"] = kwargs["stderr"] = subprocess.PIPE
    with subprocess.Popen(*args, **background_options(kwargs)) as process:
        job = None
        try:
            job = _WindowsJob(process)
            stdout, stderr = process.communicate(input, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            _cancel_windows_tree(process, job)
            exc.stdout, exc.stderr = process.communicate()
            raise
        except BaseException:
            _cancel_windows_tree(process, job)
            process.wait()
            raise
        finally:
            if job is not None:
                job.close()
        code = process.poll()
        if check and code:
            raise subprocess.CalledProcessError(code, process.args, output=stdout, stderr=stderr)
        return subprocess.CompletedProcess(process.args, code, stdout, stderr)


def hidden_run(*args, leaf=False, **kwargs):
    if os.name == "nt" and not leaf:
        return _windows_tree_run(*args, **kwargs)
    return subprocess.run(*args, **background_options(kwargs, leaf=leaf))


def hidden_popen(*args, leaf=False, **kwargs):
    return subprocess.Popen(*args, **background_options(kwargs, leaf=leaf))


def hidden_check_output(*args, **kwargs):
    return subprocess.check_output(*args, **background_options(kwargs, leaf=True))
