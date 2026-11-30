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
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from uuid import uuid4

from PIL import Image, ImageTk, ImageOps

from .processes import hidden_process_options

from .activation import active
from .doctor import diagnose, synthetic_image
from .state import consent_matches, fingerprint, plain, read_settings
from .worker import atomic_json, directory, history_at
from .ui_model import references, gallery_image, record_details, diagnostic_summary
from .schedule import configure, current_plan


def open_folder(path: Path) -> None:
    plain(path)
    if not path.is_dir():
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
        self.process = None
        self.job_id = None
        self.cancel_pending = False
        self.probe_queue = queue.SimpleQueue()
        self.checking = False
        self.synthetic_check = False
        self.auth_report = None
        self.auth_text = tk.StringVar(value="Codex: checking existing sign-in…")
        self.test_text = tk.StringVar(value="")
        self.last_diagnostic = None
        self.probe_after = None
        self.recheck_pending = False
        self.records = []
        self.selected = None
        self.photo = None
        self.loaded_path = None
        self.settings_panel = None
        self.preview_key = None
        self.settings = read_settings(root)
        self.codex = tk.StringVar(value=self.settings["codexPath"])
        version = (checkout / "VERSION").read_text().strip()
        window.title("ParallelLife v" + version + (" — Python preview" if not self.enabled else ""))
        window.geometry("860x650")
        window.minsize(680, 500)
        body = ttk.Frame(window, padding=12)
        body.pack(fill="both", expand=True)
        self.preview = tk.Canvas(body, bg="#202020", highlightthickness=0, bd=0, width=1, height=1, cursor="hand2")
        self.preview.pack(fill="both", expand=True)
        self.preview.bind("<Configure>", self.resize_preview)
        self.preview.bind("<Button-1>", lambda _: self.zoom())
        self.concept = ttk.Label(body, wraplength=620)
        self.concept.pack(fill="x", pady=(8, 4))
        self.concept.bind("<Configure>", lambda e: self.concept.configure(wraplength=max(1,e.width)))
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=4)
        self.generate_button = ttk.Button(actions, text="Generate", command=self.start_generation)
        self.generate_button.pack(side="left", padx=(0, 4))
        ttk.Button(actions, text="Gallery", command=self.gallery).pack(side="left", padx=4)
        ttk.Button(actions, text="Preview", command=self.zoom).pack(side="left", padx=4)
        ttk.Button(actions, text="Settings", command=self.settings_window).pack(side="left", padx=4)
        self.cancel_button = ttk.Button(actions, text="Cancel", command=self.cancel, state="disabled")
        self.cancel_button.pack(side="left", padx=4)
        feedback = ttk.Frame(body)
        feedback.pack(fill="x", pady=4)
        self.feedback_buttons = []
        for label, rating in (("Like", "like"), ("Dislike", "dislike"), ("Clear rating", "clear"), ("Favorite", "favorite")):
            button = ttk.Button(feedback, text=label, command=lambda r=rating: self.feedback(r))
            button.pack(side="left", padx=(0, 4))
            self.feedback_buttons.append(button)
        ttk.Label(body, textvariable=self.auth_text, wraplength=620).pack(fill="x", pady=(6, 0))
        self.status = ttk.Label(body, wraplength=800)
        self.status.pack(fill="x", pady=(6, 0))
        self.refresh()
        self.window.after(750, self.poll)
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.codex.trace_add("write", self.runtime_changed)
        self.probe_after = window.after_idle(self.auto_probe)

    def alert(self, message):
        messagebox.showwarning("ParallelLife", message, parent=self.window)

    def close(self):
        if self.checking and self.synthetic_check:
            self.alert("The synthetic image test is still running. Close after it completes.")
            return
        if self.cancel_pending and self.process and self.process.poll() is None:
            self.alert("Cancellation is still being delivered.")
            return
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
            status_path = self.root / "status.json"
            if self.enabled and status_path.exists():
                plain(status_path)
                value = json.loads(status_path.read_text(encoding="utf-8-sig"))
                self.status.configure(text=str(value.get("message", "Ready."))[:400])
            elif not self.enabled:
                self.status.configure(text="Python preview: gallery and Codex diagnostics are available. Personal generation and scheduling require native acceptance.")
            else:
                self.status.configure(text="Ready.")
        except (OSError, ValueError, KeyError, TypeError):
            self.status.configure(text="Local history or wallpaper could not be read.")
        busy = self.process is not None
        self.generate_button.configure(state="normal" if self.enabled and not busy else "disabled")
        self.cancel_button.configure(state="normal" if self.enabled and busy and self.job_id and not self.cancel_pending else "disabled")
        for button in self.feedback_buttons:
            button.configure(state="normal" if self.enabled and self.selected and not busy else "disabled")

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
            self.preview.create_text(w // 2, h // 2, text="No wallpaper generated yet.", fill="#e8e8e8")
            return
        try:
            # Cover is a display-only center crop; the gallery/full preview
            # continues to use the original uncropped wallpaper.
            with Image.open(self.loaded_path) as image:
                with ImageOps.fit(image.convert("RGB"), (w, h), method=Image.Resampling.LANCZOS) as fitted:
                    self.photo = ImageTk.PhotoImage(fitted)
            self.preview.create_image(0, 0, image=self.photo, anchor="nw")
        except (OSError, ValueError):
            self.preview.create_text(w // 2, h // 2, text="Wallpaper preview unavailable.", fill="#e8e8e8")

    def zoom(self, record=None):
        record = record or self.selected
        if not record:
            return
        try:
            path = gallery_image(self.root, record)
            panel = tk.Toplevel(self.window)
            panel.title("Wallpaper preview")
            with Image.open(path) as image:
                image.thumbnail((int(panel.winfo_screenwidth() * .85), int(panel.winfo_screenheight() * .8)))
                panel.photo = ImageTk.PhotoImage(image)
            ttk.Label(panel, image=panel.photo).pack(padx=8, pady=8)
        except (OSError, ValueError):
            self.alert("Wallpaper preview unavailable.")

    def gallery(self):
        panel = tk.Toplevel(self.window)
        panel.title("ParallelLife gallery")
        panel.geometry("900x580")
        left = ttk.Frame(panel, padding=8)
        left.pack(side="left", fill="y")
        right = ttk.Frame(panel, padding=8)
        right.pack(side="left", fill="both", expand=True)
        records = list(self.records)
        listing = tk.Listbox(left, width=36, exportselection=False)
        listing.pack(fill="y", expand=True)
        for record in records:
            listing.insert("end", ("★ " if record["favorite"] else "") + record["concept"])
        preview = ttk.Label(right, text="Select a wallpaper")
        preview.pack(fill="both", expand=True)
        text = tk.Text(right, wrap="word", height=12, state="disabled")
        text.pack(fill="both", expand=True)
        def selected():
            indices = listing.curselection()
            return records[indices[0]] if indices else None
        def change(_=None):
            record = selected()
            if not record:
                return
            try:
                with Image.open(gallery_image(self.root, record)) as image:
                    image.thumbnail((500, 300))
                    panel.photo = ImageTk.PhotoImage(image)
                preview.configure(image=panel.photo, text="")
            except (OSError, ValueError):
                preview.configure(image="", text="Preview unavailable.")
            text.configure(state="normal")
            text.delete("1.0", "end")
            text.insert("1.0", record_details(record))
            text.configure(state="disabled")
        def export():
            record = selected()
            if not record:
                return
            try:
                path = gallery_image(self.root, record)
                dest = filedialog.asksaveasfilename(parent=panel, initialfile=path.name,
                                                      defaultextension=path.suffix)
                if dest:
                    target = Path(dest).resolve()
                    if target.is_relative_to(self.root.resolve()):
                        raise ValueError("Choose a destination outside managed data.")
                    shutil.copyfile(path, target)
            except (OSError, ValueError):
                self.alert("Could not save the image copy.")
        ttk.Button(left, text="Preview", command=lambda: self.zoom(selected())).pack(fill="x", pady=4)
        ttk.Button(left, text="Save copy", command=export).pack(fill="x")
        listing.bind("<<ListboxSelect>>", change)
        if records:
            listing.selection_set(0)
            change()

    def save_settings(self, values):
        if not self.enabled:
            raise ValueError("Python activation is pending.")
        directory(self.root)
        atomic_json(self.root / "settings.json", values)
        self.settings = values

    def settings_window(self):
        if self.settings_panel is not None and self.settings_panel.winfo_exists():
            self.settings_panel.lift()
            self.settings_panel.focus_set()
            return
        panel = tk.Toplevel(self.window)
        self.settings_panel = panel
        panel.transient(self.window)
        panel.title("ParallelLife settings")
        panel.geometry("700x430")
        panel.minsize(620, 380)
        form = ttk.Frame(panel, padding=12)
        form.pack(fill="both", expand=True)
        ttk.Label(form, text="Codex runtime (blank = auto-detect)").pack(anchor="w")
        row = ttk.Frame(form)
        row.pack(fill="x")
        ttk.Entry(row, textvariable=self.codex).pack(side="left", fill="x", expand=True)
        def choose():
            path = filedialog.askopenfilename(parent=panel, title="Select installed Codex executable")
            if path:
                self.codex.set(path)
        ttk.Button(row, text="Choose", command=choose).pack(side="left")
        ttk.Button(row, text="Auto", command=lambda: self.codex.set("")).pack(side="left")
        ttk.Label(form, textvariable=self.auth_text, wraplength=600).pack(anchor="w", pady=6)
        ttk.Label(form, textvariable=self.test_text, wraplength=600).pack(anchor="w")
        probe_actions = ttk.Frame(form)
        probe_actions.pack(fill="x")
        ttk.Button(probe_actions, text="Retry connection", command=self.auto_probe).pack(side="left")
        ttk.Button(probe_actions, text="Test image generation", command=self.smoke).pack(side="left", padx=6)
        ttk.Button(probe_actions, text="Copy diagnostic", command=self.copy_diagnostic).pack(side="left")
        ttk.Separator(form).pack(fill="x", pady=10)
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
                            parent=panel, default="no"):
                        if fingerprint(references(self.root)) != digest:
                            raise ValueError("References changed.")
                        self.save_settings({**self.settings, "referenceConsent":True,"consentFingerprint":digest})
                consent_status()
            except (OSError, ValueError):
                self.alert("Add one to five valid reference images and review consent again.")
        def open_refs():
            try:
                folder = self.root / "references"
                if self.enabled:
                    directory(folder)
                open_folder(folder)
            except (OSError, ValueError):
                self.alert("Reference folder is unavailable.")
        row = ttk.Frame(form)
        row.pack(fill="x", pady=4)
        ttk.Button(row, text="References", command=open_refs).pack(side="left")
        ttk.Button(row, text="Allow / revoke references", command=consent,
                   state="normal" if self.enabled else "disabled").pack(side="left", padx=4)
        consent_status()
        ttk.Separator(form).pack(fill="x", pady=10)
        automatic = tk.BooleanVar(value=self.settings["autoEnabled"])
        interval = tk.StringVar(value=str(self.settings["intervalHours"]))
        daily = tk.StringVar(value=self.settings["dailyTime"])
        row = ttk.Frame(form)
        row.pack(fill="x")
        state = "normal" if self.enabled else "disabled"
        ttk.Checkbutton(row, text="Automatic", variable=automatic, state=state).pack(side="left")
        ttk.Combobox(row, textvariable=interval, values=("6","12","24","168"), width=6,
                     state="readonly" if self.enabled else "disabled").pack(side="left", padx=4)
        ttk.Label(row, text="hours; local time").pack(side="left")
        ttk.Entry(row, textvariable=daily, width=8, state=state).pack(side="left", padx=4)
        def save():
            try:
                values = {**self.settings, "codexPath":self.codex.get(), "autoEnabled":automatic.get(),
                          "intervalHours":int(interval.get()), "dailyTime":daily.get()}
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
                panel.destroy()
            except Exception:
                self.alert("Could not save schedule or settings. Review consent and native scheduler availability.")
        ttk.Button(form, text="Save settings", command=save, state=state).pack(anchor="w", pady=8)
        if not self.enabled:
            ttk.Label(form, text="Preview mode: legacy data is read-only.").pack(anchor="w")

    def copy_diagnostic(self):
        report = getattr(self, "last_diagnostic", None)
        if report is None:
            self.alert("Run a Codex check first.")
            return
        self.window.clipboard_clear()
        self.window.clipboard_append(json.dumps(report, indent=2, ensure_ascii=False))

    def smoke(self):
        if self.checking:
            return
        if messagebox.askyesno("Test image generation",
                "Run one online image test with an abstract synthetic reference? It may use Codex quota. "
                "No personal photos or wallpaper settings are touched. This does not enable automatic generation.",
                parent=self.settings_panel, default="no"):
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
        if not self.enabled or self.process is not None:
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
            self.alert("Allow the current reference photos before generating.")

    def feedback(self, rating):
        if not self.selected:
            return
        if rating == "favorite" and self.selected["favorite"]:
            rating = "unfavorite"
        try:
            self.start_worker("feedback", "--feedback-id", self.selected["id"], "--rating", rating)
        except OSError:
            self.alert("Could not launch the feedback worker.")

    def cancel(self):
        if self.enabled and self.job_id and self.process and self.process.poll() is None:
            self.cancel_pending = True
            self.refresh()

    def poll(self):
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
        self.window.after(750, self.poll)


def launch(root: Path, checkout: Path, *, check_ui=False) -> int:
    if not root.is_absolute():
        raise ValueError("Data root must be absolute.")
    window = tk.Tk()
    if check_ui:
        window.withdraw()
    app = App(window, root, checkout)
    if check_ui:
        window.deiconify()
        window.update_idletasks()
        app.resize_preview()
        before = (app.preview.winfo_width(), app.preview.winfo_height())
        if app.selected:
            assert app.photo is not None
            assert (app.photo.width(), app.photo.height()) == before, "Preview does not cover viewport"
        app.settings_window()
        window.update_idletasks()
        assert (app.preview.winfo_width(), app.preview.winfo_height()) == before, "Settings resized preview"
        app.settings_window()
        window.update_idletasks()
        app.gallery()
        window.update_idletasks()
        window.destroy()
        return 0
    window.mainloop()
    return 0
