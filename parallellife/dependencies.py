"""Stage dependencies without altering a running interpreter's installed packages."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile

from . import dependency_path
from .processes import file_lock, hidden_process_options


def python_command() -> str:
    executable = Path(sys.executable)
    if executable.name.lower() == "pythonw.exe":
        return str(executable.with_name("python.exe"))
    return str(executable)


def verify(source: Path, packages: Path | None = None, *, runner=subprocess.run) -> None:
    env = dict(os.environ)
    env.pop("PYTHONPATH", None)
    args = [python_command()]
    if packages is not None:
        # Validate against the prepared packages, not older site-packages.
        env["PYTHONPATH"] = str(packages)
        args.append("-S")
    runner([*args, "-c", "import tkinter; import parallellife.ui"],
           cwd=source, env=env, stdin=subprocess.DEVNULL, capture_output=True,
           timeout=60, check=True, **hidden_process_options())


def prepare(root: Path, source: Path, *, runner=subprocess.run) -> Path:
    requirements = source / "requirements.txt"
    target = dependency_path(root, requirements.read_bytes())
    if target.is_dir():
        verify(source, target, runner=runner)
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".prepare-", dir=target.parent) as temp:
        packages = Path(temp) / "packages"
        runner([python_command(), "-m", "pip", "install", "--no-input",
                "--disable-pip-version-check", "--ignore-installed",
                "--target", str(packages), "-r", str(requirements)],
               cwd=source, stdin=subprocess.DEVNULL, capture_output=True,
               timeout=600, check=True, **hidden_process_options())
        packages.mkdir(exist_ok=True)
        verify(source, packages, runner=runner)
        os.replace(packages, target)
    return target


def prune(root: Path) -> None:
    """Discard obsolete managed package sets, never the active interpreter's files."""
    requirements = root / "requirements.txt"
    if not requirements.is_file():
        return
    active = dependency_path(root, requirements.read_bytes())
    if not active.is_dir():
        return
    try:
        paths = list(active.parent.iterdir())
    except OSError:
        return
    for path in paths:
        managed = path.name.startswith(".prepare-") or (
            len(path.name) == 64 and all(char in "0123456789abcdef" for char in path.name))
        if path != active and managed and path.is_dir() and str(path) not in sys.path:
            shutil.rmtree(path, ignore_errors=True)


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    with file_lock(root / ".parallellife-ui.lock"):
        prepare(root, root)
        prune(root)
