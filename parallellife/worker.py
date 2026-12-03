"""Shared job lifecycle; platform wallpaper and Codex calls are explicit dependencies."""
from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import tempfile
import time
from uuid import UUID, uuid4

from PIL import Image, ImageFilter, ImageOps

from .bridge import Cancelled, GenerationError, IsolationUnverified, Result, check_cancel, job_file
from .creative import direction
from .diversity import guidance, history_signatures, signature
from .state import consent_matches, due, plain, read_settings, timestamp


class Busy(Exception):
    pass


def directory(path: Path) -> Path:
    for parent in (path, *path.parents):
        if parent.exists() or parent.is_symlink():
            plain(parent)
            break
    path.mkdir(parents=True, exist_ok=True)
    plain(path)
    if not path.is_dir():
        raise ValueError("Expected a managed directory.")
    return path


@contextmanager
def worker_lock(root: Path):
    # This lock is shared by all Python manual/scheduled/feedback workers.
    # Do not activate alongside the legacy PowerShell scheduler/mutex.
    lock = root / ".worker.lock"
    if lock.exists() or lock.is_symlink():
        plain(lock)
    with lock.open("a+b") as handle:
        if handle.seek(0, os.SEEK_END) == 0:
            handle.write(b"0")
            handle.flush()
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                raise Busy() from None
        else:
            import fcntl
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Busy() from None
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == "nt":
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle, fcntl.LOCK_UN)


def atomic_json(path: Path, value) -> None:
    plain(path.parent)
    if path.exists() or path.is_symlink():
        plain(path)
    fd, temporary = tempfile.mkstemp(prefix=".state-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            json.dump(value, file, ensure_ascii=False, indent=2, allow_nan=False)
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def canonical_id(value: str) -> str:
    if not isinstance(value, str) or str(UUID(value)) != value.lower():
        raise ValueError("Invalid job or feedback ID.")
    return value.lower()


def history_at(root: Path) -> list[dict]:
    path = root / "history.json"
    if not path.exists() and not path.is_symlink():
        return []
    plain(path)
    records = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(records, list):
        raise ValueError("Invalid history array.")
    seen = set()
    for r in records:
        if not isinstance(r, dict):
            raise ValueError("Invalid history record.")
        id_ = canonical_id(r["id"])
        if (id_ in seen or r.get("imageFile") not in (id_ + ".jpg", id_ + ".png")
                or not isinstance(r.get("concept"), str) or not r["concept"].strip()
                or len(r["concept"]) > 600 or type(r.get("favorite")) is not bool
                or r.get("rating") not in (None, "like", "dislike")
                or any(type(r.get(k)) is not int or r[k] < 1 for k in ("width", "height"))):
            raise ValueError("Invalid history record.")
        timestamp(r)
        seen.add(id_)
    return sorted(records, key=timestamp, reverse=True)


def retain(records: list[dict], limit: int, current: str) -> list[dict]:
    return [r for i, r in enumerate(sorted(records, key=timestamp, reverse=True))
            if i < limit or r["favorite"] or r["id"] == current]


def remove_old(archive: Path, previous: list[dict], kept: list[dict]) -> None:
    ids = {r["id"] for r in kept}
    for r in previous:
        if r["id"] not in ids:
            try:
                job_file(archive / r["imageFile"], archive).unlink()
            except (OSError, ValueError, GenerationError):
                pass


def decode(path: Path) -> Image.Image:
    with Image.open(path) as image:
        if image.format not in ("PNG", "JPEG") or image.width * image.height > 64_000_000:
            raise ValueError("Invalid PNG/JPEG.")
        image.load()
        return ImageOps.exif_transpose(image).convert("RGB")


def stage_references(root: Path, job: Path, settings: dict) -> list[Path]:
    if not settings["referenceConsent"]:
        raise ValueError("Reference consent is missing.")
    source = root / "references"
    plain(source)
    files = sorted(p for p in source.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    if not 1 <= len(files) <= 5:
        raise ValueError("Expected 1-5 reference images.")
    staged = directory(job / "references")
    refs = []
    for path in files:
        plain(path)
        if not path.is_file():
            raise ValueError("Invalid reference file.")
        dest = staged / (str(uuid4()) + path.suffix.lower())
        with path.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        with decode(dest):
            pass
        refs.append(dest)
    # Check exact bytes sent, not just original source filenames.
    if not consent_matches(settings, refs):
        raise ValueError("Reference consent no longer matches the files.")
    return refs


def crop(source: Path, target: Path, size: tuple[int, int]) -> tuple[int, int]:
    w, h = size
    if any(type(n) is not int or not 1 <= n <= 65535 for n in size):
        raise ValueError("Invalid display dimensions.")
    with decode(source) as image:
        ratio = w / h
        # Center crop to the screen ratio and resample to the screen size
        # (Codex images are a little under Full HD); never enlarge more than 2x.
        crop_width = min(image.width, image.height * ratio)
        width = max(1, int(min(w, crop_width * 2)))
        height = max(1, min(round(width / ratio), h))
        with ImageOps.fit(image, (width, height), method=Image.Resampling.LANCZOS) as cropped:
            if width > crop_width:
                # Light sharpening offsets the softness of enlargement.
                cropped = cropped.filter(ImageFilter.UnsharpMask(radius=1.2, percent=60, threshold=2))
            with target.open("xb") as file:
                cropped.save(file, format="JPEG", quality=92)
    return width, height


def run(root: Path, *, director_file: Path, generate, display_size, apply_wallpaper,
        mode: str = "manual", job_id: str | None = None,
        feedback_id: str | None = None, rating: str | None = None) -> int:
    """Exit 0 success/legitimate skip; 1 failure/busy; 2 cancelled."""
    if mode not in ("manual", "scheduled", "feedback") or not root.is_absolute():
        raise ValueError("Invalid worker mode or data root.")
    job_id = canonical_id(job_id) if job_id else str(uuid4())
    directory(root)
    try:
        with worker_lock(root):
            return _locked(root, director_file, generate, display_size, apply_wallpaper,
                           mode, job_id, feedback_id, rating)
    except Busy:
        return 0 if mode == "scheduled" else 1


def _locked(root, director_file, generate, display_size, apply_wallpaper,
            mode, job_id, feedback_id, rating):
    previous = ""
    job = None
    archived = None
    applied = False
    stage = "settings"
    status_owned = mode != "feedback"

    def status(state, message, image):
        atomic_json(root / "status.json", {"jobId": job_id, "state": state,
                    "message": message, "updatedUtc": utcnow().isoformat(), "wallpaperFile": image})

    try:
        settings = read_settings(root)
        if mode == "scheduled" and not settings["autoEnabled"]:
            return 0
        stage = "history"
        history = history_at(root)
        previous = history[0]["imageFile"] if history else ""
        if mode == "feedback":
            ident = canonical_id(feedback_id)
            records = [r for r in history if r["id"] == ident]
            if len(records) != 1 or rating not in ("like", "dislike", "clear", "favorite", "unfavorite"):
                return 1
            r = records[0]
            if rating in ("favorite", "unfavorite"):
                r["favorite"] = rating == "favorite"
            else:
                r["rating"] = None if rating == "clear" else rating
            kept = retain(history, settings["maxHistory"], history[0]["id"])
            atomic_json(root / "history.json", kept)
            remove_old(root / "wallpapers", history, kept)
            return 0
        if mode == "scheduled" and not due(settings, history, utcnow()):
            return 0
        status_owned = True
        status("running", "Preparing generation.", previous)
        stage = "job preparation"
        jobs, archive = directory(root / "jobs"), directory(root / "wallpapers")
        candidate = jobs / job_id
        if any(r["id"] == job_id for r in history) or any(
                (archive / (job_id + ext)).exists() for ext in (".png", ".jpg")):
            raise ValueError("Job ID already used.")
        candidate.mkdir(exist_ok=True)
        plain(candidate)
        if any(p.name != "cancel.request" for p in candidate.iterdir()):
            raise ValueError("Stale job directory.")
        job = candidate
        check_cancel(job)
        stage = "reference consent or image validation"
        refs = stage_references(root, job, settings)
        size = display_size()
        if len(size) != 2 or any(type(n) is not int or not 1 <= n <= 65535 for n in size):
            raise ValueError("Invalid display dimensions.")
        director = director_file.read_text(encoding="utf-8-sig")
        prior = history[0].get("creativeRotation") if history else None
        creative = direction(director, datetime.now().date(), prior)
        visual = guidance(history_signatures(archive, history))
        creative["text"] += "\n\n" + visual["text"]
        recent = [{k: r.get(k) for k in ("concept", "favorite", "rating")} for r in history[:30]]
        stage = "generation"
        started = time.monotonic()
        check_cancel(job)
        result = generate(job, refs, creative["text"], recent, size, settings["codexPath"])
        check_cancel(job)
        duration = round(time.monotonic() - started, 1)
        stage = "generated image validation"
        if (not isinstance(result, Result) or not isinstance(result.concept, str)
                or not result.concept.strip() or len(result.concept) > 600):
            raise ValueError("Invalid generation metadata.")
        source = job_file(result.image, job)
        if source in refs or any(os.path.samefile(source, ref) for ref in refs):
            raise ValueError("Generation returned an input reference.")
        validated = job / "validated.jpg"
        width, height = crop(source, validated, size)
        visual_observed = signature(validated)
        check_cancel(job)
        stage = "wallpaper application"
        target = archive / (job_id + ".jpg")
        with target.open("xb") as dest:
            archived = target
            with validated.open("rb") as src:
                shutil.copyfileobj(src, dest)
        check_cancel(job)
        apply_wallpaper(target)
        applied = True
        stage = "history persistence"
        record = {"id": job_id, "createdUtc": utcnow().isoformat(), "concept": result.concept.strip(),
                  "imageFile": target.name, "favorite": False, "rating": None,
                  "width": width, "height": height, "creativeRotation": creative["rotation"],
                  "generation": {"creativeMode": creative["creativeMode"], "presenceMode": creative["presenceMode"],
                                 "visualDirection": {k:v for k,v in visual.items() if k != "text"},
                                 "visualObserved": visual_observed,
                                 "directorPrompt": creative["text"],
                                 "directorVersion": hashlib.sha256(director.encode()).hexdigest(),
                                 "reportedImagePrompt": result.image_prompt, "generationSeconds": duration,
                                 "referenceCount": len(refs), "displayWidth": size[0], "displayHeight": size[1]}}
        kept = retain([record, *history], settings["maxHistory"], job_id)
        atomic_json(root / "history.json", kept)
        remove_old(archive, history, kept)
        status("succeeded", "Wallpaper installed.", target.name)
        return 0
    except Exception as exc:
        cancelled = not applied and (isinstance(exc, Cancelled) or
                                     (job is not None and (job / "cancel.request").exists()))
        message = "Generation cancelled." if cancelled else f"Worker failed during {stage}."
        if isinstance(exc, IsolationUnverified) and not cancelled:
            message = "Native Codex image isolation is not yet verified. No photos were submitted."
        elif isinstance(exc, GenerationError) and not cancelled:
            # Do not persist exception content from external tools.
            message = "Codex could not complete generation. No new wallpaper was installed."
        if applied:
            message = "Wallpaper installed, but local state persistence failed."
            previous = archived.name
        if status_owned:
            try:
                if not previous and (root / "status.json").exists():
                    path = root / "status.json"
                    plain(path)
                    prior = json.loads(path.read_text(encoding="utf-8-sig")).get("wallpaperFile", "")
                    if isinstance(prior, str) and prior.endswith((".jpg", ".png")):
                        if canonical_id(prior[:-4]) + prior[-4:] == prior:
                            previous = prior
            except Exception:
                pass
            try:
                status("cancelled" if cancelled else "failed", message, previous)
            except Exception:
                pass
        return 2 if cancelled else 1
    finally:
        if archived is not None and not applied:
            try:
                archived.unlink()
            except OSError:
                pass
        if job is not None:
            # A generated symlink/junction must not redirect recursive cleanup.
            try:
                plain(job)
                for path in job.rglob("*"):
                    plain(path)
                shutil.rmtree(job)
            except (OSError, ValueError):
                pass
