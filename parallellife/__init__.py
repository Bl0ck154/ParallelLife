"""Portable ParallelLife core."""
import hashlib
from pathlib import Path
import sys
import sysconfig


def dependency_path(root: Path, requirements: bytes) -> Path:
    key = hashlib.sha256(requirements).hexdigest()
    return root / ".dependencies" / (sys.implementation.cache_tag + "-" + sysconfig.get_platform()) / key


# Managed dependencies match the checked-out requirements and interpreter ABI.
# Manual installations can still use their explicitly installed Python packages.
_root = Path(__file__).resolve().parent.parent
_requirements = _root / "requirements.txt"
if _requirements.is_file():
    _packages = dependency_path(_root, _requirements.read_bytes())
    if _packages.is_dir():
        sys.path.insert(0, str(_packages))
