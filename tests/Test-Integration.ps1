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
    foreach ($name in @('App.ps1','Generate.ps1','Codex.ps1','Wallpaper.ps1','Director.md','Schedule.ps1','VERSION')) {
        Copy-Item -LiteralPath (Join-Path $source $name) -Destination $fixture
    }
    Copy-Item -LiteralPath (Join-Path $source 'assets') -Destination $fixture -Recurse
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
    Assert-Integration ((Run-Integration) -eq 1) 'invalid CLI fails closed'
    $status = Read-PLStatus $data
    Assert-Integration ($status.state -eq 'failed' -and $status.message -match 'verify its version.*No photos') 'actionable safe capability error reaches UI'
    Assert-Integration (-not (Test-Path (Join-Path $root 'applied.txt'))) 'gate never applies an image'
    Assert-Integration (-not (Test-Path (Join-Path $data 'history.json'))) 'gate never records success'
    # Test-only override in the isolated fixture. No configuration switch or live bypass.
    @'

function Invoke-ParallelCodexProbe {
    param($Executable,$Arguments,$JobDir)
    if ($Arguments -contains '--version') { return 'codex-cli 0.163.0' }
    'Logged in using ChatGPT'
}
function Get-ParallelCodexHome { $env:PARALLEL_INTEGRATION_ROOT }
function Invoke-ParallelCodexProcess {
    param($Executable,$Arguments,$JobDir,$Prompt,$TimeoutSeconds,[switch]$CaptureThread)
    if ($TimeoutSeconds -ne 360 -or $Prompt -notmatch '160x90' -or
        @($Arguments | Where-Object { $_ -eq '--image' }).Count -ne 1) { throw 'Incorrect bridge invocation.' }
    # Simulate one transient backend failure per job; the bridge must retry.
    $marker = Join-Path $JobDir 'fake-attempt'
    Add-Content -LiteralPath (Join-Path $env:PARALLEL_INTEGRATION_ROOT 'attempts.txt') -Value $JobDir
    if (-not (Test-Path -LiteralPath $marker)) {
        [IO.File]::WriteAllText($marker, '1')
        [IO.File]::WriteAllText((Join-Path $JobDir 'result.json'), '{"concept":"stale","imagePrompt":null}')
        throw (New-ParallelCodexError 'CodexFailed' 'Codex CLI failed (exit 1). 503 Service Unavailable')
    }
    $threadId = [guid]::NewGuid().ToString('D')
    $dir = Join-Path (Join-Path $env:PARALLEL_INTEGRATION_ROOT 'generated_images') $threadId
    [void][IO.Directory]::CreateDirectory($dir)
    $b = [Drawing.Bitmap]::new(80,60)
    try { $b.Save((Join-Path $dir 'call_1.png'),[Drawing.Imaging.ImageFormat]::Png) }
    finally { $b.Dispose() }
    [IO.File]::WriteAllText((Join-Path $JobDir 'result.json'),'{"concept":"Offline integration concept","imagePrompt":"Synthetic scene prompt"}')
    $threadId
}
'@ | Add-Content -LiteralPath (Join-Path $fixture 'Codex.ps1') -Encoding UTF8
    $id = [guid]::NewGuid().ToString()
    Assert-Integration ((Run-Integration @('-JobId',$id)) -eq 0) 'real worker and bridge contract accepts synthetic output'
    Assert-Integration (@(Get-Content (Join-Path $root 'attempts.txt')).Count -eq 2) 'transient Codex failure is retried once, then succeeds'
    $current = Get-PLCurrent $data
    Assert-Integration ($current.Record.id -eq $id -and $current.Record.width -eq 160 -and $current.Record.height -eq 90) 'UI reads cropped wallpaper and history'
    Assert-Integration ((Read-PLStatus $data).state -eq 'succeeded') 'successful status'
    Assert-Integration ($current.Record.generation.reportedImagePrompt -eq 'Synthetic scene prompt' -and (Get-PLGenerationDetails $current.Record) -match 'Synthetic scene prompt') 'saved reported prompt reaches gallery details'
    Assert-Integration ((Run-Integration @('-Mode','Feedback','-FeedbackId',$id,'-Rating','favorite')) -eq 0) 'feedback uses worker'
    Assert-Integration ((Get-PLCurrent $data).Record.favorite) 'favorite visible to UI'
    Assert-Integration ((Run-Integration @('-Mode','Scheduled')) -eq 0) 'disabled scheduled invocation is a no-op'
    Assert-Integration (@(Get-Content (Join-Path $root 'applied.txt')).Count -eq 1) 'only one wallpaper application'
    & $exe -NoProfile -STA -ExecutionPolicy Bypass -File (Join-Path $fixture 'App.ps1') -DataRoot $data -CheckUi
    Assert-Integration ($LASTEXITCODE -eq 0) 'gallery constructs with a real saved image'
    $rotation = $current.Record.creativeRotation
    Assert-Integration ($null -ne $rotation -and @($rotation.misses.PSObject.Properties).Count -eq 13) 'Rotation state saved in real worker history'
    $before = ConvertTo-Json $rotation -Depth 6 -Compress
    Assert-Integration ((ConvertTo-Json (Get-PLCurrent $data).Record.creativeRotation -Depth 6 -Compress) -eq $before) 'Feedback and skipped run preserve rotation'
    $settings.maxHistory = 1
    Save-PLSettings $data $settings
    Assert-Integration ((Run-Integration) -eq 0) 'Second generation reloads state after process restart'
    $next = (Get-PLCurrent $data).Record.creativeRotation
    foreach ($prop in $next.selected.PSObject.Properties) {
        $key = $prop.Name + '.' + $prop.Value
        Assert-Integration ($next.misses.PSObject.Properties[$key].Value -eq 0) 'Selected reset persisted'
    }
    foreach ($prop in $next.misses.PSObject.Properties) {
        if ($prop.Value -ne 0) { Assert-Integration ($prop.Value -eq $rotation.misses.PSObject.Properties[$prop.Name].Value + 1) 'Miss counter increment persisted' }
    }
    # Prepared-in-advance queue: generate+apply, then keep two ready; next run switches instantly.
    $queue = Join-Path $data 'queue'
    $settings.prefetchCount = 2
    Save-PLSettings $data $settings
    $appliedBefore = @(Get-Content (Join-Path $root 'applied.txt')).Count
    Assert-Integration ((Run-Integration) -eq 0) 'manual run with prefetch succeeds'
    Assert-Integration (@(Get-Content (Join-Path $root 'applied.txt')).Count -eq $appliedBefore + 1) 'prefetch run applies exactly one wallpaper'
    $ready = @(Get-ChildItem -LiteralPath $queue -Filter '*.json' | Sort-Object LastWriteTime)
    Assert-Integration ($ready.Count -eq 2 -and @(Get-ChildItem -LiteralPath $queue -Filter '*.jpg').Count -eq 2) 'two wallpapers prepared in advance'
    Assert-Integration ((Read-PLStatus $data).message -match '2 ready in advance') 'status reports the prepared queue'
    $nextId = (Get-Content -LiteralPath $ready[0].FullName -Raw | ConvertFrom-Json).id
    $attemptsBefore = @(Get-Content (Join-Path $root 'attempts.txt')).Count
    Assert-Integration ((Run-Integration) -eq 0) 'next manual run succeeds'
    $current = Get-PLCurrent $data
    Assert-Integration ($current.Record.id -eq $nextId -and (Test-Path (Join-Path (Join-Path $data 'wallpapers') ($nextId + '.jpg')))) 'next run installs the oldest prepared wallpaper'
    Assert-Integration (@(Get-Content (Join-Path $root 'attempts.txt')).Count -eq $attemptsBefore + 2) 'only the refill calls Codex (one transient failure + success)'
    Assert-Integration (@(Get-ChildItem -LiteralPath $queue -Filter '*.json').Count -eq 2) 'queue topped back up to two'
    Write-Host 'Integration PASS (offline, no real Codex or desktop changes)'
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
