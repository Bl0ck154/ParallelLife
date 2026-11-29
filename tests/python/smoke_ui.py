"""Actual Tk construction against synthetic, isolated data. No Codex or desktop calls."""
from pathlib import Path
import tempfile
from uuid import uuid4

from PIL import Image

from parallellife.ui import launch
from parallellife.worker import atomic_json


def main():
    checkout = Path(__file__).resolve().parents[2]
    with tempfile.TemporaryDirectory() as temporary:
        root = Path(temporary).resolve()
        wallpapers = root / "wallpapers"
        wallpapers.mkdir()
        ident = str(uuid4())
        Image.new("RGB", (320, 180), "blue").save(wallpapers / (ident + ".jpg"))
        atomic_json(root / "history.json", [{"id":ident,"createdUtc":"2026-11-29T00:00:00Z",
                    "concept":"Synthetic UI smoke","imageFile":ident + ".jpg","favorite":False,
                    "rating":None,"width":320,"height":180}])
        before = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        assert launch(root, checkout, check_ui=True) == 0
        after = {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}
        assert before == after, "Preview unexpectedly wrote local data"


if __name__ == "__main__":
    main()
