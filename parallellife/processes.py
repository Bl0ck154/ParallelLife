"""Platform-specific process startup options for background commands."""
import os
from pathlib import Path
import subprocess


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
