"""Prepare the Windows source checkout without touching application data."""
from pathlib import Path
import os
import subprocess
import sys


def install(root: Path) -> None:
    if sys.version_info < (3, 11):
        raise RuntimeError("Python 3.11 or newer is required.")
    environment = root / ".venv"
    executable = environment / "Scripts" / "python.exe"
    if not executable.is_file():
        subprocess.run([sys.executable, "-m", "venv", str(environment)], check=True)
    subprocess.run([str(executable), "-m", "pip", "install", "-r",
                    str(root / "requirements.txt")], check=True)
    subprocess.run([str(executable), "-c", "import tkinter; import parallellife.ui"],
                   cwd=root, check=True)

    # Use the same launcher as a manual start, including its console-free behavior.
    env = dict(os.environ, PARALLELLIFE_INSTALL_ROOT=str(root))
    powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command",
                    "$ErrorActionPreference = 'Stop'; "
                    "$root = $env:PARALLELLIFE_INSTALL_ROOT; "
                    "$shell = New-Object -ComObject WScript.Shell; "
                    "$link = $shell.CreateShortcut((Join-Path $shell.SpecialFolders.Item('Programs') 'ParallelLife.lnk')); "
                    "$link.TargetPath = Join-Path $env:SystemRoot 'System32\\wscript.exe'; "
                    "$link.Arguments = '\"' + (Join-Path $root 'Start.vbs') + '\"'; "
                    "$link.WorkingDirectory = $root; "
                    "$link.IconLocation = (Join-Path $root 'assets\\ParallelLife.ico'); "
                    "$link.Save()"], env=env, check=True)


def main() -> int:
    if os.name != "nt":
        print("This installer is for Windows.")
        return 1
    try:
        install(Path(__file__).resolve().parent.parent)
    except (OSError, ImportError, RuntimeError, subprocess.CalledProcessError) as exc:
        print(f"Installation failed: {exc}")
        return 1
    print("ParallelLife is ready. A Start menu shortcut has been created.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
