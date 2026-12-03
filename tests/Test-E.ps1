# Offline tests for Codex runs that save the image but never finish the turn.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$source = Split-Path -Parent $PSScriptRoot
. (Join-Path $source 'Codex.ps1')
$root = Join-Path ([IO.Path]::GetTempPath()) ('ParallelLife stall ' + [guid]::NewGuid())
[void][IO.Directory]::CreateDirectory($root)
$exe = Join-Path $PSHOME 'powershell.exe'
$script:Count = 0
function Assert-E($Condition, [string]$Message) {
    if (-not $Condition) { throw "FAIL: $Message" }
    $script:Count++
    Write-Host "PASS: $Message"
}
function New-FakeCodexArgs([bool]$SaveImage) {
    # Prints the thread event, optionally saves this thread's image, then hangs.
    $body = @'
$id = [guid]::NewGuid().ToString('D')
[Console]::Out.WriteLine('{"type":"thread.started","thread_id":"' + $id + '"}')
[Console]::Out.Flush()
if ($env:PL_FAKE_SAVE -eq '1') {
    $dir = Join-Path $env:PL_FAKE_IMAGES $id
    [void][IO.Directory]::CreateDirectory($dir)
    [IO.File]::WriteAllBytes((Join-Path $dir 'exec-1.png'), [byte[]](1..200))
}
Start-Sleep -Seconds 600
'@
    $env:PL_FAKE_SAVE = if ($SaveImage) { '1' } else { '0' }
    @('-NoProfile', '-NonInteractive', '-EncodedCommand', [Convert]::ToBase64String([Text.Encoding]::Unicode.GetBytes($body)))
}
try {
    $images = Join-Path $root 'generated_images'
    $env:PL_FAKE_IMAGES = $images
    $job = Join-Path $root 'job1'
    [void][IO.Directory]::CreateDirectory($job)

    $clock = [Diagnostics.Stopwatch]::StartNew()
    $thread = Invoke-ParallelCodexProcess -Executable $exe -Arguments (New-FakeCodexArgs $true) -JobDir $job -Prompt 'x' `
        -TimeoutSeconds 120 -CaptureThread -ImageRoot $images -ImageGraceSeconds 2
    $elapsed = $clock.Elapsed.TotalSeconds
    Assert-E ([guid]::TryParse([string]$thread, [ref][guid]::Empty)) 'stalled run still returns its thread'
    Assert-E ($elapsed -lt 40) "stalled run stops soon after the image is saved ($([int]$elapsed)s)"
    Assert-E (Test-Path -LiteralPath (Join-Path (Join-Path $images $thread) 'exec-1.png')) 'saved image is left for the artifact copy'

    $job2 = Join-Path $root 'job2'
    [void][IO.Directory]::CreateDirectory($job2)
    $code = $null
    try {
        $null = Invoke-ParallelCodexProcess -Executable $exe -Arguments (New-FakeCodexArgs $false) -JobDir $job2 -Prompt 'x' `
            -TimeoutSeconds 4 -CaptureThread -ImageRoot $images -ImageGraceSeconds 2
    } catch { $code = $_.Exception.Data['ParallelLifeCode'] }
    Assert-E ($code -eq 'CodexTimeout') 'a run with no image still times out'

    # Bridge level: image delivered without result.json gets a fallback description.
    $job3 = Join-Path $root 'job3'
    [void][IO.Directory]::CreateDirectory($job3)
    $ref = Join-Path $job3 'ref.png'
    $b = [Drawing.Bitmap]::new(8, 8)
    try { $b.Save($ref, [Drawing.Imaging.ImageFormat]::Png) } finally { $b.Dispose() }
    function Invoke-ParallelCodexRunner {
        param($JobDir, $Prompt, $References, $CodexPath, $TimeoutSeconds)
        Copy-Item -LiteralPath $References[0] -Destination (Join-Path $JobDir 'wallpaper.png')
    }
    $result = Invoke-ParallelCodex -JobDir $job3 -DirectorText 'Director' -References @($ref) -HistoryJson '[]' -Width 160 -Height 90
    Assert-E ($result.Concept -match 'did not return a description' -and $null -eq $result.ImagePrompt) 'image without metadata gets a fallback concept'
    Write-Host "Codex stall tests PASS ($script:Count checks, offline)"
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
    Remove-Item Env:PL_FAKE_SAVE, Env:PL_FAKE_IMAGES -ErrorAction SilentlyContinue
}
