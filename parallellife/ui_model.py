"""Pure, testable UI data helpers."""
from pathlib import Path
import hashlib
import shutil
from uuid import uuid4
from .state import MAX_PHOTOS, consent_matches, fingerprint, plain
from .worker import canonical_id, directory, wallpaper_file_id
from .images import decode

def references(root: Path) -> list[Path]:
    folder = root / "references"
    if not folder.exists() and not folder.is_symlink():
        return []
    plain(folder)
    return sorted(p for p in folder.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))


def import_references(root: Path, selected: list[Path]) -> int:
    """Import explicit local selections without overwriting existing reference files."""
    existing = references(root)

    def digest(path):
        plain(path)
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").digest()

    hashes = {digest(path) for path in existing}
    additions = []
    for path in selected:
        if path.suffix.lower() not in (".jpg", ".jpeg", ".png"):
            raise ValueError("Reference photos must be JPG or PNG.")
        checksum = digest(path)
        if checksum in hashes:
            continue
        try:
            with decode(path):
                pass
        except (OSError, ValueError):
            raise ValueError(f"{path.name} could not be read as a photo. Nothing was added.") from None
        hashes.add(checksum)
        additions.append(path)
    if len(existing) + len(additions) > MAX_PHOTOS:
        raise ValueError(f"ParallelLife keeps up to {MAX_PHOTOS} photos. Nothing was added.")
    if not additions:
        return 0
    folder = directory(root / "references")
    created = []
    try:
        for path in additions:
            target = folder / path.name
            if target.exists() or target.is_symlink():
                target = folder / (str(uuid4()) + path.suffix.lower())
            with target.open("xb") as dest:
                created.append(target)
                with path.open("rb") as source:
                    shutil.copyfileobj(source, dest)
    except OSError:
        for target in created:
            target.unlink(missing_ok=True)
        raise
    return len(created)


def remove_reference(root: Path, settings: dict, path: Path) -> dict:
    """Delete one managed copy. Permission given for all photos still covers the remaining ones."""
    paths = references(root)
    if path not in paths:
        raise ValueError("This photo is no longer in the folder.")
    allowed = len(paths) <= MAX_PHOTOS and consent_matches(settings, paths)
    plain(path)
    path.unlink()
    rest = [other for other in paths if other != path]
    return {**settings, "referenceConsent": bool(allowed and rest),
            "consentFingerprint": fingerprint(rest) if allowed and rest else ""}


def gallery_image(root: Path, record: dict) -> Path:
    ident = canonical_id(record["id"])
    filename = record["imageFile"]
    if wallpaper_file_id(filename) != ident:
        raise ValueError("Invalid gallery path.")
    path = root / "wallpapers" / filename
    plain(path)
    if not path.is_file():
        raise ValueError("Gallery image is missing.")
    return path


def record_details(record: dict) -> str:
    fields = [record["concept"], f'{record["createdUtc"]} | {record["width"]} × {record["height"]}',
              "Favorite" if record["favorite"] else "", record["rating"] or ""]
    metadata = record.get("generation")
    if isinstance(metadata, dict):
        for label, key in (("Reported image prompt (not independently verified)", "reportedImagePrompt"),
                           ("Creative instructions", "directorPrompt")):
            value = metadata.get(key)
            if isinstance(value, str) and value:
                fields += [label + ":", value]
        if isinstance(metadata.get("generationSeconds"), (float, int)):
            fields.append(f'Generation: {metadata["generationSeconds"]} s')
    return "\n\n".join(str(v) for v in fields if v)




def diagnostic_summary(report: dict, synthetic: bool = False) -> str:
    if report.get("ok"):
        if synthetic:
            size = report.get("imageSize", [])
            if len(size) == 2:
                return f"Synthetic image received: {size[0]} × {size[1]}."
            return "Synthetic image test passed."
        selected = report.get("selected", {})
        return f"Ready · {selected.get('version', '')} · {selected.get('store', '')}"
    if report.get("authOk"):
        return "This Codex version lacks required features. Update Codex on this computer."
    return str(report.get("message") or report.get("code") or "Codex diagnostic failed.")[:400]


def image_prompt(record: dict) -> str:
    """The scene prompt sent to the image tool, without the app's own instructions."""
    meta = record.get("generation")
    value = meta.get("reportedImagePrompt") if isinstance(meta, dict) else None
    return value.strip() if isinstance(value, str) and value.strip() else ""


def caption_meta(record: dict) -> str:
    from datetime import datetime
    stamp = datetime.fromisoformat(record["createdUtc"].replace("Z", "+00:00")).astimezone().strftime("%d %b %Y, %H:%M")
    parts = [stamp, f'{record["width"]} × {record["height"]}']
    if record.get("favorite"):
        parts.append("★ Favorite")
    if record.get("rating") in ("like", "dislike"):
        parts.append({"like": "Liked", "dislike": "Disliked"}[record["rating"]])
    return "   ·   ".join(parts)


def gallery_sections(record: dict) -> dict[str, str]:
    from datetime import datetime
    stamp = datetime.fromisoformat(record["createdUtc"]).astimezone().strftime("%d %b %Y, %H:%M")
    overview = f'{record["concept"]}\n\nCreated: {stamp}   ·   {record["width"]} × {record["height"]}'
    if record.get("favorite"):
        overview += "   ·   Favorite"
    if record.get("rating"):
        overview += "   ·   " + record["rating"].capitalize()
    meta = record.get("generation")
    if not isinstance(meta, dict):
        meta = {}
    fields = []
    for label, key in (("Creative direction", "creativeMode"), ("Subject prominence", "presenceMode"),
                       ("Generation time (seconds)", "generationSeconds"), ("Reference photos", "referenceCount")):
        if meta.get(key) is not None:
            fields.append(f"{label}: {meta[key]}")
    if meta.get("displayWidth") and meta.get("displayHeight"):
        fields.append(f'Display: {meta["displayWidth"]} × {meta["displayHeight"]}')
    fields.append(f'File: {record["imageFile"]}')
    if meta.get("directorVersion"):
        fields.append(f'Director revision: {str(meta["directorVersion"])[:12]}')
    prompts = "\n\n".join(label + "\n" + str(meta[key]) for label,key in
        (("Reported image prompt (not independently verified)", "reportedImagePrompt"),
         ("Creative instructions", "directorPrompt")) if meta.get(key))
    return {"overview": overview, "generation": "\n".join(fields), "prompts": prompts or "No prompt recorded."}
