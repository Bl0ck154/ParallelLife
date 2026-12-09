"""Real, local Git fixture tests; no network or private repository credentials."""
from pathlib import Path
import shutil
import subprocess
import os
import threading
import tempfile
import unittest
from contextlib import contextmanager
from unittest.mock import patch

from parallellife import updater


@unittest.skipUnless(shutil.which("git"), "Git is required")
class UpdaterTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.remote = self.root / "remote"
        self.clone = self.root / "app"
        self.remote.mkdir()
        updater.git(self.remote, "init", "-b", "main")
        updater.git(self.remote, "config", "user.name", "Fixture")
        updater.git(self.remote, "config", "user.email", "fixture@example.invalid")
        (self.remote / ".gitignore").write_text("/.parallellife-ui.lock\n/.dependencies/\n")
        package = self.remote / "parallellife"
        package.mkdir()
        (package / "__init__.py").write_text("")
        (package / "ui.py").write_text("value = 1\n")
        (self.remote / "tkinter.py").write_text("# Synthetic Tk import for offline fixture.\n")
        (self.remote / "VERSION").write_text("0.3.0\n")
        (self.remote / "requirements.txt").write_text("Pillow\n")
        self.commit("initial")
        updater.git(self.root, "clone", str(self.remote), str(self.clone))
        # The local test remote stands in for the official URL. All remaining
        # operations, including fetch and fast-forward, are actual Git commands.
        self.run = lambda root, *args, **kw: (
            "https://github.com/Bl0ck154/ParallelLife.git"
            if args == ("remote", "get-url", "origin") else updater.git(root, *args, **kw))

    def commit(self, title):
        updater.git(self.remote, "add", ".")
        updater.git(self.remote, "commit", "-m", title)

    def advance(self, version="0.3.1"):
        (self.remote / "VERSION").write_text(version + "\n")
        self.commit("advance")

    def test_check_fetches_without_install_and_install_fast_forwards(self):
        self.assertEqual(updater.check(self.clone, self.run).state, "current")
        self.advance()
        result = updater.check(self.clone, self.run)
        self.assertEqual(result.state, "available")
        self.assertEqual(result.version, "0.3.1")
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.0")
        installed = updater.install(self.clone, result, self.run)
        self.assertEqual(installed.state, "installed")
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.1")
        self.assertEqual(updater.git(self.clone, "rev-parse", "HEAD"), result.target)

    def test_commits_without_version_bump_are_described_honestly(self):
        self.advance("0.3.1")
        first = updater.check(self.clone, self.run)
        self.assertFalse(first.same_version)
        self.assertEqual(first.message, "Version 0.3.1 is available.")
        self.assertEqual(updater.install(self.clone, first, self.run).state, "installed")
        (self.remote / "NOTES.txt").write_text("fix without a version bump\n")
        self.commit("fix")
        second = updater.check(self.clone, self.run)
        self.assertEqual(second.state, "available")
        self.assertTrue(second.same_version)
        self.assertEqual(second.message, "A newer build of version 0.3.1 is available.")

    def test_dirty_and_unofficial_remote_are_refused(self):
        self.advance()
        result = updater.check(self.clone, self.run)
        (self.clone / "VERSION").write_text("local changes")
        self.assertEqual(updater.install(self.clone, result, self.run).state, "unavailable")
        self.assertIn("Local changes", updater.check(self.clone, self.run).message)
        self.assertEqual((self.clone / "VERSION").read_text(), "local changes")
        self.assertIn("official", updater.check(self.clone).message)

    def test_new_target_requires_new_check(self):
        self.advance()
        result = updater.check(self.clone, self.run)
        self.advance("0.3.2")
        self.assertEqual(updater.install(self.clone, result, self.run).state, "unavailable")
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.0")

    def test_dependencies_and_auto_preference(self):
        self.assertTrue(updater.auto_preference(self.clone))
        updater.set_auto(self.clone, True, self.run)
        self.assertTrue(updater.auto_preference(self.clone))
        (self.remote / "requirements.txt").write_text("Pillow\nnew-fixture-package\n")
        self.advance()
        result = updater.check(self.clone, self.run)
        self.assertEqual(result.state, "available")
        self.assertTrue(result.dependencies_changed)
        self.assertTrue(result.automatic)
        with patch("parallellife.updater.dependencies.prepare",
                   side_effect=subprocess.CalledProcessError(1, ["pip"])):
            self.assertEqual(updater.install(self.clone, result, self.run).state, "unavailable")
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.0")
        with patch("parallellife.updater.dependencies.prepare") as prepare:
            self.assertEqual(updater.install(self.clone, result, self.run).state, "installed")
            prepare.assert_called_once()
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.1")
        updater.set_auto(self.clone, False, self.run)
        self.assertFalse(updater.auto_preference(self.clone))

    def test_default_and_explicit_disable_persist_across_checks(self):
        self.assertTrue(updater.check(self.clone, self.run).automatic)
        self.advance()
        self.assertTrue(updater.check(self.clone, self.run).automatic)
        updater.set_auto(self.clone, False, self.run)
        self.assertFalse(updater.check(self.clone, self.run).automatic)
        self.advance("0.3.2")
        self.assertFalse(updater.check(self.clone, self.run).automatic)
        updater.git(self.clone, "config", "--local", "--unset", "parallellife.autoupdate")
        self.assertTrue(updater.check(self.clone, self.run).automatic)
        updater.git(self.clone, "config", "--local", "parallellife.autoupdate", "invalid")
        self.assertFalse(updater.check(self.clone, self.run).automatic)

    def test_busy_worker_refuses_install(self):
        self.advance()
        result = updater.check(self.clone, self.run)
        @contextmanager
        def busy(*args):
            raise updater.Busy()
            yield
        with patch("parallellife.worker.worker_lock", busy):
            install = updater.install(self.clone, result, self.run, data_root=self.root / "data")
        self.assertIn("generation is active", install.message)
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.0")
        self.assertFalse((self.root / "data").exists())

    @unittest.skipUnless(os.name == "nt", "Windows worker mutex")
    def test_real_windows_worker_mutex_is_exclusive(self):
        from parallellife.worker import worker_lock
        entered = threading.Event()
        release = threading.Event()
        errors = []
        def owner():
            try:
                with worker_lock(self.root / "data"):
                    entered.set()
                    release.wait(10)
            except Exception as exc:
                errors.append(exc)
                entered.set()
        thread = threading.Thread(target=owner)
        thread.start()
        try:
            self.assertTrue(entered.wait(5))
            self.assertFalse(errors)
            with self.assertRaises(updater.Busy):
                with worker_lock(self.root / "data"):
                    self.fail("Legacy worker mutex was not exclusive")
        finally:
            release.set()
            thread.join(10)
        self.assertFalse(errors)
        self.assertFalse(thread.is_alive())

    def test_ignored_local_file_is_not_overwritten(self):
        (self.remote / ".gitignore").write_text("private.txt\n")
        self.commit("ignore")
        updater.git(self.clone, "pull", "--ff-only")
        (self.clone / "private.txt").write_text("local personal data")
        (self.remote / "private.txt").write_text("new tracked file")
        updater.git(self.remote, "add", "-f", "private.txt")
        self.commit("track previously ignored")
        result = updater.check(self.clone, self.run)
        self.assertEqual(result.state, "available")
        self.assertEqual(updater.install(self.clone, result, self.run).state, "unavailable")
        self.assertEqual((self.clone / "private.txt").read_text(), "local personal data")

    def test_unattended_installs_only_when_ui_closed(self):
        self.advance()
        with updater.ui_guard(self.clone):
            result = updater.unattended(self.clone, self.root / "data", self.run)
        self.assertEqual(result.state, "skipped")
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.0")
        result = updater.unattended(self.clone, self.root / "data", self.run)
        self.assertEqual(result.state, "installed")
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.1")

    def test_unattended_respects_opt_out(self):
        self.advance()
        updater.set_auto(self.clone, False, self.run)
        result = updater.unattended(self.clone, self.root / "data", self.run)
        self.assertEqual(result.state, "skipped")
        self.assertEqual((self.clone / "VERSION").read_text().strip(), "0.3.0")

    def test_broken_target_never_advances_head(self):
        (self.remote / "parallellife" / "ui.py").write_text("raise ImportError('broken target')\n")
        self.advance()
        expected = updater.check(self.clone, self.run)
        result = updater.install(self.clone, expected, self.run)
        self.assertEqual(result.state, "unavailable")
        self.assertIn("current version was kept", result.message)
        self.assertEqual(updater.git(self.clone, "rev-parse", "HEAD"), expected.current)
        self.assertEqual((self.clone / "parallellife" / "ui.py").read_text(), "value = 1\n")

    def test_detached_or_other_branch_and_no_clone(self):
        updater.git(self.clone, "checkout", "-b", "experiment")
        self.assertIn("main branch", updater.check(self.clone, self.run).message)
        self.assertIn("not a Git clone", updater.check(self.root, self.run).message)


class GitExecutableTest(unittest.TestCase):
    def test_falls_back_to_the_git_setup_installs_per_user(self):
        with tempfile.TemporaryDirectory() as temp:
            bundled = Path(temp) / "Programs" / "Git" / "cmd" / "git.exe"
            bundled.parent.mkdir(parents=True)
            bundled.write_bytes(b"")
            with patch.object(updater.shutil, "which", return_value=None),                     patch.dict(os.environ, {"LOCALAPPDATA": temp}):
                self.assertEqual(updater.git_executable(), str(bundled))
                bundled.unlink()
                self.assertIsNone(updater.git_executable())
            with patch.object(updater.shutil, "which", return_value="C:/git/git.exe"):
                self.assertEqual(updater.git_executable(), "C:/git/git.exe")


if __name__ == "__main__":
    unittest.main()
