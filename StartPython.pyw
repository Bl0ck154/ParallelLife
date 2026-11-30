"""Windows GUI launcher (pythonw); intentionally still a preview."""
from pathlib import Path
import tkinter.messagebox as messagebox

try:
    from parallellife.paths import data_root
    from parallellife.ui import launch

    launch(data_root(), Path(__file__).resolve().parent)
except Exception:
    messagebox.showerror("ParallelLife", "Could not open Python preview. Install Python with Tkinter and the requirements.txt dependencies.")
