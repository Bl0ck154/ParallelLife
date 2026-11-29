"""Local, non-generating compatibility check during the Python migration."""
import argparse
import json
from pathlib import Path
import tempfile
from .runtime import RuntimeError, select_runtime


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["check-codex"])
    parser.add_argument("--codex-path", default="")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="ParallelLife-probe-") as directory:
        try:
            selected = select_runtime(cwd=Path(directory), explicit=args.codex_path)
        except RuntimeError as exc:
            print(json.dumps({"ok": False, "code": exc.code, "message": str(exc)}))
            return 1
        print(json.dumps({"ok": True, "version": selected.version, "store": selected.store,
                          "executable": str(selected.executable), "codexHome": str(selected.codex_home)}))
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
