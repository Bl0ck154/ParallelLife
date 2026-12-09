from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

from parallellife.bridge import ProcessFailure, Result
from parallellife.doctor import diagnose, synthetic_image
from parallellife.runtime import Runtime, RuntimeError


class DoctorTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.runtime = Runtime(self.root / "codex", self.root / "home", "file", "codex-cli 0.163.0")

    def test_doctor_is_offline_and_no_isolation_claim(self):
        def selector(**kwargs):
            kwargs["report"].append({"result": "selected"})
            return self.runtime
        result = diagnose(selector=selector, check=lambda r, cwd: {"ok": True, "missingFlags":[]})
        self.assertTrue(result["authOk"])
        self.assertFalse(result["liveGenerationAttempted"])
        self.assertFalse(result["nativeImageIsolationVerified"])
        self.assertEqual(result["candidates"], [{"result":"selected"}])

    def test_smoke_requires_explicit_consent(self):
        with patch("parallellife.doctor.select_runtime") as select:
            result = synthetic_image()
        self.assertFalse(result["ok"])
        self.assertFalse(result["liveGenerationAttempted"])
        select.assert_not_called()

    def test_synthetic_smoke_does_not_read_personal_references(self):
        def protocol(runtime, job, refs, director, recent, size, **kwargs):
            self.assertEqual(runtime, self.runtime)
            self.assertEqual(len(refs), 1)
            self.assertEqual(refs[0].parent, job)
            self.assertEqual(recent, [])
            self.assertEqual(kwargs["timeout"], 300)
            with Image.open(refs[0]) as image:
                self.assertEqual(image.size, (256,256))
            path = job / "wallpaper.png"
            Image.new("RGB", (160,90)).save(path)
            return Result(path, "Synthetic", None)
        result = synthetic_image(confirmed=True, selector=lambda **_: self.runtime, protocol=protocol)
        self.assertTrue(result["ok"])
        self.assertEqual(result["imageSize"], [160,90])
        self.assertFalse(result["personalPhotosUsed"])
        self.assertFalse(result["nativeImageIsolationVerified"])
        self.assertFalse(result["wallpaperApplied"])

    def test_synthetic_smoke_reports_sanitized_process_failure(self):
        def protocol(*args, **kwargs):
            raise ProcessFailure("sandbox", 2, None)
        result = synthetic_image(confirmed=True, selector=lambda **_: self.runtime, protocol=protocol)
        self.assertFalse(result["ok"])
        self.assertEqual(result["diagnostic"], {"category":"sandbox", "exitCode":2, "sessionStarted":False})
        self.assertTrue(result["liveGenerationAttempted"])
        self.assertFalse(result["nativeImageIsolationVerified"])


if __name__ == "__main__":
    unittest.main()
