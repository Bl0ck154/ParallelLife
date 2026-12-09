from pathlib import Path
import os
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from parallellife.install import install


class InstallTest(unittest.TestCase):
    def test_prepare_and_reinstall(self):
        with tempfile.TemporaryDirectory(prefix="ParallelLife source ") as directory:
            root = Path(directory)
            executable = root / ".venv" / "Scripts" / "python.exe"
            with patch.dict(os.environ, {"SystemRoot": r"C:\Windows"}), \
                    patch("parallellife.install.subprocess.run") as run:
                install(root)
                self.assertEqual(run.call_args_list[0].args[0],
                                 [sys.executable, "-m", "venv", str(root / ".venv")])
                self.assertEqual(run.call_args_list[1].args[0],
                                 [str(executable), "-m", "pip", "install", "-r",
                                  str(root / "requirements.txt")])
                self.assertEqual(run.call_args_list[2].kwargs["cwd"], root)
                shortcut = run.call_args_list[3]
                self.assertEqual(shortcut.kwargs["env"]["PARALLELLIFE_INSTALL_ROOT"], str(root))
                self.assertIn("Start.vbs", shortcut.args[0][-1])
                executable.parent.mkdir(parents=True)
                executable.touch()
                run.reset_mock()
                install(root)
                self.assertEqual(run.call_count, 3)
                self.assertEqual(run.call_args_list[0].args[0][1:4], ["-m", "pip", "install"])

    def test_failed_dependencies_do_not_create_shortcut(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            executable = root / ".venv" / "Scripts" / "python.exe"
            executable.parent.mkdir(parents=True)
            executable.touch()
            with patch("parallellife.install.subprocess.run",
                       side_effect=subprocess.CalledProcessError(1, ["pip"])) as run:
                with self.assertRaises(subprocess.CalledProcessError):
                    install(root)
                self.assertEqual(run.call_count, 1)


if __name__ == "__main__":
    unittest.main()
