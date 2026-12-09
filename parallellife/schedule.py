"""Per-user scheduling plans for one Python worker; no system changes on import.

Installation is deliberately not exposed by the preview launcher until the
native generation gate and legacy-to-Python cutover are verified.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import os
import json
import plistlib
import re
import subprocess
import sys

from .processes import hidden_process_options, windowless_python

TASK = "ParallelLifePython"
LABEL = "io.parallellife.worker"
SERVICE = "parallellife-worker.service"
TIMER = "parallellife-worker.timer"


@dataclass(frozen=True)
class Schedule:
    executable: Path
    checkout: Path
    data_root: Path
    interval_hours: int
    daily_time: str

    def __post_init__(self):
        if self.interval_hours not in (6, 12, 24, 168):
            raise ValueError("Invalid schedule interval.")
        if not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", self.daily_time):
            raise ValueError("Invalid local schedule time.")
        for path in (self.executable, self.checkout, self.data_root):
            if not path.is_absolute() or any(ord(c) < 32 or ord(c) == 127 for c in str(path)):
                raise ValueError("Schedule requires ordinary absolute paths.")

    @property
    def argv(self) -> list[str]:
        return [str(self.executable), "-m", "parallellife", "worker",
                "--mode", "scheduled", "--data-root", str(self.data_root)]

    @property
    def hour_minute(self) -> tuple[int, int]:
        return tuple(map(int, self.daily_time.split(":")))


def mac_agent(plan: Schedule) -> bytes:
    hour, minute = plan.hour_minute
    calendar = {"Minute": minute}
    if plan.interval_hours == 24:
        calendar["Hour"] = hour
    return plistlib.dumps({
        "Label": LABEL, "ProgramArguments": plan.argv, "WorkingDirectory": str(plan.checkout),
        "RunAtLoad": True, "StartCalendarInterval": calendar,
        "ProcessType": "Background", "LimitLoadToSessionType": "Aqua",
    }, fmt=plistlib.FMT_XML)


def systemd_arg(value: str, *, expand_env: bool = True) -> str:
    # ExecStart is not a shell. Escape systemd quoting, specifiers and variable expansion.
    escaped = value.replace("\\", "\\\\").replace('"', '\\"').replace("%", "%%")
    return '"' + (escaped.replace("$", "$$") if expand_env else escaped) + '"'


def linux_units(plan: Schedule) -> dict[str, str]:
    hour, minute = plan.hour_minute
    calendar = f"*-*-* {hour:02}:{minute:02}:00" if plan.interval_hours == 24 else f"*-*-* *:{minute:02}:00"
    service = "\n".join((
        "# Managed by ParallelLife Python",
        "[Unit]", "Description=Generate ParallelLife wallpaper when due",
        "PartOf=graphical-session.target", "After=graphical-session.target",
        "Requisite=graphical-session.target", "",
        "[Service]", "Type=oneshot",
        "WorkingDirectory=" + systemd_arg(str(plan.checkout), expand_env=False),
        "ExecStart=" + " ".join(systemd_arg(a) for a in plan.argv),
        "TimeoutStartSec=15min", "",
    ))
    timer = "\n".join((
        "# Managed by ParallelLife Python", "[Unit]",
        "Description=Check ParallelLife wallpaper schedule", "PartOf=graphical-session.target",
        "After=graphical-session.target", "",
        "[Timer]", "OnCalendar=" + calendar, "OnActiveSec=15s", "Persistent=true",
        "Unit=" + SERVICE, "", "[Install]", "WantedBy=graphical-session.target", "",
    ))
    return {SERVICE: service, TIMER: timer}


def windows_args(plan: Schedule, enabled: bool) -> list[str]:
    script = Path(__file__).with_name("windows_schedule.ps1")
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    return [str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
            "-File", str(script), "-Action", "Enable" if enabled else "Disable",
            "-Python", str(plan.executable), "-Checkout", str(plan.checkout),
            "-DataRoot", str(plan.data_root), "-IntervalHours", str(plan.interval_hours),
            "-DailyTime", plan.daily_time]


def current_plan(data_root: Path, settings: dict, checkout: Path) -> Schedule:
    return Schedule(windowless_python(Path(sys.executable)), checkout, data_root, settings["intervalHours"], settings["dailyTime"])


def _run(args: list[str], *, allow_failure: bool = False) -> int:
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, timeout=30, check=False,
                                **hidden_process_options())
    except (OSError, subprocess.TimeoutExpired):
        raise ScheduleError("Native scheduler is unavailable.") from None
    if result.returncode and not allow_failure:
        raise ScheduleError("Native scheduler command failed.")
    return result.returncode


class ScheduleError(Exception):
    pass


def _snapshot(path: Path, owned) -> bytes | None:
    from .state import plain
    if not path.exists() and not path.is_symlink():
        return None
    plain(path)
    if not path.is_file() or path.stat().st_size > 65536:
        raise ScheduleError("Refusing to modify an unmanaged scheduler file.")
    data = path.read_bytes()
    if not owned(data):
        raise ScheduleError("Refusing to modify an unmanaged scheduler file.")
    return data


def _write(path: Path, data: bytes | None) -> None:
    from .worker import directory
    from .state import plain
    import tempfile
    directory(path.parent)
    if path.exists() or path.is_symlink():
        plain(path)
    if data is None:
        path.unlink(missing_ok=True)
        return
    fd, temp = tempfile.mkstemp(prefix=".parallellife-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def _owned_agent(data: bytes) -> bool:
    try:
        value = plistlib.loads(data)
        args = value.get("ProgramArguments", [])
        return value.get("Label") == LABEL and args[1:4] == ["-m", "parallellife", "worker"]
    except Exception:
        return False


def configure_mac(plan: Schedule, enabled: bool, *, home: Path, uid: int, runner=_run) -> None:
    path = home / "Library" / "LaunchAgents" / (LABEL + ".plist")
    domain = f"gui/{uid}"
    target = domain + "/" + LABEL
    launch = ["/bin/launchctl"]
    before = _snapshot(path, _owned_agent)
    loaded = runner([*launch, "print", target], allow_failure=True) == 0
    if loaded and before is None:
        raise ScheduleError("Refusing to replace an unmanaged loaded LaunchAgent.")
    if not enabled and before is None:
        return
    if loaded:
        runner([*launch, "bootout", target])
    try:
        _write(path, mac_agent(plan) if enabled else None)
        if enabled:
            runner([*launch, "bootstrap", domain, str(path)])
    except Exception as exc:
        try:
            _write(path, before)
            if loaded:
                runner([*launch, "bootstrap", domain, str(path)])
        except Exception:
            raise ScheduleError("LaunchAgent update failed and could not be fully restored.") from None
        raise ScheduleError("LaunchAgent update failed.") from exc


def configure_linux(plan: Schedule, enabled: bool, *, home: Path, runner=_run) -> None:
    from .desktop import gnome_supported
    if enabled and not gnome_supported():
        raise ScheduleError("Linux scheduling currently targets GNOME.")
    config = Path(os.environ.get("XDG_CONFIG_HOME") or home / ".config")
    if not config.is_absolute():
        config = home / ".config"
    folder = config / "systemd" / "user"
    paths = {name: folder / name for name in (SERVICE, TIMER)}
    owner = lambda data: data.startswith(b"# Managed by ParallelLife Python\n")
    before = {name: _snapshot(path, owner) for name, path in paths.items()}
    ctl = ["systemctl", "--user"]
    active = runner([*ctl, "is-active", "--quiet", TIMER], allow_failure=True) == 0
    registered = runner([*ctl, "is-enabled", "--quiet", TIMER], allow_failure=True) == 0
    if (active or registered) and not all(before.values()):
        raise ScheduleError("Refusing to modify an unmanaged timer.")
    if not enabled and not any(before.values()):
        return
    if enabled and runner([*ctl, "is-active", "--quiet", "graphical-session.target"], allow_failure=True):
        raise ScheduleError("No supported active graphical session.")
    if active or registered:
        runner([*ctl, "disable", "--now", TIMER])
    try:
        units = linux_units(plan) if enabled else {}
        for name, path in paths.items():
            _write(path, units[name].encode() if enabled else None)
        runner([*ctl, "daemon-reload"])
        if enabled:
            runner([*ctl, "enable", "--now", TIMER])
    except Exception as exc:
        try:
            runner([*ctl, "disable", "--now", TIMER], allow_failure=True)
            for name, path in paths.items():
                _write(path, before[name])
            runner([*ctl, "daemon-reload"])
            if registered:
                runner([*ctl, "enable", TIMER])
            if active:
                runner([*ctl, "start", TIMER])
        except Exception:
            raise ScheduleError("Systemd timer update failed and could not be fully restored.") from None
        raise ScheduleError("Systemd timer update failed.") from exc


def legacy_schedule(checkout: Path, data_root: Path, operation: str = "Apply", *, runner=subprocess.run) -> dict:
    """One Windows adapter for apply, inspection and repair of the current task."""
    script = checkout / "ConfigureSchedule.ps1"
    powershell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32/WindowsPowerShell/v1.0/powershell.exe"
    try:
        result = runner([str(powershell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "RemoteSigned",
                         "-File", str(script), "-DataRoot", str(data_root), "-Operation", operation],
                        stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
                        errors="replace", timeout=60, check=True, **hidden_process_options())
        return {} if operation == "Apply" else json.loads(result.stdout)
    except (OSError, ValueError, subprocess.SubprocessError):
        raise ScheduleError("Windows scheduler could not be inspected or configured.") from None


def schedule_summary(report: dict) -> str:
    state = report.get("state")
    message = {"off": "Automatic changes are off.", "missing": "Scheduled task is missing.",
               "stale": "Scheduled task needs repair.", "unmanaged": "A task with this name is not managed by ParallelLife.",
               "registered": "Scheduled task is registered.", "running": "Scheduled task is running."}.get(
                    state, "Scheduler status is unavailable.")
    if report.get("repaired"):
        message += " Repaired automatically."
    if report.get("nextRun"):
        message += " Next check: " + report["nextRun"][:16].replace("T", " ") + "."
    if report.get("lastResult") not in (None, 0, 267011, 267009):
        message += f" Last task result: {report['lastResult']}."
    return message


def configure(plan: Schedule, enabled: bool) -> None:
    import platform
    system = platform.system()
    if system == "Windows":
        _run(windows_args(plan, enabled))
    elif system == "Darwin":
        configure_mac(plan, enabled, home=Path.home(), uid=os.getuid())
    elif system == "Linux":
        configure_linux(plan, enabled, home=Path.home())
    else:
        raise ScheduleError("Unsupported operating system.")
