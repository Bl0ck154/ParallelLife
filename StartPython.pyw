"""Console-free Python GUI launcher from a source checkout."""
from pathlib import Path
import sys
import tkinter.messagebox as messagebox

try:
    if sys.version_info < (3, 12):
        raise ImportError("Python 3.12 or newer required.")
    from parallellife.paths import data_root
    from parallellife.ui import launch

    launch(data_root(), Path(__file__).resolve().parent)
except Exception:
    messagebox.showerror("ParallelLife", "Could not open ParallelLife. Install Python 3.12+ with Tkinter and run: python -m pip install -r requirements.txt")
