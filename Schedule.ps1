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

function Get-ParallelScheduleAction {
    param([string]$DataRoot, [string]$Python, [string]$Checkout)
    $argsText = '-m parallellife worker --mode scheduled --data-root ' + (ConvertTo-ParallelScheduleArgument -Value $DataRoot)
    New-ScheduledTaskAction -Execute $Python -Argument $argsText -WorkingDirectory $Checkout
}

function New-ParallelUnlockTrigger {
    param([string]$UserId)
    # New-ScheduledTaskTrigger has no option for unlocking; 8 is TASK_SESSION_UNLOCK.
    $class = Get-CimClass -Namespace ROOT\Microsoft\Windows\TaskScheduler -ClassName MSFT_TaskSessionStateChangeTrigger
    New-CimInstance -CimClass $class -ClientOnly -Property @{ Enabled = $true; StateChange = [uint32]8; UserId = $UserId }
}

function Test-ParallelTriggerOwner {
    param($Trigger)
    if (@($Trigger).Count -ne 1 -or -not @($Trigger)[0].UserId) { return $false }
    try { (Get-ParallelTaskOwnerSid -UserId @($Trigger)[0].UserId) -eq (Get-ParallelScheduleIdentity) } catch { $false }
}

function Get-ParallelScheduleTask {
    $tasks = @(Get-ScheduledTask -ErrorAction Stop |
        Where-Object { $_.TaskPath -eq '\' -and $_.TaskName -eq 'ParallelLife' })
    if ($tasks.Count -gt 1) { throw 'Unexpected duplicate ParallelLife tasks.' }
    if ($tasks.Count -eq 1) {
        $owner = $tasks[0].Principal.UserId
        if ([string]::IsNullOrWhiteSpace($owner) -or
            (Get-ParallelTaskOwnerSid -UserId $owner) -ne (Get-ParallelScheduleIdentity)) {
            throw 'The ParallelLife task belongs to another Windows user.'
        }
        $tasks[0]
    }
}

function Get-ParallelScheduleStatus {
    param([string]$DataRoot, [bool]$Enabled, [int]$IntervalHours, [string]$DailyTime, [string]$Python, [string]$Checkout)
    $task = Get-ParallelScheduleTask
    if ($null -eq $task) {
        return @{ state = $(if ($Enabled) { 'missing' } else { 'off' }) }
    }
    if ($task.Description -ne 'Generate a ParallelLife desktop wallpaper when due.') {
        return @{ state = 'unmanaged' }
    }
    $expected = Get-ParallelScheduleAction -DataRoot ([IO.Path]::GetFullPath($DataRoot)) -Python ([IO.Path]::GetFullPath($Python)) -Checkout ([IO.Path]::GetFullPath($Checkout))
    $actions = @($task.Actions)
    $hourly = @($task.Triggers | Where-Object { $_.Repetition -and $_.Repetition.Interval -eq 'PT1H' })
    $logon = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and $_.Enabled })
    $unlock = @($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskSessionStateChangeTrigger' -and $_.StateChange -eq 8 -and $_.Enabled })
    $start = [DateTime]::MinValue
    $clockMatches = $hourly.Count -eq 1 -and [DateTime]::TryParse($hourly[0].StartBoundary, [ref]$start) -and $start.Minute -eq [int]$DailyTime.Substring(3, 2)
    if ($IntervalHours -eq 24) { $clockMatches = $clockMatches -and $start.Hour -eq [int]$DailyTime.Substring(0, 2) }
    $matches = $Enabled -and $task.State -ne 'Disabled' -and $actions.Count -eq 1 -and
        $actions[0].Execute -eq $expected.Execute -and $actions[0].Arguments -ceq $expected.Arguments -and
        $actions[0].WorkingDirectory -eq $expected.WorkingDirectory -and
        $hourly.Count -eq 1 -and $hourly[0].Enabled -and $clockMatches -and
        (Test-ParallelTriggerOwner $logon) -and (Test-ParallelTriggerOwner $unlock) -and
        $task.Settings.StartWhenAvailable -and $task.Settings.MultipleInstances -eq 'IgnoreNew' -and
        -not $task.Settings.WakeToRun
    $info = Get-ScheduledTaskInfo -TaskName 'ParallelLife' -TaskPath '\' -ErrorAction Stop
    return @{
        state = $(if (-not $matches) { 'stale' } elseif ($task.State -eq 'Running') { 'running' } else { 'registered' })
        running = ($task.State -eq 'Running')
        nextRun = $(if ($info.NextRunTime.Year -gt 2000) { $info.NextRunTime.ToString('o') } else { '' })
        lastResult = $info.LastTaskResult
    }
}

function Set-ParallelSchedule {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][string]$DataRoot,
        [Parameter(Mandatory)][bool]$Enabled,
        [Parameter(Mandatory)][int]$IntervalHours,
        [Parameter(Mandatory)][string]$DailyTime,
        [string]$Python, [string]$Checkout
    )
    $ErrorActionPreference = 'Stop'
    $taskName = 'ParallelLife'
    $taskPath = '\'

    if ($Enabled) {
        $start = Get-ParallelScheduleStart -IntervalHours $IntervalHours -DailyTime $DailyTime
        foreach ($path in @($DataRoot, $Python, $Checkout)) {
            if ($path -notmatch '^(?:[a-zA-Z]:[\\/]|\\\\[^\\]+\\[^\\]+(?:\\|$))') {
                throw 'Scheduled paths must be absolute.'
            }
        }
        $DataRoot = [IO.Path]::GetFullPath($DataRoot)
        $Python = [IO.Path]::GetFullPath($Python)
        $Checkout = [IO.Path]::GetFullPath($Checkout)
        if (-not (Test-Path -LiteralPath $Python -PathType Leaf) -or
            -not (Test-Path -LiteralPath (Join-Path $Checkout 'parallellife\__main__.py') -PathType Leaf)) {
            throw 'Python application is not installed.'
        }
    }

    $sid = Get-ParallelScheduleIdentity
    $existing = @(Get-ParallelScheduleTask)
    if ($existing.Count -eq 1 -and $existing[0].Description -ne 'Generate a ParallelLife desktop wallpaper when due.') {
        throw 'Refusing to modify an unmanaged task.'
    }
    if (-not $Enabled) {
        if ($existing.Count -eq 1) {
            Unregister-ScheduledTask -TaskName $taskName -TaskPath $taskPath -Confirm:$false -ErrorAction Stop
        }
        return
    }

    $action = Get-ParallelScheduleAction -DataRoot $DataRoot -Python $Python -Checkout $Checkout
    if ($existing.Count -eq 1 -and $existing[0].State -eq 'Running' -and (
        $existing[0].Actions[0].Execute -ne $action.Execute -or
        $existing[0].Actions[0].Arguments -cne $action.Arguments -or
        $existing[0].Actions[0].WorkingDirectory -ne $action.WorkingDirectory)) {
        throw 'The existing wallpaper task is running. Its action will be migrated when idle.'
    }
    # Daily runs also repeat hourly after the slot, so a run that failed because
    # Codex was unavailable is retried the same day. No repetition duration means
    # indefinite repetition, with no resident service; the worker skips without
    # side effects when nothing is due.
    $triggers = @(New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Hours 1))
    $triggers += New-ScheduledTaskTrigger -AtLogOn -User $sid
    # Many computers are locked or asleep overnight and never sign out.
    $triggers += New-ParallelUnlockTrigger -UserId $sid
    $principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun:$false
    $task = New-ScheduledTask -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Description 'Generate a ParallelLife desktop wallpaper when due.'
    $null = Register-ScheduledTask -TaskName $taskName -TaskPath $taskPath -InputObject $task -Force -ErrorAction Stop
}
