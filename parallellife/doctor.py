"""Owner-workstation diagnostics. No credential reads or legacy data mutations."""
from __future__ import annotations

import os
from pathlib import Path
import platform
import subprocess
import tempfile

from .processes import hidden_process_options

from .runtime import Runtime, RuntimeError, select_runtime


def capabilities(runtime: Runtime, cwd: Path) -> dict:
    try:
        result = subprocess.run([str(runtime.executable), "exec", "--help"], cwd=cwd,
                                env=runtime.environment(), stdin=subprocess.DEVNULL,
                                capture_output=True, timeout=15, check=False,
                                encoding="utf-8", errors="replace", text=True,
                                **hidden_process_options())
        flags = ("--ignore-user-config", "--ignore-rules", "--strict-config", "--json",
                 "--ephemeral", "--output-schema", "--output-last-message", "--image")
        found = [flag for flag in flags if flag in result.stdout]
        return {"ok": result.returncode == 0 and len(found) == len(flags),
                "missingFlags": [flag for flag in flags if flag not in found]}
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "code": "help_unavailable"}


def diagnose(explicit: str = "", *, selector=select_runtime, check=capabilities) -> dict:
    report = {"os": platform.system(), "candidates": [],
              "nativeImageIsolationVerified": False, "liveGenerationAttempted": False}
    with tempfile.TemporaryDirectory(prefix="ParallelLife-doctor-") as directory:
        cwd = Path(directory).resolve()
        try:
            runtime = selector(cwd=cwd, explicit=explicit, report=report["candidates"])
        except RuntimeError as exc:
            return {**report, "ok": False, "code": exc.code, "message": str(exc)}
        result = check(runtime, cwd)
        return {**report, "ok": result["ok"], "authOk": True,
                "selected": {"executable": str(runtime.executable), "version": runtime.version,
                             "store": runtime.store, "codexHome": str(runtime.codex_home)},
                "cliCapabilities": result}


def synthetic_image(explicit: str = "", *, confirmed: bool = False,
                    selector=select_runtime, protocol=None) -> dict:
    """One explicit, synthetic online smoke. Never open the user's reference folder."""
    if not confirmed:
        return {"ok": False, "code": "confirmation_required", "liveGenerationAttempted": False}
    from PIL import Image, ImageDraw
    from .bridge import ProcessFailure, _native_protocol, run_process
    from .images import decode
    attempted = False
    report = {"nativeImageIsolationVerified": False, "personalPhotosUsed": False,
              "wallpaperApplied": False}
    with tempfile.TemporaryDirectory(prefix="ParallelLife-synthetic-") as directory:
        job = Path(directory).resolve()
        try:
            runtime = selector(cwd=job, explicit=explicit)
            report["version"] = runtime.version
            report["store"] = runtime.store
            path = job / "reference.png"
            with Image.new("RGB", (256, 256), "#e8d9b8") as image:
                draw = ImageDraw.Draw(image)
                draw.rectangle((30, 30, 225, 225), fill="#1e5682")
                draw.ellipse((70, 70, 185, 185), fill="#f3a43b")
                image.save(path)
            attempted = True
            invoke = protocol or _native_protocol
            result = invoke(runtime, job, [path],
                            "Create a simple abstract landscape from this synthetic geometric reference. "
                            "This is a diagnostic only, not a personal wallpaper.",
                            [], (1600, 900), runner=run_process, timeout=300)
            with decode(result.image) as image:
                width, height = image.size
            return {**report, "ok": True, "liveGenerationAttempted": True,
                    "imageSize": [width, height],
                    "note": "Native image output validated; unrelated-file isolation is not yet proven."}
        except RuntimeError as exc:
            return {**report, "ok": False, "code": exc.code, "liveGenerationAttempted": attempted,
                    "message": str(exc)}
        except ProcessFailure as exc:
            return {**report, "ok": False, "code": "native_smoke_failed",
                    "liveGenerationAttempted": attempted, "diagnostic": exc.diagnostic(),
                    "message": str(exc)}
        except Exception:
            return {**report, "ok": False, "code": "native_smoke_failed",
                    "liveGenerationAttempted": attempted,
                    "message": "Native synthetic generation failed. No personal reference was submitted."}
