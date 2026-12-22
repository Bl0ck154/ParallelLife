import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

from parallellife.processes import hidden_process_options, windowless_python


class ProcessTest(unittest.TestCase):
    def test_platform_options(self):
        opts = hidden_process_options()
        if os.name == "nt":
            self.assertEqual(opts["creationflags"], subprocess.CREATE_NO_WINDOW)
            self.assertTrue(opts["startupinfo"].dwFlags & subprocess.STARTF_USESHOWWINDOW)
            self.assertEqual(opts["startupinfo"].wShowWindow, subprocess.SW_HIDE)
        else:
            self.assertEqual(opts, {})
            self.assertEqual(windowless_python(Path(sys.executable)), Path(sys.executable))

    @unittest.skipUnless(os.name == "nt", "Windows console API")
    def test_child_has_no_console(self):
        result = subprocess.run([sys.executable, "-c",
                                 "import ctypes; print(int(bool(ctypes.windll.kernel32.GetConsoleWindow())))"],
                                capture_output=True, text=True, timeout=10, check=True,
                                **hidden_process_options())
        self.assertEqual(result.stdout.strip(), "0")

    @unittest.skipUnless(os.name == "nt", "Windows GUI launcher")
    def test_vbs_launcher_uses_windowless_python(self):
        # Exercise the actual launcher with an isolated synthetic .pyw in CI.
        # No real app data, Codex or desktop settings are accessed.
        checkout = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(prefix="ParallelLife launch ") as temp:
            root = Path(temp)
            shutil.copyfile(checkout / "Start.vbs", root / "Start.vbs")
            script = root / "StartPython.pyw"
            script.write_text(
                "import ctypes, sys\nfrom pathlib import Path\n"
                "p=Path(__file__).with_name('result.tmp')\n"
                "p.write_text("
                "str(int(bool(ctypes.windll.kernel32.GetConsoleWindow()))) + '|' + sys.executable)\n"
                "p.replace(p.with_name('result.txt'))\n",
                encoding="utf-8")
            subprocess.run([sys.executable, "-m", "venv", "--without-pip", str(root / ".venv")],
                           timeout=40, check=True, **hidden_process_options())
            host = Path(os.environ["SystemRoot"]) / "System32" / "wscript.exe"
            subprocess.run([str(host), str(root / "Start.vbs")], timeout=10, check=True,
                           **hidden_process_options())
            result = root / "result.txt"
            deadline = time.monotonic() + 10
            while not result.exists() and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertTrue(result.exists(), "GUI launcher did not start")
            console, executable = result.read_text().split("|", 1)
            self.assertEqual(console, "0")
            self.assertEqual(Path(executable).name.lower(), "pythonw.exe")
            self.assertEqual(windowless_python(root / ".venv" / "Scripts" / "python.exe"),
                             root / ".venv" / "Scripts" / "pythonw.exe")
            result.unlink()
            # pythonw is detached by design. On Windows the result can appear
            # just before the interpreter releases its executable file handle.
            for attempt in range(100):
                try:
                    shutil.rmtree(root / ".venv")
                    break
                except PermissionError:
                    if attempt == 99:
                        raise
                    time.sleep(.05)
            env = dict(os.environ)
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
            subprocess.run([str(host), str(root / "Start.vbs")], env=env, timeout=10,
                           check=True, **hidden_process_options())
            deadline = time.monotonic() + 10
            while not result.exists() and time.monotonic() < deadline:
                time.sleep(.05)
            self.assertTrue(result.exists(), "GUI launcher without a venv did not start")
            console, executable = result.read_text().split("|", 1)
            self.assertEqual(console, "0")
            self.assertEqual(Path(executable).name.lower(), "pythonw.exe")

    @unittest.skipUnless(os.name == "nt", "Windows scheduled launcher")
    def test_existing_scheduled_launcher_forwards_to_python_worker(self):
        checkout = Path(__file__).resolve().parents[2]
        with tempfile.TemporaryDirectory(prefix="ParallelLife scheduled ") as temp:
            root = Path(temp)
            for name in ("RunHidden.vbs", "Start.vbs"):
                shutil.copyfile(checkout / name, root / name)
            worker = root / "Generate.ps1"
            self.assertFalse(worker.exists())
            (root / "StartPython.pyw").write_text(
                "import json, sys\nfrom pathlib import Path\n"
                "Path(__file__).with_name('update.json').write_text(json.dumps(sys.argv[1:]))\n"
                "raise SystemExit(9)\n", encoding="utf-8")
            env = dict(os.environ)
            env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + env["PATH"]
            host = Path(os.environ["SystemRoot"]) / "System32" / "wscript.exe"
            data = str(root / "personal data")
            result = subprocess.run([str(host), "//B", str(root / "RunHidden.vbs"),
                                     str(worker), "-Mode", "Scheduled", "-DataRoot", data],
                                    env=env, timeout=30, **hidden_process_options())
            self.assertEqual(result.returncode, 9)
            import json
            self.assertEqual(json.loads((root / "update.json").read_text()),
                             ["worker", "--mode", "scheduled", "--data-root", data])


@unittest.skipUnless(os.name == "nt", "Windows installer mutex")
class InstallingTest(unittest.TestCase):
    def test_nothing_starts_while_the_installer_replaces_files(self):
        import ctypes
        from ctypes import wintypes
        from parallellife import __main__
        from parallellife.processes import installing
        kernel = ctypes.WinDLL("kernel32")
        kernel.CreateMutexW.restype = wintypes.HANDLE
        kernel.CloseHandle.argtypes = [wintypes.HANDLE]
        self.assertFalse(installing())
        handle = kernel.CreateMutexW(None, False, "Local\\ParallelLife-Installing")
        try:
            self.assertTrue(installing())
            with patch.object(sys, "argv", ["parallellife"]), patch("parallellife.ui.launch") as window:
                self.assertEqual(__main__.main(), 0)
            window.assert_not_called()
            # The installer's own last step still has to save its option.
            with tempfile.TemporaryDirectory() as data:
                command = ["parallellife", "setup", "--glamour", "on", "--data-root", str(Path(data).resolve())]
                with patch.object(sys, "argv", command), contextlib.redirect_stdout(io.StringIO()):
                    self.assertEqual(__main__.main(), 0)
                self.assertTrue(json.loads((Path(data) / "settings.json").read_text(encoding="utf-8"))["glamour"])
        finally:
            kernel.CloseHandle(handle)
        self.assertFalse(installing())


if __name__ == "__main__":
    unittest.main()
