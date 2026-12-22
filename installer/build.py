"""Stage the Windows edition: the application plus a private, trimmed copy of this Python.

Run on Windows with the Python that should be shipped: python installer/build.py <empty folder>
"""
from pathlib import Path
import os
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parent.parent
APP = ("assets", "parallellife", "ConfigureSchedule.ps1", "Director.md", "requirements.txt",
       "Schedule.ps1", "StartPython.pyw", "Uninstall.ps1", "VERSION")
# Never needed by the application; TLS is left out because updates use Windows' own curl.
SKIP = {
    "Lib": ("__pycache__", "ensurepip", "idlelib", "lib2to3", "pydoc_data", "site-packages",
            "sqlite3", "test", "tests", "turtledemo", "venv"),
    "DLLs": ("*.ico", "_ctypes_test*", "_hashlib*", "_sqlite3*", "_ssl*", "_test*", "libcrypto*",
             "libssl*", "sqlite3*", "xx*"),
    "tcl": ("*.lib", "*.sh", "dde*", "demos", "nmake", "reg*", "tix*", "tzdata"),
}


def stage(target: Path) -> None:
    if os.name != "nt" or sys.maxsize < 2**32:
        raise SystemExit("Build with 64-bit Python on Windows.")
    if target.exists() and any(target.iterdir()):
        raise SystemExit("The staging folder must be empty.")
    target.mkdir(parents=True, exist_ok=True)
    clean = shutil.ignore_patterns("__pycache__")
    for name in APP:
        source = ROOT / name
        if source.is_dir():
            shutil.copytree(source, target / name, ignore=clean)
        else:
            shutil.copy2(source, target / name)

    # Pillow goes where the application already looks for its managed packages.
    subprocess.run([sys.executable, "-m", "parallellife.dependencies"], cwd=target, check=True)
    (target / ".parallellife-ui.lock").unlink()

    base = Path(sys.base_prefix)
    python = target / "python"
    python.mkdir()
    tag = f"python{sys.version_info.major}{sys.version_info.minor}"
    for name in ("python.exe", "pythonw.exe", "python3.dll", tag + ".dll", "LICENSE.txt"):
        shutil.copy2(base / name, python / name)
    for runtime in base.glob("vcruntime*.dll"):
        shutil.copy2(runtime, python / runtime.name)
    for name, skip in SKIP.items():
        shutil.copytree(base / name, python / name, ignore=shutil.ignore_patterns(*skip))
    # Fixed search path: other Pythons, user packages and PYTHON* variables cannot interfere.
    (python / (tag + "._pth")).write_text("Lib\nDLLs\n..\n", encoding="ascii")
    for cache in target.rglob("__pycache__"):
        shutil.rmtree(cache)

    check = ("import sys, tkinter, parallellife.ui, parallellife.release, PIL; tkinter.Tcl(); "
             "outside = [p for p in [*sys.path, PIL.__file__] if not p.lower().startswith(sys.argv[1].lower())]; "
             "assert not outside, outside")
    subprocess.run([str(python / "python.exe"), "-B", "-c", check, str(target)], cwd=base, check=True)
    size = sum(path.stat().st_size for path in target.rglob("*") if path.is_file())
    print(f"Staged {(target / 'VERSION').read_text().strip()}: {size / 1048576:.1f} MB in {target}")


if __name__ == "__main__":
    stage(Path(sys.argv[1]).resolve())
