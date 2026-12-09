# Windows PowerShell 5.1, offline. No task registration or desktop changes.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
. (Join-Path $PSScriptRoot '..\Wallpaper.ps1')
. (Join-Path $PSScriptRoot '..\Schedule.ps1')

function Assert-True {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw "Assertion failed: $Message" }
    $script:Assertions++
}
function Assert-Throws {
    param([scriptblock]$Action, [string]$MessagePattern)
    $caught = $null
    try { & $Action } catch { $caught = $_ }
    Assert-True ($null -ne $caught) "expected error: $MessagePattern"
    Assert-True ($caught.Exception.Message -match $MessagePattern) "expected error matching $MessagePattern"
}

$script:Assertions = 0

# Compile the native declarations, but do not invoke a desktop-changing API.
Initialize-ParallelWallpaperNative
Assert-True ([Runtime.InteropServices.Marshal]::SizeOf([type][ParallelLife.NativeWallpaper+DisplayMode]) -eq 220) 'DEVMODEW layout'
Initialize-ParallelWallpaperNative

# In-memory factory calls exercise the installed ScheduledTasks module.
# They do not register, run or delete anything.
$nativeTrigger = New-ScheduledTaskTrigger -Once -At ([DateTime]::Now.AddMinutes(2)) -RepetitionInterval (New-TimeSpan -Hours 1)
Assert-True ($nativeTrigger.Repetition.Interval -eq 'PT1H') 'real hourly trigger factory'
$nativeSettings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -WakeToRun:$false
Assert-True ($nativeSettings.StartWhenAvailable -and -not $nativeSettings.WakeToRun) 'real settings factory'
$nativeSid = Get-ParallelScheduleIdentity
$nativePrincipal = New-ScheduledTaskPrincipal -UserId $nativeSid -LogonType Interactive -RunLevel Limited
Assert-True ($null -ne $nativePrincipal) 'real interactive principal factory'

function Get-ParallelNativeDisplaySize { [pscustomobject]@{ Width = 2560; Height = 1440 } }
$size = Get-ParallelDisplaySize
Assert-True ($size.Width -eq 2560 -and $size.Height -eq 1440) 'primary resolution'
function Get-ParallelNativeDisplaySize { [pscustomobject]@{ Width = 0; Height = 1440 } }
Assert-Throws { Get-ParallelDisplaySize } 'invalid dimensions'

$root = Join-Path ([IO.Path]::GetTempPath()) ('ParallelLife C ' + [char]0x0416 + ' ' + [guid]::NewGuid().ToString())
$null = New-Item -ItemType Directory -Path $root
try {
    $image = Join-Path $root 'new wallpaper.png'
    $oldImage = Join-Path $root 'old wallpaper.jpg'
    $worker = Join-Path $root 'Generate.ps1'
    $data = Join-Path $root 'Data with spaces'
    foreach ($path in @($image, $oldImage, $worker)) {
        [IO.File]::WriteAllText($path, 'synthetic fixture')
    }
    $script:OriginalStyle = @{
        WallpaperStyle = @{ Exists = $true; Value = '2'; Kind = [Microsoft.Win32.RegistryValueKind]::String }
        TileWallpaper = @{ Exists = $false }
    }
    $script:Style = $script:OriginalStyle
    $script:CurrentWallpaper = $oldImage
    $script:FailApply = $false
    $script:FailRollback = $false
    $script:NativeCalls = 0
    function Get-ParallelNativeWallpaperPath { $script:CurrentWallpaper }
    function Get-ParallelWallpaperStyle { $script:Style }
    function Write-ParallelWallpaperStyle {
        param([hashtable]$Style)
        $script:Style = $Style
    }
    function Set-ParallelNativeWallpaper {
        param([string]$Path)
        $script:NativeCalls++
        if ($script:FailRollback -and $Path -eq $oldImage) { throw 'mock rollback failure' }
        $script:CurrentWallpaper = $Path
        if ($script:FailApply -and $Path -eq $image) { throw 'mock apply failure' }
    }

    Assert-Throws { Set-ParallelWallpaper -Path 'relative.png' } 'absolute'
    Assert-Throws { Set-ParallelWallpaper -Path (Join-Path $root 'missing.png') } 'does not exist'
    Assert-Throws { Set-ParallelWallpaper -Path $worker } 'JPG or PNG'
    Assert-True ($script:NativeCalls -eq 0) 'invalid paths never reach native API'
    $result = @(Set-ParallelWallpaper -Path $image)
    Assert-True ($result.Count -eq 0) 'no output on success'
    Assert-True ($script:CurrentWallpaper -eq $image) 'new wallpaper applied'
    Assert-True ($script:Style.WallpaperStyle.Value -eq '10' -and $script:Style.TileWallpaper.Value -eq '0') 'fill style'

    $script:CurrentWallpaper = $oldImage
    $script:Style = $script:OriginalStyle
    $script:FailApply = $true
    Assert-Throws { Set-ParallelWallpaper -Path $image } 'mock apply failure'
    Assert-True ($script:CurrentWallpaper -eq $oldImage) 'prior image recovered after partial apply'
    Assert-True ($script:Style.WallpaperStyle.Value -eq '2' -and -not $script:Style.TileWallpaper.Exists) 'prior registry values including absent value recovered'
    $script:FailRollback = $true
    Assert-Throws { Set-ParallelWallpaper -Path $image } 'could not fully restore'

    # Shadow every task cmdlet before calling the public scheduler function.
    # This allows ordinary Windows PowerShell without admin privileges.
    $script:Sid = 'S-1-5-21-1-2-3-1001'
    $script:FakeTasks = @()
    $script:Registered = 0
    $script:Removed = 0
    $script:LastTask = $null
    $script:FailRegister = $false
    function Get-ParallelScheduleIdentity { $script:Sid }
    function Get-ScheduledTask {
        [CmdletBinding()]param()
        $script:FakeTasks
    }
    function New-ScheduledTaskAction {
        param($Execute, $Argument, $WorkingDirectory)
        [pscustomobject]@{ Execute = $Execute; Argument = $Argument; Arguments = $Argument; WorkingDirectory = $WorkingDirectory }
    }
    function New-ScheduledTaskTrigger {
        param([switch]$Daily, [switch]$Once, [switch]$AtLogOn, $At, $User, $RepetitionInterval)
        [pscustomobject]@{ Daily = $Daily.IsPresent; Once = $Once.IsPresent; Logon = $AtLogOn.IsPresent; At = $At; User = $User; Repetition = $RepetitionInterval }
    }
    function New-ScheduledTaskPrincipal {
        param($UserId, $LogonType, $RunLevel)
        [pscustomobject]@{ UserId = $UserId; LogonType = $LogonType; RunLevel = $RunLevel }
    }
    function New-ScheduledTaskSettingsSet {
        param([switch]$StartWhenAvailable, $MultipleInstances, [switch]$AllowStartIfOnBatteries,
            [switch]$DontStopIfGoingOnBatteries, [switch]$WakeToRun)
        [pscustomobject]@{ StartWhenAvailable = $StartWhenAvailable.IsPresent; MultipleInstances = $MultipleInstances; WakeToRun = $WakeToRun.IsPresent; Battery = $AllowStartIfOnBatteries.IsPresent -and $DontStopIfGoingOnBatteries.IsPresent }
    }
    function New-ScheduledTask {
        param($Action, $Trigger, $Principal, $Settings, $Description)
        [pscustomobject]@{ Action = $Action; Trigger = $Trigger; Principal = $Principal; Settings = $Settings; Description = $Description }
    }
    function Register-ScheduledTask {
        [CmdletBinding()]param($TaskName, $TaskPath, $InputObject, [switch]$Force)
        Assert-True ($TaskName -eq 'ParallelLife' -and $TaskPath -eq '\' -and $Force.IsPresent) 'only fixed root task registered'
        if ($script:FailRegister) { throw 'synthetic registration failure' }
        $script:Registered++
        $script:LastTask = $InputObject
        $script:FakeTasks = @($script:FakeTasks | Where-Object { $_.TaskName -ne $TaskName -or $_.TaskPath -ne $TaskPath })
        $script:FakeTasks += [pscustomobject]@{
            TaskName = $TaskName; TaskPath = $TaskPath; Principal = $InputObject.Principal
            Description = $InputObject.Description; State = 'Ready'; Actions = @($InputObject.Action)
        }
        $InputObject
    }
    function Unregister-ScheduledTask {
        [CmdletBinding(SupportsShouldProcess)]param($TaskName, $TaskPath)
        Assert-True ($TaskName -eq 'ParallelLife' -and $TaskPath -eq '\') 'only fixed root task removed'
        $script:Removed++
        $script:FakeTasks = @($script:FakeTasks | Where-Object { $_.TaskName -ne $TaskName -or $_.TaskPath -ne $TaskPath })
    }
    $other = [pscustomobject]@{ TaskName = 'Unrelated'; TaskPath = '\'; Principal = [pscustomobject]@{ UserId = $script:Sid } }
    $nested = [pscustomobject]@{ TaskName = 'ParallelLife'; TaskPath = '\Other\'; Principal = [pscustomobject]@{ UserId = $script:Sid } }
    $script:FakeTasks = @($other, $nested)
    $params = @{ DataRoot = $data; WorkerPath = $worker; Enabled = $true; IntervalHours = 24; DailyTime = '09:05' }

    $bad = $params.Clone(); $bad.IntervalHours = 7
    Assert-Throws { Set-ParallelSchedule @bad } 'IntervalHours'
    $bad = $params.Clone(); $bad.DailyTime = '24:00'
    Assert-Throws { Set-ParallelSchedule @bad } 'DailyTime'
    $bad = $params.Clone(); $bad.WorkerPath = 'Generate.ps1'
    Assert-Throws { Set-ParallelSchedule @bad } 'absolute'
    $bad = $params.Clone(); $bad.WorkerPath = Join-Path $root 'missing.ps1'
    Assert-Throws { Set-ParallelSchedule @bad } 'does not exist'
    Assert-True ($script:Registered -eq 0) 'invalid settings do not register'
    Assert-True ((ConvertTo-ParallelScheduleArgument -Value 'C:\') -ceq '"C:\\"') 'trailing slash safely quoted'
    Assert-Throws { ConvertTo-ParallelScheduleArgument -Value 'bad"arg' } 'quote'

    $result = @(Set-ParallelSchedule @params)
    Assert-True ($result.Count -eq 0) 'schedule emits no task objects'
    $task = $script:LastTask
    Assert-True ($task.Action.Argument -ceq ('-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy RemoteSigned -File "' + $worker + '" -Mode Scheduled -DataRoot "' + $data + '"')) 'spaces and Unicode preserved in command'
    Assert-True ($task.Action.Execute -eq (Join-Path $env:SystemRoot 'System32\WindowsPowerShell\v1.0\powershell.exe')) 'explicit Windows PowerShell path'
    Assert-True ($task.Action.WorkingDirectory -eq $root) 'explicit working directory'
    Assert-True ($task.Trigger.Count -eq 2 -and $task.Trigger[0].Once -and $task.Trigger[0].Repetition.TotalHours -eq 1 -and $task.Trigger[0].At.ToString('HH:mm') -eq '09:05') 'daily schedule at selected time, retried hourly'
    Assert-True ($task.Trigger[1].Logon -and $task.Trigger[1].User -eq $script:Sid) 'current-user logon catch-up'
    Assert-True ($task.Principal.UserId -eq $script:Sid -and $task.Principal.LogonType -eq 'Interactive' -and $task.Principal.RunLevel -eq 'Limited') 'interactive token without elevation'
    Assert-True ($task.Settings.StartWhenAvailable -and $task.Settings.MultipleInstances -eq 'IgnoreNew' -and -not $task.Settings.WakeToRun -and $task.Settings.Battery) 'missed run, no duplicates, no wake, battery allowed'

    # With RunHidden.vbs installed next to the worker, the task starts windowless through wscript.
    $runner = Join-Path $root 'RunHidden.vbs'
    [IO.File]::WriteAllText($runner, "' fixture")
    Set-ParallelSchedule @params
    $task = $script:LastTask
    Assert-True ($task.Action.Execute -eq (Join-Path $env:SystemRoot 'System32\wscript.exe')) 'hourly runs start through wscript, no console flash'
    Assert-True ($task.Action.Argument -ceq ('//B //Nologo "' + $runner + '" "' + $worker + '" -Mode Scheduled -DataRoot "' + $data + '"')) 'hidden runner receives worker and data paths'
    [IO.File]::Delete($runner)

    foreach ($interval in @(6, 12, 168)) {
        $params.IntervalHours = $interval
        Set-ParallelSchedule @params
        Assert-True ($script:LastTask.Trigger[0].Once -and $script:LastTask.Trigger[0].Repetition.TotalHours -eq 1) "UTC due polling for $interval hours"
        Assert-True ($script:LastTask.Trigger[0].At.Minute -eq 5) 'hourly check aligned to selected minute'
    }
    $params.Enabled = $false
    Set-ParallelSchedule @params
    Set-ParallelSchedule @params
    Assert-True ($script:Removed -eq 1 -and $script:FakeTasks.Count -eq 2) 'disable idempotently preserves unrelated and nested tasks'
    $params.Enabled = $true
    Set-ParallelSchedule @params
    Assert-True ($script:Registered -eq 6) 're-enable after removal'

    $script:FakeTasks = @($other, [pscustomobject]@{ TaskName = 'ParallelLife'; TaskPath = '\'; Principal = [pscustomobject]@{ UserId = 'S-1-5-21-1-2-3-1002' } })
    Assert-Throws { Set-ParallelSchedule @params } 'another Windows user'
    $params.Enabled = $false
    Assert-Throws { Set-ParallelSchedule @params } 'another Windows user'
    Assert-True ($script:Registered -eq 6 -and $script:Removed -eq 1) 'foreign task not changed'

    # The same action factory drives registration and drift inspection.
    function Get-ScheduledTaskInfo {
        [CmdletBinding()]param($TaskName, $TaskPath)
        [pscustomobject]@{ NextRunTime = [DateTime]::Now.AddHours(1); LastTaskResult = 0 }
    }
    $params.Enabled = $true
    $params.IntervalHours = 24
    $script:FakeTasks = @()
    Assert-True ((Get-ParallelScheduleStatus @params).state -eq 'missing') 'missing task detected'
    $expectedAction = Get-ParallelScheduleAction -DataRoot $data -WorkerPath $worker
    $task = [pscustomobject]@{
        TaskName = 'ParallelLife'; TaskPath = '\'; Principal = [pscustomobject]@{ UserId = $script:Sid }
        Description = 'Generate a ParallelLife desktop wallpaper when due.'
        State = 'Ready'; Actions = @($expectedAction)
        Triggers = @(
            [pscustomobject]@{ Repetition = [pscustomobject]@{ Interval = 'PT1H' }; Enabled = $true; StartBoundary = '2026-01-01T09:05:00'; CimClass = [pscustomobject]@{ CimClassName = 'MSFT_TaskTimeTrigger' } },
            [pscustomobject]@{ Repetition = $null; Enabled = $true; UserId = $script:Sid; CimClass = [pscustomobject]@{ CimClassName = 'MSFT_TaskLogonTrigger' } }
        )
        Settings = [pscustomobject]@{ StartWhenAvailable = $true; MultipleInstances = 'IgnoreNew'; WakeToRun = $false }
    }
    $script:FakeTasks = @($task)
    Assert-True ((Get-ParallelScheduleStatus @params).state -eq 'registered') 'actual matching task detected'
    $task.State = 'Disabled'
    Assert-True ((Get-ParallelScheduleStatus @params).state -eq 'stale') 'disabled task detected'
    $task.State = 'Ready'
    $task.Actions[0].Arguments = 'outdated paths'
    Assert-True ((Get-ParallelScheduleStatus @params).state -eq 'stale') 'outdated task action detected'
    $task.Description = 'Other application'
    Assert-True ((Get-ParallelScheduleStatus @params).state -eq 'unmanaged') 'unmanaged task never repaired'

    # Migrate the existing task by updating its action in place, never deleting
    # the old one before the replacement is registered.
    $task.Description = 'Generate a ParallelLife desktop wallpaper when due.'
    $task.Actions[0] = Get-ParallelScheduleAction -DataRoot $data -WorkerPath $worker
    $python = Join-Path $root 'pythonw.exe'
    [IO.File]::WriteAllText($python, 'synthetic executable')
    $null = New-Item -ItemType Directory -Path (Join-Path $root 'parallellife')
    [IO.File]::WriteAllText((Join-Path $root 'parallellife\__main__.py'), '# fixture')
    $native = $params.Clone()
    $native.Python = $python
    $native.Checkout = $root
    $oldAction = $task.Actions[0]
    $beforeRegistered = $script:Registered
    $beforeRemoved = $script:Removed
    Assert-True ((Get-ParallelScheduleStatus @native).state -eq 'stale') 'legacy action detected for native plan'
    $task.State = 'Running'
    Assert-Throws { Set-ParallelSchedule @native } 'running'
    Assert-True ($script:Registered -eq $beforeRegistered) 'running task remains intact'
    $task.State = 'Ready'
    $script:FailRegister = $true
    Assert-Throws { Set-ParallelSchedule @native } 'synthetic registration failure'
    Assert-True ($script:FakeTasks[0].Actions[0] -eq $oldAction -and $script:Removed -eq $beforeRemoved) 'failed registration leaves old task'
    $script:FailRegister = $false
    Set-ParallelSchedule @native
    Assert-True ($script:FakeTasks.Count -eq 1 -and $script:Removed -eq $beforeRemoved) 'migration replaces one task without unregistering'
    Assert-True ($script:LastTask.Action.Execute -eq $python) 'native Python action selected'
    Assert-True ($script:LastTask.Action.Argument -ceq ('-m parallellife worker --mode scheduled --data-root "' + $data + '"')) 'native command preserves data path'
    Assert-True ($script:LastTask.Action.WorkingDirectory -eq $root) 'native checkout preserved'
    $script:FakeTasks[0].Description = 'Other application'
    Assert-Throws { Set-ParallelSchedule @native } 'unmanaged'
    $native.Enabled = $false
    Assert-Throws { Set-ParallelSchedule @native } 'unmanaged'
    Assert-True ($script:Removed -eq $beforeRemoved) 'unmanaged task never deleted'

    Write-Output "C mock tests PASS ($script:Assertions assertions). No desktop/task changes."
} finally {
    Remove-Item -LiteralPath $root -Recurse -Force
}
