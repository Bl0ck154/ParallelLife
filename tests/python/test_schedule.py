import os
from datetime import datetime, timedelta

import subprocess
from unittest.mock import Mock
from pathlib import Path
import plistlib
import sys
import tempfile
import unittest
from unittest.mock import patch

from parallellife.state import due, DEFAULTS
from parallellife.schedule import (LABEL, SERVICE, TIMER, Schedule, ScheduleError, configure_linux,
                                   configure_mac, linux_units, mac_agent, windows_args, windows_schedule, schedule_summary)


class ScheduleTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.plan = Schedule(Path(sys.executable), self.root / "source % folder",
                             self.root / "data $ Ж", 24, "09:15")

    def test_shared_worker_and_calendar(self):
        agent = plistlib.loads(mac_agent(self.plan))
        self.assertEqual(agent["ProgramArguments"], self.plan.argv)
        self.assertEqual(agent["StartCalendarInterval"], {"Minute":15})
        self.assertTrue(agent["RunAtLoad"])
        units = linux_units(self.plan)
        self.assertIn("OnCalendar=*-*-* *:15:00", units[TIMER])
        self.assertIn("Persistent=true", units[TIMER])
        self.assertIn("graphical-session.target", units[SERVICE])
        # Each Codex attempt is bounded; a service-wide cap must not kill valid
        # retry, prefetch or dependency-install work mid-flight.
        self.assertIn("TimeoutStartSec=infinity", units[SERVICE])
        self.assertIn("%% folder", units[SERVICE])
        self.assertIn("$$ Ж", units[SERVICE])
        args = windows_args(self.plan, True)
        self.assertIn(str(self.plan.data_root), args)
        self.assertIn("Enable", args)
        self.assertIn(str(self.plan.checkout / "ConfigureSchedule.ps1"), args)
        self.assertIn(str(self.plan.executable), args)
        self.assertNotIn("-ExecutionPolicy Bypass", args)
        hourly = Schedule(self.plan.executable, self.plan.checkout, self.plan.data_root, 6, "09:15")
        self.assertEqual(plistlib.loads(mac_agent(hourly))["StartCalendarInterval"], {"Minute":15})
        self.assertIn("OnCalendar=*-*-* *:15:00", linux_units(hourly)[TIMER])

    def test_daily_retry_and_no_extra_generation(self):
        settings = {**DEFAULTS, "autoEnabled": True, "dailyTime": "09:15"}
        slot = datetime.now().astimezone().replace(hour=9, minute=15, second=0, microsecond=0)
        history = [{"createdUtc": (slot - timedelta(days=1)).isoformat()}]
        self.assertFalse(due(settings, history, slot - timedelta(hours=1)))
        self.assertTrue(due(settings, history, slot))
        # A failed run leaves history unchanged; the next hourly trigger retries.
        self.assertTrue(due(settings, history, slot + timedelta(hours=1)))
        history.append({"createdUtc": (slot + timedelta(hours=1, minutes=5)).isoformat()})
        self.assertFalse(due(settings, history, slot + timedelta(hours=2)))

    def test_windows_inspection_and_summary(self):
        runner = Mock(return_value=subprocess.CompletedProcess([], 0,
            '{"state":"registered","repaired":true,"nextRun":"2026-12-09T09:15:00","lastResult":0}', ""))
        result = windows_schedule(self.plan.checkout, self.plan.data_root, "Reconcile", executable=self.plan.executable, runner=runner)
        args = runner.call_args.args[0]
        self.assertIn("Reconcile", args)
        self.assertIn(str(self.plan.data_root), args)
        self.assertIn("Repaired automatically", schedule_summary(result))
        self.assertIn("Next check: 2026-12-09 09:15", schedule_summary(result))
        windows_schedule(self.plan.checkout, self.plan.data_root, "Inspect", executable=self.plan.executable, runner=runner)
        self.assertIn("-Python", runner.call_args.args[0])
        self.assertIn(str(self.plan.executable), runner.call_args.args[0])
        runner.side_effect = subprocess.CalledProcessError(1, args)
        with self.assertRaises(ScheduleError):
            windows_schedule(self.plan.checkout, self.plan.data_root, "Inspect", executable=self.plan.executable, runner=runner)

    @unittest.skipUnless(os.name == "nt", "Windows Task Scheduler API")
    def test_windows_scheduler_migration_mock(self):
        checkout = Path(__file__).resolve().parents[2]
        powershell = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(powershell), "-NoProfile", "-NonInteractive",
                                 "-ExecutionPolicy", "RemoteSigned", "-File", str(checkout / "tests" / "Test-C.ps1")],
                                capture_output=True, text=True, errors="replace", timeout=60)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("C mock tests PASS", result.stdout)

    def test_invalid_schedule(self):
        for interval, clock in [(3,"09:00"), (24,"24:00"), (24,"9:00")]:
            with self.assertRaises(ValueError):
                Schedule(self.plan.executable, self.plan.checkout, self.plan.data_root, interval, clock)

    def test_launchagent_enable_disable_and_unmanaged_refusal(self):
        calls = []
        def runner(args, *, allow_failure=False):
            calls.append(args)
            return 1 if args[1] == "print" else 0
        path = self.root / "Library" / "LaunchAgents" / (LABEL + ".plist")
        configure_mac(self.plan, True, home=self.root, uid=123, runner=runner)
        self.assertTrue(path.is_file())
        self.assertEqual(calls[-1][1:3], ["bootstrap","gui/123"])
        configure_mac(self.plan, False, home=self.root, uid=123, runner=runner)
        self.assertFalse(path.exists())
        path.write_bytes(b"not managed")
        with self.assertRaises(ScheduleError):
            configure_mac(self.plan, True, home=self.root, uid=123, runner=runner)
        self.assertEqual(path.read_bytes(), b"not managed")

    def test_systemd_install_and_rollback(self):
        calls = []
        def runner(args, *, allow_failure=False):
            calls.append(args)
            if "is-active" in args and "graphical-session.target" in args:
                return 0
            if "is-active" in args or "is-enabled" in args:
                return 1
            if "enable" in args:
                raise ScheduleError("synthetic enable failure")
            return 0
        config = self.root / "config"
        with patch.dict(os.environ, {"XDG_CONFIG_HOME":str(config), "XDG_CURRENT_DESKTOP":"GNOME"}):
            with self.assertRaises(ScheduleError):
                configure_linux(self.plan, True, home=self.root, runner=runner)
        self.assertFalse((config / "systemd" / "user" / SERVICE).exists())
        self.assertFalse((config / "systemd" / "user" / TIMER).exists())
        self.assertTrue(any("daemon-reload" in c for c in calls))


if __name__ == "__main__":
    unittest.main()
