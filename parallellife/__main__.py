"""One portable entrypoint; live worker activation waits for native verification."""
import argparse
import json
from pathlib import Path
import tempfile

from .runtime import RuntimeError, select_runtime


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check-codex", help="Check existing Codex sign-in without generation")
    check.add_argument("--codex-path", default="")
    worker = commands.add_parser("worker", help="Shared worker (activation pending)")
    worker.add_argument("--mode", choices=["manual", "scheduled", "feedback"], default="manual")
    worker.add_argument("--data-root", type=Path, required=True)
    worker.add_argument("--job-id")
    worker.add_argument("--feedback-id")
    worker.add_argument("--rating", choices=["like","dislike","clear","favorite","unfavorite"])
    args = parser.parse_args()
    if args.command == "worker":
        # Cutover and native-image acceptance are explicit engineering gates.
        # This command must not modify legacy state or install tasks before then.
        print("Python worker is not activated: native image isolation and legacy cutover are pending.")
        return 1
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
