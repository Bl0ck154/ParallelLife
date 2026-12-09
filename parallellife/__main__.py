"""One portable entrypoint; live worker activation waits for native verification."""
import argparse
import json
from pathlib import Path
import tempfile

from .runtime import RuntimeError, select_runtime
from .activation import active
from .paths import data_root


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command")
    check = commands.add_parser("check-codex", help="Check existing Codex sign-in without generation")
    check.add_argument("--codex-path", default="")
    doctor = commands.add_parser("doctor", help="Diagnose installed Codex and CLI flags without generation")
    doctor.add_argument("--codex-path", default="")
    smoke = commands.add_parser("smoke-codex", help="Owner-only synthetic online generation diagnostic")
    smoke.add_argument("--codex-path", default="")
    smoke.add_argument("--confirm-quota", action="store_true", help="Consent to one synthetic online image attempt")
    worker = commands.add_parser("worker", help="Shared worker (activation pending)")
    worker.add_argument("--mode", choices=["manual", "scheduled", "feedback"], default="manual")
    worker.add_argument("--data-root", type=Path, required=True)
    worker.add_argument("--job-id")
    worker.add_argument("--feedback-id")
    worker.add_argument("--rating", choices=["like","dislike","clear","favorite","unfavorite"])
    update = commands.add_parser("update-idle", help="Check and install an unattended update")
    update.add_argument("--data-root", type=Path, default=None)
    ui = commands.add_parser("ui", help="Open the shared Python interface")
    ui.add_argument("--data-root", type=Path, default=None)
    ui.add_argument("--check-ui", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    checkout = Path(__file__).resolve().parent.parent
    if args.command in ("doctor", "smoke-codex"):
        from .doctor import diagnose, synthetic_image
        result = (diagnose(args.codex_path) if args.command == "doctor" else
                  synthetic_image(args.codex_path, confirmed=args.confirm_quota))
        print(json.dumps(result, indent=2))
        return 0 if result["ok"] else 1
    if args.command in (None, "ui"):
        try:
            from .ui import launch
            return launch(getattr(args, "data_root", None) or data_root(), checkout, check_ui=getattr(args, "check_ui", False))
        except ImportError:
            print("Tkinter and Pillow are required. See docs/python-migration.md.")
            return 1
    if args.command == "update-idle":
        from .updater import scheduled_update
        scheduled_update(checkout, args.data_root or data_root(), python_active=active())
        return 0
    if args.command == "worker":
        # Cutover and native-image acceptance are explicit engineering gates.
        # This command must not modify legacy state or install tasks before then.
        if not active():
            print("Python worker is not activated: native image isolation and legacy cutover are pending.")
            return 1
        from .worker import run
        from .bridge import generate
        from .desktop import display_size, apply_wallpaper
        # Coordinate with any already-running Windows worker during cutover.
        from .updater import legacy_worker_guard, UpdateError
        try:
            with legacy_worker_guard():
                result = run(args.data_root, director_file=checkout / "Director.md", generate=generate,
                             display_size=display_size, apply_wallpaper=apply_wallpaper, mode=args.mode,
                             job_id=args.job_id, feedback_id=args.feedback_id, rating=args.rating)
        except UpdateError as exc:
            print(str(exc))
            return 0 if args.mode == "scheduled" else 1
        if args.mode == "scheduled":
            from .updater import scheduled_update
            scheduled_update(checkout, args.data_root, python_active=True)
        return result
    with tempfile.TemporaryDirectory(prefix="ParallelLife-probe-") as directory:
        try:
            selected = select_runtime(cwd=Path(directory).resolve(), explicit=args.codex_path)
        except RuntimeError as exc:
            print(json.dumps({"ok": False, "code": exc.code, "message": str(exc)}))
            return 1
        print(json.dumps({"ok": True, "version": selected.version, "store": selected.store,
                          "executable": str(selected.executable), "codexHome": str(selected.codex_home)}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
