"""Native Windows terminal launcher must display output in its existing console."""
import ctypes
from ctypes import wintypes
from pathlib import Path
import subprocess
import sys


class Coord(ctypes.Structure):
    _fields_ = [("X", ctypes.c_short), ("Y", ctypes.c_short)]


def main(launcher):
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.GetStdHandle.argtypes = [wintypes.DWORD]
    kernel.GetStdHandle.restype = wintypes.HANDLE
    kernel.ReadConsoleOutputCharacterW.argtypes = [
        wintypes.HANDLE, wintypes.LPWSTR, wintypes.DWORD, Coord,
        ctypes.POINTER(wintypes.DWORD),
    ]
    kernel.ReadConsoleOutputCharacterW.restype = wintypes.BOOL
    assert kernel.GetConsoleCP(), "No attached Windows console"
    subprocess.run([sys.executable, "-I", str(launcher), "paths"], check=True, timeout=30)
    handle = kernel.GetStdHandle(-11 & 0xFFFFFFFF)
    buf = ctypes.create_unicode_buffer(12000)
    read = wintypes.DWORD()
    if not kernel.ReadConsoleOutputCharacterW(handle, buf, len(buf), Coord(0, 0), ctypes.byref(read)):
        raise ctypes.WinError(ctypes.get_last_error())
    output = buf[:read.value]
    assert '"workspace"' in output and '"skills"' in output, "Launcher output missing from original console"


if __name__ == "__main__":
    main(Path(sys.argv[1]))
