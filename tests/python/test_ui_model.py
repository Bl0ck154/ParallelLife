import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from uuid import uuid4

from PIL import Image

from parallellife.images import thumbnail
from parallellife.state import consent_matches, fingerprint
from parallellife.ui_model import import_references, remove_reference, gallery_image, record_details, references, diagnostic_summary, gallery_sections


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

    def test_timestamped_gallery_name_and_record_identity(self):
        from datetime import datetime, timezone
        from parallellife.worker import wallpaper_filename
        ident = str(uuid4())
        name = wallpaper_filename(ident, datetime(2026, 12, 19, tzinfo=timezone.utc))
        folder = self.root / "wallpapers"
        folder.mkdir()
        (folder / name).touch()
        self.assertEqual(gallery_image(self.root, {"id": ident, "imageFile": name}), folder / name)
        with self.assertRaises(ValueError):
            gallery_image(self.root, {"id": str(uuid4()), "imageFile": name})

    def test_windows_reveal_uses_explorer_and_not_image_viewer(self):
        from unittest.mock import patch
        from parallellife.ui import open_folder
        image = self.root / "image with spaces, and unicode-é.jpg"
        image.touch()
        with patch("parallellife.ui.platform.system", return_value="Windows"), \
                patch("parallellife.ui.subprocess.Popen") as launch:
            open_folder(image, select=True)
        launch.assert_called_once_with(f'explorer.exe /select,"{image}"')

    def test_diagnostic_summary_reports_image_delivery(self):
        self.assertEqual(diagnostic_summary({"ok": True,"imageSize":[160,90]}, True), "Synthetic image received: 160 × 90.")
        self.assertIn("Ready", diagnostic_summary({"ok":True,"selected":{"version":"0.163.0","store":"auto"}}))
        self.assertIn("Update Codex", diagnostic_summary({"ok":False,"authOk":True}))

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

    def test_removing_a_photo_keeps_permission_for_the_others_only(self):
        for name, colour in (("a.png", "red"), ("b.png", "blue")):
            source = self.root / name
            Image.new("RGB", (40, 60), colour).save(source)
            import_references(self.root, [source])
        paths = references(self.root)
        allowed = {"referenceConsent": True, "consentFingerprint": fingerprint(paths), "dailyTime": "09:00"}
        with self.assertRaises(ValueError):
            remove_reference(self.root, allowed, self.root / "a.png")
        after = remove_reference(self.root, allowed, paths[0])
        self.assertEqual(references(self.root), paths[1:])
        self.assertTrue(consent_matches(after, paths[1:]))
        self.assertEqual(after["dailyTime"], "09:00")
        last = remove_reference(self.root, after, paths[1])
        self.assertFalse(last["referenceConsent"])
        self.assertEqual((references(self.root), last["consentFingerprint"]), ([], ""))
        self.assertTrue((self.root / "a.png").is_file())

    def test_removing_a_photo_never_grants_permission(self):
        for name, colour in (("a.png", "red"), ("b.png", "blue")):
            source = self.root / name
            Image.new("RGB", (40, 60), colour).save(source)
            import_references(self.root, [source])
        paths = references(self.root)
        stale = {"referenceConsent": True, "consentFingerprint": fingerprint(paths[:1])}
        self.assertFalse(remove_reference(self.root, stale, paths[1])["referenceConsent"])

    def test_thumbnail_is_exactly_the_requested_size(self):
        for name, size in (("wide.jpg", (3840, 2160)), ("tall.png", (300, 900)), ("tiny.jpg", (20, 20))):
            path = self.root / name
            Image.new("RGB", size, "teal").save(path)
            self.assertEqual(thumbnail(path, (96, 54)).size, (96, 54))

    def test_invalid_selection_does_not_change_references(self):
        original = self.root / "good.png"
        Image.new("RGB", (20, 20), "red").save(original)
        invalid = self.root / "invalid.png"
        invalid.write_text("invalid")
        with self.assertRaises((ValueError, OSError)):
            import_references(self.root, [original, invalid])
        self.assertEqual(references(self.root), [])

    def test_reference_list_and_disabled_schedule(self):
        self.assertEqual(references(self.root), [])
        self.assertFalse((self.root / "references").exists())
        folder = self.root / "references"
        folder.mkdir()
        (folder / "test.PNG").touch()
        (folder / "notes.txt").touch()
        self.assertEqual(references(self.root), [folder / "test.PNG"])
        isolated = self.root / "never-created"
        from unittest.mock import patch
        from parallellife.__main__ import main
        with patch.object(sys, "argv", ["parallellife", "worker", "--mode", "scheduled", "--data-root", str(isolated)]), \
                patch("parallellife.updater.scheduled_update") as update, \
                patch("parallellife.bridge.generate", side_effect=AssertionError("disabled schedule generated an image")) as generate:
            self.assertEqual(main(), 0)
        generate.assert_not_called()
        update.assert_called_once()
        self.assertFalse((isolated / "status.json").exists())


if __name__ == "__main__":
    unittest.main()
