"""Resolve a locally installed, already signed-in Codex CLI without handling credentials."""
from __future__ import annotations

import os
import platform
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping

from .processes import hidden_process_options

MIN_VERSION = (0, 163, 0)
STORES = ("auto", "file", "keyring")
BLOCKED_ENV = {
    "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "OPENAI_API_BASE",
    "CODEX_ACCESS_TOKEN", "OPENAI_IDENTITY_TOKEN_FILE", "CODEX_IDENTITY_TOKEN_FILE",
}


class RuntimeError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Runtime:
    executable: Path
    codex_home: Path
    store: str
    version: str

    def environment(self, environ: Mapping[str, str] | None = None) -> dict[str, str]:
        source = os.environ if environ is None else environ
        return {**{k: v for k, v in source.items() if k.upper() not in BLOCKED_ENV},
                "CODEX_HOME": str(self.codex_home)}

    @property
    def auth_args(self) -> tuple[str, str]:
        return ("-c", f'cli_auth_credentials_store="{self.store}"')


def codex_home(environ: Mapping[str, str], home: Path, system: str) -> Path:
    value = environ.get("CODEX_HOME")
    if not value and system == "Windows" and os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
                value, kind = winreg.QueryValueEx(key, "CODEX_HOME")
                if kind == winreg.REG_EXPAND_SZ:
                    value = winreg.ExpandEnvironmentStrings(value)
        except FileNotFoundError:
            pass
    path = Path(value).expanduser() if value else home / ".codex"
    if not path.is_absolute():
        raise RuntimeError("invalid_home", "CODEX_HOME must be an absolute path.")
    return path


def _windows_appx_roots(env: Mapping[str, str]) -> list[Path]:
    """Query registered packages of the current user, not protected-folder scans."""
    if os.name != "nt":
        return []
    powershell = Path(env.get("SystemRoot") or r"C:\Windows") / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    script = ("[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false); "
              "Get-AppxPackage -Name OpenAI.Codex -ErrorAction SilentlyContinue | "
              "ForEach-Object { $_.InstallLocation }")
    try:
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive", "-Command", script],
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=8,
                                text=True, encoding="utf-8", errors="replace", check=False,
                                **hidden_process_options())
        if result.returncode:
            return []
        return [Path(line.strip()) for line in result.stdout.splitlines()
                if line.strip() and Path(line.strip()).is_absolute()]
    except (OSError, subprocess.TimeoutExpired):
        return []


_SHIM_TARGET = re.compile(r"""([^"'\s]*?node_modules[\\/]@openai[\\/]codex)[\\/]""", re.IGNORECASE)
_SHIM_BASE = re.compile(r"^(?:%~?dp0%?|\$\{?basedir\}?|\$PSScriptRoot)[\\/]*", re.IGNORECASE)


def _shim_packages(directory: Path) -> list[Path]:
    """Locate the @openai/codex package folders referenced by a Node package-manager shim.

    Only the shim's text is read, to find a path that is then probed like any other
    candidate; nothing is executed and no credentials are involved."""
    found: list[Path] = []
    for shim in ("codex.cmd", "codex.ps1", "codex"):
        path = directory / shim
        try:
            if not path.is_file() or path.stat().st_size > 65536:
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        # npm and nvm-windows keep node_modules next to the shim.
        found.append(directory / "node_modules" / "@openai" / "codex")
        for match in _SHIM_TARGET.finditer(text):
            relative = _SHIM_BASE.sub("", match.group(1)).replace("\\", "/")
            package = Path(os.path.normpath(relative if Path(relative).is_absolute() else directory / relative))
            if package.is_absolute() and package not in found:
                found.append(package)
    return found


def candidates(explicit: str = "", *, environ: Mapping[str, str] | None = None,
               home: Path | None = None, system: str | None = None) -> list[Path]:
    env = os.environ if environ is None else environ
    home = Path.home() if home is None else home
    system = platform.system() if system is None else system
    windows = system == "Windows"
    name = "codex.exe" if windows else "codex"
    if explicit:
        path = Path(explicit).expanduser()
        if not path.is_absolute() or path.name.lower() != name or not path.is_file():
            raise RuntimeError("not_found", f"Select an installed absolute {name} executable.")
        return [path]

    paths: list[Path] = []
    # Recent desktop builds can point directly at their registered MSIX runtime.
    configured = env.get("CODEX_CLI_PATH")
    if configured:
        path = Path(configured)
        if path.is_absolute() and path.name.lower() == name:
            paths.append(path)
    registered: list[Path] = []
    if windows:
        registered = [root / "app" / "resources" / name for root in _windows_appx_roots(env)]
        paths.extend(registered)
        local = Path(env.get("LOCALAPPDATA") or home / "AppData" / "Local")
        cache = local / "OpenAI" / "Codex" / "bin"
        paths.append(cache / name)
        try:
            children = sorted((p for p in cache.iterdir() if p.is_dir() and not p.name.startswith(".")),
                              key=lambda p: p.stat().st_mtime, reverse=True)
            paths.extend(p / name for p in children)
        except OSError:
            pass
        paths.append(local / "Programs" / "OpenAI" / "Codex" / "bin" / name)
        paths.append(local / "Microsoft" / "WinGet" / "Links" / name)
        npm = Path(env.get("APPDATA") or home / "AppData" / "Roaming") / "npm"
        arch = (env.get("PROCESSOR_ARCHITEW6432") or env.get("PROCESSOR_ARCHITECTURE", "")).upper()
        suffix = "arm64" if arch == "ARM64" else "x64"
        target = "aarch64-pc-windows-msvc" if suffix == "arm64" else "x86_64-pc-windows-msvc"
        package = f"codex-win32-{suffix}"
        # The default npm prefix, then every package a PATH shim points to (nvm-windows,
        # pnpm, a custom npm prefix): those install only a codex.cmd shim, not codex.exe.
        packages = [npm / "node_modules" / "@openai" / "codex"]
        for directory in env.get("PATH", "").split(os.pathsep):
            if directory and Path(directory).is_absolute():
                packages.extend(_shim_packages(Path(directory)))
        for codex in packages:
            for base in (codex.parent / package,
                         codex / "node_modules" / "@openai" / package,
                         codex):
                paths.append(base / "vendor" / target / "bin" / name)
    elif system == "Darwin":
        paths.extend(p / app / "Contents" / "Resources" / name
                     for p in (Path("/Applications"), home / "Applications")
                     for app in ("Codex.app", "ChatGPT.app"))
    # Standard CLI installations work without the desktop app.
    for directory in env.get("PATH", "").split(os.pathsep):
        if directory and Path(directory).is_absolute():
            paths.append(Path(directory) / name)
    paths.extend((home / ".local" / "bin" / name, home / ".codex" / "bin" / name))
    if not windows:
        paths.extend(Path(p) / name for p in ("/usr/local/bin", "/opt/homebrew/bin", "/usr/bin"))
    result: list[Path] = []
    seen: set[str] = set()
    for path in paths:
        try:
            # MSIX may deny path-resolution or metadata access to a registered
            # binary. A probe will report that failure; do not alter ACLs.
            key = os.path.normcase(str(path)) if path in registered else os.path.normcase(str(path.resolve(strict=False)))
            if key not in seen and (path in registered or (path.is_file() and (windows or os.access(path, os.X_OK)))):
                result.append(path)
                seen.add(key)
        except OSError:
            continue
    return result


@dataclass(frozen=True)
class Probe:
    code: int
    output: str


def _probe(executable: Path, args: tuple[str, ...], env: dict[str, str], cwd: Path) -> Probe:
    try:
        result = subprocess.run([str(executable), *args], cwd=cwd, env=env,
                                stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
                                check=False, text=True, encoding="utf-8", errors="replace",
                                **hidden_process_options())
    except (OSError, subprocess.TimeoutExpired):
        raise RuntimeError("probe_failed", "Codex local status check failed.") from None
    # Return only recognized status strings; never expose raw diagnostics.
    output = (result.stdout + "\n" + result.stderr).strip()
    if args == ("--version",):
        safe = output if re.fullmatch(r"codex-cli \d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?", output) else ""
    else:
        matches = [line.strip() for line in output.splitlines()
                   if line.strip() in {"Logged in using ChatGPT", "Not logged in"}]
        safe = matches[0] if len(matches) == 1 else ""
        if not matches and any(line.startswith("Logged in using ") for line in output.splitlines()):
            safe = "Other login"
    return Probe(result.returncode, safe)


def select_runtime(*, cwd: Path, explicit: str = "", environ: Mapping[str, str] | None = None,
                   home: Path | None = None, system: str | None = None,
                   probe: Callable = _probe, report: list[dict] | None = None) -> Runtime:
    env = os.environ if environ is None else environ
    home = Path.home() if home is None else home
    system = platform.system() if system is None else system
    root = codex_home(env, home, system)
    last = RuntimeError("not_found", "Codex is not installed on this computer. Install Codex to generate wallpapers.")
    for executable in candidates(explicit, environ=env, home=home, system=system):
        entry = {"executable": str(executable), "version": None, "checks": []}
        if report is not None:
            report.append(entry)
        base = Runtime(executable, root, "auto", "")
        clean = base.environment(env)
        try:
            version = probe(executable, ("--version",), clean, cwd)
            match = re.fullmatch(r"codex-cli (\d+)\.(\d+)\.(\d+)(-[0-9A-Za-z.-]+)?", version.output)
            if (version.code or not match or tuple(map(int, match.groups()[:3])) < MIN_VERSION
                    or (tuple(map(int, match.groups()[:3])) == MIN_VERSION and match[4])):
                entry["result"] = "unsupported"
                last = RuntimeError("unsupported", "Use a compatible Codex CLI (0.163.0 or newer).")
                continue
            entry["version"] = version.output
            for store in STORES:
                runtime = Runtime(executable, root, store, version.output)
                status = probe(executable, (*runtime.auth_args, "login", "status"), clean, cwd)
                recognized = {"Logged in using ChatGPT": "chatgpt", "Not logged in": "not_logged_in",
                              "Other login": "other_login"}.get(status.output, "unrecognized")
                entry["checks"].append({"store": store, "status": recognized, "exitCode": status.code})
                if status.code == 0 and status.output == "Logged in using ChatGPT":
                    entry["result"] = "selected"
                    return runtime
                if status.output == "Other login":
                    raise RuntimeError("other_login", "The selected Codex login is not ChatGPT; no API fallback.")
                if status.output != "Not logged in":
                    raise RuntimeError("probe_failed", "Codex could not verify its existing login.")
            entry["result"] = "login_missing"
            last = RuntimeError("login_missing", "Codex on this computer is installed but does not work yet. Open Codex itself and make sure it answers.")
        except RuntimeError as exc:
            entry["result"] = exc.code
            if exc.code == "other_login":
                raise
            last = exc
    raise last
