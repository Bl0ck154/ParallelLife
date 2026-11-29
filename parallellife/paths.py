"""Existing Windows data layout plus native per-user directories on other systems."""
from pathlib import Path
import os
import platform
from typing import Mapping


def data_root(*, environ: Mapping[str, str] | None = None, home: Path | None = None,
              system: str | None = None) -> Path:
    env = os.environ if environ is None else environ
    home = Path.home() if home is None else home
    system = platform.system() if system is None else system
    if system == "Windows":
        return Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local") / "ParallelLife"
    if system == "Darwin":
        return home / "Library" / "Application Support" / "ParallelLife"
    xdg = Path(env.get("XDG_DATA_HOME") or home / ".local" / "share")
    if not xdg.is_absolute():
        xdg = home / ".local" / "share"
    return xdg / "ParallelLife"
