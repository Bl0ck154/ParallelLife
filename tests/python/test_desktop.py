import os
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from parallellife.desktop import (DesktopError, apply_wallpaper, display_size, gnome_wallpaper,
                                  linux_size, mac_wallpaper, mutter_size)


class DesktopTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.image = self.root / "wall paper ' Ж.jpg"
        self.image.write_bytes(b"fixture")
        self.env = {"XDG_CURRENT_DESKTOP": "ubuntu:GNOME", "XDG_SESSION_TYPE": "x11"}

    def test_platform_dispatch(self):
        for system, method in (("Windows", "windows_size"), ("Darwin", "mac_size"), ("Linux", "linux_size")):
            with patch("parallellife.desktop.platform.system", return_value=system), patch(
                    "parallellife.desktop." + method, return_value=(1920,1080)) as get:
                self.assertEqual(display_size(), (1920,1080))
                get.assert_called_once()
        with patch("parallellife.desktop.platform.system", return_value="Windows"), patch(
                "parallellife.desktop.windows_wallpaper") as apply:
            apply_wallpaper(self.image)
            apply.assert_called_once_with(self.image)

    def test_xrandr_primary_and_ambiguous(self):
        output = "HDMI-1 connected 1280x720+1920+0\nDP-1 connected primary 1920x1080+0+0"
        self.assertEqual(linux_size(runner=lambda _: output, environ=self.env), (1920,1080))
        with self.assertRaises(DesktopError):
            linux_size(runner=lambda _: output.replace("primary ", ""), environ=self.env)
        with self.assertRaises(DesktopError):
            linux_size(runner=lambda _: output, environ={"XDG_CURRENT_DESKTOP":"KDE"})

    def test_mutter_physical_mode_and_rotation(self):
        spec = ["DP-1", "vendor", "product", "serial"]
        inactive = ["old", 1920, 1080, 60., 1., [1.], {}]
        active = ["current", 3840, 2160, 60., 2., [1.,2.], {"is-current": SimpleNamespace(value=True)}]
        monitors = [[spec, [inactive, active], {}]]
        logical = [[0,0,2.,1,True,[spec],{}]]
        self.assertEqual(mutter_size([1,monitors,logical,{}]), (2160,3840))
        with self.assertRaises(DesktopError):
            mutter_size([1,monitors,[],{}])
        with patch("parallellife.desktop.wayland_size", return_value=(3840,2160)):
            self.assertEqual(linux_size(environ={**self.env,"XDG_SESSION_TYPE":"wayland"}), (3840,2160))

    def test_mac_path_is_argument_not_script(self):
        calls = []
        mac_wallpaper(self.image, runner=lambda args: calls.append(args))
        self.assertEqual(calls[0][-1], str(self.image))
        self.assertNotIn(str(self.image), calls[0][-2])

    def test_gnome_light_dark_rollback(self):
        calls = []
        schema = "org.gnome.desktop.background"
        old = {"picture-uri": "'file:///old-light.jpg'", "picture-uri-dark": "'file:///old-dark.jpg'"}
        def runner(args):
            calls.append(args)
            if args[1] == "list-keys":
                return "picture-uri\npicture-uri-dark"
            if args[1] == "get":
                return old[args[-1]]
            if args[-2] == "picture-uri-dark" and args[-1] != old["picture-uri-dark"]:
                raise DesktopError("mock failure")
            return ""
        with self.assertRaises(DesktopError):
            gnome_wallpaper(self.image, runner=runner, environ=self.env)
        self.assertEqual(calls[-2:], [["gsettings","set",schema,"picture-uri-dark",old["picture-uri-dark"]],
                                      ["gsettings","set",schema,"picture-uri",old["picture-uri"]]])
        self.assertIn("%27", calls[3][-1])
        self.assertIn("%20", calls[3][-1])


if __name__ == "__main__":
    unittest.main()
