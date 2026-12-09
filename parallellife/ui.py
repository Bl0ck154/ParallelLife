"""One Tkinter UI for all supported desktop platforms."""
from __future__ import annotations

import json
import os
from pathlib import Path
import platform
import queue
import re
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

from .activation import active
from .doctor import diagnose, synthetic_image
from .state import consent_matches, fingerprint, plain, read_settings
from .worker import atomic_json, directory, history_at
from .ui_model import import_references, references, gallery_image, diagnostic_summary, image_prompt, caption_meta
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


def open_folder(path: Path) -> None:
    """Open a managed folder or image with the system's default app."""
    plain(path)
    if not (path.is_dir() or (path.is_file() and path.suffix.lower() in (".jpg", ".png"))):
        raise ValueError("Folder is unavailable.")
    system = platform.system()
    if system == "Windows":
        os.startfile(str(path))
    else:
        subprocess.Popen(["open" if system == "Darwin" else "xdg-open", str(path)],
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


class App:
    def __init__(self, window: tk.Tk, root: Path, checkout: Path):
        self.window, self.root, self.checkout = window, root, checkout
        self.enabled = active()
        # On Windows, generation and feedback run through the proven PowerShell
        # worker (the same one the daily task uses, with its Codex retries).
        self.legacy_worker = checkout / "Generate.ps1"
        self.can_generate = self.enabled or (os.name == "nt" and self.legacy_worker.is_file())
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
        self.login_process = None
        self.auth_text = tk.StringVar(value="Codex: checking existing sign-in…")
        self.test_text = tk.StringVar(value="")
        self.last_diagnostic = None
        self.probe_after = None
        self.recheck_pending = False
        self.records = []
        self.gallery_snapshot = None
        self.selected = None
        self.photo = None
        self.loaded_path = None
        self.settings_panel = None
        self.preview_key = None
        self.settings = read_settings(root)
        self.codex = tk.StringVar(value=self.settings["codexPath"])
        version = (checkout / "VERSION").read_text().strip()
        window.title("ParallelLife v" + version + (" — Python preview" if not self.can_generate else ""))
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
        self.nav_buttons = {}
        for name, label in (("home", "Home"), ("gallery", "Gallery"), ("settings", "Settings")):
            button = ttk.Button(nav, text=label, style="Nav.TButton", command=lambda n=name: self.navigate(n))
            button.pack(side="left", padx=3)
            self.nav_buttons[name] = button
        ttk.Separator(window).pack(fill="x")
        self.content = ttk.Frame(window, padding=(18, 12))
        self.content.pack(fill="both", expand=True)
        self.content.columnconfigure(0, weight=1)
        self.content.rowconfigure(0, weight=1)
        self.pages = {}
        self.current_page = "home"
        body = ttk.Frame(self.content)
        self.pages["home"] = body
        body.grid(row=0, column=0, sticky="nsew")
        self.preview = tk.Canvas(body, bg=bg, highlightthickness=0, bd=0, width=1, height=1, cursor="hand2")
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", self.resize_preview)
        self.preview.bind("<Button-1>", lambda _: self.zoom())
        self.concept = ttk.Label(body, wraplength=620)
        self.concept.pack(fill="x", pady=(8, 4))
        self.concept.bind("<Configure>", lambda e: self.concept.configure(wraplength=max(1,e.width)))
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=4)
        self.generate_button = ttk.Button(actions, text="Next wallpaper", command=self.start_generation, style="Primary.TButton")
        self.generate_button.pack(side="left", padx=(0, 4))
        self.cancel_button = ttk.Button(actions, text="Cancel", command=self.cancel)
        ttk.Button(actions, text="Open folder", command=self.open_wallpapers).pack(side="left", padx=4)
        # Ratings toggle: pressing the active one again clears it.
        self.feedback_buttons = {}
        for rating in ("favorite", "dislike", "like"):
            button = ttk.Button(actions, **self.rating_look(rating, False),
                                command=lambda r=rating: self.feedback(r))
            button.pack(side="right", padx=(6, 0))
            self.feedback_buttons[rating] = button
        # One quiet line, shown only while something is happening or went wrong.
        footer = ttk.Frame(window, padding=(18, 0, 18, 0))
        footer.pack(fill="x", side="bottom", before=self.content)
        self.status = ttk.Label(footer, wraplength=760, style="Muted.TLabel")
        self.update_link = ttk.Button(footer, text="Update available", command=lambda: self.navigate("updates"))
        self.navigate("home")
        self.refresh()
        if self.can_generate and not self.records and not (self.root / "settings.json").exists():
            self.navigate("settings")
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
        for name in ("probe_after", "poll_after", "startup_update_after", "periodic_update_after", "scheduler_after"):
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
            self.status.configure(text=self.status_message())
        except (OSError, ValueError, KeyError, TypeError):
            self.status.configure(text="Local history or wallpaper could not be read.")
        # An empty status line takes no space at all.
        if self.status.cget("text"):
            if not self.status.winfo_manager():
                self.status.pack(side="left", anchor="w", pady=(0, 8))
        elif self.status.winfo_manager():
            self.status.pack_forget()
        busy = self.process is not None
        self.generate_button.configure(state="normal" if self.can_generate and not busy else "disabled")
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
                             state="normal" if self.can_generate and self.selected and not busy else "disabled")

    def rating_look(self, key, active):
        """Button options for a rating toggle: colour emoji when available, faded until chosen."""
        style = "IconActive.TButton" if active else "Icon.TButton"
        if key in self.emoji:
            return {"image": self.emoji[key][1 if active else 0], "text": "", "style": style}
        return {"text": rating_symbol(key, active), "style": style}

    def status_message(self) -> str:
        """Only what needs attention: work in progress, or a failure newer than the wallpaper."""
        if not self.can_generate:
            return "Preview mode: generation is not available on this system."
        path = self.root / "status.json"
        if not path.exists():
            return ""
        plain(path)
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        state, message = value.get("state"), str(value.get("message", ""))[:300]
        if state == "running" or self.process is not None:
            return message
        if state in ("failed", "cancelled"):
            from datetime import datetime
            latest = self.records[0]["createdUtc"] if self.records else None
            updated = value.get("updatedUtc")
            if not latest or not updated or datetime.fromisoformat(updated.replace("Z", "+00:00")) > datetime.fromisoformat(latest.replace("Z", "+00:00")):
                return message
        return ""

    def open_wallpapers(self):
        try:
            folder = self.root / "wallpapers"
            plain(folder)
            open_folder(folder)
        except (OSError, ValueError):
            self.alert("The wallpaper folder is unavailable.")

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
            # Cover is a display-only center crop; the gallery/full preview
            # continues to use the original uncropped wallpaper.
            with Image.open(self.loaded_path) as image:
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

    def zoom(self, record=None):
        if self.installing_update:
            return
        record = record or self.selected
        if not record:
            return
        try:
            path = gallery_image(self.root, record)
        except (OSError, ValueError):
            self.alert("Wallpaper preview unavailable.")
            return
        previous = self.current_page if self.current_page != "preview" else "home"
        if "preview" in self.pages:
            self.pages["preview"].destroy()
        panel = ttk.Frame(self.content)
        self.pages["preview"] = panel
        panel.grid(row=0, column=0, sticky="nsew")
        back = lambda *_: self.show_page(previous) if self.current_page == "preview" else None
        bar = ttk.Frame(panel)
        bar.pack(fill="x", pady=(0, 8))
        ttk.Button(bar, text="← Back", command=back).pack(side="left")
        ttk.Button(bar, text="Open in Windows viewer", command=lambda: self.open_image(record)).pack(side="right")
        ttk.Button(bar, text="Open folder", command=self.open_wallpapers).pack(side="right", padx=6)
        ttk.Label(bar, text="Click the image or press Esc to go back", style="Muted.TLabel").pack(side="left", padx=12)
        canvas = tk.Canvas(panel, bg=self.palette["bg"], highlightthickness=0, width=1, height=1, cursor="hand2")
        canvas.pack(fill="both", expand=True)
        canvas.bind("<Button-1>", back)
        self.window.bind("<Escape>", back)
        def resize(_=None):
            w, h = canvas.winfo_width(), canvas.winfo_height()
            if min(w, h) <= 1:
                return
            canvas.delete("all")
            try:
                with Image.open(path) as image:
                    scale = min(w/image.width, h/image.height)
                    fitted = image.resize((max(1,round(image.width*scale)), max(1,round(image.height*scale))),
                                          Image.Resampling.LANCZOS)
                    canvas.photo = ImageTk.PhotoImage(fitted)
                canvas.create_image(w//2, h//2, image=canvas.photo)
            except (OSError, ValueError):
                canvas.create_text(w//2, h//2, text="Preview unavailable", fill=self.palette["muted"])
        canvas.bind("<Configure>", resize)
        self.show_page("preview")

    def gallery(self):
        if "gallery" in self.pages and self.gallery_snapshot == self.records:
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
        ttk.Button(heading, text="Open folder", command=self.open_wallpapers).pack(side="right")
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
        panel.thumbnails = []
        cards = []
        for i, record in enumerate(records):
            thumb = None
            try:
                with Image.open(gallery_image(self.root, record)) as image:
                    thumb = ImageTk.PhotoImage(ImageOps.fit(image.convert("RGB"), (96, 54), method=Image.Resampling.LANCZOS))
                panel.thumbnails.append(thumb)
            except (OSError, ValueError):
                pass
            concept = record["concept"]
            title = concept[:34].rstrip() + ("…" if len(concept) > 34 else "")
            marks = ("★ " if record["favorite"] else "") + {"like": "♥ ", "dislike": "✗ "}.get(record["rating"], "")
            date = caption_meta(record).split("   ·   ")[0].split(",")[0]
            card = tk.Button(items, text=f"{title}\n{marks}{date}",
                             compound="left", anchor="w", justify="left", wraplength=150,
                             relief="flat", borderwidth=0, padx=8, pady=6,
                             bg="#ffffff", fg=self.palette["ink"], activebackground=self.palette["soft"], highlightthickness=1, highlightbackground=self.palette["line"],
                             command=lambda i=i: select(i), **({"image": thumb} if thumb else {}))
            card.pack(fill="x", pady=(0, 5))
            card.bind("<MouseWheel>", lambda e: list_canvas.yview_scroll(-1 if e.delta > 0 else 1, "units"))
            cards.append(card)
        preview = tk.Canvas(right, bg=self.palette["bg"], highlightthickness=0, width=1, height=1, cursor="hand2")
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
            for i, card in enumerate(cards):
                card.configure(bg=self.palette["soft"] if i == index else "#ffffff")
            change()
        def draw(_=None):
            w,h = preview.winfo_width(),preview.winfo_height()
            if min(w,h) <= 1:
                return
            preview.delete("all")
            record = selected()
            try:
                if not record:
                    raise ValueError()
                with Image.open(gallery_image(self.root, record)) as image:
                    # Whole image, centred; the canvas matches the page so there are no bars.
                    fitted = ImageOps.contain(image.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS)
                    preview.photo = ImageTk.PhotoImage(fitted)
                preview.create_image(w//2, h//2, image=preview.photo)
            except (OSError, ValueError):
                preview.create_text(w//2,h//2,text="No wallpaper selected",fill=self.palette["muted"])
        def change(_=None):
            record = selected()
            draw()
            if not record:
                return
            caption.configure(text=record["concept"])
            meta.configure(text=caption_meta(record))
            copy_button.configure(state="normal" if image_prompt(record) else "disabled")
            for key, button in rate_buttons.items():
                active = (key == "favorite" and record["favorite"]) or record.get("rating") == key
                button.configure(**self.rating_look(key, active),
                                 state="normal" if self.can_generate and self.process is None else "disabled")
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
        ttk.Button(bar, text="Full screen", command=lambda: self.zoom(selected()) if selected() else None).pack(side="left")
        copy_button = ttk.Button(bar, text="Copy prompt", command=copy_prompt)
        copy_button.pack(side="left", padx=6)
        ttk.Button(bar, text="Save copy", command=export).pack(side="left")
        rate_buttons = {}
        for key in ("favorite", "dislike", "like"):
            button = ttk.Button(bar, **self.rating_look(key, False), command=lambda k=key: rate(k))
            button.pack(side="right", padx=(6, 0))
            rate_buttons[key] = button
        preview.bind("<Configure>", draw)
        preview.bind("<Button-1>", lambda _: self.zoom(selected()) if selected() else None)
        if records:
            select(0)
        else:
            caption.configure(text="No wallpapers yet.")
        self.show_page("gallery")

    def save_settings(self, values):
        if not self.can_generate:
            raise ValueError("Python activation is pending.")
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
        ttk.Button(form, text="Install / sign in to Codex", command=self.sign_in).pack(anchor="w", pady=(6, 0))
        ttk.Label(probe_actions, textvariable=self.test_text, wraplength=360, style="Muted.TLabel").pack(side="left", padx=10)
        form = ttk.LabelFrame(panel, text="Reference photos & privacy", padding=(12, 8))
        form.pack(fill="x", pady=(0,8), before=codex_form)
        photos_form = form
        consent_text = ttk.Label(form, text="", wraplength=600)
        consent_text.pack(anchor="w")
        def consent_status():
            try:
                paths = references(self.root)
                granted = consent_matches(self.settings, paths) if paths else False
                consent_text.configure(text=f"{len(paths)} reference file(s). " + ("Consent recorded." if granted else "Consent required."))
            except (ValueError, OSError):
                consent_text.configure(text="Reference folder is invalid.")
        def consent():
            try:
                paths = references(self.root)
                if consent_matches(self.settings, paths):
                    self.save_settings({**self.settings, "referenceConsent":False,"consentFingerprint":""})
                else:
                    digest = fingerprint(paths)
                    if messagebox.askyesno("Reference consent",
                            "Allow the installed Codex CLI to send these exact reference photos to its online generation service? Changing them requires renewed consent.",
                            parent=self.window, default="no"):
                        if fingerprint(references(self.root)) != digest:
                            raise ValueError("References changed.")
                        self.save_settings({**self.settings, "referenceConsent":True,"consentFingerprint":digest})
                consent_status()
            except (OSError, ValueError):
                self.alert("Add one to five valid reference images and review consent again.")
        def add_photos():
            selected = filedialog.askopenfilenames(parent=self.window, title="Add reference photos",
                                                   filetypes=[("Photos", "*.jpg *.jpeg *.png")])
            if not selected:
                return
            try:
                if import_references(self.root, [Path(path) for path in selected]):
                    self.save_settings({**self.settings, "referenceConsent":False, "consentFingerprint":""})
                consent_status()
            except (OSError, ValueError) as exc:
                self.alert(str(exc) if isinstance(exc, ValueError) else "Could not import the selected reference photos.")

        def open_refs():
            try:
                folder = self.root / "references"
                if self.can_generate:
                    directory(folder)
                open_folder(folder)
            except (OSError, ValueError):
                self.alert("Reference folder is unavailable.")
        row = ttk.Frame(form)
        row.pack(fill="x", pady=(8, 0))
        ttk.Button(row, text="Add photos…", command=add_photos,
                   state="normal" if self.can_generate else "disabled").pack(side="left", padx=(0, 8))
        ttk.Button(row, text="Open photos folder", command=open_refs).pack(side="left")
        ttk.Button(row, text="Allow / revoke", command=consent,
                   state="normal" if self.can_generate else "disabled").pack(side="left", padx=8)
        consent_status()
        # Existing users keep the schedule first; a new user sees connection/photos first.
        first_setup = not self.records and not (self.root / "settings.json").exists()
        if first_setup:
            ttk.Label(panel, text="Connect Codex, add reference photos, allow their use, then save your preferred schedule.",
                      style="Muted.TLabel", wraplength=620).pack(fill="x", before=photos_form, pady=(0, 8))
            photos_form.pack_configure(after=codex_form)
        form = ttk.LabelFrame(panel, text="Automatic wallpaper changes", padding=(12, 8))
        if first_setup:
            form.pack(fill="x", pady=(0,8))
        else:
            form.pack(fill="x", pady=(0,8), before=photos_form)
        intervals = {"Every 6 hours": 6, "Every 12 hours": 12, "Every day": 24, "Every week": 168}
        aheads = {"None": 0, "1 wallpaper": 1, "2 wallpapers": 2, "3 wallpapers": 3}
        automatic = tk.BooleanVar(value=self.settings["autoEnabled"])
        interval = tk.StringVar(value=next((k for k, v in intervals.items() if v == self.settings["intervalHours"]), "Every day"))
        daily = tk.StringVar(value=self.settings["dailyTime"])
        ahead = tk.StringVar(value=next((k for k, v in aheads.items() if v == self.settings["prefetchCount"]), "None"))
        state = "normal" if self.can_generate else "disabled"
        pick = "readonly" if self.can_generate else "disabled"
        ttk.Checkbutton(form, text="Change the wallpaper automatically", variable=automatic, state=state).pack(anchor="w")
        ttk.Label(form, textvariable=self.scheduler_text, style="Muted.TLabel", wraplength=620).pack(anchor="w")
        # One row of labelled fields; the columns share the width instead of leaving it empty.
        grid = ttk.Frame(form)
        grid.pack(fill="x", pady=(10, 0))
        fields = (("How often", ttk.Combobox(grid, textvariable=interval, values=tuple(intervals), state=pick)),
                  ("First change at (HH:MM)", ttk.Entry(grid, textvariable=daily, state=state)),
                  ("Prepare in advance", ttk.Combobox(grid, textvariable=ahead, values=tuple(aheads), state=pick)))
        for column, (label, control) in enumerate(fields):
            grid.columnconfigure(column, weight=1, uniform="field")
            ttk.Label(grid, text=label, style="Muted.TLabel").grid(row=0, column=column, sticky="w", padx=(0, 12))
            control.grid(row=1, column=column, sticky="nsew", padx=(0, 12), pady=(3, 0))
        def save():
            try:
                values = {**self.settings, "codexPath":self.codex.get(), "autoEnabled":automatic.get(),
                          "intervalHours":intervals[interval.get()], "dailyTime":daily.get(),
                          "prefetchCount":aheads[ahead.get()]}
                if not self.enabled:
                    self.save_legacy_schedule(values)
                    self.show_page("home")
                    return
                plan = current_plan(self.root, values, self.checkout)
                if values["autoEnabled"] and not consent_matches(values, references(self.root)):
                    raise ValueError("Consent required.")
                old = dict(self.settings)
                # Disable generation in the stored snapshot before altering tasks;
                # a trigger racing the change cannot submit a job.
                self.save_settings({**values, "autoEnabled":False})
                try:
                    configure(plan, values["autoEnabled"])
                    self.save_settings(values)
                except Exception:
                    try:
                        configure(current_plan(self.root, old, self.checkout), old["autoEnabled"])
                        self.save_settings(old)
                    except Exception:
                        self.save_settings({**old, "autoEnabled":False})
                    raise
                self.check_schedule()
                self.show_page("home")
            except Exception:
                self.alert("Could not save schedule or settings. Review consent and native scheduler availability.")
        ttk.Button(grid, text="Save", command=save, state=state, style="Primary.TButton").grid(row=1, column=3, sticky="nsew", pady=(3, 0))
        if not self.can_generate:
            ttk.Label(form, text="Preview mode: legacy data is read-only.").pack(anchor="w")
        self.show_page("settings")

    def check_schedule(self):
        if os.name != "nt" or not self.can_generate:
            self.scheduler_text.set("Native scheduler activation is pending.")
            return
        if self.scheduler_busy:
            self.scheduler_pending = True
            return
        self.scheduler_busy = True
        def work():
            try:
                with self.scheduler_lock:
                    settings = read_settings(self.root)
                    # Only restore a schedule that the user already enabled with
                    # matching consent; a disabled or changed setup is read-only.
                    try:
                        repair = settings["autoEnabled"] and consent_matches(settings, references(self.root))
                    except (OSError, ValueError):
                        repair = False
                    executable = current_plan(self.root, settings, self.checkout).executable if self.enabled else None
                    if self.enabled and repair:
                        # Do not replace the scheduled action while an older
                        # Windows generation owns the existing user mutex.
                        try:
                            with updater.legacy_worker_guard():
                                report = windows_schedule(self.checkout, self.root, "Reconcile", executable=executable)
                        except updater.UpdateError:
                            report = windows_schedule(self.checkout, self.root, "Inspect", executable=executable)
                    else:
                        report = windows_schedule(self.checkout, self.root, "Reconcile" if repair else "Inspect",
                                                  executable=executable)
                summary = schedule_summary(report)
                if settings["autoEnabled"] and not repair:
                    summary += " Review reference consent before automatic generation."
            except (OSError, ValueError, ScheduleError):
                summary = "Scheduled task could not be checked. Review settings."
            self.scheduler_queue.put(summary)
        threading.Thread(target=work, daemon=True).start()

    def sign_in(self):
        """Use the official CLI for a user-initiated ChatGPT sign-in."""
        if self.login_process is not None and self.login_process.poll() is None:
            return
        from .runtime import Runtime, codex_home, RuntimeError as CodexRuntimeError
        report = self.auth_report or {}
        candidate = next((entry for entry in report.get("candidates", [])
                          if entry.get("version") and entry.get("executable")), None)
        if os.name != "nt" or not candidate:
            webbrowser.open("https://developers.openai.com/codex/cli")
            return
        try:
            runtime = Runtime(Path(candidate["executable"]), codex_home(os.environ, Path.home(), platform.system()),
                              "auto", candidate["version"])
            self.login_process = subprocess.Popen(
                [str(runtime.executable), *runtime.auth_args, "-c", 'forced_login_method="chatgpt"', "login"],
                cwd=self.checkout, env=runtime.environment(), creationflags=subprocess.CREATE_NEW_CONSOLE)
            self.auth_text.set("Codex: complete sign-in in the opened window.")
        except (OSError, CodexRuntimeError):
            self.alert("Could not start the official Codex sign-in. See the Codex installation instructions.")

    def save_legacy_schedule(self, values):
        """Windows: persist settings, then register the PowerShell worker's task."""
        if values["autoEnabled"] and not consent_matches(values, references(self.root)):
            raise ValueError("Consent required.")
        if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", values["dailyTime"]):
            raise ValueError("Invalid time.")
        old = dict(self.settings)
        def apply(settings):
            self.save_settings(settings)
            windows_schedule(self.checkout, self.root)
        with self.scheduler_lock:
            try:
                apply(values)
            except Exception:
                try:
                    apply(old)
                except Exception:
                    self.save_settings({**old, "autoEnabled": False})
                raise
        self.check_schedule()

    def updates_page(self):
        if "updates" not in self.pages:
            panel = ttk.Frame(self.content)
            self.pages["updates"] = panel
            ttk.Label(panel, text="Application updates", style="Title.TLabel").pack(anchor="w", pady=(0,12))
            form = ttk.LabelFrame(panel, text="GitHub · Bl0ck154/ParallelLife · main", padding=16)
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
            ttk.Label(form, text="Checks at startup, hourly while open, and after scheduled wallpaper runs. Local changes are never overwritten. "
                      "Git uses your existing repository access; no credentials are requested or stored by the app.",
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
        return self.process is None and not self.checking and not self.scheduler_busy and self.login_process is None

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
                result = updater.install(self.checkout, expected, data_root=self.root, python_active=self.enabled)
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
        self.update_summary.set({"available": f"Update {result.version} available",
                                 "current": f"Version {result.version} is up to date",
                                 "installed": "Update installed",
                                 "unavailable": "Update check or installation unavailable"}.get(result.state, result.state))
        # The home screen mentions updates only when there is something to install.
        if result.state == "available":
            self.update_link.configure(text=self.update_summary.get())
            if not self.update_link.winfo_manager():
                self.update_link.pack(side="right")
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
        self.auth_text.set("Codex: checking existing sign-in…")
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
            self.auth_text.set("Codex: checking existing sign-in…")
        explicit = self.codex.get()
        def work():
            try:
                result = synthetic_image(explicit, confirmed=True) if synthetic else diagnose(explicit)
            except Exception:
                result = {"ok": False, "code": "diagnostic_failed"}
            self.probe_queue.put((explicit, synthetic, result))
        threading.Thread(target=work, daemon=True).start()

    def start_worker(self, mode, *args):
        if self.installing_update or not self.can_generate or self.process is not None:
            return
        if self.enabled:
            cmd = [sys.executable, "-m", "parallellife", "worker", "--mode", mode,
                   "--data-root", str(self.root), *args]
        else:
            names = {"--job-id": "-JobId", "--feedback-id": "-FeedbackId", "--rating": "-Rating"}
            powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
            cmd = [str(powershell), "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden",
                   "-ExecutionPolicy", "RemoteSigned", "-File", str(self.legacy_worker),
                   "-Mode", mode.capitalize(), "-DataRoot", str(self.root),
                   *(names.get(arg, arg) for arg in args)]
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
            self.alert("Allow the current reference photos before generating.")

    def feedback(self, rating, record=None):
        record = record or self.selected
        if not record:
            return
        if rating == "favorite" and record["favorite"]:
            rating = "unfavorite"
        elif rating in ("like", "dislike") and record.get("rating") == rating:
            rating = "clear"
        try:
            self.start_worker("feedback", "--feedback-id", record["id"], "--rating", rating)
        except OSError:
            self.alert("Could not launch the feedback worker.")

    def cancel(self):
        if self.can_generate and self.job_id and self.process and self.process.poll() is None:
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
        if self.login_process is not None and self.login_process.poll() is not None:
            self.login_process = None
            self.auto_probe()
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
        if self.current_page == "gallery" and self.gallery_snapshot != self.records:
            self.gallery()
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
        if app.selected:
            app.zoom()
            window.update_idletasks()
            assert app.current_page == "preview"
        assert not any(isinstance(child, tk.Toplevel) for child in window.winfo_children()), "Unexpected secondary window"
        app.destroy()
        return False
    window.mainloop()
    return app.restart_requested
