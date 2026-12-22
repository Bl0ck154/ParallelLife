"""Read existing v1 settings and preserve consent fingerprints across the migration."""
from datetime import datetime, timedelta, timezone
import hashlib
import json
from pathlib import Path
import re
import stat

DEFAULTS = {
    "schemaVersion": 1, "codexPath": "", "referenceConsent": False,
    "consentFingerprint": "", "autoEnabled": False, "intervalHours": 24,
    "dailyTime": "09:00", "maxHistory": 100, "creativeFreedom": True,
    "prefetchCount": 0, "glamour": False,
}


def plain(path: Path) -> None:
    for component in (path, *path.parents):
        info = component.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise ValueError("Symlinks and reparse points are not supported in managed data.")


def read_settings(root: Path) -> dict:
    path = root / "settings.json"
    values = DEFAULTS.copy()
    try:
        path.lstat()
    except FileNotFoundError:
        return values
    plain(path)
    raw = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw, dict):
        raise ValueError("Invalid settings object.")
    values.update(raw)
    if (type(values["schemaVersion"]) is not int or values["schemaVersion"] != 1
            or any(type(values[k]) is not bool for k in ("referenceConsent", "autoEnabled", "creativeFreedom", "glamour"))
            or any(not isinstance(values[k], str) for k in ("codexPath", "consentFingerprint", "dailyTime"))
            or type(values["intervalHours"]) is not int or values["intervalHours"] not in (6, 12, 24, 168)
            or not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", values["dailyTime"])
            or type(values["maxHistory"]) is not int or not 1 <= values["maxHistory"] <= 100
            or type(values["prefetchCount"]) is not int or not 0 <= values["prefetchCount"] <= 3):
        raise ValueError("Invalid settings values.")
    return values


# "When I sign in": the day starts before anyone gets up, so the first sign-in or unlock already shows a new picture.
SIGN_IN = "04:00"

MAX_PHOTOS = 50
PHOTOS_PER_IMAGE = 5  # the image tool inside Codex refuses more (MAX_EDIT_IMAGES)


def fingerprint(paths: list[Path]) -> str:
    """Match the original PowerShell uppercase SHA256-of-sorted-SHA256s format."""
    if not 1 <= len(paths) <= MAX_PHOTOS:
        raise ValueError(f"Expected 1 to {MAX_PHOTOS} reference files.")
    hashes = []
    for path in paths:
        plain(path)
        if not path.is_file() or path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
            raise ValueError("Expected an ordinary reference image file.")
        with path.open("rb") as stream:
            hashes.append(hashlib.file_digest(stream, "sha256").hexdigest().upper())
    return hashlib.sha256("\n".join(sorted(hashes)).encode("utf-8")).hexdigest().upper()


def consent_matches(settings: dict, paths: list[Path]) -> bool:
    expected = settings.get("consentFingerprint", "")
    return (settings.get("referenceConsent") is True
            and isinstance(expected, str) and re.fullmatch(r"[a-fA-F0-9]{64}", expected) is not None
            and fingerprint(paths) == expected.upper())


def timestamp(record: dict) -> datetime:
    value = datetime.fromisoformat(record["createdUtc"])
    if value.tzinfo is None:
        raise ValueError("History timestamp must include an offset.")
    return value


def due(settings: dict, history: list[dict], now: datetime) -> bool:
    if now.tzinfo is None:
        raise ValueError("Current time must include an offset.")
    if not settings["autoEnabled"]:
        return False
    last = max((timestamp(record) for record in history), default=None)
    interval = settings["intervalHours"]
    if interval == 24:
        local = now.astimezone()
        hour, minute = map(int, settings["dailyTime"].split(":"))
        slot = local.replace(hour=hour, minute=minute, second=0, microsecond=0)
        if local < slot:
            if last is None:
                return False
            slot -= timedelta(days=1)
        return last is None or last.astimezone().replace(tzinfo=None) < slot.replace(tzinfo=None)
    return last is None or now.astimezone(timezone.utc) - last.astimezone(timezone.utc) >= timedelta(hours=interval)
