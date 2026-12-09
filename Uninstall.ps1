# Remove only this installation's task and shortcut. Never delete personal data.
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
. (Join-Path $root 'Schedule.ps1')
try {
    $tasks = @(Get-ScheduledTask -ErrorAction Stop | Where-Object {
        $_.TaskPath -eq '\' -and $_.Actions.WorkingDirectory -eq $root -and
        (($_.TaskName -eq 'ParallelLife' -and $_.Description -eq 'Generate a ParallelLife desktop wallpaper when due.') -or
         ($_.TaskName -eq 'ParallelLifePython' -and $_.Description -eq 'ParallelLife Python worker (managed)'))
    })
    $busy = @(Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe' OR Name='powershell.exe'" |
        Where-Object { $_.ProcessId -ne $PID -and
            (($_.ExecutablePath -and $_.ExecutablePath.StartsWith($root + '\', [StringComparison]::OrdinalIgnoreCase)) -or
             ($_.CommandLine -and $_.CommandLine.IndexOf($root, [StringComparison]::OrdinalIgnoreCase) -ge 0)) })
    if ($busy.Count -or @($tasks | Where-Object { $_.State -eq 'Running' }).Count) {
        throw 'Close ParallelLife and allow its active generation to finish, then run Uninstall again.'
    }
    foreach ($task in $tasks) {
        if ((Get-ParallelTaskOwnerSid -UserId $task.Principal.UserId) -ne (Get-ParallelScheduleIdentity)) {
            throw 'The scheduled task belongs to another Windows user.'
        }
    }
    foreach ($task in $tasks) {
        $data = Join-Path $env:LOCALAPPDATA 'ParallelLife'
        if ($task.TaskName -eq 'ParallelLife') {
            Set-ParallelSchedule -DataRoot $data -Enabled $false -IntervalHours 24 -DailyTime '09:00' -WorkerPath (Join-Path $root 'Generate.ps1')
        } else {
            & (Join-Path $root 'parallellife\windows_schedule.ps1') -Action Disable
        }
    }
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = Join-Path $shell.SpecialFolders.Item('Programs') 'ParallelLife.lnk'
    if (Test-Path -LiteralPath $shortcut) {
        $link = $shell.CreateShortcut($shortcut)
        if ($link.WorkingDirectory -eq $root -and $link.Arguments -eq ('"' + (Join-Path $root 'Start.vbs') + '"')) {
            Remove-Item -LiteralPath $shortcut
        }
    }

    $managed = Join-Path $env:LOCALAPPDATA 'Programs\ParallelLife'
    if ($root -eq $managed -and -not ((Get-Item -LiteralPath $root).Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        $env:Path = (Join-Path $env:LOCALAPPDATA 'Programs\Git\cmd') + ';' + (Join-Path $env:ProgramFiles 'Git\cmd') + ';' + $env:Path
        $git = Get-Command git.exe -ErrorAction SilentlyContinue
        if ($git) {
            $changes = & $git.Source -C $root status --porcelain --untracked-files=all
            if ($LASTEXITCODE -eq 0 -and -not $changes) {
                # Dry run only: preserve any user-created ignored files as well.
                $extra = & $git.Source -C $root clean -ndx -e .venv -e .dependencies -e __pycache__ -e .parallellife-ui.lock
                if ($LASTEXITCODE -eq 0 -and -not $extra) {
                    Set-Location -LiteralPath $env:TEMP
                    [IO.Directory]::Delete($root, $true)
                    Write-Host 'ParallelLife was uninstalled. Personal data and Codex were kept.'
                    exit 0
                }
            }
        }
    }
    Write-Host 'Task and shortcut removed. Source files were kept because this is a manual or modified installation.'
    Write-Host ('Personal data kept in ' + (Join-Path $env:LOCALAPPDATA 'ParallelLife'))
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
