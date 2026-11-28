# Offline tests: no Windows API, Codex, task registration, or real photos.
$ErrorActionPreference = 'Stop'
$root = Join-Path ([IO.Path]::GetTempPath()) ('ParallelLife test ' + [char]0x0416 + ' ' + [guid]::NewGuid())
[void][IO.Directory]::CreateDirectory($root)
try {
    . (Join-Path (Split-Path -Parent $PSScriptRoot) 'App.ps1') -DataRoot $root -NoGui
    $count = 0
    function Assert-PL($Condition,[string]$Message) {
        if (-not $Condition) { throw "FAIL: $Message" }
        $script:count++
        Write-Output "PASS: $Message"
    }
    function Assert-PLThrows([scriptblock]$Action,[string]$Message) {
        $thrown = $false
        try { & $Action | Out-Null } catch { $thrown = $true }
        Assert-PL $thrown $Message
    }
    $appRoot = Split-Path -Parent $PSScriptRoot
    $version = Get-PLVersion $appRoot
    Assert-PL ($version -match '^\d+\.\d+\.\d+$') 'Version read from VERSION'
    Assert-PL ((Get-PLVersion $root) -eq 'dev') 'Missing version gracefully falls back to dev'
    [IO.File]::WriteAllText((Join-Path $root 'VERSION'),'invalid')
    Assert-PL ((Get-PLVersion $root) -eq 'dev') 'Malformed version gracefully falls back to dev'
    [IO.File]::Delete((Join-Path $root 'VERSION'))
    $s = Get-PLSettings $root
    Assert-PL ($s.schemaVersion -eq 1 -and -not $s.referenceConsent -and -not $s.autoEnabled -and
        $s.intervalHours -eq 24 -and $s.dailyTime -eq '09:00') 'Safe defaults'
    $s.codexPath = 'C:\Program Files\Codex\codex.cmd'
    Save-PLSettings $root $s
    Assert-PL ((Get-PLSettings $root).codexPath -eq $s.codexPath) 'Settings round trip'
    $s.intervalHours = 12
    Save-PLSettings $root $s
    Assert-PL ((Get-PLSettings $root).intervalHours -eq 12) 'Atomic replacement'
    Assert-PL (@(Get-ChildItem -LiteralPath $root -Force -Filter '*.tmp').Count -eq 0) 'No temporary settings left'
    $settingsPath = Join-Path $root 'settings.json'
    [IO.File]::WriteAllText($settingsPath,'{"schemaVersion":1}')
    Assert-PLThrows { Get-PLSettings $root } 'Malformed settings are not silently replaced'
    Save-PLSettings $root $s

    $refs = Join-Path $root 'references'
    [void][IO.Directory]::CreateDirectory($refs)
    Assert-PLThrows { Get-PLFingerprint $root } 'No references rejected'
    [IO.File]::WriteAllText((Join-Path $refs 'a.jpg'),'abc')
    $fp = Get-PLFingerprint $root
    Assert-PL ($fp -ceq '4F671028986FEA052075FF8C08FC1A0E7741CC60DA6607BF0A8F8882465E79AF') 'Worker-compatible uppercase SHA256 fingerprint'
    $s.referenceConsent = $true
    $s.consentFingerprint = $fp
    Save-PLSettings $root $s
    Assert-PL (Test-PLConsent $s $fp) 'Consent matches content'
    [IO.File]::Move((Join-Path $refs 'a.jpg'),(Join-Path $refs 'renamed.PNG'))
    Assert-PL ((Get-PLFingerprint $root) -eq $fp) 'Filename does not affect fingerprint'
    [IO.File]::WriteAllText((Join-Path $refs 'renamed.PNG'),'changed')
    $new = Get-PLFingerprint $root
    Assert-PL (-not (Test-PLConsent $s $new)) 'Changed photo invalidates consent'
    Sync-PLConsent $root $s $new
    $reloaded = Get-PLSettings $root
    Assert-PL (-not $reloaded.referenceConsent -and $reloaded.consentFingerprint -eq '') 'Consent revocation persisted'
    foreach ($n in 1..5) { [IO.File]::WriteAllText((Join-Path $refs "$n.png"),[string]$n) }
    Assert-PLThrows { Get-PLFingerprint $root } 'More than five photos rejected'

    $id = [guid]::NewGuid()
    $worker = 'C:\My Tools\Generate.ps1'
    $manual = New-PLWorkerArguments $worker $root Manual $id ''
    Assert-PL ($manual.Contains('"-File" "C:\My Tools\Generate.ps1"') -and
        $manual.Contains('"-DataRoot" "' + $root + '"') -and
        $manual.Contains('"-JobId" "' + $id + '"')) 'Manual worker argument quoting with spaces and Unicode'
    Assert-PL (-not $manual.Contains('-FeedbackId')) 'No feedback flags in manual mode'
    $feedback = New-PLWorkerArguments $worker $root Feedback $id favorite
    Assert-PL ($feedback.Contains('"-FeedbackId" "' + $id + '" "-Rating" "favorite"') -and
        -not $feedback.Contains('-JobId')) 'Feedback worker arguments'
    Assert-PLThrows { New-PLWorkerArguments $worker $root Feedback $id invalid } 'Invalid rating rejected'
    Assert-PL ((Quote-PLArgument 'C:\path\') -eq '"C:\path\\"') 'Trailing backslash escaped'
    Assert-PL ((Quote-PLArgument 'a"b') -eq '"a\"b"') 'Embedded quote escaped'
    Assert-PL ((Quote-PLArgument '') -eq '""') 'Empty argument escaped'

    $other = [guid]::NewGuid()
    $jobs = Join-Path $root 'jobs'
    $otherJob = Join-Path $jobs $other.ToString()
    [void][IO.Directory]::CreateDirectory($otherJob)
    Assert-PL (-not (Request-PLCancel $root $id)) 'Early cancel waits for own job directory'
    Assert-PL (-not (Test-Path (Join-Path $otherJob 'cancel.request'))) 'Other job untouched'
    $ownJob = Join-Path $jobs $id.ToString()
    [void][IO.Directory]::CreateDirectory($ownJob)
    Assert-PL (Request-PLCancel $root $id) 'Own cancellation marker created'
    Assert-PL (Test-Path (Join-Path $ownJob 'cancel.request')) 'Cancellation marker exists'
    Assert-PL (Request-PLCancel $root $id) 'Cancellation request is idempotent'
    Assert-PL (-not (Test-Path (Join-Path $otherJob 'cancel.request'))) 'Other job still untouched'

    Assert-PL ($null -eq (Read-PLStatus $root)) 'Missing worker status'
    $statusPath = Join-Path $root 'status.json'
    [IO.File]::WriteAllText($statusPath,'{"state":"succeeded"}')
    Assert-PLThrows { Read-PLStatus $root } 'Incomplete worker status rejected'
    $status = [pscustomobject]@{jobId=$other.ToString();state='succeeded';message='Old job'}
    [IO.File]::WriteAllText($statusPath,(ConvertTo-Json $status))
    Assert-PL ((Read-PLStatus $root).jobId -eq $other.ToString()) 'Read worker status'
    Assert-PL ((Get-PLJobResult $status $id 1) -match 'failed') 'Old success is not current job success'
    $status.jobId = $id.ToString()
    Assert-PL ((Get-PLJobResult $status $id 0) -eq 'succeeded: Old job') 'Matching terminal status'
    Assert-PL ((Get-PLJobResult $null $id 2) -eq 'Cancelled.') 'Cancellation exit code'
    Assert-PL ((Get-PLJobResult $null $id 0) -match 'no matching') 'No fabricated success'

    $history = Join-Path $root 'history.json'
    [IO.File]::WriteAllText($history,'[]')
    Assert-PL ($null -eq (Get-PLCurrent $root)) 'Empty history'
    $gallery = Join-Path $root 'wallpapers'
    [void][IO.Directory]::CreateDirectory($gallery)
    $imageFile = $id.ToString() + '.png'
    [IO.File]::WriteAllText((Join-Path $gallery $imageFile),'synthetic placeholder')
    $record = [pscustomobject]@{id=$id.ToString();createdUtc='2026-01-01T00:00:00Z';concept='Synthetic';imageFile=$imageFile;favorite=$false;rating=$null}
    [IO.File]::WriteAllText($history,(ConvertTo-Json -InputObject @($record)))
    Assert-PL ((Get-PLCurrent $root).Record.id -eq $id.ToString()) 'Current successful history record'
    $older = [pscustomobject]@{id=$other.ToString();createdUtc='2025-01-01T00:00:00Z';concept='Older';imageFile=($other.ToString()+'.png');favorite=$false;rating=$null}
    [IO.File]::WriteAllText($history,(ConvertTo-Json -InputObject @($older,$record)))
    Assert-PL ((Get-PLCurrent $root).Record.id -eq $id.ToString()) 'Multiple history records sorted correctly'
    Assert-PL (@(Get-PLHistory $root).Count -eq 2) 'gallery lists historical records'
    Assert-PL ((Get-PLGenerationDetails $record) -match 'Prompt not recorded') 'legacy history remains readable'
    $record | Add-Member -NotePropertyName generation -NotePropertyValue ([pscustomobject]@{creativeMode='free';reportedImagePrompt='Synthetic image prompt';directorPrompt='Synthetic director'})
    Assert-PL ((Get-PLGenerationDetails $record) -match 'Synthetic image prompt' -and (Get-PLGenerationDetails $record) -match 'Synthetic director') 'gallery details include both prompt types'
    $record.imageFile = '../outside.png'
    [IO.File]::WriteAllText($history,(ConvertTo-Json -InputObject @($record)))
    Assert-PLThrows { Get-PLCurrent $root } 'History traversal rejected'

    $script:fakeCalled = $false
    $fake = {
        param($DataRoot,$Enabled,$IntervalHours,$DailyTime,$WorkerPath)
        if ($DataRoot -ne $root -or -not $Enabled -or $IntervalHours -ne 6 -or $DailyTime -ne '08:30' -or
            $WorkerPath -ne $worker -or -not (Get-PLSettings $root).autoEnabled) { throw 'Bad schedule arguments or settings order' }
        $script:fakeCalled = $true
    }
    Set-PLScheduleSettings $root $s $true 6 '08:30' $worker $fake
    Assert-PL ($script:fakeCalled -and (Get-PLSettings $root).autoEnabled) 'Fake scheduler called with persisted settings'
    Assert-PLThrows { Set-PLScheduleSettings $root $s $true 12 '09:00' $worker { throw 'fake failure' } } 'Schedule failure surfaced'
    Assert-PL (-not (Get-PLSettings $root).autoEnabled) 'Schedule failure disables automatic generation'
    Assert-PLThrows { Set-PLScheduleSettings $root $s $true 3 '09:00' $worker {} } 'Unsupported interval rejected'
    Assert-PLThrows { Set-PLScheduleSettings $root $s $true 24 '25:00' $worker {} } 'Invalid local time rejected'
    Write-Output "PASS: $count checks"
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force
}
