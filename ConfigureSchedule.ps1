# Apply the saved settings.json schedule to the current-user ParallelLife task.
# Used by the Python UI on Windows; reads only persisted settings, no other input.
param([Parameter(Mandatory)][string]$DataRoot)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Schedule.ps1')
$settings = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText((Join-Path $DataRoot 'settings.json')))
Set-ParallelSchedule -DataRoot $DataRoot -Enabled ([bool]$settings.autoEnabled) `
    -IntervalHours ([int]$settings.intervalHours) -DailyTime ([string]$settings.dailyTime) `
    -WorkerPath (Join-Path $PSScriptRoot 'Generate.ps1')
