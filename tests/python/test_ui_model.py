import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

from PIL import Image

from parallellife.ui_model import import_references, gallery_image, record_details, references, diagnostic_summary, gallery_sections


class UiModelTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()

    def test_existing_gallery_details_and_path_boundary(self):
        ident = str(uuid4())
        record = {"id":ident, "imageFile":ident + ".jpg", "concept":"Existing concept",
                  "createdUtc":"2026-11-29T00:00:00Z", "width":80, "height":45,
                  "favorite":True, "rating":"like",
                  "generation":{"reportedImagePrompt":"Existing prompt","directorPrompt":"Existing direction",
                                "generationSeconds":12.3}}
        folder = self.root / "wallpapers"
        folder.mkdir()
        image = folder / record["imageFile"]
        image.write_bytes(b"fixture")
        self.assertEqual(gallery_image(self.root, record), image)
        sections = gallery_sections(record)
        self.assertIn("Existing concept", sections["overview"])
        self.assertNotIn("Existing prompt", sections["overview"])
        self.assertIn("12.3", sections["generation"])
        self.assertIn("Existing prompt", sections["prompts"])
        text = record_details(record)
        self.assertIn("Existing prompt", text)
        self.assertIn("not independently verified", text)
        self.assertIn("Favorite", text)
        self.assertIn("12.3 s", text)
        with self.assertRaises(ValueError):
            gallery_image(self.root, {**record, "imageFile":"../outside.jpg"})

    def test_diagnostic_summary_does_not_claim_isolation(self):
        self.assertIn("File isolation is not yet verified", diagnostic_summary({"ok": True,"imageSize":[160,90]}, True))
        self.assertIn("Signed in with ChatGPT", diagnostic_summary({"ok":True,"selected":{"version":"0.163.0","store":"auto"}}))
        self.assertIn("missing", diagnostic_summary({"ok":False,"authOk":True}))

    def test_import_reference_photos_preserves_existing_and_deduplicates(self):
        source = self.root / "source"
        source.mkdir()
        original = source / "photo.png"
        Image.new("RGB", (20, 20), "red").save(original)
        self.assertEqual(import_references(self.root, [original]), 1)
        self.assertEqual(import_references(self.root, [original]), 0)
        first = references(self.root)[0]
        self.assertEqual(first.read_bytes(), original.read_bytes())
        Image.new("RGB", (20, 20), "blue").save(original)
        self.assertEqual(import_references(self.root, [original]), 1)
        self.assertEqual(len(references(self.root)), 2)
        self.assertNotEqual(first.read_bytes(), original.read_bytes())

    def test_invalid_selection_does_not_change_references(self):
        original = self.root / "good.png"
        Image.new("RGB", (20, 20), "red").save(original)
        invalid = self.root / "invalid.png"
        invalid.write_text("invalid")
        with self.assertRaises((ValueError, OSError)):
            import_references(self.root, [original, invalid])
        self.assertEqual(references(self.root), [])

    def test_reference_list_read_only_and_worker_gate(self):
        self.assertEqual(references(self.root), [])
        self.assertFalse((self.root / "references").exists())
        folder = self.root / "references"
        folder.mkdir()
        (folder / "test.PNG").touch()
        (folder / "notes.txt").touch()
        self.assertEqual(references(self.root), [folder / "test.PNG"])
        isolated = self.root / "never-created"
        result = subprocess.run([sys.executable, "-m", "parallellife", "worker",
                                 "--mode", "scheduled", "--data-root", str(isolated)],
                                capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 1)
        self.assertIn(b"not activated", result.stdout)
        self.assertFalse(isolated.exists())


if __name__ == "__main__":
    unittest.main()
