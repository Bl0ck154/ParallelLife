# End-to-end check of the real installer. For a disposable CI machine only: it installs and removes ParallelLife.
param([Parameter(Mandatory)][string]$Setup)
$ErrorActionPreference = 'Stop'
if ($env:CI -ne 'true') { throw 'Run only on a disposable CI machine.' }
$Setup = (Resolve-Path -LiteralPath $Setup).Path
$app = Join-Path $env:LOCALAPPDATA 'Programs\ParallelLife'
$data = Join-Path $env:LOCALAPPDATA 'ParallelLife'
$python = Join-Path $app 'python\python.exe'
$link = Join-Path ([Environment]::GetFolderPath('Programs')) 'ParallelLife.lnk'
$version = [IO.File]::ReadAllText((Join-Path $PSScriptRoot '..\VERSION')).Trim()
# The machine's own Python and Git must not be able to help.
$env:Path = "$env:SystemRoot\System32;$env:SystemRoot"
$env:PYTHONHOME = 'C:\missing'; $env:PYTHONPATH = 'C:\missing'

function Assert($Condition, $Message) { if (-not $Condition) { throw "FAILED: $Message" }; Write-Host "ok: $Message" }
function Invoke-Checked($File, $Arguments) {
    $run = Start-Process -FilePath $File -ArgumentList $Arguments -PassThru -WorkingDirectory $env:TEMP
    if (-not $run.WaitForExit(90000)) { $run.Kill(); throw "Timed out: $File $Arguments" }
    $run.ExitCode
}
function Wait-Until($Seconds, [scriptblock]$Condition) {
    $end = [DateTime]::Now.AddSeconds($Seconds)
    while (-not (& $Condition)) { if ([DateTime]::Now -gt $end) { return $false }; Start-Sleep -Milliseconds 300 }
    $true
}
function Get-Window { @(Get-Process pythonw -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$app\*" }) }
function Get-Task { @(Get-ScheduledTask -TaskName ParallelLife -ErrorAction SilentlyContinue) }

Assert ((Invoke-Checked $Setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART') -eq 0) 'silent installation'
Assert (-not (Test-Path -LiteralPath "$data\settings.json")) 'ordinary installation leaves the defaults'
Assert ((Invoke-Checked $Setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /GLAMOUR=1') -eq 0) 'repeated installation with an option'
Assert ((Get-Content -Raw -LiteralPath "$data\settings.json" | ConvertFrom-Json).glamour -eq $true) 'the option is saved'
Assert ([IO.File]::ReadAllText("$app\VERSION").Trim() -eq $version) "version $version is installed"
Assert (Test-Path -LiteralPath $link) 'Start menu shortcut'

New-Item -ItemType Directory -Force $data | Out-Null
Set-Content -LiteralPath "$data\keep.txt" -Value 'personal'
Assert ((Invoke-Checked $python "-m parallellife ui --check-ui --data-root `"$data`"") -eq 0) 'interface opens with the bundled Python'

# Same call the Settings page makes.
$schedule = "from pathlib import Path; from parallellife.schedule import Schedule, configure; import sys; " +
    "app, data = map(Path, sys.argv[1:]); configure(Schedule(app / 'python' / 'pythonw.exe', app, data, 24, '09:00'), True)"
& $python -c $schedule $app $data
Assert ($LASTEXITCODE -eq 0) 'schedule is applied'
Assert (@(Get-Task).Count -eq 1) 'daily task is registered'
Assert (@(Get-Task)[0].Actions[0].Execute -eq "$app\python\pythonw.exe") 'daily task uses the bundled Python'
Assert ((Invoke-Checked $python "-m parallellife worker --mode scheduled --data-root `"$data`"") -eq 0) 'scheduled run with nothing due'

# An update requested by the running application: old version, a leftover module and a process still holding files.
Set-Content -LiteralPath "$app\VERSION" -Value '0.0.1'
Set-Content -LiteralPath "$app\parallellife\leftover.py" -Value ''
New-Item -ItemType Directory -Force "$app\.update" | Out-Null
Copy-Item -LiteralPath $Setup "$app\.update\ParallelLife-Setup.exe"
& $python -c "import sys, time; from pathlib import Path; from parallellife import updater; updater.restart(Path(sys.argv[1]), Path(sys.argv[2])); time.sleep(4)" $app $data
Assert (Wait-Until 60 { (Test-Path "$app\VERSION") -and [IO.File]::ReadAllText("$app\VERSION").Trim() -eq $version }) 'update waits for the application and installs'
Assert (Wait-Until 30 { @(Get-Window).Count -ge 1 }) 'application reopens after the update'
Assert (-not (Test-Path "$app\parallellife\leftover.py")) 'removed modules do not linger'
Assert (@(Get-Task).Count -eq 1) 'daily task survives the update'
Assert ((Get-Content -Raw -LiteralPath "$data\settings.json" | ConvertFrom-Json).glamour -eq $true) 'settings survive the update'

# The same handover from Task Scheduler, where the task ends as soon as the installer has started.
Get-Window | ForEach-Object { Stop-Process -Id $_.Id -Force }
Assert (Wait-Until 20 { @(Get-Window).Count -eq 0 }) 'reopened window is closed'
Set-Content -LiteralPath "$app\VERSION" -Value '0.0.1'
New-Item -ItemType Directory -Force "$app\.update" | Out-Null
Copy-Item -LiteralPath $Setup "$app\.update\ParallelLife-Setup.exe" -Force
$script = Join-Path $env:TEMP 'handover.py'
Set-Content -LiteralPath $script -Encoding ascii -Value "from pathlib import Path`nfrom parallellife import release`nrelease.start(Path(r'$app'), reopen=False)"
$action = New-ScheduledTaskAction -Execute "$app\python\pythonw.exe" -Argument "`"$script`"" -WorkingDirectory $app
Register-ScheduledTask -TaskName ParallelLifeCheck -Action $action | Out-Null
Start-ScheduledTask -TaskName ParallelLifeCheck
Assert (Wait-Until 60 { (Test-Path "$app\VERSION") -and [IO.File]::ReadAllText("$app\VERSION").Trim() -eq $version }) 'update started by Task Scheduler installs'
Unregister-ScheduledTask -TaskName ParallelLifeCheck -Confirm:$false
Assert (Wait-Until 30 { -not (Get-Process ParallelLife-Setup* -ErrorAction SilentlyContinue) }) 'background update finishes'
Assert (@(Get-Window).Count -eq 0) 'background update opens no window'
Start-Process -FilePath "$app\python\pythonw.exe" -ArgumentList "`"$app\StartPython.pyw`"" -WorkingDirectory $app
Assert (Wait-Until 20 { @(Get-Window).Count -ge 1 }) 'application starts from its shortcut target'

Assert ((Invoke-Checked $Setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART') -ne 0) 'setup refuses to replace an open application'
$uninstaller = "$app\unins000.exe"
Assert ((Invoke-Checked $uninstaller '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART') -ne 0) 'uninstall refuses while the application is open'
Assert (Test-Path $python) 'refused uninstall changes nothing'
Get-Window | ForEach-Object { Stop-Process -Id $_.Id -Force }
Assert (Wait-Until 20 { @(Get-Window).Count -eq 0 }) 'application is closed'

$null = Invoke-Checked $uninstaller '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
Assert (Wait-Until 40 { -not (Test-Path $app) }) 'application folder is removed'
Assert (@(Get-Task).Count -eq 0) 'daily task is removed'
Assert (-not (Test-Path -LiteralPath $link)) 'shortcut is removed'
Assert (Test-Path -LiteralPath "$data\keep.txt") 'personal data is kept'
