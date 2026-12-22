"""Platform-specific process startup options for background commands."""
import os
import re
from contextlib import contextmanager
from pathlib import Path
import subprocess

from .state import plain


def hidden_process_options() -> dict:
    if os.name != "nt":
        return {}
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = subprocess.SW_HIDE
    return {"startupinfo": startup, "creationflags": subprocess.CREATE_NO_WINDOW}


def installing() -> bool:
    """The Windows installer is replacing the application files right now."""
    if os.name != "nt":
        return False
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32")
    kernel.OpenMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.OpenMutexW(0x00100000, False, "Local\\ParallelLife-Installing")
    if handle:
        kernel.CloseHandle(handle)
    return bool(handle)


def windowless_python(executable: Path) -> Path:
    """Use the same interpreter installation's GUI binary for Windows tasks."""
    if os.name != "nt":
        return executable
    if executable.name.lower() == "pythonw.exe" and executable.is_file():
        return executable
    sibling = executable.with_name("pythonw.exe")
    if executable.name.lower() == "python.exe" and sibling.is_file():
        return sibling
    raise ValueError("A windowless Python interpreter (pythonw.exe) is required for scheduling.")


class Busy(Exception):
    pass


@contextmanager
def file_lock(lock: Path):
    if lock.exists() or lock.is_symlink():
        plain(lock)
    with lock.open("a+b") as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise Busy() from None
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Busy() from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


@contextmanager
def windows_worker_lock():
    """Use the existing per-user Windows wallpaper mutex across upgrades."""
    if os.name != "nt":
        yield
        return
    import csv
    import ctypes
    from ctypes import wintypes
    try:
        whoami = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
        result = subprocess.run([str(whoami), "/user", "/fo", "csv", "/nh"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=5, **hidden_process_options())
        sid = next(csv.reader(result.stdout.splitlines()))[-1]
        if result.returncode or not re.fullmatch(r"S-\d+(?:-\d+)+", sid):
            raise ValueError()
    except (OSError, ValueError, KeyError, IndexError, StopIteration, subprocess.TimeoutExpired):
        raise OSError("Could not identify the Windows wallpaper worker.") from None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, "Global\\ParallelLife-" + sid)
    if not handle:
        raise OSError("Could not lock the Windows wallpaper worker.")
    owned = False
    try:
        owned = kernel.WaitForSingleObject(handle, 0) in (0, 0x80)
        if not owned:
            raise Busy()
        yield
    finally:
        if owned:
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)
