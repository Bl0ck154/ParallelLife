"""Small platform adapters for the current user's desktop; no changes on import."""
from __future__ import annotations

import ctypes
import asyncio
from pathlib import Path
import os
import platform
import re
import subprocess

from .processes import hidden_process_options

from .state import plain


class DesktopError(Exception):
    pass


def command(args: list[str]) -> str:
    try:
        result = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=15,
                                check=False, **hidden_process_options())
        if result.returncode:
            raise DesktopError("Desktop command failed.")
        return result.stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        raise DesktopError("Required desktop service is unavailable.") from None


def _positive(size: tuple[int, int]) -> tuple[int, int]:
    if len(size) != 2 or any(type(n) is not int or not 1 <= n <= 65535 for n in size):
        raise DesktopError("Cannot determine the primary display size.")
    return size


def windows_size() -> tuple[int, int]:
    # Current display mode is in physical pixels, not DPI-virtualized window coordinates.
    from ctypes import wintypes

    class Mode(ctypes.Structure):
        _fields_ = [
            ("deviceName", wintypes.WCHAR * 32),
            ("specVersion", wintypes.WORD), ("driverVersion", wintypes.WORD),
            ("size", wintypes.WORD), ("driverExtra", wintypes.WORD), ("fields", wintypes.DWORD),
            ("positionX", wintypes.LONG), ("positionY", wintypes.LONG),
            ("orientation", wintypes.DWORD), ("fixedOutput", wintypes.DWORD),
            ("color", ctypes.c_short), ("duplex", ctypes.c_short), ("yResolution", ctypes.c_short),
            ("ttOption", ctypes.c_short), ("collate", ctypes.c_short),
            ("formName", wintypes.WCHAR * 32), ("logPixels", wintypes.WORD),
            ("bitsPerPel", wintypes.DWORD), ("pelsWidth", wintypes.DWORD),
            ("pelsHeight", wintypes.DWORD), ("displayFlags", wintypes.DWORD),
            ("displayFrequency", wintypes.DWORD), ("icmMethod", wintypes.DWORD),
            ("icmIntent", wintypes.DWORD), ("mediaType", wintypes.DWORD),
            ("ditherType", wintypes.DWORD), ("reserved1", wintypes.DWORD),
            ("reserved2", wintypes.DWORD), ("panningWidth", wintypes.DWORD), ("panningHeight", wintypes.DWORD),
        ]

    query = ctypes.windll.user32.EnumDisplaySettingsW
    query.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(Mode)]
    query.restype = wintypes.BOOL
    mode = Mode()
    mode.size = ctypes.sizeof(Mode)
    if not query(None, 0xFFFFFFFF, ctypes.byref(mode)):
        raise DesktopError("Cannot query primary Windows display mode.")
    return _positive((mode.pelsWidth, mode.pelsHeight))


def mac_size() -> tuple[int, int]:
    try:
        cg = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
        cg.CGMainDisplayID.restype = ctypes.c_uint32
        cg.CGDisplayCopyDisplayMode.argtypes = [ctypes.c_uint32]
        cg.CGDisplayCopyDisplayMode.restype = ctypes.c_void_p
        for fn in (cg.CGDisplayModeGetPixelWidth, cg.CGDisplayModeGetPixelHeight):
            fn.argtypes = [ctypes.c_void_p]
            fn.restype = ctypes.c_size_t
        cg.CGDisplayModeRelease.argtypes = [ctypes.c_void_p]
        cg.CGDisplayModeRelease.restype = None
        mode = cg.CGDisplayCopyDisplayMode(cg.CGMainDisplayID())
        if not mode:
            raise DesktopError("Cannot query primary macOS display mode.")
        try:
            return _positive((cg.CGDisplayModeGetPixelWidth(mode), cg.CGDisplayModeGetPixelHeight(mode)))
        finally:
            cg.CGDisplayModeRelease(mode)
    except OSError:
        raise DesktopError("macOS display service is unavailable.") from None


def gnome_supported(environ=None) -> bool:
    env = os.environ if environ is None else environ
    names = (env.get("XDG_CURRENT_DESKTOP", "") + ":" + env.get("XDG_SESSION_DESKTOP", "")).lower()
    return "gnome" in names.split(":") or "ubuntu" in names.split(":")


def mutter_size(state) -> tuple[int, int]:
    """Parse Mutter DisplayConfig.GetCurrentState's typed D-Bus response."""
    try:
        _, monitors, logical, _ = state
        primary = [item for item in logical if item[4]]
        if len(primary) != 1:
            raise ValueError()
        _, _, _, transform, _, specs, _ = primary[0]
        if transform not in range(8):
            raise ValueError()
        dimensions = set()
        for spec in specs:
            matching = [m for m in monitors if tuple(m[0]) == tuple(spec)]
            if len(matching) != 1:
                raise ValueError()
            modes = [m for m in matching[0][1]
                     if getattr(m[6].get("is-current"), "value", False) is True]
            if len(modes) != 1:
                raise ValueError()
            w, h = modes[0][1:3]
            dimensions.add((h, w) if transform in (1, 3, 5, 7) else (w, h))
        if len(dimensions) != 1:
            raise ValueError()
        return _positive(dimensions.pop())
    except (ValueError, TypeError, IndexError, AttributeError):
        raise DesktopError("Cannot identify the primary GNOME display mode.") from None


async def _mutter_state():
    from dbus_next.aio import MessageBus
    bus = await MessageBus().connect()
    try:
        name = "org.gnome.Mutter.DisplayConfig"
        path = "/org/gnome/Mutter/DisplayConfig"
        introspection = await bus.introspect(name, path)
        proxy = bus.get_proxy_object(name, path, introspection)
        return await proxy.get_interface(name).call_get_current_state()
    finally:
        bus.disconnect()


def wayland_size() -> tuple[int, int]:
    async def bounded():
        return await asyncio.wait_for(_mutter_state(), timeout=10)
    try:
        return mutter_size(asyncio.run(bounded()))
    except DesktopError:
        raise
    except Exception:
        raise DesktopError("GNOME Wayland display service is unavailable.") from None


def linux_size(*, runner=command, environ=None) -> tuple[int, int]:
    env = os.environ if environ is None else environ
    if not gnome_supported(env):
        raise DesktopError("This Linux desktop is not supported yet; GNOME is the initial target.")
    if env.get("XDG_SESSION_TYPE", "").lower() == "wayland":
        return wayland_size()
    result = runner(["xrandr", "--current"])
    match = re.search(r"^\S+ connected primary (\d+)x(\d+)[+-]", result, re.MULTILINE)
    if not match:
        # A single connected display is unambiguous even if not marked primary.
        displays = re.findall(r"^\S+ connected (\d+)x(\d+)[+-]", result, re.MULTILINE)
        if len(displays) != 1:
            raise DesktopError("Cannot identify a primary Linux display.")
        return _positive(tuple(map(int, displays[0])))
    return _positive(tuple(map(int, match.groups())))


def display_size() -> tuple[int, int]:
    system = platform.system()
    if system == "Windows":
        return windows_size()
    if system == "Darwin":
        return mac_size()
    if system == "Linux":
        return linux_size()
    raise DesktopError("Unsupported operating system.")


def windows_wallpaper(path: Path) -> None:
    from ctypes import wintypes
    import winreg
    spi = ctypes.windll.user32.SystemParametersInfoW
    spi.argtypes = [wintypes.UINT, wintypes.UINT, ctypes.c_void_p, wintypes.UINT]
    spi.restype = wintypes.BOOL
    buffer = ctypes.create_unicode_buffer(32768)
    if not spi(0x0073, len(buffer), ctypes.cast(buffer, ctypes.c_void_p), 0):
        raise DesktopError("Cannot read the existing desktop wallpaper.")
    previous = buffer.value

    def apply(value: str) -> None:
        text = ctypes.create_unicode_buffer(value)
        if not spi(0x0014, 0, ctypes.cast(text, ctypes.c_void_p), 3):
            raise DesktopError("Windows could not set the desktop wallpaper.")

    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Control Panel\Desktop", 0,
                        winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE) as key:
        old = {}
        for name in ("WallpaperStyle", "TileWallpaper"):
            try:
                old[name] = winreg.QueryValueEx(key, name)
            except FileNotFoundError:
                old[name] = None
        try:
            winreg.SetValueEx(key, "WallpaperStyle", 0, winreg.REG_SZ, "10")
            winreg.SetValueEx(key, "TileWallpaper", 0, winreg.REG_SZ, "0")
            apply(str(path))
        except Exception as exc:
            failed = False
            for name, value in old.items():
                try:
                    if value is None:
                        try:
                            winreg.DeleteValue(key, name)
                        except FileNotFoundError:
                            pass
                    else:
                        winreg.SetValueEx(key, name, 0, value[1], value[0])
                except OSError:
                    failed = True
            try:
                apply(previous)
            except DesktopError:
                failed = True
            if failed:
                raise DesktopError("Wallpaper application failed; Windows could not fully restore the previous settings.") from None
            raise DesktopError("Windows wallpaper application failed.") from exc


# Pass filenames as argv, never interpolate them into AppleScript source.
MAC_SCRIPT = """on run argv
    tell application "System Events"
        set targetDesktop to desktop 1
        set oldPicture to picture of targetDesktop
        try
            set picture of targetDesktop to (POSIX file (item 1 of argv))
        on error
            try
                set picture of targetDesktop to oldPicture
            end try
            error "Wallpaper application failed."
        end try
    end tell
end run"""


def mac_wallpaper(path: Path, *, runner=command) -> None:
    runner(["/usr/bin/osascript", "-e", MAC_SCRIPT, str(path)])


def gnome_wallpaper(path: Path, *, runner=command, environ=None) -> None:
    if not gnome_supported(environ):
        raise DesktopError("This Linux desktop is not supported yet.")
    schema = "org.gnome.desktop.background"
    keys = set(runner(["gsettings", "list-keys", schema]).splitlines())
    if "picture-uri" not in keys:
        raise DesktopError("GNOME wallpaper setting is unavailable.")
    names = [name for name in ("picture-uri", "picture-uri-dark") if name in keys]
    old = {name: runner(["gsettings", "get", schema, name]) for name in names}
    # Path.as_uri percent-encodes quotes/spaces; wrap as a GVariant string.
    value = "'" + path.as_uri() + "'"
    changed = []
    try:
        for name in names:
            changed.append(name)
            runner(["gsettings", "set", schema, name, value])
    except DesktopError:
        failed = False
        for name in reversed(changed):
            try:
                runner(["gsettings", "set", schema, name, old[name]])
            except DesktopError:
                failed = True
        if failed:
            raise DesktopError("GNOME could not fully restore the previous wallpaper.") from None
        raise


def apply_wallpaper(path: Path) -> None:
    if not path.is_absolute() or path.suffix.lower() not in (".png", ".jpg", ".jpeg"):
        raise DesktopError("Expected an absolute validated wallpaper image.")
    plain(path)
    if not path.is_file():
        raise DesktopError("Wallpaper image does not exist.")
    system = platform.system()
    if system == "Windows":
        windows_wallpaper(path)
    elif system == "Darwin":
        mac_wallpaper(path)
    elif system == "Linux":
        gnome_wallpaper(path)
    else:
        raise DesktopError("Unsupported operating system.")


def copy_wallpaper_image(path: Path, owner: int) -> None:
    """Publish full-resolution pixels to the Windows clipboard (CF_DIB)."""
    from io import BytesIO
    from ctypes import wintypes
    from .images import decode

    if platform.system() != "Windows":
        raise DesktopError("Image clipboard is not supported on this platform.")
    plain(path)
    with decode(path) as image, BytesIO() as bmp:
        image.save(bmp, format="BMP")
        data = bmp.getvalue()[14:]  # CF_DIB has no BITMAPFILEHEADER.

    kernel = ctypes.windll.kernel32
    user = ctypes.windll.user32
    kernel.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalLock.restype = ctypes.c_void_p
    kernel.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalUnlock.restype = wintypes.BOOL
    kernel.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel.GlobalFree.restype = wintypes.HGLOBAL
    user.OpenClipboard.argtypes = [wintypes.HWND]
    user.OpenClipboard.restype = wintypes.BOOL
    user.EmptyClipboard.argtypes = []
    user.EmptyClipboard.restype = wintypes.BOOL
    user.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user.SetClipboardData.restype = wintypes.HANDLE
    user.CloseClipboard.argtypes = []
    user.CloseClipboard.restype = wintypes.BOOL

    handle = kernel.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
    if not handle:
        raise DesktopError("Could not allocate clipboard image.")
    try:
        pointer = kernel.GlobalLock(handle)
        if not pointer:
            raise DesktopError("Could not access clipboard image.")
        try:
            ctypes.memmove(pointer, data, len(data))
        finally:
            kernel.GlobalUnlock(handle)
        if not user.OpenClipboard(owner):
            raise DesktopError("Clipboard is busy. Try again.")
        try:
            if not user.EmptyClipboard() or not user.SetClipboardData(8, handle):  # CF_DIB
                raise DesktopError("Could not copy image.")
            handle = None  # Windows owns the memory after SetClipboardData succeeds.
        finally:
            user.CloseClipboard()
    finally:
        if handle:
            kernel.GlobalFree(handle)
