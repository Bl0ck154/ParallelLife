# Current-user Task Scheduler integration; dot-sourcing makes no changes.
function Get-ParallelScheduleIdentity {
    $identity = [Security.Principal.WindowsIdentity]::GetCurrent()
    try { $identity.User.Value }
    finally { $identity.Dispose() }
}

function Get-ParallelTaskOwnerSid {
    param([Parameter(Mandatory)][string]$UserId)
    if ($UserId -match '^S-\d+(?:-\d+)+$') { return $UserId }
    $account = [Security.Principal.NTAccount]::new($UserId)
    $account.Translate([Security.Principal.SecurityIdentifier]).Value
}

function ConvertTo-ParallelScheduleArgument {
    param([Parameter(Mandatory)][string]$Value)
    # Windows paths cannot contain a double quote. Backslashes before the
    # closing quote must be doubled, including a drive root like C:\.
    if ($Value.Contains('"')) { throw 'Invalid quote in scheduled path.' }
    '"' + ($Value -replace '(\\+)$', '$1$1') + '"'
}

function Get-ParallelScheduleStart {
    param([int]$IntervalHours, [string]$DailyTime)
    if ($IntervalHours -notin @(6, 12, 24, 168)) {
        throw 'IntervalHours must be 6, 12, 24 or 168.'
    }
    if ($DailyTime -notmatch '^(?:[01][0-9]|2[0-3]):[0-5][0-9]$') {
        throw 'DailyTime must be a local time in HH:mm format.'
    }
    $minute = [int]$DailyTime.Substring(3, 2)
    if ($IntervalHours -eq 24) {
        return [DateTime]::Today.AddHours([int]$DailyTime.Substring(0, 2)).AddMinutes($minute)
    }
    # The worker owns elapsed UTC due times for non-daily intervals. A
    # lightweight hourly check avoids missing an entire 6/12/168h interval
    # merely because the previous generation finished after its trigger.
    $now = [DateTime]::Now
    $next = $now.Date.AddHours($now.Hour).AddMinutes($minute)
    if ($next -le $now) { $next = $next.AddHours(1) }
    return $next
}

function Set-ParallelSchedule {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$DataRoot,
        [Parameter(Mandatory)][bool]$Enabled,
        [Parameter(Mandatory)][int]$IntervalHours,
        [Parameter(Mandatory)][string]$DailyTime,
        [Parameter(Mandatory)][string]$WorkerPath
    )
    $ErrorActionPreference = 'Stop'
    $taskName = 'ParallelLife'
    $taskPath = '\'

    if ($Enabled) {
        $start = Get-ParallelScheduleStart -IntervalHours $IntervalHours -DailyTime $DailyTime
        foreach ($path in @($DataRoot, $WorkerPath)) {
            if ($path -notmatch '^(?:[a-zA-Z]:[\\/]|\\\\[^\\]+\\[^\\]+(?:\\|$))') {
                throw 'Scheduled paths must be absolute.'
            }
        }
        $DataRoot = [IO.Path]::GetFullPath($DataRoot)
        $WorkerPath = [IO.Path]::GetFullPath($WorkerPath)
        if (-not (Test-Path -LiteralPath $WorkerPath -PathType Leaf)) {
            throw 'Scheduled worker script does not exist.'
        }
        if ([IO.Path]::GetExtension($WorkerPath) -ne '.ps1') {
            throw 'Scheduled worker must be a PowerShell script.'
        }
    }

    $sid = Get-ParallelScheduleIdentity
    # The fixed task name is shared within the root task folder, so refuse
    # to overwrite/delete a task owned by a different principal.
    $existing = @(Get-ScheduledTask -ErrorAction Stop |
        Where-Object { $_.TaskPath -eq $taskPath -and $_.TaskName -eq $taskName })
    if ($existing.Count -gt 1) { throw 'Unexpected duplicate ParallelLife tasks.' }
    if ($existing.Count -eq 1) {
        $owner = $existing[0].Principal.UserId
        if ([string]::IsNullOrWhiteSpace($owner) -or
            (Get-ParallelTaskOwnerSid -UserId $owner) -ne $sid) {
            throw 'The ParallelLife task belongs to another Windows user.'
        }
    }
    if (-not $Enabled) {
        if ($existing.Count -eq 1) {
            Unregister-ScheduledTask -TaskName $taskName -TaskPath $taskPath -Confirm:$false -ErrorAction Stop
        }
        return
    }

    # powershell.exe -WindowStyle Hidden still flashes a console for a moment,
    # which is visible every hour. wscript.exe has no window and starts
    # PowerShell already hidden through RunHidden.vbs next to the worker.
    $runner = Join-Path ([IO.Path]::GetDirectoryName($WorkerPath)) 'RunHidden.vbs'
    if (Test-Path -LiteralPath $runner -PathType Leaf) {
        $exe = Join-Path $env:SystemRoot 'System32\wscript.exe'
        $argsText = '//B //Nologo {0} {1} -Mode Scheduled -DataRoot {2}' -f (
            ConvertTo-ParallelScheduleArgument -Value $runner), (
            ConvertTo-ParallelScheduleArgument -Value $WorkerPath), (
            ConvertTo-ParallelScheduleArgument -Value $DataRoot)
    } else {
        $exe = Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe'
        $argsText = '-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File {0} -Mode Scheduled -DataRoot {1}' -f (
            ConvertTo-ParallelScheduleArgument -Value $WorkerPath), (
            ConvertTo-ParallelScheduleArgument -Value $DataRoot)
    }
    $action = New-ScheduledTaskAction -Execute $exe -Argument $argsText -WorkingDirectory ([IO.Path]::GetDirectoryName($WorkerPath))
    # Daily runs also repeat hourly after the slot, so a run that failed because
    # Codex was unavailable is retried the same day. No repetition duration means
    # indefinite repetition, with no resident service; Generate.ps1 skips without
    # side effects when nothing is due.
    $triggers = @(New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Hours 1))
    $triggers += New-ScheduledTaskTrigger -AtLogOn -User $sid
    $principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun:$false
    $task = New-ScheduledTask -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description 'Generate a ParallelLife desktop wallpaper when due.'
    $null = Register-ScheduledTask -TaskName $taskName -TaskPath $taskPath -InputObject $task -Force -ErrorAction Stop
}
