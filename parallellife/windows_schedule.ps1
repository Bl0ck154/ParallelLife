# Native Windows scheduling adapter only; shared worker is Python.
param(
    [ValidateSet('Enable','Disable')][string]$Action,
    [string]$Python, [string]$Checkout, [string]$DataRoot,
    [ValidateSet(6,12,24,168)][int]$IntervalHours, [string]$DailyTime
)
$ErrorActionPreference = 'Stop'
$name = 'ParallelLifePython'
$description = 'ParallelLife Python worker (managed)'
$sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
function OwnerSid([string]$Identity) {
    if ($Identity -match '^S-\d+(?:-\d+)+$') { return $Identity }
    ([Security.Principal.NTAccount]::new($Identity)).Translate([Security.Principal.SecurityIdentifier]).Value
}
$tasks = @(Get-ScheduledTask | Where-Object { $_.TaskPath -eq '\' })
$existing = @($tasks | Where-Object { $_.TaskName -eq $name })
if ($existing.Count -gt 1) { throw 'Duplicate Python tasks.' }
if ($existing.Count -eq 1 -and ((OwnerSid $existing[0].Principal.UserId) -ne $sid -or
    $existing[0].Description -ne $description)) { throw 'Refusing to modify an unmanaged task.' }
if ($Action -eq 'Disable') {
    if ($existing.Count -eq 1) { Unregister-ScheduledTask -TaskName $name -TaskPath '\' -Confirm:$false }
    return
}
# Do not install a second scheduler beside the existing PowerShell application.
if (@($tasks | Where-Object { $_.TaskName -eq 'ParallelLife' }).Count) {
    throw 'Remove the legacy ParallelLife schedule before enabling Python scheduling.'
}
if ($DailyTime -notmatch '^(?:[01]\d|2[0-3]):[0-5]\d$') { throw 'Invalid daily time.' }
foreach ($path in @($Python,$Checkout,$DataRoot)) {
    if (-not [IO.Path]::IsPathRooted($path) -or $path.Contains('"')) { throw 'Invalid scheduled path.' }
}
if (-not (Test-Path -LiteralPath $Python -PathType Leaf) -or
    -not (Test-Path -LiteralPath (Join-Path $Checkout 'parallellife\__main__.py') -PathType Leaf)) {
    throw 'Python application is not installed.'
}
function Quote([string]$value) { '"' + ($value -replace '(\\+)$','$1$1') + '"' }
$argsText = '-m parallellife worker --mode scheduled --data-root ' + (Quote $DataRoot)
$taskAction = New-ScheduledTaskAction -Execute $Python -Argument $argsText -WorkingDirectory $Checkout
$minute = [int]$DailyTime.Substring(3,2)
if ($IntervalHours -eq 24) {
    $start = [DateTime]::Today.AddHours([int]$DailyTime.Substring(0,2)).AddMinutes($minute)
    $triggers = @(New-ScheduledTaskTrigger -Daily -At $start)
} else {
    $now = [DateTime]::Now
    $start = $now.Date.AddHours($now.Hour).AddMinutes($minute)
    if ($start -le $now) { $start = $start.AddHours(1) }
    $triggers = @(New-ScheduledTaskTrigger -Once -At $start -RepetitionInterval (New-TimeSpan -Hours 1))
}
$triggers += New-ScheduledTaskTrigger -AtLogOn -User $sid
$principal = New-ScheduledTaskPrincipal -UserId $sid -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun:$false
$task = New-ScheduledTask -Action $taskAction -Trigger $triggers -Principal $principal -Settings $settings -Description $description
$null = Register-ScheduledTask -TaskName $name -TaskPath '\' -InputObject $task -Force
