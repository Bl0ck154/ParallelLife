# Native desktop integration. Dot-sourcing this file has no side effects.
function Initialize-ParallelWallpaperNative {
    if ('ParallelLife.NativeWallpaper' -as [type]) { return }
    Add-Type -ErrorAction Stop -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
namespace ParallelLife {
    public static class NativeWallpaper {
        [StructLayout(LayoutKind.Sequential, CharSet = CharSet.Unicode)]
        public struct DisplayMode {
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
            public string deviceName;
            public ushort specVersion, driverVersion, size, driverExtra;
            public uint fields;
            // DEVMODEW display union: POINTL, orientation, fixed output.
            public int positionX, positionY;
            public uint orientation, fixedOutput;
            public short color, duplex, yResolution, ttOption, collate;
            [MarshalAs(UnmanagedType.ByValTStr, SizeConst = 32)]
            public string formName;
            public ushort logPixels;
            public uint bitsPerPel, pelsWidth, pelsHeight, displayFlags, displayFrequency;
            public uint icmMethod, icmIntent, mediaType, ditherType, reserved1, reserved2;
            public uint panningWidth, panningHeight;
        }

        [DllImport("user32.dll", EntryPoint = "EnumDisplaySettingsW",
            CharSet = CharSet.Unicode, ExactSpelling = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        private static extern bool EnumDisplaySettings(string device, int mode, ref DisplayMode data);

        public static int[] PrimaryResolution() {
            DisplayMode mode = new DisplayMode();
            mode.size = (ushort)Marshal.SizeOf(typeof(DisplayMode));
            // NULL device selects the primary display; current mode is in
            // physical pixels, not DPI-virtualized window coordinates.
            if (!EnumDisplaySettings(null, -1, ref mode))
                throw new InvalidOperationException("Cannot query primary display mode.");
            return new int[] { checked((int)mode.pelsWidth), checked((int)mode.pelsHeight) };
        }

        [DllImport("user32.dll", EntryPoint = "SystemParametersInfoW",
            CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool Get(uint action, uint param, StringBuilder value, uint flags);

        [DllImport("user32.dll", EntryPoint = "SystemParametersInfoW",
            CharSet = CharSet.Unicode, ExactSpelling = true, SetLastError = true)]
        [return: MarshalAs(UnmanagedType.Bool)]
        public static extern bool Set(uint action, uint param, string value, uint flags);
    }
}
'@
}

function Get-ParallelNativeDisplaySize {
    Initialize-ParallelWallpaperNative
    $resolution = [ParallelLife.NativeWallpaper]::PrimaryResolution()
    [pscustomobject]@{ Width = $resolution[0]; Height = $resolution[1] }
}

function Get-ParallelDisplaySize {
    $ErrorActionPreference = 'Stop'
    $size = Get-ParallelNativeDisplaySize
    if ($size.Width -le 0 -or $size.Height -le 0) {
        throw 'Primary display has invalid dimensions.'
    }
    [pscustomobject]@{ Width = [int]$size.Width; Height = [int]$size.Height }
}

function Get-ParallelNativeWallpaperPath {
    Initialize-ParallelWallpaperNative
    $buffer = [System.Text.StringBuilder]::new(32768)
    if (-not [ParallelLife.NativeWallpaper]::Get(0x0073, $buffer.Capacity, $buffer, 0)) {
        throw 'Cannot read the existing desktop wallpaper.'
    }
    $buffer.ToString()
}

function Set-ParallelNativeWallpaper {
    param([AllowEmptyString()][string]$Path)
    Initialize-ParallelWallpaperNative
    # SPI_SETDESKWALLPAPER, SPIF_UPDATEINIFILE | SPIF_SENDCHANGE.
    if (-not [ParallelLife.NativeWallpaper]::Set(0x0014, 0, $Path, 3)) {
        throw [System.ComponentModel.Win32Exception]::new(
            [Runtime.InteropServices.Marshal]::GetLastWin32Error())
    }
}

function Get-ParallelWallpaperStyle {
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Control Panel\Desktop', $false)
    if ($null -eq $key) { throw 'Cannot read desktop wallpaper style.' }
    try {
        $snapshot = @{}
        foreach ($name in @('WallpaperStyle', 'TileWallpaper')) {
            if ($key.GetValueNames() -contains $name) {
                $snapshot[$name] = @{
                    Exists = $true
                    Value = $key.GetValue($name, $null, [Microsoft.Win32.RegistryValueOptions]::DoNotExpandEnvironmentNames)
                    Kind = $key.GetValueKind($name)
                }
            } else {
                $snapshot[$name] = @{ Exists = $false }
            }
        }
        $snapshot
    } finally { $key.Dispose() }
}

function Write-ParallelWallpaperStyle {
    param([Parameter(Mandatory)][hashtable]$Style)
    $key = [Microsoft.Win32.Registry]::CurrentUser.OpenSubKey('Control Panel\Desktop', $true)
    if ($null -eq $key) { throw 'Cannot write desktop wallpaper style.' }
    try {
        foreach ($name in @('WallpaperStyle', 'TileWallpaper')) {
            $entry = $Style[$name]
            if ($entry.Exists) {
                $key.SetValue($name, $entry.Value, $entry.Kind)
            } else {
                $key.DeleteValue($name, $false)
            }
        }
    } finally { $key.Dispose() }
}

function Set-ParallelWallpaper {
    [CmdletBinding()]
    param([Parameter(Mandatory)][string]$Path)
    $ErrorActionPreference = 'Stop'

    if ($Path -notmatch '^(?:[a-zA-Z]:[\\/]|\\\\[^\\]+\\[^\\]+(?:\\|$))') {
        throw 'Wallpaper path must be absolute.'
    }
    $Path = [IO.Path]::GetFullPath($Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw 'Wallpaper image does not exist.'
    }
    if ([IO.Path]::GetExtension($Path) -notin @('.jpg', '.jpeg', '.png')) {
        throw 'Wallpaper image must be JPG or PNG.'
    }

    # The worker validates and crops the raster first. Touch only the two
    # desktop style values required for aspect-preserving Fill.
    $previousPath = Get-ParallelNativeWallpaperPath
    $previousStyle = Get-ParallelWallpaperStyle
    $fillStyle = @{
        WallpaperStyle = @{ Exists = $true; Value = '10'; Kind = [Microsoft.Win32.RegistryValueKind]::String }
        TileWallpaper = @{ Exists = $true; Value = '0'; Kind = [Microsoft.Win32.RegistryValueKind]::String }
    }
    try {
        Write-ParallelWallpaperStyle -Style $fillStyle
        Set-ParallelNativeWallpaper -Path $Path
    } catch {
        # Restore the exact previous values (including absent keys/types).
        # Attempt both recoveries even if one of them fails.
        $rollbackFailed = $false
        try { Write-ParallelWallpaperStyle -Style $previousStyle }
        catch { $rollbackFailed = $true }
        try {
            if ((Get-ParallelNativeWallpaperPath) -ne $previousPath) {
                Set-ParallelNativeWallpaper -Path $previousPath
            }
        } catch { $rollbackFailed = $true }
        if ($rollbackFailed) {
            throw 'Wallpaper application failed and Windows could not fully restore the previous desktop settings.'
        }
        throw
    }
}
