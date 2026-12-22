"""Updates of the installed Windows edition, with a fake GitHub and no installer started."""
from contextlib import contextmanager
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from parallellife import release, updater

PAYLOAD = b"synthetic installer"


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="ParallelLife installed ")
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        (self.root / "python").mkdir()
        (self.root / "python" / "pythonw.exe").touch()
        (self.root / "VERSION").write_text("0.8.0\n")
        self.publish("0.9.0")

    def publish(self, version, **changes):
        asset = {"name": release.ASSET, "digest": "sha256:" + hashlib.sha256(PAYLOAD).hexdigest(),
                 "browser_download_url": f"{release.DOWNLOADS}v{version}/{release.ASSET}", **changes}
        self.release = {"tag_name": "v" + version, "assets": [asset]}
        self.payload = PAYLOAD

    def fetch(self, url, target, *, timeout):
        target.write_bytes(json.dumps(self.release).encode() if url == release.API else self.payload)

    def check(self):
        return release.check(self.root, self.fetch)

    def prepare(self, expected, data_root=None):
        return release.prepare(self.root, expected, data_root, self.fetch)

    def test_only_an_installed_copy_uses_releases(self):
        self.assertIs(updater.packaged(self.root), release)
        (self.root / ".git").mkdir()
        self.assertIsNone(updater.packaged(self.root))

    def test_check_compares_versions_as_numbers(self):
        self.assertEqual((self.check().state, self.check().version), ("available", "0.9.0"))
        self.publish("0.10.0")
        self.assertEqual(self.check().state, "available")
        for version in ("0.8.0", "0.7.9"):
            self.publish(version)
            self.assertEqual((self.check().state, self.check().version), ("current", "0.8.0"))

    def test_release_without_installer_is_not_offered_yet(self):
        self.release["assets"] = []
        self.assertEqual(self.check().state, "current")
        self.assertIn("being published", self.check().message)

    def test_unverifiable_releases_are_refused(self):
        for changes in ({"digest": None}, {"digest": "md5:1"},
                        {"browser_download_url": "https://example.invalid/ParallelLife-Setup.exe"}):
            self.publish("0.9.0", **changes)
            self.assertEqual(self.check().state, "unavailable", changes)
        self.release = {"message": "rate limited"}
        self.assertEqual(self.check().state, "unavailable")
        self.release = ["unexpected"]
        self.assertEqual(self.check().state, "unavailable")

    def test_verified_download_is_ready_for_the_installer(self):
        result = self.prepare(self.check())
        self.assertEqual(result.state, "installed")
        self.assertEqual((self.root / ".update" / release.ASSET).read_bytes(), PAYLOAD)
        self.assertEqual((self.root / "VERSION").read_text(), "0.8.0\n")

    def test_damaged_or_replaced_download_is_discarded(self):
        expected = self.check()
        self.payload = b"tampered"
        self.assertEqual(self.prepare(expected).state, "unavailable")
        self.assertEqual(list((self.root / ".update").iterdir()), [])
        self.publish("0.9.1")
        self.assertIn("changed", self.prepare(expected).message)

    def test_generation_in_progress_postpones_the_update(self):
        @contextmanager
        def busy(*_):
            raise updater.Busy()
            yield
        with patch("parallellife.worker.worker_lock", busy):
            self.assertIn("generation is active", self.prepare(self.check(), self.root / "data").message)
        self.assertFalse((self.root / ".update" / release.ASSET).exists())

    def test_failed_installer_is_not_restarted_automatically_in_a_loop(self):
        self.prepare(self.check())
        again = self.check()
        self.assertEqual((again.state, again.automatic), ("available", None))
        old = time.time() - release.RETRY_SECONDS - 60
        os.utime(self.root / ".update" / "attempted", (old, old))
        self.assertTrue(self.check().automatic)
        self.prepare(self.check())
        self.publish("0.9.1")
        self.assertTrue(self.check().automatic)

    def test_finished_update_removes_the_downloaded_installer(self):
        self.prepare(self.check())
        (self.root / "VERSION").write_text("0.9.0\n")
        self.assertEqual(self.check().state, "current")
        self.assertFalse((self.root / ".update").exists())

    def test_automatic_preference(self):
        self.assertTrue(updater.auto_preference(self.root))
        updater.set_auto(self.root, False)
        self.assertFalse(updater.auto_preference(self.root))
        self.assertFalse(self.check().automatic)
        self.assertEqual(updater.unattended(self.root, self.root / "data").state, "skipped")
        updater.set_auto(self.root, True)
        self.assertTrue(self.check().automatic)

    def test_scheduled_update_installs_silently_and_only_when_closed(self):
        data = self.root / "data"
        with patch.object(release, "check", partial(release.check, fetch=self.fetch)), \
                patch.object(release, "prepare", partial(release.prepare, fetch=self.fetch)), \
                patch.object(release, "start") as start:
            with updater.ui_guard(self.root):
                updater.scheduled_update(self.root, data)
            start.assert_not_called()
            updater.scheduled_update(self.root, data)
            start.assert_called_once_with(self.root, reopen=False)
        self.assertIn("0.9.0", json.loads((data / "update-status.json").read_text())["message"])

    def test_update_from_the_window_reopens_it(self):
        with patch.object(release.subprocess, "Popen") as popen:
            updater.restart(self.root, self.root / "data")
            window = popen.call_args.args[0]
            release.start(self.root, reopen=False)
            background = popen.call_args.args[0]
        self.assertIn("/REOPEN=1", window)
        self.assertNotIn("/REOPEN=1", background)
        self.assertIn("/VERYSILENT", background)
        self.assertIn("/DIR=" + str(self.root), background)


if __name__ == "__main__":
    unittest.main()
