from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
import shutil
import zipfile

from parallellife import dependency_path, dependencies


class DependencyTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.source = self.root / "source"
        self.source.mkdir()
        (self.source / "requirements.txt").write_text("synthetic>=1\n")
        package = self.source / "parallellife"
        package.mkdir()
        (package / "__init__.py").write_text("")
        (package / "ui.py").write_text("import synthetic_package\n")
        (self.source / "tkinter.py").write_text("# fixture\n")
        self.target = dependency_path(self.root, (self.source / "requirements.txt").read_bytes())

    def runner(self, args, **kw):
        if "-m" in args and "pip" in args:
            path = Path(args[args.index("--target") + 1])
            path.mkdir()
            (path / "synthetic_package.py").write_text("value = 1\n")
            return subprocess.CompletedProcess(args, 0)
        return subprocess.run(args, **kw)

    def test_prepare_is_atomic_and_reuses_verified_set(self):
        target = dependencies.prepare(self.root, self.source, runner=self.runner)
        self.assertEqual(target, self.target)
        self.assertTrue((target / "synthetic_package.py").is_file())
        calls = []
        def verify_only(args, **kw):
            calls.append(args)
            return subprocess.run(args, **kw)
        self.assertEqual(dependencies.prepare(self.root, self.source, runner=verify_only), target)
        self.assertEqual(len(calls), 1)
        self.assertIn("-S", calls[0])

    def test_failed_validation_leaves_no_activated_set(self):
        (self.source / "parallellife" / "ui.py").write_text("raise ImportError('broken')\n")
        with self.assertRaises(subprocess.CalledProcessError):
            dependencies.prepare(self.root, self.source, runner=self.runner)
        self.assertFalse(self.target.exists())
        self.assertEqual(list(self.target.parent.iterdir()), [])

    def test_failed_pip_preserves_previous_packages(self):
        old = dependency_path(self.root, b"old requirements")
        old.mkdir(parents=True)
        (old / "working.py").write_text("value = 1")
        def broken(args, **kw):
            raise subprocess.CalledProcessError(1, args)
        with self.assertRaises(subprocess.CalledProcessError):
            dependencies.prepare(self.root, self.source, runner=broken)
        self.assertFalse(self.target.exists())
        self.assertTrue((old / "working.py").is_file())

    def test_real_offline_pip_and_runtime_selection(self):
        # A tiny local wheel exercises pip, not a network or a mocked install.
        wheel = self.source / "synthetic_package-1.0-py3-none-any.whl"
        with zipfile.ZipFile(wheel, "w") as archive:
            archive.writestr("synthetic_package.py", "value = 42\n")
            info = "synthetic_package-1.0.dist-info/"
            archive.writestr(info + "METADATA", "Metadata-Version: 2.1\nName: synthetic-package\nVersion: 1.0\n")
            archive.writestr(info + "WHEEL", "Wheel-Version: 1.0\nGenerator: fixture\nRoot-Is-Purelib: true\nTag: py3-none-any\n")
            archive.writestr(info + "RECORD", "")
        (self.source / "requirements.txt").write_text("--no-index\n./" + wheel.name + "\n")
        shutil.copyfile(Path(dependencies.__file__).with_name("__init__.py"),
                        self.source / "parallellife" / "__init__.py")
        (self.source / "parallellife" / "ui.py").write_text("import synthetic_package\nassert synthetic_package.value == 42\n")
        target = dependencies.prepare(self.source, self.source)
        self.assertTrue((target / "synthetic_package.py").is_file())
        env = dict(os.environ)
        env.pop("PYTHONPATH", None)
        subprocess.run([sys.executable, "-S", "-c", "import parallellife.ui"],
                       cwd=self.source, env=env, capture_output=True, check=True, timeout=30)

    def test_prune_does_not_remove_active_or_currently_loaded_set(self):
        (self.root / "requirements.txt").write_bytes((self.source / "requirements.txt").read_bytes())
        self.target.mkdir(parents=True)
        loaded = dependency_path(self.root, b"loaded")
        stale = dependency_path(self.root, b"stale")
        loaded.mkdir()
        stale.mkdir()
        interrupted = stale.parent / ".prepare-interrupted"
        interrupted.mkdir()
        sys.path.insert(0, str(loaded))
        try:
            dependencies.prune(self.root)
        finally:
            sys.path.remove(str(loaded))
        self.assertTrue(self.target.exists())
        self.assertTrue(loaded.exists())
        self.assertFalse(stale.exists())
        self.assertFalse(interrupted.exists())


if __name__ == "__main__":
    unittest.main()
