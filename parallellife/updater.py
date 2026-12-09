"""Noninteractive, fast-forward-only updates from the official Git checkout."""
from __future__ import annotations

from dataclasses import dataclass
from contextlib import contextmanager, ExitStack
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import zipfile

from . import dependency_path
from . import dependencies
from .processes import Busy, file_lock, hidden_process_options, windowless_python

REPOSITORY = "Bl0ck154/ParallelLife"
REMOTE_URLS = {
    "https://github.com/bl0ck154/parallellife",
    "git@github.com:bl0ck154/parallellife",
    "ssh://git@github.com/bl0ck154/parallellife",
}
SHA = re.compile(r"[0-9a-f]{40,64}\Z")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+\Z")


class UpdateError(Exception):
    pass


@dataclass(frozen=True)
class Update:
    state: str
    message: str
    current: str = ""
    target: str = ""
    version: str = ""
    automatic: bool | None = None
    dependencies_changed: bool = False


def git(root: Path, *args: str, timeout: int = 20) -> str:
    executable = shutil.which("git")
    if not executable:
        raise UpdateError("Git is not installed. Use a Git clone to enable updates.")
    env = dict(os.environ)
    env.update(GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="Never",
               GIT_SSH_COMMAND="ssh -o BatchMode=yes -o ConnectTimeout=10",
               SSH_ASKPASS_REQUIRE="never", GIT_ASKPASS="")
    # Ignore ambient repository redirection variables; use the actual app checkout.
    for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR"):
        env.pop(key, None)
    try:
        result = subprocess.run([executable, "-C", str(root), "-c", "core.askPass=", *args],
                                stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", errors="replace",
                                env=env, timeout=timeout, **hidden_process_options())
    except (OSError, subprocess.TimeoutExpired):
        raise UpdateError("Git is unavailable or the request timed out.") from None
    if result.returncode:
        # Never show raw Git output: it can contain private remote URLs.
        raise UpdateError("Git operation failed. Check your connection and existing GitHub access.")
    return result.stdout.strip()


def validate_checkout(root: Path, run=git) -> None:
    if not (root / ".git").exists():
        raise UpdateError("This is not a Git clone. Install from the repository to enable updates.")
    top = Path(run(root, "rev-parse", "--show-toplevel")).resolve()
    if top != root.resolve():
        raise UpdateError("The application is not the root of its Git checkout.")
    remote = run(root, "remote", "get-url", "origin").lower().rstrip("/").removesuffix(".git")
    if remote not in REMOTE_URLS:
        raise UpdateError("Updates are available only from the official ParallelLife repository.")
    if run(root, "branch", "--show-current") != "main":
        raise UpdateError("Switch to the main branch to enable automatic updates.")
    if run(root, "status", "--porcelain", "--untracked-files=all"):
        raise UpdateError("Local changes detected. Updates will not overwrite them.")


def auto_preference(root: Path, run=git) -> bool:
    try:
        return run(root, "config", "--local", "--type=bool", "--default=true", "--get", "parallellife.autoupdate") == "true"
    except UpdateError:
        return False


def set_auto(root: Path, enabled: bool, run=git) -> None:
    # Preference belongs to this checkout, not the legacy application data.
    validate_checkout(root, run)
    run(root, "config", "--local", "parallellife.autoupdate", "true" if enabled else "false")


def check(root: Path, run=git) -> Update:
    automatic = None
    try:
        validate_checkout(root, run)
        automatic = auto_preference(root, run)
        current = run(root, "rev-parse", "HEAD")
        # Fetch a specific branch, not arbitrary tags, without merging code.
        run(root, "fetch", "--no-tags", "origin", "refs/heads/main", timeout=40)
        target = run(root, "rev-parse", "FETCH_HEAD")
        if not SHA.fullmatch(current) or not SHA.fullmatch(target):
            raise UpdateError("Could not verify the update commit.")
        version = run(root, "show", target + ":VERSION")
        if not VERSION.fullmatch(version):
            raise UpdateError("The update does not contain a valid version.")
        if current == target:
            return Update("current", f"Version {version} is up to date.", current, target, version, automatic)
        if run(root, "merge-base", current, target) != current:
            raise UpdateError("Local history has diverged. No automatic merge will be performed.")
        changed = bool(run(root, "diff", "--name-only", current, target, "--", "requirements.txt"))
        message = f"Version {version} is available."
        if changed:
            message += " Dependencies will be prepared before installation."
        return Update("available", message, current, target, version, automatic, changed)
    except UpdateError as exc:
        return Update("unavailable", str(exc), automatic=automatic)


@contextmanager
def legacy_worker_guard():
    """Coordinate with the current Windows rollback worker's per-user mutex."""
    if os.name != "nt":
        yield
        return
    import csv
    import ctypes
    from ctypes import wintypes
    try:
        whoami = Path(os.environ["SystemRoot"]) / "System32" / "whoami.exe"
        result = subprocess.run([str(whoami), "/user", "/fo", "csv", "/nh"],
                                stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                errors="replace", timeout=5, **hidden_process_options())
        sid = next(csv.reader(result.stdout.splitlines()))[-1]
        if result.returncode or not re.fullmatch(r"S-\d+(?:-\d+)+", sid):
            raise ValueError()
    except (OSError, ValueError, KeyError, IndexError, StopIteration, subprocess.TimeoutExpired):
        raise UpdateError("Could not verify that the legacy worker is idle.") from None
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.ReleaseMutex.argtypes = [wintypes.HANDLE]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateMutexW(None, False, "Global\\ParallelLife-" + sid)
    if not handle:
        raise UpdateError("Could not lock the legacy wallpaper worker.")
    owned = False
    try:
        owned = kernel.WaitForSingleObject(handle, 0) in (0, 0x80)
        if not owned:
            raise UpdateError("Wallpaper generation is active. Try the update later.")
        yield
    finally:
        if owned:
            kernel.ReleaseMutex(handle)
        kernel.CloseHandle(handle)


def verify_target(root: Path, update: Update, run=git) -> None:
    """Verify the exact target in an isolated source tree before moving HEAD."""
    try:
        with tempfile.TemporaryDirectory(prefix="ParallelLife-update-") as directory:
            source = Path(directory).resolve()
            archive = source / "source.zip"
            run(root, "archive", "--format=zip", "--output=" + str(archive), update.target, timeout=40)
            with zipfile.ZipFile(archive) as bundle:
                bundle.extractall(source)
            if update.dependencies_changed:
                dependencies.prepare(root, source)
            else:
                packages = dependency_path(root, (source / "requirements.txt").read_bytes())
                dependencies.verify(source, packages if packages.is_dir() else None)
    except (OSError, ValueError, zipfile.BadZipFile, subprocess.SubprocessError):
        raise UpdateError("The new version could not be prepared or verified. The current version was kept.") from None


def install(root: Path, expected: Update, run=git, *, data_root: Path | None = None,
            python_active: bool = False) -> Update:
    try:
        if expected.state != "available" or not SHA.fullmatch(expected.target):
            raise UpdateError("No verified update is available.")
        # Re-fetch and re-check immediately before installation.
        fresh = check(root, run)
        if fresh.state != "available" or fresh.target != expected.target or fresh.current != expected.current:
            raise UpdateError("The checkout or available update changed. Check again.")
        with ExitStack() as stack:
            if data_root is not None:
                stack.enter_context(legacy_worker_guard())
                if python_active:
                    from .worker import worker_lock
                    try:
                        stack.enter_context(worker_lock(data_root))
                    except Busy:
                        raise UpdateError("Wallpaper generation is active. Try the update later.") from None
            validate_checkout(root, run)
            if run(root, "rev-parse", "HEAD") != fresh.current:
                raise UpdateError("The checkout changed. Check again.")
            verify_target(root, fresh, run)
            # Preparation can take time; recheck the user's checkout before changing it.
            validate_checkout(root, run)
            if run(root, "rev-parse", "HEAD") != fresh.current:
                raise UpdateError("The checkout changed during preparation. Check again.")
            run(root, "merge", "--ff-only", "--no-overwrite-ignore", fresh.target, timeout=40)
            if run(root, "rev-parse", "HEAD") != fresh.target:
                raise UpdateError("Could not confirm the installed revision.")
            # Old packages may still be mapped by this process; leave those until
            # the next maintenance pass running the new version.
            dependencies.prune(root)
        return Update("installed", f"Version {fresh.version} installed.",
                      fresh.current, fresh.target, fresh.version, fresh.automatic)
    except UpdateError as exc:
        return Update("unavailable", str(exc))
    except (OSError, ValueError):
        return Update("unavailable", "Could not safely install the update.")


@contextmanager
def ui_guard(root: Path):
    """The UI holds this checkout lock; unattended installation holds it too."""
    if not (root / ".git").exists():
        yield
        return
    with file_lock(root / ".parallellife-ui.lock"):
        yield


def unattended(root: Path, data_root: Path, run=git, *, python_active: bool = False) -> Update:
    """Install verified updates after a scheduled run, without starting a GUI."""
    if not auto_preference(root, run):
        return Update("skipped", "Automatic updates are disabled or unavailable.")
    expected = check(root, run)
    if not expected.automatic:
        return expected
    try:
        with ui_guard(root):
            if expected.state == "current":
                with ExitStack() as stack:
                    stack.enter_context(legacy_worker_guard())
                    if python_active:
                        from .worker import worker_lock
                        stack.enter_context(worker_lock(data_root))
                    dependencies.prune(root)
                return expected
            if expected.state != "available":
                return expected
            return install(root, expected, run, data_root=data_root, python_active=python_active)
    except Busy:
        return Update("skipped", "ParallelLife is open; its own updater will handle the update.")
    except (OSError, UpdateError):
        return Update("unavailable", "Could not coordinate with the open application or worker.")


def scheduled_update(root: Path, data_root: Path, *, python_active: bool = False) -> None:
    """Best effort: an update must not change the wallpaper worker's exit code."""
    from datetime import datetime, timezone
    from .worker import atomic_json, directory
    try:
        result = unattended(root, data_root, python_active=python_active)
        if result.state != "skipped":
            directory(data_root)
            atomic_json(data_root / "update-status.json",
                        {"state": result.state, "message": result.message,
                         "version": result.version, "updatedUtc": datetime.now(timezone.utc).isoformat()})
    except (OSError, ValueError, UpdateError):
        pass


def restart(root: Path, data_root: Path) -> None:
    executable = str(windowless_python(Path(sys.executable)))
    subprocess.Popen([executable, "-m", "parallellife", "ui", "--data-root", str(data_root)],
                     cwd=root, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=os.name != "nt",
                     **hidden_process_options())
