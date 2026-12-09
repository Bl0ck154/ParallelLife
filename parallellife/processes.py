"""Platform-specific process startup options for background commands."""
import os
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
