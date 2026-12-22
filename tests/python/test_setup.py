import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from PIL import Image

from parallellife.schedule import ScheduleError
from parallellife.setup import apply
from parallellife.state import SIGN_IN, read_settings


class SetupTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, self.photo, self.other = base / "data", base / "me.jpg", base / "you.jpg"
        Image.new("RGB", (32, 32), "red").save(self.photo)
        Image.new("RGB", (32, 32), "blue").save(self.other)
        self.schedule = Mock()

    def apply(self, **options):
        return apply(self.root, Path(__file__).resolve().parents[2], schedule=self.schedule, **options)

    def test_full_quiet_setup(self):
        result = self.apply(photos=[self.photo], allow=True, daily="08:30", ahead=1, glamour="off")
        self.assertEqual(result, {"ok": True, "photos": 1, "photosAllowed": True, "daily": "08:30",
                                  "ahead": 1, "glamour": "off"})
        self.assertFalse(read_settings(self.root)["glamour"])
        self.assertTrue(self.schedule.call_args.args[1])
        self.assertEqual(self.apply(daily="off")["daily"], "off")
        self.assertFalse(self.schedule.call_args.args[1])

    def test_daily_change_at_sign_in(self):
        self.assertEqual(self.apply(daily="sign-in")["daily"], SIGN_IN)
        self.assertTrue(self.schedule.call_args.args[1])
        self.assertEqual(read_settings(self.root)["dailyTime"], SIGN_IN)

    def test_glamour_is_off_until_switched_on_and_then_stays(self):
        self.assertFalse(read_settings(self.root)["glamour"])
        self.assertEqual(self.apply()["glamour"], "off")
        self.assertEqual(self.apply(glamour="on")["glamour"], "on")
        self.assertEqual(self.apply(ahead=2)["glamour"], "on")
        # Settings saved before this option existed follow the new default.
        saved = json.loads((self.root / "settings.json").read_text(encoding="utf-8"))
        del saved["glamour"]
        (self.root / "settings.json").write_text(json.dumps(saved), encoding="utf-8")
        self.assertFalse(read_settings(self.root)["glamour"])

    def test_photos_are_never_allowed_implicitly(self):
        self.assertFalse(self.apply(photos=[self.photo])["photosAllowed"])
        self.assertTrue(self.apply(allow=True)["photosAllowed"])
        self.assertFalse(self.apply(photos=[self.other])["photosAllowed"])
        self.schedule.assert_not_called()

    def test_nothing_changes_on_invalid_input(self):
        with self.assertRaises(ValueError):
            self.apply(photos=[self.photo], daily="25:00")
        self.assertFalse(self.root.exists())
        with self.assertRaises(ValueError):
            self.apply(allow=True)
        self.assertFalse((self.root / "settings.json").exists())

    def test_failed_schedule_is_not_reported_as_enabled(self):
        self.schedule.side_effect = ScheduleError("Native scheduler is unavailable.")
        with self.assertRaises(ValueError):
            self.apply(daily="09:00", glamour="off")
        settings = read_settings(self.root)
        self.assertFalse(settings["autoEnabled"])
        self.assertFalse(settings["glamour"])


if __name__ == "__main__":
    unittest.main()
