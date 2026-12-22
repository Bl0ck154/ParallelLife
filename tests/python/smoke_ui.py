"""Actual Tk construction against synthetic, isolated data. No Codex or desktop calls."""
from pathlib import Path
from contextlib import nullcontext
import shutil
import tempfile
from uuid import uuid4
from unittest.mock import patch
import time
import os
import tkinter as tk

from PIL import Image

from parallellife.ui import App, launch
from parallellife.updater import Update
from parallellife.worker import atomic_json


def double_click(widget):
    # Time moves on first, so an earlier synthetic press cannot turn this into a triple click.
    double_click.time += 5000
    for offset in (0, 60):
        for event in ("<ButtonPress-1>", "<ButtonRelease-1>"):
            widget.event_generate(event, x=10, y=10, time=double_click.time + offset)
    widget.update()


double_click.time = 100000


def check_photos(window, app, folder):
    """Add several photos at once, allow, use and remove them entirely on the Photos page."""
    page = app.pages["photos"]
    canvas, state, detail, add, allow, create = page.parts
    assert not page.tiles and state.cget("text") == "No photos yet"
    assert not allow.winfo_manager() and not create.winfo_manager()
    folder.mkdir()
    try:
        photos = []
        for i in range(7):
            photos.append(folder / f"{i}.png")
            Image.new("RGB", (400, 600), (i * 30, 90, 90)).save(photos[-1])
        with patch("parallellife.ui.filedialog.askopenfilenames", return_value=tuple(map(str, photos))):
            add.invoke()
        assert len(page.tiles) == 7 and allow.cget("text") == "Allow these photos" and not create.winfo_manager()
        deadline = time.monotonic() + 4
        while app.thumbnail_waiting and time.monotonic() < deadline:
            window.update()
            time.sleep(.02)
        assert len(canvas.find_withtag("picture")) == 7 and all(canvas.itemcget(item, "image") for item in canvas.find_withtag("picture")), "photo thumbnails did not appear"
        allow.invoke()
        assert app.settings["referenceConsent"] and create.winfo_manager()
        assert "7 photos" in state.cget("text") and "uses 5" in detail.cget("text")
        with patch.object(app, "start_worker") as worker:
            create.invoke()
            worker.assert_called_once()
        assert app.current_page == "home"
        app.navigate("photos")
        # A file dropped into the folder shows up by itself and needs permission again.
        Image.new("RGB", (300, 300), "red").save(app.root / "references" / "dropped.png")
        app.refresh()
        assert len(page.tiles) == 8 and not create.winfo_manager()
        with patch("parallellife.ui.open_folder") as viewer:
            double_click(canvas)
            viewer.assert_called_once_with(page.shown[0])
        def click_remove():
            double_click.time += 5000
            canvas.event_generate("<Motion>", x=60, y=90)
            assert [canvas.itemcget(tag + "x", "state") for tag in page.tiles[:2]] == ["normal", "hidden"][:len(page.tiles)]
            for event in ("<Motion>", "<ButtonPress-1>", "<ButtonRelease-1>"):
                canvas.event_generate(event, x=112, y=17, time=double_click.time)
            window.update()
        with patch("parallellife.ui.messagebox.askyesno", return_value=False) as question:
            click_remove()
            question.assert_called_once()
        assert len(page.tiles) == 8
        with patch("parallellife.ui.messagebox.askyesno", return_value=True):
            for left in range(7, -1, -1):
                click_remove()
                assert len(page.tiles) == left
        assert not list((app.root / "references").iterdir()) and all(photo.exists() for photo in photos)
        assert state.cget("text") == "No photos yet"
        # Generating without permission leads here instead of only complaining.
        app.navigate("home")
        app.start_generation()
        assert app.current_page == "photos" and app.process is None
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def check_sign_in(app):
    """The friendly choice is stored as a time, and Settings shows it as the same choice again."""
    def controls(widget):
        for child in widget.winfo_children():
            yield child
            yield from controls(child)
    def first_change():
        return next(w for w in controls(app.pages["settings"])
                    if w.winfo_class() == "TCombobox" and "When I sign in" in w.cget("values"))
    saved, plans = [], []
    with patch.object(app, "save_settings", side_effect=lambda values: (saved.append(values), app.settings.update(values))), \
            patch("parallellife.ui.configure", side_effect=lambda plan, enabled: plans.append(plan)):
        for choice, stored in (("When I sign in", "04:00"), ("09:00", "09:00")):
            first_change().set(choice)
            next(w for w in controls(app.pages["settings"]) if w.winfo_class() == "TButton" and w.cget("text") == "Save").invoke()
            assert saved[-1]["dailyTime"] == plans[-1].daily_time == stored
            app.settings_window()
            assert first_change().get() == choice


def main():
    checkout = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        wallpapers = root / "wallpapers"
        wallpapers.mkdir()
        ident = str(uuid4())
        Image.new("RGB", (320, 180), "blue").save(wallpapers / (ident + ".jpg"))
        older = str(uuid4())
        Image.new("RGB", (320, 180), "red").save(wallpapers / (older + ".jpg"))
        atomic_json(root / "history.json", [{"id":ident,"createdUtc":"2026-11-29T00:00:00Z",
                    "concept":"Synthetic UI smoke","imageFile":ident + ".jpg","favorite":False,
                    "rating":None,"width":320,"height":180},
                    {"id":older,"createdUtc":"2026-11-28T00:00:00Z",
                     "concept":"Older synthetic wallpaper","imageFile":older + ".jpg","favorite":False,
                     "rating":None,"width":320,"height":180}])
        before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        calls = []
        def fake(explicit):
            calls.append(explicit)
            return {"ok": True, "selected": {"version":"codex-cli 0.163.0","store":"auto"}}
        with patch("parallellife.ui.windows_schedule", return_value={"state":"off"}), patch("parallellife.ui.diagnose", side_effect=fake), patch(
                "parallellife.ui.synthetic_image", side_effect=AssertionError("automatic generation forbidden")) as smoke, patch(
                "parallellife.ui.updater.check", return_value=Update("available","Version 0.3.1 is available.",version="0.3.1",automatic=True)) as updates, patch(
                "parallellife.ui.updater.install", side_effect=AssertionError("auto-install before idle")) as install:
            assert launch(root, checkout, check_ui=True) == 0
            # The same self-check passes on a fresh installation with no wallpaper yet.
            assert launch(root / "no-wallpaper-yet", checkout, check_ui=True) == 0
            # Fresh installation is usable immediately, with no preview gate.
            fresh = root / "fresh-install"
            fresh_window = tk.Tk()
            fresh_app = App(fresh_window, fresh, checkout)
            try:
                assert fresh_app.current_page == "photos"
                assert str(fresh_app.generate_button.cget("state")) == "normal"
                assert not [p for p in fresh.rglob("*") if p.is_file()], "Opening the app wrote local data"
                check_photos(fresh_window, fresh_app, root.parent / (root.name + "-photos"))
            finally:
                fresh_app.destroy()
            shutil.rmtree(fresh, ignore_errors=True)
            calls.clear()
            window = tk.Tk()
            app = App(window, root, checkout)
            def until(predicate):
                deadline = time.monotonic() + 4
                while not predicate() and time.monotonic() < deadline:
                    window.update()
                    if not predicate():
                        time.sleep(.02)
                assert predicate(), "automatic Codex status was not updated"
            try:
                until(lambda: app.auth_report is not None)
                assert calls == [""], calls
                until(lambda: app.update_result is not None)
                assert updates.called
                assert app.update_result.state == "available"
                assert app.auto_update.get()
                install.assert_not_called()
                app.navigate("home")
                window.update()
                assert app.update_link.winfo_manager()
                assert app.update_link.master is app.status.master
                assert app.update_link.master is not app.content
                assert app.update_link.cget("text") == "↑ Update"
                geometry = (app.preview.winfo_width(), app.preview.winfo_height())
                status_file = root / "status.json"
                try:
                    for state, expected in (("running", "Working…"), ("failed", "Details"), ("succeeded", "")):
                        atomic_json(status_file, {"state": state, "message": "Synthetic status detail " * 12,
                                                  "updatedUtc": "2026-12-19T10:00:00Z"})
                        app.refresh()
                        window.update_idletasks()
                        assert bool(app.status.winfo_manager()) == bool(expected)
                        if expected:
                            assert app.status.cget("text") == expected
                            with patch("parallellife.ui.messagebox.showinfo") as details:
                                app.status.invoke()
                                details.assert_called_once_with("Wallpaper status", "Synthetic status detail " * 12, parent=window)
                        assert (app.preview.winfo_width(), app.preview.winfo_height()) == geometry
                    app.update_queue.put(("check", Update("current", "Up to date.", version="0.6.2")))
                    app.poll_updates()
                    window.update_idletasks()
                    assert not app.update_link.winfo_manager()
                    assert (app.preview.winfo_width(), app.preview.winfo_height()) == geometry
                    app.update_queue.put(("check", Update("available", "Update available.", version="0.7.0", automatic=True)))
                    app.poll_updates()
                    window.update_idletasks()
                    assert app.update_link.winfo_manager()
                    assert (app.preview.winfo_width(), app.preview.winfo_height()) == geometry
                finally:
                    status_file.unlink(missing_ok=True)
                    app.refresh()
                app.update_link.invoke()
                window.update_idletasks()
                assert app.current_page == "updates"
                assert str(app.update_buttons[1].cget("state")) == "normal"
                assert "Codex: Ready" in app.auth_text.get()
                # Capture synthetic screens on the virtual display for visual QA.
                capture_dir = os.environ.get("PARALLELLIFE_UI_SCREENSHOTS")
                if capture_dir:
                    from PIL import ImageGrab
                    folder = Path(capture_dir)
                    folder.mkdir(parents=True, exist_ok=True)
                    for name in ("home", "gallery", "photos", "settings", "updates"):
                        app.navigate(name)
                        window.update()
                        x,y = window.winfo_rootx(),window.winfo_rooty()
                        ImageGrab.grab(bbox=(x,y,x+window.winfo_width(),y+window.winfo_height())).save(folder / (name+".png"))
                app.settings_window()
                window.update_idletasks()
                assert app.current_page == "settings"
                # Codex present: nothing to do. Codex absent: the only offer is to install it.
                assert not app.install_button.winfo_manager()
                ready, app.auth_report = app.auth_report, {"ok": False, "code": "not_found"}
                app.show_install()
                assert app.install_button.winfo_manager() == "pack"
                app.auth_report = ready
                app.show_install()
                assert not app.install_button.winfo_manager()
                assert "Codex: Ready" in app.auth_text.get()
                check_sign_in(app)
                app.gallery()
                window.update_idletasks()
                assert app.current_page == "gallery"
                # Gallery preview is passive: no navigation on a single click.
                def descendants(widget):
                    for child in widget.winfo_children():
                        yield child
                        yield from descendants(child)
                gallery_widgets = list(descendants(app.pages["gallery"]))
                previews = [w for w in gallery_widgets if isinstance(w, tk.Canvas) and w.bind("<Button-3>")]
                assert len(previews) == 1
                previews[0].event_generate("<Button-1>", x=10, y=10)
                window.update_idletasks()
                assert app.current_page == "gallery"
                viewers = [w for w in gallery_widgets if isinstance(w, tk.ttk.Button) and w.cget("text") == "Open in viewer"]
                assert len(viewers) == 1
                with patch("parallellife.ui.open_folder") as viewer:
                    viewers[0].invoke()
                    viewer.assert_called_once_with(wallpapers / (ident + ".jpg"))
                # Rate a non-current wallpaper without destroying the gallery or changing selection.
                panel = app.pages["gallery"]
                cards = [w for w in gallery_widgets if isinstance(w, tk.Button)]
                assert len(cards) == 2
                # Thumbnails arrive from the background thread after the page is already usable.
                until(lambda: all(card.cget("image") != str(panel.empty) for card in cards))
                assert not app.thumbnail_waiting
                with patch("parallellife.ui.open_folder") as viewer:
                    double_click(previews[0])
                    viewer.assert_called_once_with(wallpapers / (ident + ".jpg"))
                with patch("parallellife.ui.open_folder") as viewer:
                    double_click(cards[1])
                    viewer.assert_called_once_with(wallpapers / (older + ".jpg"))
                cards[1].invoke()
                window.update_idletasks()
                size = (previews[0].winfo_width(), previews[0].winfo_height())
                photo = previews[0].photo
                with patch("parallellife.worker.worker_lock", return_value=nullcontext()), \
                        patch("parallellife.ui.subprocess.Popen", side_effect=AssertionError("feedback spawned a process")):
                    for rating in ("like", "dislike", "favorite", "dislike", "favorite"):
                        app.feedback(rating, next(r for r in app.records if r["id"] == older))
                        window.update_idletasks()
                        assert app.process is None and app.pages["gallery"] is panel
                        rated = next(r for r in app.records if r["id"] == older)["rating"]
                        assert bool(panel.badges[1].winfo_manager()) == bool(rated and app.small_emoji)
                        assert app.gallery_selected_id == older
                        assert previews[0].photo is photo
                        assert (previews[0].winfo_width(), previews[0].winfo_height()) == size
                        assert not app.status.winfo_manager()
                assert next(r for r in app.records if r["id"] == older)["rating"] is None
                with patch("parallellife.ui.open_folder") as viewer:
                    viewers[0].invoke()
                    viewer.assert_called_once_with(wallpapers / (older + ".jpg"))
                app.navigate("home")
                window.update_idletasks()
                assert app.current_page == "home"
                app.preview.event_generate("<Button-1>", x=10, y=10)
                window.update_idletasks()
                assert app.current_page == "home"
                with patch("parallellife.ui.open_folder") as viewer:
                    app.viewer_button.invoke()
                    viewer.assert_called_once_with(wallpapers / (ident + ".jpg"))
                with patch("parallellife.ui.open_folder") as viewer:
                    double_click(app.preview)
                    viewer.assert_called_once_with(wallpapers / (ident + ".jpg"))
                assert not any(isinstance(c, tk.Toplevel) for c in window.winfo_children())
                window.geometry("800x620")
                for name in ("gallery", "photos", "settings", "updates", "home"):
                    app.navigate(name)
                    window.update_idletasks()
                    page = app.pages[name]
                    assert page.winfo_height() > 0 and page.winfo_width() > 0
                    assert app.status.winfo_exists()  # header action, not a bottom row
                    assert all(not other.winfo_ismapped() for key,other in app.pages.items() if key != name)
                app.settings_window()
                app.codex.set("alternate")
                until(lambda: app.auth_report is not None)
                assert calls == ["", "alternate"], calls
                assert "Codex: Ready" in app.auth_text.get()
                smoke.assert_not_called()
                install.assert_not_called()
                # An explicit opt-out must prevent an idle automatic install.
                with patch("parallellife.ui.updater.set_auto") as preference:
                    app.navigate("updates")
                    app.auto_update.set(False)
                    app.change_auto_update()
                    preference.assert_called_once_with(checkout, False)
                    updates.return_value = Update("available", "Version 0.3.1 is available.",
                                                  version="0.3.1", automatic=False)
                    app.check_updates()
                    until(lambda: not app.update_busy)
                    app.navigate("home")
                    app.last_interaction = time.monotonic() - 15
                    deadline = time.monotonic() + 1
                    while time.monotonic() < deadline:
                        window.update()
                        time.sleep(.02)
                    install.assert_not_called()
                    assert not app.auto_update.get()
                # Simulate a checkout without a stored preference. The normal
                # startup result enables installation without a user click.
                updates.return_value = Update("available", "Version 0.3.1 is available.",
                                              version="0.3.1", automatic=True)
                install.side_effect = None
                install.return_value = Update("installed", "Version 0.3.1 installed.", version="0.3.1")
                app.check_updates()
                until(lambda: app.restart_requested)
                install.assert_called_once()
                assert app.update_result.state == "installed"
            finally:
                if not app.restart_requested:
                    app.destroy()
            with patch("parallellife.ui._launch", return_value=True), patch("parallellife.ui.updater.restart") as restart:
                def after_close(*args):
                    # The next process must be able to acquire the lock.
                    from parallellife.updater import ui_guard
                    with ui_guard(checkout):
                        pass
                restart.side_effect = after_close
                assert launch(root, checkout) == 0
                restart.assert_called_once_with(checkout, root)
        after = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        assert before == after, "Preview unexpectedly wrote local data"


if __name__ == "__main__":
    main()
