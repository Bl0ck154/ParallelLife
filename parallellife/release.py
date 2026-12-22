"""Updates for the installed Windows edition: the next installer from the official release.

A source checkout updates through Git (updater.py). The installed edition has no Git, so it
downloads the released installer, checks it against the SHA-256 GitHub publishes for that
asset and lets it replace the application once this process has exited.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time

from .processes import Busy, hidden_process_options
from .updater import REPOSITORY, VERSION, Update, UpdateError

ASSET = "ParallelLife-Setup.exe"
API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
DOWNLOADS = f"https://github.com/{REPOSITORY}/releases/download/"
DIGEST = re.compile(r"sha256:([0-9a-f]{64})\Z")
RETRY_SECONDS = 24 * 3600


def installed(root: Path) -> bool:
    return (root / "python" / "pythonw.exe").is_file() and not (root / ".git").exists()


def folder(root: Path) -> Path:
    return root / ".update"


def auto_preference(root: Path) -> bool:
    return not (root / ".updates-off").exists()


def set_auto(root: Path, enabled: bool) -> None:
    marker = root / ".updates-off"
    try:
        marker.unlink(missing_ok=True) if enabled else marker.touch()
    except OSError:
        raise UpdateError("Could not save the update preference.") from None


def fetch(url: str, target: Path, *, timeout: int) -> None:
    """Windows' own curl uses the system certificate store, so no TLS library is bundled."""
    curl = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "curl.exe"
    try:
        subprocess.run([str(curl), "--fail", "--silent", "--location", "--proto", "=https",
                        "--max-time", str(timeout), "--max-filesize", "200000000",
                        "--user-agent", "ParallelLife", "--output", str(target), url],
                       stdin=subprocess.DEVNULL, capture_output=True, timeout=timeout + 10,
                       check=True, **hidden_process_options())
    except (OSError, subprocess.SubprocessError):
        raise UpdateError("Could not reach GitHub. Check your connection.") from None


def number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def latest(fetch=fetch) -> tuple[str, str, str]:
    """Version, download address and SHA-256; the last two are empty until the asset is published."""
    with tempfile.TemporaryDirectory(prefix="ParallelLife-release-") as directory:
        path = Path(directory) / "release.json"
        fetch(API, path, timeout=30)
        try:
            release = json.loads(path.read_text(encoding="utf-8"))
            version = str(release["tag_name"]).removeprefix("v")
            assets = {asset["name"]: asset for asset in release["assets"]}
            asset = assets.get(ASSET)
            url = str(asset["browser_download_url"]) if asset else ""
            digest = DIGEST.fullmatch(str(asset.get("digest"))) if asset else None
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            raise UpdateError("GitHub returned an unexpected answer.") from None
    if not VERSION.fullmatch(version):
        raise UpdateError("The update does not contain a valid version.")
    if not asset:
        return version, "", ""
    if not url.startswith(DOWNLOADS) or not digest:
        raise UpdateError("The update could not be verified.")
    return version, url, digest[1]


def recently_attempted(root: Path, version: str) -> bool:
    marker = folder(root) / "attempted"
    try:
        return (marker.read_text(encoding="utf-8") == version
                and time.time() - marker.stat().st_mtime < RETRY_SECONDS)
    except OSError:
        return False


def check(root: Path, fetch=fetch) -> Update:
    automatic = auto_preference(root)
    try:
        current = (root / "VERSION").read_text(encoding="utf-8").strip()
        version, url, digest = latest(fetch)
        if number(version) <= number(current):
            shutil.rmtree(folder(root), ignore_errors=True)
            return Update("current", f"Version {current} is up to date.", current, version=current, automatic=automatic)
        if not url:
            return Update("current", f"Version {version} is being published. It will be offered shortly.",
                          current, version=current, automatic=automatic)
        message = f"Version {version} is available."
        if automatic and recently_attempted(root, version):
            # An installer that could not finish must not restart the application in a loop.
            automatic = None
            message += " The last automatic installation did not finish; select Update and restart to try again."
        return Update("available", message, current, digest, version, automatic)
    except UpdateError as exc:
        return Update("unavailable", str(exc), automatic=automatic)
    except (OSError, ValueError):
        return Update("unavailable", "Could not read the installed version.", automatic=automatic)


def prepare(root: Path, expected: Update, data_root: Path | None, fetch=fetch) -> Update:
    """Download and verify the installer. Nothing in the application changes yet."""
    try:
        if expected.state != "available":
            raise UpdateError("No verified update is available.")
        version, url, digest = latest(fetch)
        if (version, digest) != (expected.version, expected.target):
            raise UpdateError("The available update changed. Check again.")
        target = folder(root)
        target.mkdir(exist_ok=True)
        partial = target / (ASSET + ".part")
        fetch(url, partial, timeout=900)
        with partial.open("rb") as stream:
            actual = hashlib.file_digest(stream, "sha256").hexdigest()
        if actual != digest:
            partial.unlink()
            raise UpdateError("The downloaded update is damaged and was discarded.")
        if data_root is not None:
            from .worker import worker_lock
            try:
                with worker_lock(data_root):
                    pass
            except Busy:
                raise UpdateError("Wallpaper generation is active. Try the update later.") from None
        os.replace(partial, target / ASSET)
        (target / "attempted").write_text(version, encoding="utf-8")
        return Update("installed", f"Version {version} is downloaded and is being installed.",
                      expected.current, digest, version, expected.automatic)
    except UpdateError as exc:
        return Update("unavailable", str(exc))
    except (OSError, ValueError):
        return Update("unavailable", "Could not safely install the update.")


def start(root: Path, *, reopen: bool) -> None:
    """Hand over to the installer. It waits for this process to exit before changing files."""
    args = [str(folder(root) / ASSET), "/SILENT" if reopen else "/VERYSILENT", "/SUPPRESSMSGBOXES",
            "/NORESTART", "/UPDATE=1", "/DIR=" + str(root)]
    if reopen:
        args.append("/REOPEN=1")
    subprocess.Popen(args, cwd=tempfile.gettempdir(), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
