"""One Tkinter UI for all supported desktop platforms."""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import queue
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

from PIL import Image, ImageTk, ImageOps

from .processes import Busy, hidden_process_options
from . import updater

from .doctor import diagnose, synthetic_image
from .desktop import DesktopError, copy_wallpaper_image
from .state import MAX_PHOTOS, PHOTOS_PER_IMAGE, SIGN_IN, consent_matches, fingerprint, plain, read_settings
from .worker import atomic_json, directory, history_at, save_feedback
from .images import thumbnail
from .ui_model import import_references, references, remove_reference, gallery_image, diagnostic_summary, image_prompt, caption_meta
from .schedule import configure, current_plan, windows_schedule, schedule_summary, ScheduleError


def rating_symbol(key: str, active: bool) -> str:
    # Text fallback when no colour-emoji font is installed.
    return {"like": "\U0001F44D", "dislike": "\U0001F44E", "favorite": "\u2605" if active else "\u2606"}[key]


EMOJI = {"like": "\U0001F44D", "dislike": "\U0001F44E", "favorite": "\u2B50"}
EMOJI_FONTS = (r"C:\Windows\Fonts\seguiemj.ttf", "/System/Library/Fonts/Apple Color Emoji.ttc",
               "/usr/share/fonts/truetype/noto/NotoColorEmoji.ttf", "/usr/share/fonts/noto/NotoColorEmoji.ttf")


def emoji_images(size: int = 22) -> dict:
    """Colour thumbs up/down and star as images (Tk draws emoji in monochrome): {key: (dimmed, full)}."""
    from PIL import ImageDraw, ImageFont
    for path in EMOJI_FONTS:
        font = None
        for font_size in (109, 160, 96):  # bitmap emoji fonts accept only their native size
            try:
                font = ImageFont.truetype(path, font_size)
                break
            except OSError:
                continue
        if font is None:
            continue
        images = {}
        for key, char in EMOJI.items():
            canvas = Image.new("RGBA", (font_size * 2, font_size * 2), (0, 0, 0, 0))
            ImageDraw.Draw(canvas).text((font_size // 4, font_size // 4), char, font=font, embedded_color=True)
            box = canvas.getbbox()
            if not box:
                break
            glyph = ImageOps.contain(canvas.crop(box), (size, size), method=Image.Resampling.LANCZOS)
            tile = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            tile.paste(glyph, ((size - glyph.width) // 2, (size - glyph.height) // 2))
            dim = tile.copy()
            dim.putalpha(dim.getchannel("A").point(lambda a: a * 45 // 100))
            images[key] = (ImageTk.PhotoImage(dim), ImageTk.PhotoImage(tile))
        if len(images) == len(EMOJI):
            return images
    return {}


def open_folder(path: Path, *, select: bool = False) -> None:
    """Open a managed folder or image; optionally reveal an image in its folder."""
    plain(path)
    if not (path.is_dir() or (path.is_file() and path.suffix.lower() in (".jpg", ".png"))):
        raise ValueError("Folder is unavailable.")
    system = platform.system()
    if select and path.is_file():
        if system == "Windows":
            # Explorer accepts the documented /select,"path" syntax.
            subprocess.Popen(f'explorer.exe /select,"{path}"')
            return
        if system == "Darwin":
            subprocess.Popen(["open", "-R", str(path)])
            return
        path = path.parent
    if system == "Windows":
        os.startfile(str(path))
    else:
        subprocess.Popen(["open" if system == "Darwin" else "xdg-open", str(path)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def remove_marks(size: int = 24) -> tuple:
    """A round translucent cross for the corner of a photo: (resting, under the pointer)."""
    from PIL import ImageDraw
    marks = []
    for alpha in (120, 220):
        big = Image.new("RGBA", (size * 4, size * 4), (0, 0, 0, 0))
        draw = ImageDraw.Draw(big)
        draw.ellipse((0, 0, size * 4 - 1, size * 4 - 1), fill=(20, 24, 36, alpha))
        near, far = size * 1.42, size * 2.58
        for line in ((near, near, far, far), (near, far, far, near)):
            draw.line(line, fill="white", width=size // 4)
        marks.append(ImageTk.PhotoImage(big.resize((size, size), Image.Resampling.LANCZOS)))
    return tuple(marks)


class App:
    def __init__(self, window: tk.Tk, root: Path, checkout: Path):
        self.window, self.root, self.checkout = window, root, checkout
        self.process = None
        self.update_queue = queue.SimpleQueue()
        self.update_busy = False
        self.installing_update = False
        self.restart_requested = False
        self.update_result = None
        self.update_text = tk.StringVar(value="Checking for updates…")
        self.update_summary = tk.StringVar(value="Checking for updates…")
        self.last_interaction = time.monotonic()
        self.auto_update = tk.BooleanVar(value=True)
        self.update_buttons = []
        self.job_id = None
        self.cancel_pending = False
        self.probe_queue = queue.SimpleQueue()
        self.scheduler_queue = queue.SimpleQueue()
        self.scheduler_busy = False
        self.scheduler_lock = threading.Lock()
        self.scheduler_text = tk.StringVar(value="Checking scheduled task…")
        self.scheduler_pending = False
        self.checking = False
        self.synthetic_check = False
        self.auth_report = None
        self.install_button = None
        self.auth_text = tk.StringVar(value="Codex: checking…")
        self.test_text = tk.StringVar(value="")
        self.last_diagnostic = None
        self.probe_after = None
        self.recheck_pending = False
        self.records = []
        self.gallery_snapshot = None
        self.gallery_selected_id = None
        self.selected = None
        self.photo = None
        self.loaded_path = None
        self.settings_panel = None
        self.preview_key = None
        self.settings = read_settings(root)
        self.codex = tk.StringVar(value=self.settings["codexPath"])
        version = (checkout / "VERSION").read_text().strip()
        window.title("ParallelLife v" + version)
        window.geometry("1080x760")
        window.minsize(800, 620)
        from tkinter import font
        style = ttk.Style(window)
        style.theme_use("clam")
        # Flat, quiet palette taken from the icon: one indigo accent, hairline borders.
        bg, ink, muted, accent, accent_dark = "#f7f8fb", "#1f2430", "#6b7385", "#4f46e5", "#4338ca"
        line, hover, soft = "#e1e4ec", "#eef0f5", "#eef0ff"
        self.palette = {"bg": bg, "ink": ink, "muted": muted, "accent": accent, "line": line, "soft": soft}
        self.emoji = emoji_images()
        self.small_emoji = emoji_images(16)
        window.configure(bg=bg)
        default = font.nametofont("TkDefaultFont", root=window)
        family = "Segoe UI" if os.name == "nt" else default.actual("family")
        default.configure(family=family, size=10)
        font.nametofont("TkTextFont", root=window).configure(family=family, size=10)
        style.configure(".", background=bg, foreground=ink, font=default, focuscolor=bg, borderwidth=1)
        style.configure("TFrame", background=bg)
        style.configure("TLabel", background=bg, foreground=ink)
        style.configure("Title.TLabel", font=(family, 17, "bold"))
        style.configure("Section.TLabel", font=(family, 11, "bold"))
        style.configure("Muted.TLabel", foreground=muted)
        # clam draws bevels with light/dark colors; matching them to the fill makes buttons flat.
        style.configure("TButton", background="#ffffff", bordercolor="#d3d8e2", lightcolor="#ffffff",
                        darkcolor="#ffffff", padding=(14, 6))
        style.map("TButton", background=[("disabled", bg), ("pressed", "#e4e7ef"), ("active", hover)],
                  lightcolor=[("disabled", bg), ("pressed", "#e4e7ef"), ("active", hover)],
                  darkcolor=[("disabled", bg), ("pressed", "#e4e7ef"), ("active", hover)],
                  bordercolor=[("disabled", line)], foreground=[("disabled", "#a3a9b6")])
        style.configure("Primary.TButton", background=accent, foreground="white", bordercolor=accent,
                        lightcolor=accent, darkcolor=accent, padding=(18, 7))
        style.map("Primary.TButton", background=[("disabled", "#c7c9f5"), ("pressed", accent_dark), ("active", accent_dark)],
                  lightcolor=[("disabled", "#c7c9f5"), ("active", accent_dark)],
                  darkcolor=[("disabled", "#c7c9f5"), ("active", accent_dark)],
                  bordercolor=[("disabled", "#c7c9f5"), ("active", accent_dark)],
                  foreground=[("disabled", "white")])
        for name, fill, text in (("Nav.TButton", bg, muted), ("ActiveNav.TButton", soft, accent_dark)):
            style.configure(name, background=fill, foreground=text, bordercolor=fill, lightcolor=fill,
                            darkcolor=fill, padding=(16, 7), font=(family, 10, "bold" if fill == soft else "normal"))
            style.map(name, background=[("active", soft)], lightcolor=[("active", soft)],
                      darkcolor=[("active", soft)], bordercolor=[("active", soft)], foreground=[("active", accent_dark)])
        # Compact header actions never change the height of the navigation bar.
        for name, fill, text, active_fill in (
                ("HeaderUpdate.TButton", soft, accent_dark, "#e0e3ff"),
                ("HeaderStatus.TButton", bg, muted, hover),
                ("HeaderAttention.TButton", "#fff4e5", "#9a5700", "#ffebcc")):
            style.configure(name, background=fill, foreground=text, bordercolor=fill,
                            lightcolor=fill, darkcolor=fill, padding=(7, 2), font=(family, 9))
            style.map(name, background=[("active", active_fill)], lightcolor=[("active", active_fill)],
                      darkcolor=[("active", active_fill)], bordercolor=[("active", active_fill)],
                      foreground=[("active", text)])
        # Square emoji toggles for ratings; the active one is tinted with the accent.
        symbol = "Segoe UI Symbol" if os.name == "nt" else family
        style.configure("Icon.TButton", padding=(8, 4), width=3, anchor="center", font=(symbol, 15))
        style.configure("IconActive.TButton", padding=(8, 4), width=3, anchor="center", font=(symbol, 15), background=soft, foreground=accent_dark,
                        bordercolor=accent, lightcolor=soft, darkcolor=soft)
        style.map("IconActive.TButton", background=[("active", "#e0e3ff")], lightcolor=[("active", "#e0e3ff")],
                  darkcolor=[("active", "#e0e3ff")])
        for name in ("TEntry", "TCombobox"):
            style.configure(name, fieldbackground="#ffffff", bordercolor=line, lightcolor=line, darkcolor=line,
                            padding=(8, 6), arrowcolor=muted, background="#ffffff")
            style.map(name, bordercolor=[("focus", accent)], lightcolor=[("focus", accent)], darkcolor=[("focus", accent)],
                      fieldbackground=[("readonly", "#ffffff"), ("disabled", bg)])
        style.configure("TCheckbutton", indicatorbackground="#ffffff", indicatorforeground="#ffffff", indicatormargin=(0, 0, 8, 0))
        style.map("TCheckbutton", indicatorbackground=[("selected", accent)], background=[("active", bg)])
        style.configure("TLabelframe", background=bg, bordercolor=line, lightcolor=bg, darkcolor=bg, relief="solid")
        style.configure("TLabelframe.Label", background=bg, foreground=ink, font=(family, 11, "bold"))
        style.configure("TSeparator", background=line)
        style.configure("TPanedwindow", background=bg)
        style.configure("Vertical.TScrollbar", background=bg, troughcolor=bg, bordercolor=bg,
                        lightcolor=bg, darkcolor=bg, arrowcolor=muted)
        window.option_add("*TCombobox*Listbox.font", (family, 10))
        header = ttk.Frame(window, padding=(18, 12))
        header.pack(fill="x")
        ttk.Label(header, text="ParallelLife", style="Title.TLabel").pack(side="left")
        ttk.Label(header, text="v" + version, style="Muted.TLabel").pack(side="left", padx=8)
        nav = ttk.Frame(header)
        nav.pack(side="right")
        self.update_link = ttk.Button(header, text="↑ Update", style="HeaderUpdate.TButton",
                                      command=lambda: self.navigate("updates"))
        self.status_detail = ""
        self.status = ttk.Button(header, style="HeaderStatus.TButton", command=self.show_status_detail)
        self.nav_buttons = {}
        for name, label in (("home", "Home"), ("gallery", "Gallery"), ("photos", "Photos"), ("settings", "Settings")):
            button = ttk.Button(nav, text=label, style="Nav.TButton", command=lambda n=name: self.navigate(n))
            button.pack(side="left", padx=3)
            self.nav_buttons[name] = button
        ttk.Separator(window).pack(fill="x")
        self.content = ttk.Frame(window, padding=(18, 12))
        self.content.pack(fill="both", expand=True)
        self.content.columnconfigure(0, weight=1)
        self.content.rowconfigure(0, weight=1)
        self.pages = {}
        # Thumbnails are decoded on a background thread; the window only receives finished ones.
        self.thumbnails = {}
        self.thumbnail_jobs = queue.SimpleQueue()
        self.thumbnail_results = queue.SimpleQueue()
        self.thumbnail_waiting = {}
        self.thumbnail_after = None
        self.thumbnail_thread = None
        self.current_page = "home"
        body = ttk.Frame(self.content)
        self.pages["home"] = body
        body.grid(row=0, column=0, sticky="nsew")
        self.preview = tk.Canvas(body, bg=bg, highlightthickness=0, bd=0, width=1, height=1)
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", self.resize_preview)
        self.preview.bind("<Button-3>", lambda e: self.image_menu(e, self.selected))
        self.preview.bind("<Double-Button-1>", lambda _: self.open_image())
        self.concept = ttk.Label(body, wraplength=620)
        self.concept.pack(fill="x", pady=(8, 4))
        self.concept.bind("<Configure>", lambda e: self.concept.configure(wraplength=max(1,e.width)))
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=4)
        self.generate_button = ttk.Button(actions, text="Next wallpaper", command=self.start_generation, style="Primary.TButton")
        self.generate_button.pack(side="left", padx=(0, 4))
        self.cancel_button = ttk.Button(actions, text="Cancel", command=self.cancel)
        ttk.Button(actions, text="Open folder", command=lambda: self.open_wallpapers(self.selected)).pack(side="left", padx=4)
        self.viewer_button = ttk.Button(actions, text="Open in viewer", command=self.open_image)
        self.viewer_button.pack(side="left", padx=4)
        # Ratings toggle: pressing the active one again clears it.
        self.feedback_buttons = {}
        for rating in ("favorite", "dislike", "like"):
            button = ttk.Button(actions, **self.rating_look(rating, False),
                                command=lambda r=rating: self.feedback(r))
            button.pack(side="right", padx=(6, 0))
            self.feedback_buttons[rating] = button
        self.navigate("home")
        self.refresh()
        if not self.records and not (self.root / "references").exists():
            self.navigate("photos")
        self.poll_after = self.window.after(750, self.poll)
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.codex.trace_add("write", self.runtime_changed)
        self.probe_after = window.after_idle(self.auto_probe)
        window.bind_all("<ButtonPress>", self.note_interaction, add="+")
        window.bind_all("<KeyPress>", self.note_interaction, add="+")
        self.startup_update_after = window.after(100, self.check_updates)
        self.periodic_update_after = window.after(3600000, self.periodic_updates)
        self.scheduler_after = window.after_idle(self.check_schedule)

    def alert(self, message):
        messagebox.showwarning("ParallelLife", message, parent=self.window)

    def close(self):
        if self.installing_update:
            self.alert("An update is being installed. Please keep the app open.")
            return
        if self.checking and self.synthetic_check:
            self.alert("The synthetic image test is still running. Close after it completes.")
            return
        if self.cancel_pending and self.process and self.process.poll() is None:
            self.alert("Cancellation is still being delivered.")
            return
        self.destroy()

    def destroy(self):
        for name in ("thumbnail_after", "probe_after", "poll_after", "startup_update_after", "periodic_update_after", "scheduler_after"):
            callback = getattr(self, name, None)
            if callback is not None:
                try:
                    self.window.after_cancel(callback)
                except tk.TclError:
                    pass
        self.window.destroy()

    def refresh(self):
        try:
            self.records = history_at(self.root)
            self.selected = self.records[0] if self.records else None
            concept = self.selected["concept"] if self.selected else "No wallpaper generated yet."
            self.concept.configure(text=concept[:190].rstrip() + ("…" if len(concept) > 190 else ""))
            path = gallery_image(self.root, self.selected) if self.selected else None
            if path != self.loaded_path:
                self.loaded_path = path
                self.resize_preview()
            label, detail = self.status_message()
        except (OSError, ValueError, KeyError, TypeError):
            label, detail = "Details", "Local history or wallpaper could not be read."
        self.status_detail = detail
        if label:
            self.status.configure(text=label, style="HeaderAttention.TButton" if label == "Details" else "HeaderStatus.TButton")
            if not self.status.winfo_manager():
                self.status.pack(side="left", padx=(5, 0))
        elif self.status.winfo_manager():
            self.status.pack_forget()
        busy = self.process is not None
        self.generate_button.configure(state="normal" if not busy else "disabled")
        self.viewer_button.configure(state="normal" if self.selected else "disabled")
        if busy and self.job_id and not self.cancel_pending:
            if not self.cancel_button.winfo_manager():
                self.cancel_button.pack(side="left", padx=4, after=self.generate_button)
        elif self.cancel_button.winfo_manager():
            self.cancel_button.pack_forget()
        rating = self.selected.get("rating") if self.selected else None
        favorite = bool(self.selected and self.selected.get("favorite"))
        for key, button in self.feedback_buttons.items():
            active = (key == "favorite" and favorite) or key == rating
            button.configure(**self.rating_look(key, active),
                             state="normal" if self.selected and not busy else "disabled")
        if self.current_page == "gallery":
            self.gallery()
        elif self.current_page == "photos":
            # Photos dropped straight into the folder appear without a restart.
            try:
                if references(self.root) != self.pages["photos"].shown:
                    self.sync_photos()
            except (OSError, ValueError):
                pass

    def rating_look(self, key, active):
        """Button options for a rating toggle: colour emoji when available, faded until chosen."""
        style = "IconActive.TButton" if active else "Icon.TButton"
        if key in self.emoji:
            return {"image": self.emoji[key][1 if active else 0], "text": "", "style": style}
        return {"text": rating_symbol(key, active), "style": style}

    def show_status_detail(self):
        if self.status_detail:
            messagebox.showinfo("Wallpaper status", self.status_detail, parent=self.window)

    def status_message(self) -> tuple[str, str]:
        """Compact header label and full detail; no status row in the page layout."""
        path = self.root / "status.json"
        if not path.exists():
            return ("Working…", "Preparing wallpaper.") if self.process is not None else ("", "")
        plain(path)
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        state, message = value.get("state"), str(value.get("message", ""))[:300]
        if state == "running":
            return "Working…", message or "Preparing wallpaper."
        if self.process is not None:
            return "Working…", "Preparing wallpaper."
        if state in ("failed", "cancelled"):
            from datetime import datetime
            latest = self.records[0]["createdUtc"] if self.records else None
            updated = value.get("updatedUtc")
            if not latest or not updated or datetime.fromisoformat(updated.replace("Z", "+00:00")) > datetime.fromisoformat(latest.replace("Z", "+00:00")):
                return "Details", message or "Wallpaper generation did not finish."
        return "", ""

    def open_wallpapers(self, record=None):
        try:
            folder = self.root / "wallpapers"
            if record:
                try:
                    path = gallery_image(self.root, record)
                except (OSError, ValueError):
                    open_folder(folder)
                else:
                    open_folder(path, select=True)
            else:
                open_folder(folder)
        except (OSError, ValueError):
            self.alert("The wallpaper folder is unavailable.")

    def image_menu(self, event, record):
        if not record:
            return
        try:
            gallery_image(self.root, record)
        except (OSError, ValueError):
            self.alert("Wallpaper image is unavailable.")
            return
        menu = getattr(event.widget, "image_context_menu", None)
        if menu is None:
            menu = event.widget.image_context_menu = tk.Menu(event.widget, tearoff=False)
        else:
            menu.delete(0, "end")
        menu.add_command(label="Open image", command=lambda: self.open_image(record))
        menu.add_command(label="Open folder", command=lambda: self.open_wallpapers(record))
        if platform.system() == "Windows":
            menu.add_command(label="Copy image", command=lambda: self.copy_image(record))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def copy_image(self, record):
        try:
            copy_wallpaper_image(gallery_image(self.root, record), self.window.winfo_id())
        except (OSError, ValueError, DesktopError) as exc:
            self.alert(str(exc) if isinstance(exc, DesktopError) else "Could not copy the wallpaper image.")

    def open_image(self, record=None):
        record = record or self.selected
        if not record:
            return
        try:
            open_folder(gallery_image(self.root, record))
        except (OSError, ValueError):
            self.alert("Wallpaper image is unavailable.")

    def resize_preview(self, _=None):
        w, h = self.preview.winfo_width(), self.preview.winfo_height()
        if w <= 1 or h <= 1:
            return
        key = (self.loaded_path, w, h)
        if key == self.preview_key:
            return
        self.preview_key = key
        self.preview.delete("all")
        self.photo = None
        if not self.loaded_path:
            self.preview.create_text(w // 2, h // 2, text="No wallpaper generated yet.", fill=self.palette["muted"])
            return
        try:
            # Cover is a display-only center crop; the gallery preview
            # continues to use the original uncropped wallpaper.
            with Image.open(self.loaded_path) as image:
                image.draft("RGB", (w, h))
                with ImageOps.fit(image.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS) as fitted:
                    self.photo = ImageTk.PhotoImage(fitted)
            self.preview.create_image(0, 0, image=self.photo, anchor="nw")
        except (OSError, ValueError):
            self.preview.create_text(w // 2, h // 2, text="Wallpaper preview unavailable.", fill=self.palette["muted"])

    def navigate(self, name):
        if self.installing_update:
            return
        if name == "updates":
            self.updates_page()
            return
        if name == "gallery":
            self.gallery()
            return
        if name == "photos":
            self.photos_page()
            return
        if name == "settings":
            self.settings_window()
            return
        self.show_page(name)

    def show_page(self, name):
        self.current_page = name
        for key, page in self.pages.items():
            if key == name:
                page.grid(row=0, column=0, sticky="nsew")
            else:
                page.grid_remove()
        self.pages[name].tkraise()
        for key, button in self.nav_buttons.items():
            button.configure(style="ActiveNav.TButton" if key == name else "Nav.TButton")

    def load_thumbnail(self, path, size, show, centering=(0.5, 0.5)):
        """Call show(photo) now when cached, otherwise as soon as the background thread has it."""
        try:
            key = (path, path.stat().st_mtime_ns, size)
        except OSError:
            return
        if key in self.thumbnails:
            show(self.thumbnails[key])
            return
        if key in self.thumbnail_waiting:
            self.thumbnail_waiting[key].append(show)
            return
        # Widgets stay on this thread: the background one only ever sees paths and pixels.
        self.thumbnail_waiting[key] = [show]
        self.thumbnail_jobs.put((key, centering))
        if self.thumbnail_thread is None:
            jobs, results = self.thumbnail_jobs, self.thumbnail_results
            def work():
                while True:
                    key, centering = jobs.get()
                    try:
                        image = thumbnail(key[0], key[2], centering)
                    except Exception:
                        image = None  # a damaged picture keeps its empty frame
                    results.put((key, image))
            self.thumbnail_thread = threading.Thread(target=work, daemon=True)
            self.thumbnail_thread.start()
        if self.thumbnail_after is None:
            self.thumbnail_after = self.window.after(15, self.show_thumbnails)

    def show_thumbnails(self):
        self.thumbnail_after = None
        for _ in range(8):  # small batches keep clicks and scrolling responsive
            try:
                key, image = self.thumbnail_results.get_nowait()
            except queue.Empty:
                break
            waiting = self.thumbnail_waiting.pop(key)
            if image is None:
                continue
            self.thumbnails[key] = ImageTk.PhotoImage(image)
            for show in waiting:
                try:
                    show(self.thumbnails[key])
                except tk.TclError:
                    pass  # its page was rebuilt meanwhile
        if self.thumbnail_waiting:
            self.thumbnail_after = self.window.after(15, self.show_thumbnails)

    def gallery(self):
        if "gallery" in self.pages:
            panel = self.pages["gallery"]
            # Ratings do not change the image list. Update the existing widgets in place.
            old_keys = [(r["id"], r["imageFile"]) for r in self.gallery_snapshot]
            new_keys = [(r["id"], r["imageFile"]) for r in self.records]
            if old_keys == new_keys:
                if self.gallery_snapshot != self.records or panel.feedback_busy != (self.process is not None):
                    panel.sync_records(self.records)
                    self.gallery_snapshot = list(self.records)
                if self.current_page != "gallery":
                    self.show_page("gallery")
                return
        if "gallery" in self.pages:
            self.pages["gallery"].destroy()
        self.gallery_snapshot = list(self.records)
        panel = ttk.Frame(self.content)
        self.pages["gallery"] = panel
        panel.grid(row=0, column=0, sticky="nsew")
        heading = ttk.Frame(panel)
        heading.pack(fill="x", pady=(0, 10))
        ttk.Label(heading, text="Your wallpapers", style="Title.TLabel").pack(side="left")
        ttk.Label(heading, text=f"{len(self.records)} images", style="Muted.TLabel").pack(side="left", padx=10, pady=(6, 0))
        ttk.Button(heading, text="Open folder", command=lambda: self.open_wallpapers(selected())).pack(side="right")
        split = ttk.Panedwindow(panel, orient="horizontal")
        split.pack(fill="both", expand=True)
        left = ttk.Frame(split, padding=(0,0,10,0))
        right = ttk.Frame(split, padding=(10,0,0,0))
        split.add(left, weight=1)
        split.add(right, weight=3)
        records = list(self.records)
        # One card per wallpaper: thumbnail, short title, date. Only the list scrolls.
        selected_index = tk.IntVar(value=0 if records else -1)
        list_canvas = tk.Canvas(left, bg=self.palette["bg"], highlightthickness=0, width=300, height=1)
        scroll = ttk.Scrollbar(left, orient="vertical", command=list_canvas.yview)
        list_canvas.configure(yscrollcommand=scroll.set)
        list_canvas.pack(side="left", fill="both", expand=True)
        items = ttk.Frame(list_canvas)
        embedded = list_canvas.create_window(0,0,window=items,anchor="nw")
        def list_layout(_=None):
            width = list_canvas.winfo_width()
            if width > 1:
                list_canvas.itemconfigure(embedded,width=width)
            list_canvas.configure(scrollregion=list_canvas.bbox("all"))
            if items.winfo_reqheight() > list_canvas.winfo_height():
                if not scroll.winfo_manager():
                    scroll.pack(side="right",fill="y",before=list_canvas)
            elif scroll.winfo_manager():
                scroll.pack_forget()
        list_canvas.bind("<Configure>",list_layout)
        items.bind("<Configure>",list_layout)
        list_canvas.bind("<MouseWheel>", lambda e: list_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
        empty = panel.empty = tk.PhotoImage(master=panel, width=96, height=54)
        cards = []
        def card_text(record):
            concept = record["concept"]
            title = concept[:34].rstrip() + ("…" if len(concept) > 34 else "")
            marks = "★" if record["favorite"] else ""
            if record["rating"] and not self.small_emoji:
                marks += " " + rating_symbol(record["rating"], True)
            date = caption_meta(record).split("   ·   ")[0].split(",")[0]
            return f"{title}\n{date}  {marks}".rstrip()
        badges = panel.badges = []
        def show_badge(i):
            # A picture, not text: the first emoji in Tk text costs a quarter of a second of font search.
            image = self.small_emoji.get(records[i]["rating"])
            if image:
                badges[i].configure(image=image[1])
                badges[i].place(relx=1, rely=1, x=-8, y=-8, anchor="se")
            else:
                badges[i].place_forget()
        for i, record in enumerate(records):
            card = tk.Button(items, text=card_text(record),
                             compound="left", anchor="w", justify="left", wraplength=150,
                             relief="flat", borderwidth=0, padx=8, pady=6,
                             bg="#ffffff", fg=self.palette["ink"], activebackground=self.palette["soft"], highlightthickness=1, highlightbackground=self.palette["line"],
                             command=lambda i=i: select(i), image=empty)
            card.pack(fill="x", pady=(0, 5))
            card.bind("<MouseWheel>", lambda e: list_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            card.bind("<Double-Button-1>", lambda _, i=i: self.open_image(records[i]))
            cards.append(card)
            badge = tk.Label(card, bg="#ffffff", borderwidth=0)
            badge.bind("<Button-1>", lambda _, i=i: select(i))
            badge.bind("<Double-Button-1>", lambda _, i=i: self.open_image(records[i]))
            badges.append(badge)
            show_badge(i)
            try:
                path = gallery_image(self.root, record)
            except (OSError, ValueError):
                continue
            self.load_thumbnail(path, (96, 54), lambda photo, card=card: card.configure(image=photo))
        preview = tk.Canvas(right, bg=self.palette["bg"], highlightthickness=0, width=1, height=1)
        preview.pack(fill="both", expand=True)
        caption = ttk.Label(right, wraplength=600, justify="left")
        caption.pack(fill="x", pady=(10, 2))
        caption.bind("<Configure>", lambda e: caption.configure(wraplength=max(1, e.width)))
        meta = ttk.Label(right, style="Muted.TLabel")
        meta.pack(fill="x")
        # One action row: what you do with the image on the left, how you rate it on the right.
        bar = ttk.Frame(right)
        bar.pack(fill="x", pady=(10, 0))
        def selected():
            index = selected_index.get()
            return records[index] if 0 <= index < len(records) else None
        def select(index):
            selected_index.set(index)
            record = selected()
            self.gallery_selected_id = record["id"] if record else None
            for i, card in enumerate(cards):
                fill = self.palette["soft"] if i == index else "#ffffff"
                card.configure(bg=fill)
                badges[i].configure(bg=fill)
            change()
        def draw(_=None):
            w,h = preview.winfo_width(),preview.winfo_height()
            if min(w,h) <= 1:
                return
            record = selected()
            key = (record["id"] if record else None, w, h)
            if key == getattr(preview, "drawn", None):
                return
            preview.drawn = key
            preview.delete("all")
            try:
                if not record:
                    raise ValueError()
                with Image.open(gallery_image(self.root, record)) as image:
                    image.draft("RGB", (w, h))
                    # Whole image, centred; the canvas matches the page so there are no bars.
                    fitted = ImageOps.contain(image.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)
                    preview.photo = ImageTk.PhotoImage(fitted)
                preview.create_image(w//2, h//2, image=preview.photo)
            except (OSError, ValueError):
                preview.create_text(w//2,h//2,text="No wallpaper selected",fill=self.palette["muted"])
        def change(*, redraw=True):
            record = selected()
            if redraw:
                draw()
            panel.feedback_busy = self.process is not None
            if record:
                caption.configure(text=record["concept"])
                # Rating state is already conveyed by the buttons, not a second variable-length label.
                meta.configure(text="   ·   ".join(caption_meta(record).split("   ·   ")[:2]))
            copy_button.configure(state="normal" if record and image_prompt(record) else "disabled")
            for key, button in rate_buttons.items():
                active = bool(record and ((key == "favorite" and record["favorite"]) or record.get("rating") == key))
                button.configure(**self.rating_look(key, active),
                                 state="normal" if record and not panel.feedback_busy else "disabled")
        def sync_records(updated):
            changed = [i for i, record in enumerate(updated) if records[i] != record]
            records[:] = updated
            for i in changed:
                cards[i].configure(text=card_text(records[i]))
                show_badge(i)
            change(redraw=False)
        panel.sync_records = sync_records
        def export():
            record = selected()
            if not record:
                return
            try:
                path = gallery_image(self.root, record)
                dest = filedialog.asksaveasfilename(parent=self.window, initialfile=path.name, defaultextension=path.suffix)
                if dest:
                    target = Path(dest).resolve()
                    if target.is_relative_to(self.root.resolve()):
                        raise ValueError("Choose a destination outside managed data.")
                    shutil.copyfile(path, target)
            except (OSError, ValueError):
                self.alert("Could not save the image copy.")
        def copy_prompt():
            record = selected()
            if record and image_prompt(record):
                self.window.clipboard_clear()
                self.window.clipboard_append(image_prompt(record))
        def rate(rating):
            record = selected()
            if record:
                self.feedback(rating, record)
        viewer_button = ttk.Button(bar, text="Open in viewer",
                                   command=lambda: self.open_image(selected()) if selected() else None,
                                   state="normal" if records else "disabled")
        viewer_button.pack(side="left")
        copy_button = ttk.Button(bar, text="Copy prompt", command=copy_prompt)
        copy_button.pack(side="left", padx=6)
        ttk.Button(bar, text="Save copy", command=export).pack(side="left")
        rate_buttons = {}
        for key in ("favorite", "dislike", "like"):
            button = ttk.Button(bar, **self.rating_look(key, False), command=lambda k=key: rate(k))
            button.pack(side="right", padx=(6, 0))
            rate_buttons[key] = button
        preview.bind("<Configure>", draw)
        preview.bind("<Button-3>", lambda e: self.image_menu(e, selected()))
        preview.bind("<Double-Button-1>", lambda _: self.open_image(selected()) if selected() else None)
        if records:
            select(next((i for i, r in enumerate(records) if r["id"] == self.gallery_selected_id), 0))
        else:
            caption.configure(text="No wallpapers yet.")
            change(redraw=False)
        self.show_page("gallery")

    def photos_page(self):
        """The person for the wallpapers: one button to add photos, one permission for all of them."""
        if "photos" not in self.pages:
            panel = ttk.Frame(self.content)
            self.pages["photos"] = panel
            heading = ttk.Frame(panel)
            heading.pack(fill="x")
            ttk.Label(heading, text="Your photos", style="Title.TLabel").pack(side="left")
            ttk.Button(heading, text="Open photos folder", command=self.open_references).pack(side="right")
            intro = ttk.Label(panel, style="Muted.TLabel", text="ParallelLife turns the person in these photos into the hero of your "
                              "wallpapers. Choose several at once: clear photos where the face is easy to see.")
            intro.pack(fill="x", pady=(4, 12))
            row = ttk.Frame(panel)
            row.pack(fill="x")
            add = ttk.Button(row, text="Add photos…", command=self.add_photos)
            add.pack(side="left", padx=(0, 8))
            allow = ttk.Button(row, command=self.change_consent)
            create = ttk.Button(row, text="Create wallpaper", style="Primary.TButton", command=self.create_first)
            state = ttk.Label(panel, style="Section.TLabel")
            state.pack(anchor="w", pady=(14, 2))
            detail = ttk.Label(panel, style="Muted.TLabel")
            detail.pack(fill="x", pady=(0, 12))
            for label in (intro, detail):
                label.bind("<Configure>", lambda e: e.widget.configure(wraplength=max(1, e.width)))
            area = ttk.Frame(panel)
            area.pack(fill="both", expand=True)
            canvas = tk.Canvas(area, bg=self.palette["bg"], highlightthickness=0, width=1, height=1)
            scroll = ttk.Scrollbar(area, orient="vertical", command=canvas.yview)
            canvas.configure(yscrollcommand=scroll.set)
            canvas.pack(side="left", fill="both", expand=True)
            def layout(_=None):
                columns = max(1, canvas.winfo_width() // 142)
                for i, tag in enumerate(panel.tiles):
                    x, y, *_ = canvas.coords(tag)
                    canvas.move(tag, i % columns * 140 + 1 - x, i // columns * 172 + 1 - y)
                height = (len(panel.tiles) + columns - 1) // columns * 172
                canvas.configure(scrollregion=(0, 0, columns * 140, height))
                if height > canvas.winfo_height() > 1:
                    if not scroll.winfo_manager():
                        scroll.pack(side="right", fill="y", before=canvas)
                else:
                    scroll.pack_forget()
                    canvas.yview_moveto(0)
            canvas.bind("<Configure>", layout)
            def wheel(event):
                if scroll.winfo_manager():
                    canvas.yview_scroll(-1 if event.delta > 0 else 1, "units")
            canvas.bind("<MouseWheel>", wheel)
            def hover(event):
                # The cross belongs to the photo under the pointer; the others stay clean.
                x, y = canvas.canvasx(event.x), canvas.canvasy(event.y)
                under = {tag for item in canvas.find_overlapping(x, y, x, y) for tag in canvas.gettags(item)}
                for tag in panel.tiles:
                    canvas.itemconfigure(tag + "x", state="normal" if tag in under else "hidden")
            canvas.bind("<Motion>", hover)
            canvas.bind("<Leave>", hover)
            panel.marks = remove_marks()
            panel.shown, panel.tiles, panel.layout = None, [], layout
            panel.parts = canvas, state, detail, add, allow, create
        self.sync_photos()
        self.show_page("photos")

    def sync_photos(self):
        panel = self.pages.get("photos")
        if panel is None:
            return
        canvas, state, detail, add, allow, create = panel.parts
        try:
            paths = references(self.root)
            allowed = 1 <= len(paths) <= MAX_PHOTOS and consent_matches(self.settings, paths)
        except (OSError, ValueError):
            paths, allowed = [], False
        if panel.shown != paths:
            panel.shown = paths
            # Everything is drawn on one canvas: a frame, the picture and its remove mark share a tag.
            canvas.delete("all")
            panel.tiles = [f"photo{i}" for i in range(len(paths))]
            for tag, path in zip(panel.tiles, paths):
                canvas.create_rectangle(1, 1, 129, 161, fill="#ffffff", outline=self.palette["line"], tags=tag)
                picture = canvas.create_image(1, 1, anchor="nw", tags=(tag, "picture"))
                canvas.create_image(123, 7, anchor="ne", image=panel.marks[0], activeimage=panel.marks[1],
                                    state="hidden", tags=(tag, tag + "x"))
                canvas.tag_bind(tag, "<Double-Button-1>", lambda _, path=path: open_folder(path))
                canvas.tag_bind(tag + "x", "<Button-1>", lambda _, path=path: self.window.after_idle(self.remove_photo, path))
                canvas.tag_bind(tag + "x", "<Enter>", lambda _: canvas.configure(cursor="hand2"))
                canvas.tag_bind(tag + "x", "<Leave>", lambda _: canvas.configure(cursor=""))
                self.load_thumbnail(path, (128, 160), lambda photo, picture=picture: canvas.itemconfigure(picture, image=photo),
                                    (0.5, 0.35))
            panel.layout()
        for button in (allow, create):
            button.pack_forget()
        add.configure(style="TButton" if paths else "Primary.TButton")
        if not paths:
            state.configure(text="No photos yet")
            detail.configure(text="Photos stay on this computer until you allow Codex to use them.")
            return
        count = "1 photo" if len(paths) == 1 else f"{len(paths)} photos"
        if len(paths) > MAX_PHOTOS:
            state.configure(text=f"{count}: too many")
            detail.configure(text=f"ParallelLife can use up to {MAX_PHOTOS}. Remove the extra ones.")
            return
        if allowed:
            state.configure(text=f"✓ {count}, ready to use")
            detail.configure(text=(f"Each new wallpaper uses {PHOTOS_PER_IMAGE} of them, picked at random. "
                                   if len(paths) > PHOTOS_PER_IMAGE else "") + "Adding photos asks for permission again.")
            create.pack(side="left", padx=(0, 8))
            allow.configure(text="Stop using photos", style="TButton")
        else:
            state.configure(text=f"{count}. One step left: allow them")
            detail.configure(text="To draw you, the Codex on this computer sends your photos to its online image service. "
                                  "Nothing is sent without your permission.")
            allow.configure(text="Allow these photos", style="Primary.TButton")
        allow.pack(side="left")

    def add_photos(self):
        selected = filedialog.askopenfilenames(parent=self.window, title="Add photos",
                                               filetypes=[("Photos", "*.jpg *.jpeg *.png")])
        if not selected:
            return
        self.window.configure(cursor="watch")
        self.window.update_idletasks()
        try:
            if import_references(self.root, [Path(path) for path in selected]):
                self.save_settings({**self.settings, "referenceConsent": False, "consentFingerprint": ""})
        except (OSError, ValueError) as exc:
            self.alert(str(exc) if isinstance(exc, ValueError) else "Could not add the selected photos.")
        finally:
            self.window.configure(cursor="")
        self.sync_photos()

    def remove_photo(self, path):
        if not messagebox.askyesno("Remove photo", "Remove this photo from ParallelLife?\n\nIts copy in the ParallelLife folder is "
                                   "deleted. The file you added it from is not touched.", parent=self.window, default="no"):
            return
        try:
            self.save_settings(remove_reference(self.root, self.settings, path))
        except (OSError, ValueError):
            self.alert("Could not remove this photo.")
        self.sync_photos()

    def change_consent(self):
        """The button states exactly what is allowed, right beside the photos it applies to."""
        try:
            paths = references(self.root)
            if paths != self.pages["photos"].shown:
                raise ValueError("Photos changed.")
            if consent_matches(self.settings, paths):
                self.save_settings({**self.settings, "referenceConsent": False, "consentFingerprint": ""})
            else:
                self.save_settings({**self.settings, "referenceConsent": True, "consentFingerprint": fingerprint(paths)})
        except (OSError, ValueError):
            self.alert("The photos changed or could not be read. Check them and try again.")
        self.sync_photos()

    def create_first(self):
        self.navigate("home")
        if self.process is None:
            self.start_generation()

    def open_references(self):
        try:
            folder = self.root / "references"
            directory(folder)
            open_folder(folder)
        except (OSError, ValueError):
            self.alert("The photos folder is unavailable.")

    def save_settings(self, values):
        directory(self.root)
        atomic_json(self.root / "settings.json", values)
        self.settings = values

    def settings_window(self):
        if "settings" in self.pages:
            self.show_page("settings")
            return
        panel = ttk.Frame(self.content)
        self.settings_panel = panel
        self.pages["settings"] = panel
        panel.grid(row=0, column=0, sticky="nsew")
        heading = ttk.Frame(panel)
        heading.pack(fill="x", pady=(0,8))
        ttk.Label(heading, text="Settings", style="Title.TLabel").pack(side="left")
        ttk.Button(heading, text="Application updates", command=lambda: self.navigate("updates")).pack(side="right")
        form = ttk.LabelFrame(panel, text="Codex connection", padding=(12, 8))
        form.pack(fill="x", pady=(0,8))
        codex_form = form
        ttk.Label(form, textvariable=self.auth_text, wraplength=600).pack(anchor="w")
        # One grid row: the entry stretches to the buttons' height so their edges line up.
        row = ttk.Frame(form)
        row.pack(fill="x", pady=(8, 0))
        row.columnconfigure(1, weight=1)
        ttk.Label(row, text="Program").grid(row=0, column=0, sticky="w", padx=(0, 10))
        ttk.Entry(row, textvariable=self.codex).grid(row=0, column=1, sticky="nsew")
        def choose():
            path = filedialog.askopenfilename(parent=self.window, title="Select installed Codex executable")
            if path:
                self.codex.set(path)
        ttk.Button(row, text="Choose…", command=choose).grid(row=0, column=2, sticky="ns", padx=(8, 0))
        ttk.Button(row, text="Auto", command=lambda: self.codex.set("")).grid(row=0, column=3, sticky="ns", padx=(8, 0))
        probe_actions = ttk.Frame(form)
        probe_actions.pack(fill="x", pady=(8, 0))
        ttk.Button(probe_actions, text="Check connection", command=self.auto_probe).pack(side="left")
        ttk.Button(probe_actions, text="Test image generation", command=self.smoke).pack(side="left", padx=8)
        ttk.Button(probe_actions, text="Copy diagnostic", command=self.copy_diagnostic).pack(side="left")
        self.install_button = ttk.Button(form, text="Install Codex",
                                         command=lambda: webbrowser.open("https://developers.openai.com/codex/cli"))
        self.show_install()
        ttk.Label(probe_actions, textvariable=self.test_text, wraplength=360, style="Muted.TLabel").pack(side="left", padx=10)
        form = ttk.LabelFrame(panel, text="Automatic wallpaper changes", padding=(12, 8))
        form.pack(fill="x", pady=(0,8), before=codex_form)
        intervals = {"Every 6 hours": 6, "Every 12 hours": 12, "Every day": 24, "Every week": 168}
        aheads = {"None": 0, "1 wallpaper": 1, "2 wallpapers": 2, "3 wallpapers": 3}
        automatic = tk.BooleanVar(value=self.settings["autoEnabled"])
        interval = tk.StringVar(value=next((k for k, v in intervals.items() if v == self.settings["intervalHours"]), "Every day"))
        sign_in = "When I sign in"
        daily = tk.StringVar(value=sign_in if self.settings["dailyTime"] == SIGN_IN else self.settings["dailyTime"])
        ahead = tk.StringVar(value=next((k for k, v in aheads.items() if v == self.settings["prefetchCount"]), "None"))
        state = "normal"
        pick = "readonly"
        ttk.Checkbutton(form, text="Change the wallpaper automatically", variable=automatic, state=state).pack(anchor="w")
        ttk.Label(form, textvariable=self.scheduler_text, style="Muted.TLabel", wraplength=620).pack(anchor="w")
        # One row of labelled fields; the columns share the width instead of leaving it empty.
        grid = ttk.Frame(form)
        grid.pack(fill="x", pady=(10, 0))
        fields = (("How often", ttk.Combobox(grid, textvariable=interval, values=tuple(intervals), state=pick)),
                  ("First change at (HH:MM)", ttk.Combobox(grid, textvariable=daily, values=(sign_in, "07:00", "08:00", "09:00"),
                                                           state=state)),
                  ("Prepare in advance", ttk.Combobox(grid, textvariable=ahead, values=tuple(aheads), state=pick)))
        for column, (label, control) in enumerate(fields):
            grid.columnconfigure(column, weight=1, uniform="field")
            ttk.Label(grid, text=label, style="Muted.TLabel").grid(row=0, column=column, sticky="w", padx=(0, 12))
            control.grid(row=1, column=column, sticky="nsew", padx=(0, 12), pady=(3, 0))
        def save():
            try:
                values = {**self.settings, "codexPath":self.codex.get(), "autoEnabled":automatic.get(),
                          "intervalHours":intervals[interval.get()], "dailyTime":SIGN_IN if daily.get() == sign_in else daily.get(),
                          "prefetchCount":aheads[ahead.get()]}
                plan = current_plan(self.root, values, self.checkout)
                old = dict(self.settings)
                with self.scheduler_lock:
                    self.save_settings(values)
                    try:
                        configure(plan, values["autoEnabled"])
                    except Exception:
                        self.save_settings(old)
                        raise
                self.check_schedule()
                self.show_page("home")
            except Exception:
                self.alert("Could not save the schedule. The previous settings were kept.")
        ttk.Button(grid, text="Save", command=save, state=state, style="Primary.TButton").grid(row=1, column=3, sticky="nsew", pady=(3, 0))
        self.show_page("settings")

    def check_schedule(self):
        if os.name != "nt":
            self.scheduler_text.set("Automatic changes enabled." if self.settings["autoEnabled"] else "Automatic changes are off.")
            return
        if self.scheduler_busy:
            self.scheduler_pending = True
            return
        self.scheduler_busy = True
        def work():
            try:
                with self.scheduler_lock:
                    settings = read_settings(self.root)
                    # Scheduling and consent are separate: the worker validates
                    # the exact staged references before each online generation.
                    repair = settings["autoEnabled"]
                    executable = current_plan(self.root, settings, self.checkout).executable
                    report = windows_schedule(self.checkout, self.root, "Reconcile" if repair else "Inspect",
                                              executable=executable)
                summary = schedule_summary(report)
            except (OSError, ValueError, ScheduleError):
                summary = "Scheduled task could not be checked. Review settings."
            self.scheduler_queue.put(summary)
        threading.Thread(target=work, daemon=True).start()

    def show_install(self, *_):
        """Codex on this computer is the only requirement; offer to install it only when it is absent."""
        button = self.install_button
        if button is None or not button.winfo_exists():
            return
        if (self.auth_report or {}).get("code") in ("not_found", "unsupported"):
            button.pack(anchor="w", pady=(8, 0))
        else:
            button.pack_forget()

    def updates_page(self):
        if "updates" not in self.pages:
            panel = ttk.Frame(self.content)
            self.pages["updates"] = panel
            ttk.Label(panel, text="Application updates", style="Title.TLabel").pack(anchor="w", pady=(0,12))
            form = ttk.LabelFrame(panel, text="GitHub · Bl0ck154/ParallelLife", padding=16)
            form.pack(fill="x")
            ttk.Label(form, textvariable=self.update_text, wraplength=600).pack(anchor="w", pady=(0,12))
            row = ttk.Frame(form)
            row.pack(fill="x")
            check_button = ttk.Button(row, text="Check now", command=self.check_updates)
            check_button.pack(side="left")
            install_button = ttk.Button(row, text="Update and restart", style="Primary.TButton", command=self.install_update)
            install_button.pack(side="left", padx=8)
            auto = ttk.Checkbutton(form, text="Automatically install available updates when idle",
                                   variable=self.auto_update, command=self.change_auto_update)
            auto.pack(anchor="w", pady=(14,6))
            ttk.Label(form, text="Checks at startup, hourly while open, and after scheduled wallpaper runs. "
                      "Your photos, wallpapers and settings are never touched.",
                      wraplength=620, style="Muted.TLabel").pack(anchor="w")
            report = self.root / "update-status.json"
            if report.is_file():
                try:
                    plain(report)
                    last = json.loads(report.read_text(encoding="utf-8"))
                    ttk.Label(form, text="Last scheduled check: " + str(last["message"])[:300],
                              wraplength=620, style="Muted.TLabel").pack(anchor="w", pady=(8, 0))
                except (OSError, ValueError, KeyError, TypeError):
                    pass
            self.update_buttons = [check_button, install_button, auto]
            ttk.Button(panel, text="Back to settings", command=lambda: self.navigate("settings")).pack(anchor="w",pady=12)
        self.show_page("updates")
        self.update_controls()

    def update_controls(self):
        if self.update_buttons:
            check, install, auto = self.update_buttons
            check.configure(state="disabled" if self.update_busy else "normal")
            install.configure(state="normal" if not self.update_busy and self.update_result
                              and self.update_result.state == "available" else "disabled")
            auto.configure(state="disabled" if self.update_busy else "normal")

    def periodic_updates(self):
        self.check_updates()
        self.check_schedule()
        self.periodic_update_after = self.window.after(3600000, self.periodic_updates)

    def note_interaction(self, _event):
        self.last_interaction = time.monotonic()

    def check_updates(self):
        if self.update_busy:
            return
        self.update_busy = True
        self.update_text.set("Checking GitHub for updates…")
        self.update_summary.set("Checking GitHub for updates…")
        self.update_controls()
        def work():
            try:
                result = updater.check(self.checkout)
            except Exception:
                result = updater.Update("unavailable", "Could not check for updates.")
            self.update_queue.put(("check", result))
        threading.Thread(target=work, daemon=True).start()

    def change_auto_update(self):
        try:
            updater.set_auto(self.checkout, self.auto_update.get())
        except updater.UpdateError as exc:
            self.auto_update.set(not self.auto_update.get())
            self.alert(str(exc))
            return
        if self.auto_update.get():
            self.check_updates()

    def update_idle(self):
        # Cross-process generation locks are acquired inside install().
        return self.process is None and not self.checking and not self.scheduler_busy

    def install_update(self):
        if self.update_busy or not self.update_result or self.update_result.state != "available":
            return
        if not self.update_idle():
            self.update_text.set("Update ready. Finish active work before installing.")
            return
        self.updates_page()
        self.update_busy = self.installing_update = True
        self.update_text.set("Installing verified update…")
        self.update_summary.set("Installing update…")
        self.update_controls()
        expected = self.update_result
        def work():
            try:
                result = updater.install(self.checkout, expected, data_root=self.root)
            except Exception:
                result = updater.Update("unavailable", "Could not safely install the update.")
            self.update_queue.put(("install", result))
        threading.Thread(target=work, daemon=True).start()

    def poll_updates(self):
        try:
            action, result = self.update_queue.get_nowait()
        except queue.Empty:
            return False
        self.update_busy = False
        self.installing_update = False
        self.update_result = result
        self.update_text.set(result.message)
        self.update_summary.set({"available": "Update available" if result.same_version
                                 else f"Update {result.version} available",
                                 "current": f"Version {result.version} is up to date",
                                 "installed": "Update installed",
                                 "unavailable": "Update check or installation unavailable"}.get(result.state, result.state))
        # One short action next to the version, available on every page.
        if result.state == "available":
            self.update_link.configure(text="↑ Update")
            if not self.update_link.winfo_manager():
                if self.status.winfo_manager():
                    self.update_link.pack(side="left", before=self.status, padx=(0, 2))
                else:
                    self.update_link.pack(side="left", padx=(0, 2))
        elif self.update_link.winfo_manager():
            self.update_link.pack_forget()
        if action == "check" and result.automatic is not None:
            self.auto_update.set(result.automatic)
        self.update_controls()
        if result.state == "installed":
            # Exit the window before launching the new version, releasing the
            # checkout guard so the new process can acquire it.
            self.restart_requested = True
            self.destroy()
            return True
        return False

    def copy_diagnostic(self):
        report = getattr(self, "last_diagnostic", None)
        if report is None:
            self.alert("Run a Codex check first.")
            return
        self.window.clipboard_clear()
        self.window.clipboard_append(json.dumps(report, indent=2, ensure_ascii=False))

    def smoke(self):
        if self.installing_update:
            return
        if self.checking:
            return
        if messagebox.askyesno("Test image generation",
                "Run one online image test with an abstract synthetic reference? It may use Codex quota. "
                "No personal photos or wallpaper settings are touched. This does not enable automatic generation.",
                parent=self.window, default="no"):
            self.probe(synthetic=True)

    def runtime_changed(self, *_):
        self.auth_report = None
        self.last_diagnostic = None
        self.auth_text.set("Codex: checking…")
        self.test_text.set("")
        if self.probe_after is not None:
            self.window.after_cancel(self.probe_after)
        self.probe_after = self.window.after(450, self.auto_probe)

    def auto_probe(self):
        if self.installing_update:
            return
        if self.probe_after is not None:
            self.window.after_cancel(self.probe_after)
            self.probe_after = None
        if self.checking:
            self.recheck_pending = True
            return
        self.probe()

    def probe(self, synthetic=False):
        if self.checking:
            return
        self.checking = True
        self.synthetic_check = synthetic
        if synthetic:
            self.test_text.set("Testing synthetic image delivery…")
        else:
            self.auth_text.set("Codex: checking…")
        explicit = self.codex.get()
        def work():
            try:
                result = synthetic_image(explicit, confirmed=True) if synthetic else diagnose(explicit)
            except Exception:
                result = {"ok": False, "code": "diagnostic_failed"}
            self.probe_queue.put((explicit, synthetic, result))
        threading.Thread(target=work, daemon=True).start()

    def start_worker(self, mode, *args):
        if self.installing_update or self.process is not None:
            return
        cmd = [sys.executable, "-m", "parallellife", "worker", "--mode", mode,
               "--data-root", str(self.root), *args]
        self.process = subprocess.Popen(cmd, cwd=self.checkout, stdin=subprocess.DEVNULL,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                        start_new_session=os.name != "nt",
                                        **hidden_process_options())
        self.refresh()

    def start_generation(self):
        try:
            self.settings = read_settings(self.root)
            if not consent_matches(self.settings, references(self.root)):
                raise ValueError("Consent required.")
            self.job_id = str(uuid4())
            self.start_worker("manual", "--job-id", self.job_id)
        except (OSError, ValueError):
            self.job_id = None
            self.navigate("photos")

    def feedback(self, rating, record=None):
        record = record or self.selected
        if not record or self.installing_update or self.process is not None:
            return
        try:
            save_feedback(self.root, record["id"], rating, toggle=True)
        except Busy:
            self.alert("A wallpaper is being prepared. Try rating it again when generation finishes.")
        except (OSError, ValueError, KeyError, TypeError):
            self.alert("Could not save your rating.")
        self.refresh()

    def cancel(self):
        if self.job_id and self.process and self.process.poll() is None:
            self.cancel_pending = True
            self.refresh()

    def poll(self):
        try:
            self.scheduler_text.set(self.scheduler_queue.get_nowait())
            self.scheduler_busy = False
            if self.scheduler_pending:
                self.scheduler_pending = False
                self.check_schedule()
        except queue.Empty:
            pass
        if self.poll_updates():
            return
        try:
            explicit, synthetic, result = self.probe_queue.get_nowait()
            self.checking = False
            self.synthetic_check = False
            if explicit == self.codex.get():
                self.last_diagnostic = result
                if synthetic:
                    self.test_text.set(diagnostic_summary(result, True))
                else:
                    self.auth_report = result
                    self.show_install()
                    self.auth_text.set("Codex: " + diagnostic_summary(result))
            if self.recheck_pending:
                self.recheck_pending = False
                self.auto_probe()
        except queue.Empty:
            pass
        except tk.TclError:
            pass
        if self.process is not None:
            if self.process.poll() is not None:
                self.process = self.job_id = None
                self.cancel_pending = False
            elif self.cancel_pending and self.job_id:
                try:
                    job = self.root / "jobs" / self.job_id
                    if job.is_dir():
                        plain(job)
                        marker = job / "cancel.request"
                        with marker.open("xb"):
                            pass
                        self.cancel_pending = False
                except FileExistsError:
                    self.cancel_pending = False
                except (OSError, ValueError):
                    pass
        self.refresh()
        if (self.update_result and self.update_result.state == "available" and
                self.update_result.automatic is True and self.auto_update.get() and not self.update_busy and self.update_idle()
                and self.current_page == "home" and time.monotonic() - self.last_interaction >= 10):
            self.install_update()
        self.poll_after = self.window.after(750, self.poll)


def window_icons(path: Path) -> list:
    """Every frame of the .ico, largest first, so Windows never upscales a small one."""
    try:
        with Image.open(path) as ico:
            sizes = sorted(ico.info.get("sizes", ()), reverse=True)
            frames = []
            for size in sizes:
                ico.size = size
                frames.append(ImageTk.PhotoImage(ico.convert("RGBA")))
            return frames
    except (OSError, ValueError, tk.TclError):
        return []


def launch(root: Path, checkout: Path, *, check_ui=False) -> int:
    try:
        with updater.ui_guard(checkout):
            restart_requested = _launch(root, checkout, check_ui=check_ui)
    except Busy:
        messagebox.showinfo("ParallelLife", "ParallelLife is already open or updating.")
        return 0
    if restart_requested:
        try:
            updater.restart(checkout, root)
        except (OSError, ValueError):
            messagebox.showwarning("ParallelLife", "Update installed. Reopen ParallelLife from its shortcut.")
    return 0


def _launch(root: Path, checkout: Path, *, check_ui=False) -> bool:
    if not root.is_absolute():
        raise ValueError("Data root must be absolute.")
    if os.name == "nt":
        import ctypes
        try:
            # Own taskbar identity (not pythonw's) and crisp rendering on scaled displays.
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Bl0ck154.ParallelLife")
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass
    window = tk.Tk()
    if check_ui:
        window.withdraw()
    window.icon_images = window_icons(checkout / "assets" / "ParallelLife.ico")
    if window.icon_images:
        window.iconphoto(True, *window.icon_images)
    app = App(window, root, checkout)
    if check_ui:
        window.deiconify()
        # A fresh installation opens on Settings; measure the preview on Home, where it lives.
        app.show_page("home")
        # Windows delivers initial mapping/configure events through the full
        # event queue, not necessarily through update_idletasks alone.
        window.update()
        window.update_idletasks()
        app.resize_preview()
        before = (app.preview.winfo_width(), app.preview.winfo_height())
        if app.selected:
            assert min(before) > 1, f"Preview viewport not laid out: {before}"
            assert app.photo is not None
            assert (app.photo.width(), app.photo.height()) == before, "Preview does not cover viewport"
        app.settings_window()
        window.update_idletasks()
        assert app.current_page == "settings"
        app.show_page("home")
        window.update_idletasks()
        assert (app.preview.winfo_width(), app.preview.winfo_height()) == before, "Settings resized preview"
        app.settings_window()
        window.update_idletasks()
        app.gallery()
        window.update_idletasks()
        assert app.current_page == "gallery"
        assert not any(isinstance(child, tk.Toplevel) for child in window.winfo_children()), "Unexpected secondary window"
        app.destroy()
        return False
    window.mainloop()
    return app.restart_requested
