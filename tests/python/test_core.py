import os
import hashlib
import json
import random
import tempfile
import unittest
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

from parallellife.creative import direction
from parallellife.paths import data_root
from parallellife.state import read_settings, fingerprint, consent_matches, due
from parallellife.runtime import Probe, RuntimeError, candidates, select_runtime


class CoreTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.home = self.root / "home"
        self.home.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        self.env = {"PATH": str(self.bin), "LOCALAPPDATA": str(self.root / "local"),
                    "CODEX_HOME": str(self.root / "codex home"), "OPENAI_API_KEY": "synthetic"}
        self.exe = self.bin / ("codex.exe" if os.name == "nt" else "codex")
        self.touch(self.exe)

    def touch(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("synthetic")
        path.chmod(0o700)

    def select(self, probe, **kwargs):
        return select_runtime(cwd=self.root, home=self.home, environ=self.env, probe=probe, **kwargs)

    def test_windows_desktop_without_running_process(self):
        local = Path(self.env["LOCALAPPDATA"])
        desktop = local / "OpenAI" / "Codex" / "bin" / "version" / "codex.exe"
        standalone = local / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe"
        for path in (desktop, standalone):
            self.touch(path)
        with patch("parallellife.runtime._windows_appx_roots", return_value=[]):
            result = candidates(environ=self.env, home=self.home, system="Windows")
        self.assertEqual(result[:2], [desktop, standalone])
        self.assertEqual(candidates(str(standalone), environ=self.env, home=self.home, system="Windows"), [standalone])

    def test_registered_appx_and_desktop_runtime_hint(self):
        package = self.root / "WindowsApps" / "OpenAI.Codex_fixture"
        bundled = package / "app" / "resources" / "codex.exe"
        self.touch(bundled)
        hinted = self.root / "configured" / "codex.exe"
        self.touch(hinted)
        with patch("parallellife.runtime._windows_appx_roots", return_value=[package]):
            result = candidates(environ={**self.env, "CODEX_CLI_PATH": str(hinted)},
                                home=self.home, system="Windows")
        self.assertEqual(result[:2], [hinted, bundled])

    def _vendor(self, package):
        return package / "node_modules" / "@openai" / "codex-win32-x64" / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"

    def test_windows_node_manager_shim_without_codex_exe(self):
        # nvm-windows: the PATH directory holds only shims, with node_modules beside them.
        node = self.root / "nvm" / "nodejs"
        codex = node / "node_modules" / "@openai" / "codex"
        self.touch(node / "codex.cmd")
        runtime = self._vendor(codex)
        self.touch(runtime)
        env = {**self.env, "PATH": str(node), "APPDATA": str(self.root / "empty"), "PROCESSOR_ARCHITECTURE": "AMD64"}
        with patch("parallellife.runtime._windows_appx_roots", return_value=[]):
            self.assertEqual(candidates(environ=env, home=self.home, system="Windows"), [runtime])

    def test_windows_pnpm_shim_resolves_relative_package(self):
        # pnpm: the shim names the package relative to its own folder.
        bin_dir = self.root / "pnpm"
        package = bin_dir / "global" / "5" / "node_modules" / "@openai" / "codex"
        bin_dir.mkdir()
        (bin_dir / "codex.cmd").write_text(
            '@ECHO off\r\nnode "%~dp0\\global\\5\\node_modules\\@openai\\codex\\bin\\codex.js" %*\r\n')
        runtime = package / "node_modules" / "@openai" / "codex-win32-x64" / "vendor" / "x86_64-pc-windows-msvc" / "bin" / "codex.exe"
        self.touch(runtime)
        env = {**self.env, "PATH": str(bin_dir), "APPDATA": str(self.root / "empty"), "PROCESSOR_ARCHITECTURE": "AMD64"}
        with patch("parallellife.runtime._windows_appx_roots", return_value=[]):
            self.assertEqual(candidates(environ=env, home=self.home, system="Windows"), [runtime])

    def test_windows_shim_directory_without_codex_is_ignored(self):
        other = self.root / "other"
        other.mkdir()
        env = {**self.env, "PATH": str(other), "APPDATA": str(self.root / "empty")}
        with patch("parallellife.runtime._windows_appx_roots", return_value=[]):
            self.assertEqual(candidates(environ=env, home=self.home, system="Windows"), [])

    def test_probe_report_never_contains_raw_output(self):
        report = []
        def probe(exe, args, env, cwd):
            if args == ("--version",):
                return Probe(0, "codex-cli 0.163.0")
            return Probe(1, "unexpected private diagnostic")
        with self.assertRaises(RuntimeError):
            self.select(probe, explicit=str(self.exe), report=report)
        self.assertEqual(report[0]["checks"][0]["status"], "unrecognized")
        self.assertNotIn("private diagnostic", json.dumps(report))

    def test_macos_user_app_and_linux_path(self):
        mac = self.home / "Applications" / "Codex.app" / "Contents" / "Resources" / "codex"
        self.touch(mac)
        self.assertIn(mac, candidates(environ=self.env, home=self.home, system="Darwin"))
        linux = self.bin / "codex"
        self.touch(linux)
        self.assertIn(linux, candidates(environ=self.env, home=self.home, system="Linux"))

    def test_existing_auth_store_and_exact_environment(self):
        calls = []
        def probe(exe, args, env, cwd):
            self.assertNotIn("OPENAI_API_KEY", env)
            self.assertEqual(env["CODEX_HOME"], self.env["CODEX_HOME"])
            calls.append(args)
            if args == ("--version",):
                return Probe(0, "codex-cli 0.167.0-alpha.3")
            if 'cli_auth_credentials_store="file"' in args:
                return Probe(0, "Logged in using ChatGPT")
            return Probe(1, "Not logged in")
        runtime = self.select(probe, explicit=str(self.exe))
        self.assertEqual(runtime.store, "file")
        self.assertEqual(runtime.auth_args, calls[-1][:2])
        self.assertEqual(len(calls), 3)
        self.assertEqual(runtime.environment(self.env)["CODEX_HOME"], self.env["CODEX_HOME"])

    def test_non_chatgpt_stops_and_missing_is_distinct(self):
        for status, expected in [(Probe(0, "Other login"), "other_login"),
                                 (Probe(1, "Not logged in"), "login_missing"),
                                 (Probe(2, ""), "probe_failed")]:
            def probe(exe, args, env, cwd):
                return Probe(0, "codex-cli 0.163.0") if args == ("--version",) else status
            with self.assertRaises(RuntimeError) as caught:
                self.select(probe, explicit=str(self.exe))
            self.assertEqual(caught.exception.code, expected)

    def test_skip_old_runtime(self):
        other = self.home / ".local" / "bin" / self.exe.name
        self.touch(other)
        def probe(exe, args, env, cwd):
            if args == ("--version",):
                return Probe(0, "codex-cli 0.100.0" if exe == self.exe else "codex-cli 0.163.0")
            return Probe(0, "Logged in using ChatGPT")
        with patch("parallellife.runtime.candidates", return_value=[self.exe, other]):
            self.assertEqual(self.select(probe).executable, other)

    def test_data_paths(self):
        self.assertEqual(data_root(environ=self.env, home=self.home, system="Windows"),
                         Path(self.env["LOCALAPPDATA"]) / "ParallelLife")
        self.assertEqual(data_root(environ={}, home=self.home, system="Darwin"),
                         self.home / "Library" / "Application Support" / "ParallelLife")
        self.assertEqual(data_root(environ={"XDG_DATA_HOME": str(self.root)}, home=self.home, system="Linux"),
                         self.root / "ParallelLife")

    def test_v1_settings_and_consent_compatibility(self):
        image = self.root / "ref.png"
        image.write_bytes(b"synthetic")
        digest = hashlib.sha256(b"synthetic").hexdigest().upper()
        expected = hashlib.sha256(digest.encode()).hexdigest().upper()
        self.assertEqual(fingerprint([image]), expected)
        settings = self.root / "settings.json"
        settings.write_text(json.dumps({"referenceConsent": True, "consentFingerprint": expected,
                                        "futureField": "preserve"}), encoding="utf-8-sig")
        values = read_settings(self.root)
        self.assertTrue(consent_matches(values, [image]))
        self.assertEqual(values["futureField"], "preserve")
        image.write_bytes(b"changed")
        self.assertFalse(consent_matches(values, [image]))
        settings.write_text('{"referenceConsent":"true"}')
        with self.assertRaises(ValueError):
            read_settings(self.root)

    def test_schedule_interval_no_backlog(self):
        settings = read_settings(self.root)
        now = datetime.now(timezone.utc)
        record = {"createdUtc": (now - timedelta(hours=7)).isoformat()}
        self.assertFalse(due(settings, [record], now))
        settings.update(autoEnabled=True, intervalHours=6)
        self.assertTrue(due(settings, [record], now))
        self.assertFalse(due(settings, [{"createdUtc": now.isoformat()}], now))

    def test_rotation_never_starves(self):
        for roll in (0, 99):
            prior, seen = None, set()
            for _ in range(200):
                result = direction("Director", date(2026, 11, 27), prior, (roll,) * 5)
                prior = json.loads(json.dumps(result["rotation"]))
                seen.update(prior["selected"].items())
                self.assertLess(max(prior["misses"].values()), 40)
            self.assertEqual(len(seen), 18)

    def test_creative_preserves_rotation_and_prompt(self):
        summer = direction("Director", date(2026, 6, 1), rolls=(99,) * 5)
        self.assertEqual(summer["rotation"]["selected"], dict.fromkeys(("creative","presence","season","detail","rendering"), "free"))
        self.assertTrue(summer["text"].startswith("Director\n\nLocal calendar date: 2026-06-01 (Monday)."))
        christmas = direction("Director", date(2026, 12, 25), rolls=(0,0,20,0,0))
        self.assertEqual(christmas["rotation"]["selected"]["season"], "seasonal")
        self.assertIn("Creative nudge: be delightfully unhinged.", christmas["text"])
        self.assertIn("must look like a real photograph", christmas["text"])
        self.assertIn("rendering=photographic", christmas["text"])
        aged = direction("Director", date(2026, 6, 1),
                         {"misses": {"creative.glamour": 100}}, rolls=(99,) * 5)
        self.assertEqual(aged["creativeMode"], "glamour")
        self.assertEqual(aged["rotation"]["misses"]["creative.glamour"], 0)
        for roll, mode in ((0, "unhinged"), (10, "glamour"), (18, "location"), (25, "occasion"), (32, "novelty")):
            with self.subTest(mode=mode):
                selected = direction("Director", date(2026, 6, 1), rolls=(roll,99,99,99,99))
                self.assertEqual(selected["creativeMode"], mode)
                self.assertIn("creative=" + mode, selected["text"])
                self.assertIn("actual image-tool prompt", selected["text"])
        self.assertNotIn("SELECTED CREATIVE EMPHASIS", summer["text"])


    def test_ratings_shift_chances_without_excluding_a_style(self):
        from parallellife.creative import preferences
        def rated(rating, **selected):
            return {"rating": rating, "creativeRotation": {"selected": selected}}
        bad = rated("dislike", creative="novelty", detail="free")
        self.assertEqual(preferences([bad]), {"creative.novelty": 0.8})
        self.assertAlmostEqual(preferences([bad] * 2)["creative.novelty"], 0.64)
        self.assertEqual(preferences([bad] * 500)["creative.novelty"], 0.25)
        good = rated("like", creative="novelty")
        self.assertEqual(preferences([bad, good]), {})
        self.assertEqual(preferences([good] * 500)["creative.novelty"], 2.5)
        # Unrated, old and damaged records carry no preference.
        self.assertEqual(preferences([rated(None, creative="novelty"), rated("like", creative="retired", other="x"),
                                      rated("like", creative=["novelty"]), {"rating": "like"},
                                      {"rating": "like", "creativeRotation": []}]), {})
        # Even the most disliked style keeps returning, only less often.
        def share(liking):
            source, prior, count = random.Random(7), None, 0
            for _ in range(3000):
                result = direction("Director", date(2026, 6, 1), prior,
                                   tuple(source.randrange(100) for _ in range(5)), liking=liking)
                prior = result["rotation"]
                count += result["creativeMode"] == "novelty"
            return count / 3000
        shares = [share(preferences([bad] * n)) for n in (500, 2, 1, 0)] + [share(preferences([good] * 2))]
        self.assertEqual(shares, sorted(shares))
        self.assertGreater(shares[0], 0.01)
        self.assertLess(shares[0], shares[3] / 2)

    def test_glamour_can_be_switched_off(self):
        from parallellife.creative import WITHOUT_GLAMOUR
        prior = {"misses": {"creative.glamour": 1000}}
        for roll in range(100):
            result = direction("Director", date(2026, 6, 1), prior, rolls=(roll, 99, 99, 99, 99), glamour=False)
            self.assertNotEqual(result["creativeMode"], "glamour")
            self.assertTrue(result["text"].endswith(WITHOUT_GLAMOUR))
        self.assertNotIn(WITHOUT_GLAMOUR, direction("Director", date(2026, 6, 1))["text"])


if __name__ == "__main__":
    unittest.main()
