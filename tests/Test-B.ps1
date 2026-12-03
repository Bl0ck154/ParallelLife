# Windows PowerShell 5.1; synthetic images and fake bridge/wallpaper only.
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$root = Join-Path ([IO.Path]::GetTempPath()) ('ParallelLife B ' + [char]0x0456 + ' ' + [guid]::NewGuid())
$source = Split-Path -Parent $PSScriptRoot
$fixture = Join-Path $root 'app'
$data = Join-Path $root 'data'
[void][IO.Directory]::CreateDirectory($fixture)
[void][IO.Directory]::CreateDirectory($data)
$worker = Join-Path $fixture 'Generate.ps1'
$exe = Join-Path $PSHOME 'powershell.exe'
$env:PARALLEL_B_TEST_ROOT = $root
$checks = 0

function Assert($Condition, [string]$Message) {
    if (-not $Condition) { throw "FAIL: $Message" }
    $script:checks++
    Write-Host "PASS: $Message"
}
function Save-Json($Path,$Value) {
    [IO.File]::WriteAllText($Path, (ConvertTo-Json -InputObject $Value -Depth 10), (New-Object Text.UTF8Encoding($false)))
}
function Read-Status { Get-Content -LiteralPath (Join-Path $data 'status.json') -Raw | ConvertFrom-Json }
function Read-TestHistory {
    $path = Join-Path $data 'history.json'
    if (Test-Path -LiteralPath $path) {
        $items = Get-Content -LiteralPath $path -Raw | ConvertFrom-Json
        foreach ($item in $items) { $item }
    }
}
function Run-Worker([string[]]$Arguments = @()) {
    $ErrorActionPreference = 'Continue'
    & $exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $worker -DataRoot $data @Arguments 2>$null | Out-Host
    $LASTEXITCODE
}
function New-TestImage([string]$Path, [int]$Width=80, [int]$Height=60) {
    $bitmap = [Drawing.Bitmap]::new($Width,$Height)
    try { $bitmap.Save($Path, [Drawing.Imaging.ImageFormat]::Png) }
    finally { $bitmap.Dispose() }
}
function Save-Settings { Save-Json (Join-Path $data 'settings.json') $settings }
function Set-Behavior([string]$Value) { $env:PARALLEL_B_TEST_BEHAVIOR = $Value }
function Get-ApplyCount {
    $path = Join-Path $root 'applied.txt'
    if (-not (Test-Path -LiteralPath $path)) { return 0 }
    @(Get-Content -LiteralPath $path).Count
}

try {
    Copy-Item -LiteralPath (Join-Path $source 'Generate.ps1') -Destination $worker
    Copy-Item -LiteralPath (Join-Path $source 'Director.md') -Destination $fixture
    @'
function Invoke-ParallelCodex {
    param($JobDir,$DirectorText,$References,$HistoryJson,$Width,$Height,$CodexPath,$TimeoutSeconds,$MaxAttempts)
    if ($TimeoutSeconds -ne 360 -or $MaxAttempts -ne 5 -or $References.Count -lt 1 -or -not $DirectorText) { throw 'Unexpected bridge inputs.' }
    foreach ($ref in $References) {
        if (-not $ref.StartsWith($JobDir + '\references\', [StringComparison]::OrdinalIgnoreCase)) { throw 'Unstaged input.' }
    }
    [IO.File]::WriteAllText((Join-Path $env:PARALLEL_B_TEST_ROOT 'history-input.json'),$HistoryJson)
    $out = Join-Path $JobDir 'output.png'
    switch ($env:PARALLEL_B_TEST_BEHAVIOR) {
        'corrupt' { [IO.File]::WriteAllText($out,'not an image') }
        'traversal' { $out = Join-Path $JobDir '..\..\..\outside.png' }
        'cancel' { [IO.File]::WriteAllText((Join-Path $JobDir 'cancel.request'),''); throw 'cancelled' }
        'failure' { throw 'fake timeout' }
        'reference' { $out = $References[0] }
        default {
            $b = [Drawing.Bitmap]::new(80,60)
            try { $b.Save($out,[Drawing.Imaging.ImageFormat]::Png) } finally { $b.Dispose() }
        }
    }
    [pscustomobject]@{ImagePath=$out;Concept='Synthetic concept';ImagePrompt='A synthetic image prompt'}
}
'@ | Set-Content -LiteralPath (Join-Path $fixture 'Codex.ps1') -Encoding UTF8
    @'
function Get-ParallelDisplaySize { [pscustomobject]@{Width=160;Height=90} }
function Set-ParallelWallpaper {
    param([string]$Path)
    if ($env:PARALLEL_B_TEST_BEHAVIOR -eq 'apply-fail') { throw 'fake apply failure' }
    if (-not [IO.File]::Exists($Path)) { throw 'missing archive image' }
    Add-Content -LiteralPath (Join-Path $env:PARALLEL_B_TEST_ROOT 'applied.txt') -Value $Path
}
'@ | Set-Content -LiteralPath (Join-Path $fixture 'Wallpaper.ps1') -Encoding UTF8

    $refDir = Join-Path $data 'references'
    [void][IO.Directory]::CreateDirectory($refDir)
    $ref = Join-Path $refDir 'reference.png'
    New-TestImage $ref
    New-TestImage (Join-Path $root 'outside.png')
    $settings = @{schemaVersion=1;referenceConsent=$false;consentFingerprint='';autoEnabled=$false;intervalHours=24;dailyTime='09:00';maxHistory=2;codexPath=''}
    Assert ((Run-Worker @('-Mode','Scheduled')) -eq 0) 'missing settings default to disabled scheduling'
    Assert (-not (Test-Path -LiteralPath (Join-Path $data 'status.json'))) 'disabled skip leaves status untouched'
    Save-Settings
    Assert ((Run-Worker) -eq 1) 'missing consent fails'
    Assert ((Read-Status).state -eq 'failed') 'missing consent records failed status'
    Assert ((Get-ApplyCount) -eq 0) 'missing consent never applies wallpaper'
    $hash = (Get-FileHash -LiteralPath $ref -Algorithm SHA256).Hash
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $settings.consentFingerprint = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($hash)))).Replace('-','') }
    finally { $sha.Dispose() }
    $settings.referenceConsent = $true
    Save-Settings
    $id = [guid]::NewGuid().ToString('D')
    Set-Behavior 'success'
    Assert ((Run-Worker @('-JobId',$id)) -eq 0) 'generation succeeds with matching consent'
    $h = @(Read-TestHistory)
    Assert ($h.Count -eq 1 -and $h[0].id -eq $id) 'success creates exactly one history record'
    Assert ($h[0].width -eq 160 -and $h[0].height -eq 90) 'crop keeps aspect ratio and resamples to the screen size'
    Assert ($h[0].generation.reportedImagePrompt -eq 'A synthetic image prompt' -and $h[0].generation.directorPrompt -match 'Local calendar date:' -and $h[0].generation.directorVersion.Length -eq 64 -and $h[0].generation.referenceCount -eq 1 -and $h[0].generation.generationSeconds -ge 0) 'generation metadata persisted'
    $archive = Join-Path $data 'wallpapers'
    $file = Join-Path $archive $h[0].imageFile
    $bmp = [Drawing.Image]::FromFile($file)
    try { Assert ($bmp.Width -eq 160 -and $bmp.Height -eq 90) 'archived image actually has recorded dimensions' }
    finally { $bmp.Dispose() }
    Assert ((Read-Status).state -eq 'succeeded') 'successful status'
    Assert (-not (Test-Path -LiteralPath (Join-Path (Join-Path $data 'jobs') $id))) 'job staging removed'
    Assert ((Run-Worker @('-JobId',$id)) -eq 1) 'reused job ID rejected'
    Assert ([IO.File]::Exists($file)) 'reused ID does not delete successful archive'
    foreach ($behavior in @('corrupt','traversal','failure','apply-fail','reference')) {
        Set-Behavior $behavior
        Assert ((Run-Worker) -eq 1) "$behavior fails safely"
        Assert ((@(Read-TestHistory)).Count -eq 1 -and (Get-ApplyCount) -eq 1) "$behavior leaves history and desktop untouched"
        Assert ((Read-Status).wallpaperFile -eq ($id + '.jpg')) "$behavior preserves previous wallpaper reference"
    }
    Assert (@(Get-ChildItem -LiteralPath $archive -File).Count -eq 1) 'no orphan archive on application failure'
    Set-Behavior 'cancel'
    Assert ((Run-Worker) -eq 2) 'bridge cancellation returns exit 2'
    Assert ((Read-Status).state -eq 'cancelled') 'cancelled status'
    $cancelId = [guid]::NewGuid().ToString('D')
    $cancelDir = Join-Path (Join-Path $data 'jobs') $cancelId
    [void][IO.Directory]::CreateDirectory($cancelDir)
    [IO.File]::WriteAllText((Join-Path $cancelDir 'cancel.request'),'')
    Assert ((Run-Worker @('-JobId',$cancelId)) -eq 2) 'pre-start cancellation works'
    $staleId = [guid]::NewGuid().ToString('D')
    $staleDir = Join-Path (Join-Path $data 'jobs') $staleId
    [void][IO.Directory]::CreateDirectory($staleDir)
    [IO.File]::WriteAllText((Join-Path $staleDir 'output.png'),'stale')
    Assert ((Run-Worker @('-JobId',$staleId)) -eq 1) 'stale job refused'
    Assert ([IO.File]::Exists((Join-Path $staleDir 'output.png'))) 'stale job not adopted or deleted'

    Set-Behavior 'success'
    New-TestImage $ref 81 60
    Assert ((Run-Worker) -eq 1) 'changed reference revokes consent'
    New-TestImage $ref
    $hash = (Get-FileHash -LiteralPath $ref -Algorithm SHA256).Hash
    $sha = [Security.Cryptography.SHA256]::Create()
    try { $settings.consentFingerprint = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($hash)))).Replace('-','') }
    finally { $sha.Dispose() }
    Save-Settings
    $statusBefore = [IO.File]::ReadAllText((Join-Path $data 'status.json'))
    $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
    $mutex = [Threading.Mutex]::new($false, ('Global\ParallelLife-' + $sid))
    try {
        Assert ($mutex.WaitOne(0)) 'test owns per-user mutex'
        try {
            Assert ((Run-Worker) -eq 1) 'manual duplicate worker rejected'
            Assert ((Run-Worker @('-Mode','Scheduled')) -eq 0) 'scheduled duplicate skips'
            Assert ([IO.File]::ReadAllText((Join-Path $data 'status.json')) -eq $statusBefore) 'busy worker cannot overwrite status'
        } finally { $mutex.ReleaseMutex() }
    } finally { $mutex.Dispose() }
    Assert ((Run-Worker @('-Mode','Feedback','-FeedbackId',$id,'-Rating','favorite')) -eq 0) 'favorite feedback works'
    Assert ((Run-Worker @('-Mode','Feedback','-FeedbackId',$id,'-Rating','like')) -eq 0) 'like feedback works'
    $h = @(Read-TestHistory)
    Assert ($h[0].favorite -and $h[0].rating -eq 'like') 'feedback stored without generation'
    Assert ($h[0].generation.reportedImagePrompt -eq 'A synthetic image prompt') 'feedback preserves metadata'
    Assert ([IO.File]::ReadAllText((Join-Path $data 'status.json')) -eq $statusBefore) 'feedback leaves status untouched'
    $settings.autoEnabled = $true
    $settings.intervalHours = 6
    Save-Settings
    Assert ((Run-Worker @('-Mode','Scheduled')) -eq 0) 'recent success skips scheduled run'
    Assert ((Get-ApplyCount) -eq 1) 'not due does not generate'
    $h[0].createdUtc = [DateTime]::UtcNow.AddDays(-3).ToString('o')
    Save-Json (Join-Path $data 'history.json') $h
    Assert ((Run-Worker @('-Mode','Scheduled')) -eq 0) 'missed schedule catches up'
    Assert ((Run-Worker @('-Mode','Scheduled')) -eq 0) 'second catch-up skips'
    Assert ((Get-ApplyCount) -eq 2) 'missed schedule generates once'
    Assert ((Run-Worker) -eq 0) 'manual generation after catch-up'
    Assert ((Run-Worker) -eq 0) 'manual generation for retention'
    $h = @(Read-TestHistory)
    Assert ($h.Count -eq 3) 'retention keeps latest two plus old favorite'
    Assert ([IO.File]::Exists($file)) 'retention preserves favorite file'
    Assert (@(Get-ChildItem -LiteralPath $archive -File).Count -eq 3) 'retention removes old archive files'
    Assert ((Run-Worker @('-Mode','Feedback','-FeedbackId',$id,'-Rating','unfavorite')) -eq 0) 'unfavorite works'
    Assert ((@(Read-TestHistory)).Count -eq 2 -and -not [IO.File]::Exists($file)) 'unfavorite prunes old non-current image'
    $settings.referenceConsent = 'true'
    Save-Settings
    Assert ((Run-Worker) -eq 1) 'string consent rejected'
    [IO.File]::WriteAllText((Join-Path $data 'settings.json'),'{bad')
    Assert ((Run-Worker) -eq 1) 'malformed settings rejected'
    Assert ((@(Read-TestHistory)).Count -eq 2) 'settings errors never add history'
    Assert ((Get-ApplyCount) -eq 4) 'only successful runs apply wallpaper'
    Write-Host "All $checks checks passed."
} finally {
    Remove-Item Env:\PARALLEL_B_TEST_ROOT -ErrorAction SilentlyContinue
    Remove-Item Env:\PARALLEL_B_TEST_BEHAVIOR -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $root -Recurse -Force
}

exit 0
