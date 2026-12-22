"""One portable entrypoint for generation, scheduling, updates and diagnostics."""
import argparse
import json
from pathlib import Path
import tempfile

from .runtime import RuntimeError, select_runtime
from .paths import data_root
from .processes import installing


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
    worker = commands.add_parser("worker", help="Shared wallpaper worker")
    worker.add_argument("--mode", choices=["manual", "scheduled", "feedback"], default="manual")
    worker.add_argument("--data-root", type=Path, required=True)
    worker.add_argument("--job-id")
    worker.add_argument("--feedback-id")
    worker.add_argument("--rating", choices=["like","dislike","clear","favorite","unfavorite"])
    setup = commands.add_parser("setup", help="Set up photos, daily change and preferences without opening a window")
    setup.add_argument("--data-root", type=Path, default=None)
    setup.add_argument("--photo", type=Path, action="append", default=[], help="Reference photo to add; repeat for several")
    setup.add_argument("--allow-photos", action="store_true",
                       help="Allow Codex to send the current reference photos to its online generation service")
    setup.add_argument("--daily", metavar="HH:MM", help="Change the wallpaper every day from this time; "
                       "'sign-in' has a new one ready when you sign in or unlock the computer; 'off' stops it")
    setup.add_argument("--ahead", type=int, choices=range(4), help="Wallpapers to prepare in advance")
    setup.add_argument("--glamour", choices=["on", "off"], help=argparse.SUPPRESS)
    ui = commands.add_parser("ui", help="Open the shared Python interface")
    ui.add_argument("--data-root", type=Path, default=None)
    ui.add_argument("--check-ui", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    # Setup only writes personal settings, and the installer itself runs it as its last step.
    if args.command != "setup" and installing():
        return 0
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
    if args.command == "setup":
        from .setup import apply
        try:
            print(json.dumps(apply(args.data_root or data_root(), checkout, photos=args.photo, allow=args.allow_photos,
                                   daily=args.daily, ahead=args.ahead, glamour=args.glamour), indent=2))
            return 0
        except (OSError, ValueError) as exc:
            print(json.dumps({"ok": False, "message": str(exc)}))
            return 1
    if args.command == "worker":
        from .worker import run
        from .bridge import generate
        from .desktop import display_size, apply_wallpaper
        result = run(args.data_root, director_file=checkout / "Director.md", generate=generate,
                     display_size=display_size, apply_wallpaper=apply_wallpaper, mode=args.mode,
                     job_id=args.job_id, feedback_id=args.feedback_id, rating=args.rating)
        if args.mode == "scheduled":
            from .updater import scheduled_update
            scheduled_update(checkout, args.data_root)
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
