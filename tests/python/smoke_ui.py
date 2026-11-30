"""Actual Tk construction against synthetic, isolated data. No Codex or desktop calls."""
from pathlib import Path
import tempfile
from uuid import uuid4
from unittest.mock import patch
import time
import os
import tkinter as tk

from PIL import Image

from parallellife.ui import App, launch
from parallellife.worker import atomic_json


def main():
    checkout = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        wallpapers = root / "wallpapers"
        wallpapers.mkdir()
        ident = str(uuid4())
        Image.new("RGB", (320, 180), "blue").save(wallpapers / (ident + ".jpg"))
        atomic_json(root / "history.json", [{"id":ident,"createdUtc":"2026-11-29T00:00:00Z",
                    "concept":"Synthetic UI smoke","imageFile":ident + ".jpg","favorite":False,
                    "rating":None,"width":320,"height":180}])
        before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        calls = []
        def fake(explicit):
            calls.append(explicit)
            return {"ok": True, "selected": {"version":"codex-cli 0.163.0","store":"auto"}}
        with patch("parallellife.ui.diagnose", side_effect=fake), patch(
                "parallellife.ui.synthetic_image", side_effect=AssertionError("automatic generation forbidden")) as smoke:
            assert launch(root, checkout, check_ui=True) == 0
            calls.clear()
            window = tk.Tk()
            app = App(window, root, checkout)
            def until(predicate):
                deadline = time.monotonic() + 4
                while not predicate() and time.monotonic() < deadline:
                    window.update()
                    time.sleep(.02)
                assert predicate(), "automatic sign-in status was not updated"
            try:
                until(lambda: app.auth_report is not None)
                assert calls == [""], calls
                assert "Signed in with ChatGPT" in app.auth_text.get()
                # Capture synthetic screens on the virtual display for visual QA.
                capture_dir = os.environ.get("PARALLELLIFE_UI_SCREENSHOTS")
                if capture_dir:
                    from PIL import ImageGrab
                    folder = Path(capture_dir)
                    folder.mkdir(parents=True, exist_ok=True)
                    for name in ("home", "gallery", "settings"):
                        app.navigate(name)
                        window.update()
                        x,y = window.winfo_rootx(),window.winfo_rooty()
                        ImageGrab.grab(bbox=(x,y,x+window.winfo_width(),y+window.winfo_height())).save(folder / (name+".png"))
                    app.zoom()
                    window.update()
                    x,y = window.winfo_rootx(),window.winfo_rooty()
                    ImageGrab.grab(bbox=(x,y,x+window.winfo_width(),y+window.winfo_height())).save(folder / "preview.png")
                app.settings_window()
                window.update_idletasks()
                assert app.current_page == "settings"
                assert "Signed in with ChatGPT" in app.auth_text.get()
                app.gallery()
                window.update_idletasks()
                assert app.current_page == "gallery"
                app.zoom()
                window.update_idletasks()
                assert app.current_page == "preview"
                app.navigate("home")
                window.update_idletasks()
                assert app.current_page == "home"
                assert not any(isinstance(c, tk.Toplevel) for c in window.winfo_children())
                window.geometry("800x620")
                for name in ("gallery", "settings", "home"):
                    app.navigate(name)
                    window.update_idletasks()
                    page = app.pages[name]
                    assert page.winfo_height() > 0 and page.winfo_width() > 0
                    assert app.status.winfo_ismapped()
                    assert all(not other.winfo_ismapped() for key,other in app.pages.items() if key != name)
                app.settings_window()
                app.codex.set("alternate")
                until(lambda: app.auth_report is not None)
                assert calls == ["", "alternate"], calls
                assert "Signed in with ChatGPT" in app.auth_text.get()
                smoke.assert_not_called()
            finally:
                window.destroy()
        after = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        assert before == after, "Preview unexpectedly wrote local data"


if __name__ == "__main__":
    main()
