"""Quiet setup for a computer without opening the window, for example over SSH."""
from pathlib import Path

from .schedule import ScheduleError, configure, current_plan
from .state import SIGN_IN, consent_matches, fingerprint, read_settings
from .ui_model import import_references, references
from .worker import atomic_json, directory


def apply(root: Path, checkout: Path, *, photos=(), allow=False, daily=None, ahead=None, glamour=None,
          schedule=configure) -> dict:
    """The same data and rules as the Settings page: new photos always need permission again."""
    settings = read_settings(root)
    old = dict(settings)
    if daily == "sign-in":
        daily = SIGN_IN
    if daily not in (None, "off"):
        settings.update(autoEnabled=True, intervalHours=24, dailyTime=daily)
    elif daily == "off":
        settings["autoEnabled"] = False
    plan = current_plan(root, settings, checkout)  # rejects an invalid time before anything is changed
    if ahead is not None:
        settings["prefetchCount"] = ahead
    if glamour is not None:
        settings["glamour"] = glamour == "on"
    directory(root)
    if photos and import_references(root, [Path(photo).resolve() for photo in photos]):
        settings.update(referenceConsent=False, consentFingerprint="")
    paths = references(root)
    if allow:
        settings.update(referenceConsent=True, consentFingerprint=fingerprint(paths))
    atomic_json(root / "settings.json", settings)
    if daily is not None:
        try:
            schedule(plan, settings["autoEnabled"])
        except ScheduleError as exc:
            settings.update({key: old[key] for key in ("autoEnabled", "intervalHours", "dailyTime")})
            atomic_json(root / "settings.json", settings)
            raise ValueError(str(exc)) from None
    return {"ok": True, "photos": len(paths), "photosAllowed": bool(paths) and consent_matches(settings, paths),
            "daily": settings["dailyTime"] if settings["autoEnabled"] else "off",
            "ahead": settings["prefetchCount"], "glamour": "on" if settings["glamour"] else "off"}
