# Apply or inspect the current-user task using persisted settings.
param([Parameter(Mandatory)][string]$DataRoot,
      [ValidateSet('Apply','Inspect','Reconcile','Enable','Disable')][string]$Operation = 'Apply',
      [string]$Python, [int]$IntervalHours, [string]$DailyTime)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Schedule.ps1')
$path = Join-Path $DataRoot 'settings.json'
$settings = if (Test-Path -LiteralPath $path) {
    ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($path))
} else {
    @{ autoEnabled = $false; intervalHours = 24; dailyTime = '09:00' }
}
$params = @{
    DataRoot = $DataRoot; Enabled = [bool]$settings.autoEnabled
    IntervalHours = [int]$settings.intervalHours; DailyTime = [string]$settings.dailyTime
    WorkerPath = (Join-Path $PSScriptRoot 'Generate.ps1')
}
if ($Python) {
    $params.Python = $Python
    $params.Checkout = $PSScriptRoot
}
if ($Operation -in @('Enable','Disable')) {
    $params.Enabled = $Operation -eq 'Enable'
    $params.IntervalHours = $IntervalHours
    $params.DailyTime = $DailyTime
}
if ($Operation -in @('Apply','Enable','Disable')) {
    Set-ParallelSchedule @params
    return
}
$status = Get-ParallelScheduleStatus @params
if ($Operation -eq 'Reconcile' -and $status.state -in @('missing','stale') -and -not $status.running) {
    Set-ParallelSchedule @params
    $status = Get-ParallelScheduleStatus @params
    $status.repaired = $true
}
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
ConvertTo-Json -InputObject $status -Compress
