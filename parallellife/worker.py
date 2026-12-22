"""Shared job lifecycle; platform wallpaper and Codex calls are explicit dependencies."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import random
import shutil
import tempfile
import time
from uuid import UUID, uuid4

from PIL import Image, ImageFilter, ImageOps

from .processes import Busy, file_lock, windows_worker_lock
from .bridge import Cancelled, GenerationError, ProcessFailure, Result, check_cancel, job_file
from .creative import direction, preferences
from .runtime import RuntimeError as CodexRuntimeError
from .images import decode
from .diversity import guidance, history_signatures, recent_context, signature
from .state import MAX_PHOTOS, PHOTOS_PER_IMAGE, consent_matches, due, plain, read_settings, timestamp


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


def worker_lock(root: Path):
    # Shared by manual, scheduled and feedback workers.
    if os.name == "nt":
        return windows_worker_lock()
    directory(root)
    return file_lock(root / ".worker.lock")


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


def wallpaper_file_id(filename: str) -> str:
    """Accept legacy GUID names and timestamped names, never arbitrary paths."""
    if not isinstance(filename, str) or not filename.endswith((".jpg", ".png")):
        raise ValueError("Invalid wallpaper filename.")
    stem = filename[:-4]
    if "_" in stem:
        stamp, stem = stem.rsplit("_", 1)
        parsed = datetime.strptime(stamp, "%Y-%m-%d_%H-%M-%SZ")
        if parsed.strftime("%Y-%m-%d_%H-%M-%SZ") != stamp:
            raise ValueError("Invalid wallpaper timestamp.")
    ident = canonical_id(stem)
    if stem != ident:
        raise ValueError("Invalid wallpaper filename.")
    return ident


def wallpaper_filename(ident: str, generated: datetime) -> str:
    return generated.astimezone(timezone.utc).strftime("%Y-%m-%d_%H-%M-%SZ") + "_" + canonical_id(ident) + ".jpg"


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
        id_ = validate_record(r)
        if id_ in seen:
            raise ValueError("Duplicate history record.")
        timestamp(r)
        seen.add(id_)
    return sorted(records, key=timestamp, reverse=True)


def validate_record(r: dict) -> str:
    if not isinstance(r, dict):
        raise ValueError("Invalid history record.")
    id_ = canonical_id(r["id"])
    if (wallpaper_file_id(r.get("imageFile")) != id_
            or not isinstance(r.get("concept"), str) or not r["concept"].strip()
            or len(r["concept"]) > 600 or type(r.get("favorite")) is not bool
            or r.get("rating") not in (None, "like", "dislike")
            or any(type(r.get(k)) is not int or r[k] < 1 for k in ("width", "height"))):
        raise ValueError("Invalid history record.")
    return id_


def clear_prepared(queue: Path, record: dict) -> None:
    for name in (record["imageFile"], record["id"] + ".json"):
        path = queue / name
        if path.exists():
            plain(path)
            path.unlink()


def prepared_at(queue: Path, jobs: Path, history: list[dict]) -> list[dict]:
    """Read the existing PowerShell queue format; recover a committed staged image."""
    if not queue.exists():
        return []
    plain(queue)
    installed = {r["id"] for r in history}
    records = []
    for path in queue.glob("*.json"):
        recovering = False
        try:
            plain(path)
            r = json.loads(path.read_text(encoding="utf-8-sig"))
            id_ = validate_record(r)
            if path.name != id_ + ".json" or not r["imageFile"].endswith(".jpg"):
                continue
            if id_ in installed:
                clear_prepared(queue, r)
                continue
            queued = timestamp({"createdUtc": r["queuedUtc"]})
            image = queue / r["imageFile"]
            if not image.exists() and r.get("sourceJobId"):
                staged = jobs / canonical_id(r["sourceJobId"]) / "validated.jpg"
                if staged.exists():
                    plain(staged)
                    with decode(staged) as decoded:
                        if decoded.size != (r["width"], r["height"]):
                            continue
                    recovering = True
                    os.replace(staged, image)
                    recovering = False
                    # The prior worker is no longer alive (we hold its lock).
                    try:
                        clear_job(staged.parent)
                    except (OSError, ValueError):
                        pass
            with decode(job_file(image, queue)) as decoded:
                if decoded.size != (r["width"], r["height"]):
                    continue
            records.append((queued, r))
        except (OSError, ValueError, KeyError, TypeError, GenerationError):
            if recovering:
                raise
            continue
    return [r for _, r in sorted(records, key=lambda pair: pair[0])]


def clear_job(job: Path, *, keep_marker: bool = False) -> None:
    plain(job)
    for path in job.rglob("*"):
        plain(path)
    if keep_marker:
        for path in job.iterdir():
            if path.name != "cancel.request":
                if path.is_dir():
                    shutil.rmtree(path)
                else:
                    path.unlink()
    else:
        shutil.rmtree(job)


def save_feedback(root: Path, feedback_id: str, action: str, *, toggle: bool = False) -> None:
    """Save a rating under the same cross-process lock as generation, without generating or pruning."""
    ident = canonical_id(feedback_id)
    if action not in ("like", "dislike", "clear", "favorite", "unfavorite"):
        raise ValueError("Invalid feedback action.")
    with worker_lock(root):
        history = history_at(root)
        record = next((r for r in history if r["id"] == ident), None)
        if record is None:
            raise ValueError("Wallpaper is no longer in history.")
        if action in ("favorite", "unfavorite"):
            record["favorite"] = not record["favorite"] if toggle and action == "favorite" else action == "favorite"
        else:
            record["rating"] = None if action == "clear" or (toggle and record["rating"] == action) else action
        atomic_json(root / "history.json", history)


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


def stage_references(root: Path, job: Path, settings: dict) -> list[Path]:
    if not settings["referenceConsent"]:
        raise ValueError("Reference consent is missing.")
    source = root / "references"
    plain(source)
    files = sorted(p for p in source.iterdir() if p.suffix.lower() in (".png", ".jpg", ".jpeg"))
    if not 1 <= len(files) <= MAX_PHOTOS:
        raise ValueError(f"Expected 1-{MAX_PHOTOS} reference images.")
    staged = directory(job / "references")
    refs = []
    for path in files:
        plain(path)
        if not path.is_file():
            raise ValueError("Invalid reference file.")
        dest = staged / (str(uuid4()) + path.suffix.lower())
        with path.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
        refs.append(dest)
    # Check exact bytes sent, not just original source filenames.
    if not consent_matches(settings, refs):
        raise ValueError("Reference consent no longer matches the files.")
    # A different handful each time: every photo gets its turn within the limit of the image tool.
    chosen = random.sample(refs, min(len(refs), PHOTOS_PER_IMAGE))
    for path in refs:
        if path in chosen:
            with decode(path):
                pass
        else:
            path.unlink()
    return chosen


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
        if mode == "feedback":
            try:
                save_feedback(root, feedback_id, rating)
            except (ValueError, KeyError, TypeError):
                return 1
            return 0
        with worker_lock(root):
            return _locked(root, director_file, generate, display_size, apply_wallpaper,
                           mode, job_id)
    except Busy:
        return 0 if mode == "scheduled" else 1
    except OSError:
        return 1


def _locked(root, director_file, generate, display_size, apply_wallpaper,
            mode, job_id):
    previous = ""
    job = None
    archived = None
    applied = False
    stage = "settings"
    status_owned = True
    recovery_pending = False

    def status(state, message, image):
        atomic_json(root / "status.json", {"jobId": job_id, "state": state,
                    "message": message, "updatedUtc": utcnow().isoformat(), "wallpaperFile": image})

    def prepare_one(id_, context, observations):
        nonlocal stage, recovery_pending
        stage = "reference consent or image validation"
        check_cancel(job)
        refs = stage_references(root, job, settings)
        size = display_size()
        if len(size) != 2 or any(type(n) is not int or not 1 <= n <= 65535 for n in size):
            raise ValueError("Invalid display dimensions.")
        director = director_file.read_text(encoding="utf-8-sig")
        prior = context[0].get("creativeRotation") if context else None
        recent = recent_context(context)
        creative = direction(director, datetime.now().date(), prior, glamour=settings["glamour"],
                             liking=preferences(context))
        recent_styles = [entry.get("style") or entry.get("plannedStyle")
                         for entry in recent[:4] if entry.get("style") or entry.get("plannedStyle")]
        visual = guidance(observations[:4], recent_styles=recent_styles)
        creative["text"] += "\n\n" + visual["text"]
        # Old records may lack both reported metadata and observed color statistics.
        # Recover observations from managed images, without changing history on disk.
        for record, entry in zip(context[:4], recent[:4]):
            if "visualObserved" not in entry:
                samples = history_signatures(queue if "queuedUtc" in record else archive, [record])
                if samples:
                    entry["visualObserved"] = samples[0]
        stage = "generation"
        started = time.monotonic()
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
        generated = utcnow()
        record = {"id": id_, "createdUtc": None, "queuedUtc": generated.isoformat(),
                  "sourceJobId": job_id, "concept": result.concept.strip(),
                  "imageFile": wallpaper_filename(id_, generated), "favorite": False, "rating": None,
                  "width": width, "height": height, "creativeRotation": creative["rotation"],
                  "generation": {"creativeMode": creative["creativeMode"], "presenceMode": creative["presenceMode"],
                                 "visualDirection": {k:v for k,v in visual.items() if k != "text"},
                                 "visualObserved": visual_observed,
                                 "directorPrompt": creative["text"],
                                 "directorVersion": hashlib.sha256(director.encode()).hexdigest(),
                                 "reportedImagePrompt": result.image_prompt, "style": result.style,
                                 "plannedImagePrompt": result.planned_image_prompt,
                                 "plannedStyle": result.planned_style,
                                 "generationSeconds": duration,
                                 "referenceCount": len(refs), "displayWidth": size[0], "displayHeight": size[1]}}
        stage = "prepared image persistence"
        directory(queue)
        target = queue / record["imageFile"]
        meta = queue / (id_ + ".json")
        if target.exists() or meta.exists():
            raise ValueError("Prepared image ID already used.")
        # Commit metadata first: a restart can recover the staged validated JPEG
        # if the process stops between these two atomic operations.
        atomic_json(meta, record)
        recovery_pending = True
        os.replace(validated, target)
        recovery_pending = False
        clear_job(job, keep_marker=True)
        return record

    try:
        settings = read_settings(root)
        if mode == "scheduled" and not settings["autoEnabled"]:
            return 0
        stage = "history"
        history = history_at(root)
        previous = history[0]["imageFile"] if history else ""
        due_now = mode != "scheduled" or due(settings, history, utcnow())
        queue, jobs, archive = root / "queue", root / "jobs", root / "wallpapers"
        queued = prepared_at(queue, jobs, history)
        if not due_now and len(queued) >= settings["prefetchCount"]:
            return 0
        status_owned = True
        stage = "job preparation"
        directory(jobs)
        directory(archive)
        candidate = jobs / job_id
        if any(r["id"] == job_id for r in history):
            return 0
        if not any(r["id"] == job_id for r in queued) and any(
                path.exists() or path.is_symlink()
                for ext in (".png", ".jpg")
                for path in (archive / (job_id + ext), *archive.glob("*_" + job_id + ext))):
            raise ValueError("Job ID already used.")
        candidate.mkdir(exist_ok=True)
        plain(candidate)
        if any(p.name != "cancel.request" for p in candidate.iterdir()):
            raise ValueError("Stale job directory.")
        job = candidate
        check_cancel(job)

        if due_now:
            if not queued:
                status("running", "Preparing generation.", previous)
                queued.append(prepare_one(job_id, history, history_signatures(archive, history)))
            stage = "wallpaper application"
            status("running", "Installing prepared wallpaper.", previous)
            item = queued[0]
            source = job_file(queue / item["imageFile"], queue)
            target = archive / item["imageFile"]
            if target.exists():
                # Crash after copying/applying but before committing history.
                plain(target)
                if target.read_bytes() != source.read_bytes():
                    raise ValueError("Prepared wallpaper conflicts with archive.")
            else:
                temporary = job / "install.jpg"
                shutil.copyfile(source, temporary)
                os.replace(temporary, target)
            archived = target
            check_cancel(job)
            apply_wallpaper(target)
            applied = True
            stage = "history persistence"
            record = {k: v for k, v in item.items() if k not in ("queuedUtc", "sourceJobId")}
            record["createdUtc"] = utcnow().isoformat()
            kept = retain([record, *history], settings["maxHistory"], record["id"])
            atomic_json(root / "history.json", kept)
            remove_old(archive, history, kept)
            history = kept
            previous = target.name
            clear_prepared(queue, item)
            queued.pop(0)
            status("succeeded", "Wallpaper installed.", previous)
        prepared = False
        while len(queued) < settings["prefetchCount"]:
            check_cancel(job)
            status("running", f"Preparing wallpaper {len(queued) + 1} of {settings['prefetchCount']} in advance.", previous)
            context = [*reversed(queued), *history]
            observations = [*history_signatures(queue, list(reversed(queued))),
                            *history_signatures(archive, history)]
            queued.append(prepare_one(str(uuid4()), context, observations))
            prepared = True
        if applied or prepared:
            lead = "Wallpaper installed." if applied else "Next wallpapers prepared."
            status("succeeded" if applied else "idle", f"{lead} {len(queued)} ready in advance.", previous)
        return 0
    except Exception as exc:
        cancelled = isinstance(exc, Cancelled) or (job is not None and (job / "cancel.request").exists())
        message = "Generation cancelled." if cancelled else f"Worker failed during {stage}."
        if isinstance(exc, (ProcessFailure, CodexRuntimeError)) and not cancelled:
            message = str(exc)
        elif isinstance(exc, GenerationError) and not cancelled:
            message = "Codex could not complete generation. No new wallpaper was installed."
        if applied:
            previous = archived.name
            if stage == "history persistence":
                message = "Wallpaper installed, but local state persistence failed. Prepared result retained."
            else:
                message = "Wallpaper installed. Preparing in advance was interrupted."
        if status_owned:
            try:
                if not previous and (root / "status.json").exists():
                    path = root / "status.json"
                    plain(path)
                    prior = json.loads(path.read_text(encoding="utf-8-sig")).get("wallpaperFile", "")
                    wallpaper_file_id(prior)
                    previous = prior
            except Exception:
                pass
            try:
                status("succeeded" if applied and stage != "history persistence" else
                       "cancelled" if cancelled else "failed", message, previous)
            except Exception:
                pass
        if applied and stage != "history persistence":
            return 0
        return 2 if cancelled else 1
    finally:
        if archived is not None and not applied:
            try:
                archived.unlink()
            except OSError:
                pass
        if job is not None and not recovery_pending:
            try:
                clear_job(job)
            except (OSError, ValueError):
                pass
