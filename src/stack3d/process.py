"""One native background process policy for interactive Windows hosts.

A hidden inherited console for backend process trees avoids a visible console
when a third-party backend starts its own console children. Short leaf probes
do not need any console. POSIX process/session settings are unchanged.
"""
import subprocess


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


def hidden_run(*args, leaf=False, **kwargs):
    return subprocess.run(*args, **background_options(kwargs, leaf=leaf))


def hidden_popen(*args, leaf=False, **kwargs):
    return subprocess.Popen(*args, **background_options(kwargs, leaf=leaf))


def hidden_check_output(*args, **kwargs):
    return subprocess.check_output(*args, **background_options(kwargs, leaf=True))
