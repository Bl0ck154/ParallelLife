# Combined offline smoke. Production bridge/worker/UI helpers; only process and Windows desktop calls are faked.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$source = Split-Path -Parent $PSScriptRoot
$root = Join-Path ([IO.Path]::GetTempPath()) ('ParallelLife integration ' + [char]0x0416 + ' ' + [guid]::NewGuid())
$fixture = Join-Path $root 'app'
$data = Join-Path $root 'data'
[void][IO.Directory]::CreateDirectory($fixture)
[void][IO.Directory]::CreateDirectory((Join-Path $data 'references'))
$env:PARALLEL_INTEGRATION_ROOT = $root
$exe = Join-Path $PSHOME 'powershell.exe'
function Assert-Integration($Condition,[string]$Message) {
    if (-not $Condition) { throw "FAIL: $Message" }
    Write-Host "PASS: $Message"
}
function Run-Integration {
    param([string[]]$Arguments = @())
    $ErrorActionPreference = 'Continue'
    & $exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $fixture 'Generate.ps1') -DataRoot $data @Arguments 2>$null | Out-Host
    $LASTEXITCODE
}
try {
    foreach ($name in @('App.ps1','Generate.ps1','Codex.ps1','Wallpaper.ps1','Director.md','Schedule.ps1')) {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination $fixture
    }
    . (Join-Path $fixture 'App.ps1') -DataRoot $data -NoGui
    $b = [Drawing.Bitmap]::new(80,60)
    try { $b.Save((Join-Path (Join-Path $data 'references') 'test.png'),[Drawing.Imaging.ImageFormat]::Png) }
    finally { $b.Dispose() }
    $settings = New-PLSettings
    $settings.referenceConsent = $true
    $settings.consentFingerprint = Get-PLFingerprint $data
    $settings.codexPath = Join-Path $root 'codex.exe'
    [IO.File]::WriteAllBytes($settings.codexPath,[byte[]](0))
    Save-PLSettings $data $settings
    @'

function Get-ParallelNativeDisplaySize { [pscustomobject]@{Width=160;Height=90} }
function Get-ParallelNativeWallpaperPath { '' }
function Get-ParallelWallpaperStyle { @{} }
function Write-ParallelWallpaperStyle { param($Style) }
function Set-ParallelNativeWallpaper {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { throw 'Missing image.' }
    Add-Content -LiteralPath (Join-Path $env:PARALLEL_INTEGRATION_ROOT 'applied.txt') -Value $Path
}
'@ | Add-Content -LiteralPath (Join-Path $fixture 'Wallpaper.ps1') -Encoding UTF8
    Assert-Integration ((Run-Integration) -eq 1) 'unverified native capability fails closed'
    $status = Read-PLStatus $data
    Assert-Integration ($status.state -eq 'failed' -and $status.message -match 'not verified.*No photos') 'actionable safe capability error reaches UI'
    Assert-Integration (-not (Test-Path (Join-Path $root 'applied.txt'))) 'gate never applies an image'
    Assert-Integration (-not (Test-Path (Join-Path $data 'history.json'))) 'gate never records success'
    # Test-only override in the isolated fixture. No configuration switch or live bypass.
    @'

function Assert-ParallelCodexCapability { param([string]$Executable) }
function Invoke-ParallelCodexProcess {
    param($Executable,$Arguments,$JobDir,$Prompt,$TimeoutSeconds)
    if ($TimeoutSeconds -ne 600 -or $Prompt -notmatch '160x90' -or
        @($Arguments | Where-Object { $_ -eq '--image' }).Count -ne 1) { throw 'Incorrect bridge invocation.' }
    $b = [Drawing.Bitmap]::new(80,60)
    try { $b.Save((Join-Path $JobDir 'wallpaper.png'),[Drawing.Imaging.ImageFormat]::Png) }
    finally { $b.Dispose() }
    [IO.File]::WriteAllText((Join-Path $JobDir 'result.json'),'{"imageFile":"wallpaper.png","concept":"Offline integration concept"}')
}
'@ | Add-Content -LiteralPath (Join-Path $fixture 'Codex.ps1') -Encoding UTF8
    $id = [guid]::NewGuid().ToString()
    Assert-Integration ((Run-Integration @('-JobId',$id)) -eq 0) 'real worker and bridge contract accepts synthetic output'
    $current = Get-PLCurrent $data
    Assert-Integration ($current.Record.id -eq $id -and $current.Record.width -eq 80 -and $current.Record.height -eq 45) 'UI reads cropped wallpaper and history'
    Assert-Integration ((Read-PLStatus $data).state -eq 'succeeded') 'successful status'
    Assert-Integration ((Run-Integration @('-Mode','Feedback','-FeedbackId',$id,'-Rating','favorite')) -eq 0) 'feedback uses worker'
    Assert-Integration ((Get-PLCurrent $data).Record.favorite) 'favorite visible to UI'
    Assert-Integration ((Run-Integration @('-Mode','Scheduled')) -eq 0) 'disabled scheduled invocation is a no-op'
    Assert-Integration (@(Get-Content (Join-Path $root 'applied.txt')).Count -eq 1) 'only one wallpaper application'
    Write-Host 'Integration PASS (offline, no real Codex or desktop changes)'
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
