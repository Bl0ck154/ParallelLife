"""Console-free Python GUI launcher from a source checkout."""
from pathlib import Path
import sys
import os

try:
    if sys.version_info < (3, 11):
        raise ImportError("Python 3.11 or newer required.")
    if os.name == "nt":
        # Before importing the package: the installer may be replacing it at this moment.
        import ctypes
        if ctypes.windll.kernel32.OpenMutexW(0x00100000, False, "Local\\ParallelLife-Installing"):
            raise SystemExit(0)
    if os.name == "nt" and Path(sys.executable).name.lower() == "python.exe":
        import subprocess
        from parallellife.processes import hidden_process_options, windowless_python
        process = subprocess.Popen([str(windowless_python(Path(sys.executable))),
                                    str(Path(__file__).resolve()), *sys.argv[1:]],
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                   **hidden_process_options())
        raise SystemExit(process.wait() if len(sys.argv) > 1 else 0)
    if len(sys.argv) > 1:
        from parallellife.__main__ import main
        raise SystemExit(main())
    from parallellife.paths import data_root
    from parallellife.ui import launch

    launch(data_root(), Path(__file__).resolve().parent)
except Exception:
    if len(sys.argv) > 1:
        raise SystemExit(1)
    import tkinter.messagebox as messagebox
    messagebox.showerror("ParallelLife", "Could not open ParallelLife. Install Python 3.11+ with Tkinter and run: python -m pip install -r requirements.txt")
