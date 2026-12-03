[CmdletBinding()]
param(
    [string]$DataRoot = (Join-Path $env:LOCALAPPDATA 'ParallelLife'),
    [switch]$NoGui,
    [switch]$CheckUi
)
Set-StrictMode -Version 2.0
$ErrorActionPreference = 'Stop'

function Get-PLVersion([string]$AppRoot) {
    $path = Join-Path $AppRoot 'VERSION'
    if (-not [IO.File]::Exists($path)) { return 'dev' }
    try {
        $value = [IO.File]::ReadAllText($path).Trim()
        if ($value -match '^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$') { return $value }
    } catch { }
    return 'dev'
}

function New-PLSettings {
    [pscustomobject]@{
        schemaVersion = 1; codexPath = ''; referenceConsent = $false
        consentFingerprint = ''; autoEnabled = $false; intervalHours = 24
        dailyTime = '09:00'; maxHistory = 100; creativeFreedom = $true
        prefetchCount = 0
    }
}
function Read-PLJson([string]$Path) {
    ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($Path, [Text.Encoding]::UTF8))
}
function Get-PLSettings([string]$Root) {
    $path = Join-Path $Root 'settings.json'
    if (-not (Test-Path -LiteralPath $path)) { return New-PLSettings }
    $s = Read-PLJson $path
    if ($null -eq $s -or $s -isnot [pscustomobject]) { throw 'Invalid settings.json.' }
    # Added later; older settings files simply have no queue.
    if (-not $s.PSObject.Properties['prefetchCount']) { $s | Add-Member -NotePropertyName prefetchCount -NotePropertyValue 0 }
    foreach ($p in (New-PLSettings).PSObject.Properties.Name) {
        if (-not $s.PSObject.Properties[$p]) { throw "Missing setting: $p" }
    }
    if ($s.schemaVersion -ne 1 -or $s.referenceConsent -isnot [bool] -or
        $s.autoEnabled -isnot [bool] -or $s.creativeFreedom -isnot [bool] -or
        $s.codexPath -isnot [string] -or $s.consentFingerprint -isnot [string] -or
        ($s.intervalHours -isnot [int] -and $s.intervalHours -isnot [long]) -or $s.intervalHours -notin @(6,12,24,168) -or $s.dailyTime -isnot [string] -or
        $s.dailyTime -notmatch '^(?:[01][0-9]|2[0-3]):[0-5][0-9]$' -or
        ($s.maxHistory -isnot [int] -and $s.maxHistory -isnot [long]) -or $s.maxHistory -lt 1 -or $s.maxHistory -gt 100 -or
        ($s.prefetchCount -isnot [int] -and $s.prefetchCount -isnot [long]) -or $s.prefetchCount -lt 0 -or $s.prefetchCount -gt 3) {
        throw 'Invalid settings.json values.'
    }
    return $s
}
function Save-PLSettings([string]$Root, $Settings) {
    $path = Join-Path $Root 'settings.json'
    $temp = Join-Path $Root ('.settings-' + [guid]::NewGuid().ToString() + '.tmp')
    try {
        $json = ConvertTo-Json -InputObject $Settings -Depth 10
        [IO.File]::WriteAllText($temp, $json, (New-Object Text.UTF8Encoding($false)))
        if ([IO.File]::Exists($path)) { [IO.File]::Replace($temp, $path, [NullString]::Value) }
        else { [IO.File]::Move($temp, $path) }
    } finally {
        if ([IO.File]::Exists($temp)) { [IO.File]::Delete($temp) }
    }
}
function Assert-PLDirectory([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw "Unsafe directory: $Path"
    }
}
function Get-PLFingerprint([string]$Root) {
    $refs = Join-Path $Root 'references'
    Assert-PLDirectory $Root
    Assert-PLDirectory $refs
    $files = @(Get-ChildItem -LiteralPath $refs -Force | Where-Object {
        -not $_.PSIsContainer -and $_.Extension -in @('.jpg','.jpeg','.png')
    })
    if ($files.Count -lt 1 -or $files.Count -gt 5) { throw 'Add 1 to 5 JPG, JPEG or PNG reference files.' }
    $hashes = @(
        foreach ($file in $files) {
            if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Reference links are not allowed.' }
            (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToUpperInvariant()
        }
    )
    [Array]::Sort($hashes, [StringComparer]::Ordinal)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        $bytes = [Text.Encoding]::UTF8.GetBytes(($hashes -join [char]10))
        return ([BitConverter]::ToString($sha.ComputeHash($bytes))).Replace('-','')
    } finally { $sha.Dispose() }
}
function Test-PLConsent($Settings, [string]$Fingerprint) {
    return ($Settings.referenceConsent -and $Fingerprint -match '^[a-fA-F0-9]{64}$' -and
        $Settings.consentFingerprint -eq $Fingerprint)
}
function Clear-PLConsent($Settings) {
    $Settings.referenceConsent = $false
    $Settings.consentFingerprint = ''
}
function Sync-PLConsent([string]$Root, $Settings, [string]$Fingerprint) {
    if (($Settings.referenceConsent -or $Settings.consentFingerprint) -and
        -not (Test-PLConsent $Settings $Fingerprint)) {
        Clear-PLConsent $Settings
        Save-PLSettings $Root $Settings
    }
}
function Quote-PLArgument([string]$Value) {
    # CommandLineToArgvW: double backslashes preceding a quote or closing quote.
    return '"' + [regex]::Replace($Value, '(\\*)("|$)', {
        param($m)
        if ($m.Groups[2].Value -eq '"') { return $m.Groups[1].Value + $m.Groups[1].Value + '\"' }
        return $m.Groups[1].Value + $m.Groups[1].Value
    }) + '"'
}
function New-PLWorkerArguments(
    [string]$WorkerPath, [string]$Root,
    [ValidateSet('Manual','Feedback')][string]$Mode,
    [guid]$Id, [string]$Rating
) {
    $argsList = @('-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',
        $WorkerPath,'-Mode',$Mode,'-DataRoot',$Root)
    if ($Mode -eq 'Manual') { $argsList += @('-JobId',$Id.ToString()) }
    else {
        if ($Rating -notin @('like','dislike','clear','favorite','unfavorite')) { throw 'Invalid rating.' }
        $argsList += @('-FeedbackId',$Id.ToString(),'-Rating',$Rating)
    }
    return (($argsList | ForEach-Object { Quote-PLArgument $_ }) -join ' ')
}
function Start-PLWorker([string]$Root, [string]$Mode, [guid]$Id, [string]$Rating) {
    $path = Join-Path $PSScriptRoot 'Generate.ps1'
    if (-not [IO.File]::Exists($path)) { throw 'Generate.ps1 is not installed yet.' }
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName = Join-Path $PSHOME 'powershell.exe'
    $info.Arguments = New-PLWorkerArguments $path $Root $Mode $Id $Rating
    $info.UseShellExecute = $false
    $info.CreateNoWindow = $true
    $info.WindowStyle = [Diagnostics.ProcessWindowStyle]::Hidden
    return [Diagnostics.Process]::Start($info)
}
function Request-PLCancel([string]$Root, [guid]$JobId) {
    $jobs = Join-Path $Root 'jobs'
    if (-not (Test-Path -LiteralPath $jobs)) { return $false }
    Assert-PLDirectory $Root
    Assert-PLDirectory $jobs
    $job = Join-Path $jobs $JobId.ToString()
    if (-not (Test-Path -LiteralPath $job)) { return $false }
    Assert-PLDirectory $job
    $marker = Join-Path $job 'cancel.request'
    # CreateNew never overwrites an existing file or follows an existing link.
    try {
        $stream = [IO.File]::Open($marker, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write, [IO.FileShare]::Read)
        $stream.Dispose()
    } catch [IO.IOException] {
        if (-not [IO.File]::Exists($marker)) { throw }
        $item = Get-Item -LiteralPath $marker -Force
        if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unsafe cancellation marker.' }
    }
    return $true
}
function Get-PLHistory([string]$Root) {
    $path = Join-Path $Root 'history.json'
    if (-not [IO.File]::Exists($path)) { return }
    # Windows PowerShell 5.1 returns a JSON array as one pipeline object.
    # Assign it first and enumerate explicitly, as the worker does.
    $raw = [IO.File]::ReadAllText($path, [Text.Encoding]::UTF8)
    if (-not $raw.TrimStart().StartsWith('[')) { throw 'Invalid history array.' }
    $parsed = ConvertFrom-Json -InputObject $raw
    $items = @($parsed | Where-Object { $null -ne $_ })
    if ($items.Count -eq 0) { return }
    $items | Sort-Object createdUtc -Descending
}
function Resolve-PLWallpaper([string]$Root,$item) {
    $id = [guid]::Empty
    if (-not [guid]::TryParse([string]$item.id, [ref]$id)) { throw 'Invalid history ID.' }
    $file = [string]$item.imageFile
    if ([IO.Path]::GetFileName($file) -ne $file -or $file -match '[:/\\]' -or
        [IO.Path]::GetExtension($file) -notin @('.jpg','.png') -or
        [IO.Path]::GetFileNameWithoutExtension($file) -ne $id.ToString()) {
        throw 'Invalid wallpaper path in history.'
    }
    $gallery = Join-Path $Root 'wallpapers'
    Assert-PLDirectory $Root
    Assert-PLDirectory $gallery
    $imagePath = Join-Path $gallery $file
    $image = Get-Item -LiteralPath $imagePath -Force
    if ($image.PSIsContainer -or ($image.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        throw 'Unsafe wallpaper file.'
    }
    return [pscustomobject]@{ Record = $item; Path = $imagePath }
}
function Get-PLCurrent([string]$Root) {
    $item = Get-PLHistory $Root | Select-Object -First 1
    if ($null -ne $item) { Resolve-PLWallpaper $Root $item }
}
function Get-PLGenerationDetails($Record) {
    $text = @("Concept: $($Record.concept)", "Created: $($Record.createdUtc)")
    if ($Record.PSObject.Properties['generation'] -and $Record.generation -is [pscustomobject]) {
        $g = $Record.generation
        foreach ($name in @('creativeMode','presenceMode','generationSeconds','referenceCount','displayWidth','displayHeight','directorVersion')) {
            if ($g.PSObject.Properties[$name]) { $text += "${name}: $($g.$name)" }
        }
        $reported = if ($g.PSObject.Properties['reportedImagePrompt'] -and $g.reportedImagePrompt -is [string] -and $g.reportedImagePrompt) { $g.reportedImagePrompt } else { 'Not available.' }
        $text += '', 'Image prompt (reported by Codex, not independently verified):', $reported
        if ($g.PSObject.Properties['directorPrompt'] -and $g.directorPrompt -is [string]) {
            $text += '', 'Creative instructions actually sent:', $g.directorPrompt
        }
    } else { $text += '', 'Prompt not recorded for this older image.' }
    if ($Record.PSObject.Properties['creativeRotation'] -and $null -ne $Record.creativeRotation -and $Record.creativeRotation.PSObject.Properties['selected']) {
        $selection = $Record.creativeRotation.selected
        foreach ($group in @('season','detail')) {
            if ($null -ne $selection -and $selection.PSObject.Properties[$group]) { $text += "${group}: $($selection.$group)" }
        }
    }
    $text -join [Environment]::NewLine
}
function Set-PLButtonStyle($Button,[switch]$Primary) {
    $Button.FlatStyle = 'Flat'
    $Button.FlatAppearance.BorderSize = 1
    $Button.FlatAppearance.BorderColor = [Drawing.SystemColors]::ControlDark
    $Button.BackColor = [Drawing.SystemColors]::Window
    $Button.ForeColor = [Drawing.SystemColors]::WindowText
    if ($Primary) {
        $Button.BackColor = [Drawing.SystemColors]::Highlight
        $Button.ForeColor = [Drawing.SystemColors]::HighlightText
        $Button.FlatAppearance.BorderColor = [Drawing.SystemColors]::Highlight
    }
    $Button.Cursor = [Windows.Forms.Cursors]::Hand
}
function Show-PLImagePreview($Image,$Owner,[switch]$CheckOnly) {
    if ($null -eq $Image) { return }
    $viewer = New-Object Windows.Forms.Form
    $viewer.Text = 'Wallpaper preview'; $viewer.StartPosition = 'CenterParent'
    $viewer.Icon = $Owner.Icon
    $viewer.WindowState = 'Maximized'; $viewer.KeyPreview = $true
    $viewer.BackColor = [Drawing.Color]::FromArgb(24,24,24)
    $picture = New-Object Windows.Forms.PictureBox
    $picture.Dock = 'Fill'; $picture.SizeMode = 'Zoom'
    $picture.Image = New-Object Drawing.Bitmap($Image)
    $picture.AccessibleName = 'Wallpaper preview'
    $close = New-Object Windows.Forms.Button
    $close.Text = 'Close'; $close.Dock = 'Bottom'; $close.Height = 36
    Set-PLButtonStyle $close
    $viewer.Controls.Add($picture); $viewer.Controls.Add($close)
    $close.Add_Click({ $viewer.Close() })
    $viewer.CancelButton = $close
    $picture.Add_DoubleClick({ $viewer.Close() })
    try {
        if ($CheckOnly) {
            $viewer.CreateControl(); $viewer.PerformLayout()
            if (-not $picture.Image -or $viewer.CancelButton -ne $close) { throw 'Preview construction failed.' }
        } else { [void]$viewer.ShowDialog($Owner) }
    } finally { $picture.Image.Dispose(); $viewer.Dispose() }
}
function Show-PLGallery([string]$Root,$Owner,[switch]$CheckOnly) {
    $records = @(Get-PLHistory $Root)
    $dialog = New-Object Windows.Forms.Form
    $dialog.Text = 'ParallelLife Gallery'; $dialog.StartPosition = 'CenterParent'
    $dialog.Icon = $Owner.Icon
    $dialog.ClientSize = New-Object Drawing.Size(940,650)
    $dialog.MinimumSize = New-Object Drawing.Size(800,500)
    $dialog.AutoScaleMode = 'Dpi'
    $dialog.BackColor = [Drawing.SystemColors]::Control
    $dialog.Font = $Owner.Font
    $dialog.Padding = New-Object Windows.Forms.Padding(12)
    $split = New-Object Windows.Forms.SplitContainer
    $split.Dock = 'Fill'; $split.Size = $dialog.ClientSize; $split.SplitterDistance = 220; $split.Panel1MinSize = 160; $split.Panel2MinSize = 510
    $dialog.Controls.Add($split)
    $list = New-Object Windows.Forms.ListBox
    $list.Dock = 'Fill'; $list.HorizontalScrollbar = $true; $list.BorderStyle = 'FixedSingle'
    $list.AccessibleName = 'Saved generations'
    $split.Panel1.Controls.Add($list)
    $right = New-Object Windows.Forms.TableLayoutPanel
    $right.Dock = 'Fill'; $right.RowCount = 3; $right.ColumnCount = 1
    [void]$right.RowStyles.Add((New-Object Windows.Forms.RowStyle('Percent',55)))
    [void]$right.RowStyles.Add((New-Object Windows.Forms.RowStyle('Percent',45)))
    [void]$right.RowStyles.Add((New-Object Windows.Forms.RowStyle('Absolute',42)))
    $split.Panel2.Controls.Add($right)
    $image = New-Object Windows.Forms.PictureBox
    $image.Dock = 'Fill'; $image.SizeMode = 'Zoom'; $image.BackColor = [Drawing.Color]::FromArgb(24,24,24)
    $image.Cursor = [Windows.Forms.Cursors]::Hand
    $right.Controls.Add($image,0,0)
    $details = New-Object Windows.Forms.TextBox
    $details.Multiline = $true; $details.ReadOnly = $true; $details.ScrollBars = 'Vertical'; $details.Dock = 'Fill'
    $details.AccessibleName = 'Generation details and prompts'
    $right.Controls.Add($details,0,1)
    $buttons = New-Object Windows.Forms.FlowLayoutPanel
    $buttons.Dock = 'Fill'; $buttons.WrapContents = $true; $buttons.AutoScroll = $false
    $right.Controls.Add($buttons,0,2)
    $copy = New-Object Windows.Forms.Button; $copy.Text = 'Copy details'; $copy.AutoSize = $true
    $save = New-Object Windows.Forms.Button; $save.Text = 'Save copy'; $save.AutoSize = $true
    $folder = New-Object Windows.Forms.Button; $folder.Text = 'Open folder'; $folder.AutoSize = $true
    $toggleDetails = New-Object Windows.Forms.Button; $toggleDetails.Text = 'Hide details'; $toggleDetails.AutoSize = $true
    $zoom = New-Object Windows.Forms.Button; $zoom.Text = 'Preview'; $zoom.AutoSize = $true
    $buttons.Controls.AddRange(@($zoom,$toggleDetails,$copy,$save,$folder))
    foreach ($b in @($zoom,$toggleDetails,$copy,$save,$folder)) { Set-PLButtonStyle $b; $b.Height = 30 }
    $zoom.Enabled = $false
    $zoom.Add_Click({ Show-PLImagePreview $image.Image $dialog })
    $image.Add_Click({ Show-PLImagePreview $image.Image $dialog })
    $toggleDetails.Add_Click({
        $expanded = $right.RowStyles[1].SizeType -eq 'Percent'
        if ($expanded) {
            $right.RowStyles[0].Height = 100
            $right.RowStyles[1].SizeType = 'Absolute'; $right.RowStyles[1].Height = 0
            $details.Visible = $false; $toggleDetails.Text = 'Show details'
        } else {
            $right.RowStyles[0].Height = 55
            $right.RowStyles[1].SizeType = 'Percent'; $right.RowStyles[1].Height = 45
            $details.Visible = $true; $toggleDetails.Text = 'Hide details'
        }
        $right.PerformLayout()
    })
    foreach ($r in $records) {
        $label = [string]$r.createdUtc
        if ($label.Length -gt 16) { $label = $label.Substring(0,16).Replace('T',' ') }
        [void]$list.Items.Add($label + '  ' + [string]$r.concept)
    }
    $details.Text = 'No saved images.'
    $save.Enabled = $false; $copy.Enabled = $false
    $list.Add_SelectedIndexChanged({
        if ($image.Image) { $image.Image.Dispose(); $image.Image = $null }
        $save.Enabled = $false; $zoom.Enabled = $false
        if ($list.SelectedIndex -lt 0) { $details.Text = 'No selection.'; $copy.Enabled = $false; return }
        $r = $records[$list.SelectedIndex]
        $details.Text = Get-PLGenerationDetails $r
        $copy.Enabled = $true
        try {
            $entry = Resolve-PLWallpaper $Root $r
            $stream = [IO.File]::Open($entry.Path,[IO.FileMode]::Open,[IO.FileAccess]::Read,([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
            try {
                $source = [Drawing.Image]::FromStream($stream)
                try { $image.Image = New-Object Drawing.Bitmap($source) } finally { $source.Dispose() }
            } finally { $stream.Dispose() }
            $save.Enabled = $true; $zoom.Enabled = $true
        } catch { $details.Text += [Environment]::NewLine + 'Image unavailable.' }
    })
    $copy.Add_Click({ try { if ($details.Text) { [Windows.Forms.Clipboard]::SetText($details.Text) } } catch { [void][Windows.Forms.MessageBox]::Show($dialog,'Could not copy details.') } })
    $folder.Add_Click({ try { $dir = Join-Path $Root 'wallpapers'; Assert-PLDirectory $dir; Invoke-Item -LiteralPath $dir } catch { [void][Windows.Forms.MessageBox]::Show($dialog,'Wallpaper folder unavailable.') } })
    $save.Add_Click({
        $picker = New-Object Windows.Forms.SaveFileDialog
        try {
            $entry = Resolve-PLWallpaper $Root $records[$list.SelectedIndex]
            $ext = [IO.Path]::GetExtension($entry.Path)
            $picker.InitialDirectory = [Environment]::GetFolderPath([Environment+SpecialFolder]::MyPictures)
            $picker.FileName = [IO.Path]::GetFileName($entry.Path)
            $picker.Filter = if ($ext -eq '.jpg') { 'JPEG image|*.jpg' } else { 'PNG image|*.png' }
            $picker.OverwritePrompt = $true
            if ($picker.ShowDialog($dialog) -eq 'OK') {
                if ([IO.Path]::GetExtension($picker.FileName) -ine $ext) { throw 'Keep the original image extension.' }
                # Copies are deliberately outside managed storage, never replace a managed image.
                $prefix = [IO.Path]::GetFullPath($Root).TrimEnd([char[]]'\/') + [IO.Path]::DirectorySeparatorChar
                if ([IO.Path]::GetFullPath($picker.FileName).StartsWith($prefix,[StringComparison]::OrdinalIgnoreCase)) { throw 'Choose a folder outside ParallelLife.' }
                [IO.File]::Copy($entry.Path,$picker.FileName,$true)
            }
        } catch { [void][Windows.Forms.MessageBox]::Show($dialog,$_.Exception.Message) }
        finally { $picker.Dispose() }
    })
    try {
        if ($list.Items.Count -gt 0) { $list.SelectedIndex = 0 }
        if ($CheckOnly) {
            $dialog.CreateControl(); $dialog.PerformLayout()
            if ($records.Count -gt 0 -and (-not $image.Image -or -not $copy.Enabled -or -not $save.Enabled -or -not $zoom.Enabled)) {
                throw 'Gallery could not display the saved generation.'
            }
            $dialog.Show(); [Windows.Forms.Application]::DoEvents()
            $toggleDetails.PerformClick()
            if ($right.RowStyles[1].Height -ne 0) { throw 'Gallery details did not collapse.' }
            $toggleDetails.PerformClick()
            if ($right.RowStyles[1].SizeType -ne 'Percent') { throw 'Gallery details did not expand.' }
            if ($image.Image) { Show-PLImagePreview $image.Image $dialog -CheckOnly }
            return
        }
        [void]$dialog.ShowDialog($Owner)
    } finally {
        if ($image.Image) { $image.Image.Dispose() }
        $dialog.Dispose()
    }
}
function Read-PLStatus([string]$Root) {
    $path = Join-Path $Root 'status.json'
    if (-not [IO.File]::Exists($path)) { return }
    $value = Read-PLJson $path
    if ($null -eq $value -or $value -isnot [pscustomobject] -or
        -not $value.PSObject.Properties['jobId'] -or -not $value.PSObject.Properties['state'] -or
        -not $value.PSObject.Properties['message'] -or
        $value.state -notin @('idle','running','succeeded','failed','cancelled')) {
        throw 'Invalid worker status.'
    }
    return $value
}
function Get-PLJobResult($Status, [guid]$JobId, [int]$ExitCode) {
    if ($null -ne $Status -and $Status.jobId -eq $JobId.ToString() -and
        $Status.state -in @('succeeded','failed','cancelled')) {
        return ([string]$Status.state + ': ' + [string]$Status.message)
    }
    if ($ExitCode -eq 2) { return 'Cancelled.' }
    if ($ExitCode -eq 0) { return 'Worker exited; no matching terminal status was found.' }
    return "Worker failed (exit $ExitCode). Another generation may already be running."
}
function Set-PLScheduleSettings([string]$Root, $Settings, [bool]$Enabled, [int]$Interval,
    [string]$Time, [string]$WorkerPath, [scriptblock]$ApplySchedule) {
    if ($Interval -notin @(6,12,24,168) -or $Time -notmatch '^(?:[01][0-9]|2[0-3]):[0-5][0-9]$') {
        throw 'Invalid schedule.'
    }
    $oldInterval = $Settings.intervalHours
    $oldTime = $Settings.dailyTime
    # Worker sees disabled state before removing a task; enabling also has valid settings
    # before the scheduler can launch it.
    $Settings.autoEnabled = $Enabled
    $Settings.intervalHours = $Interval
    $Settings.dailyTime = $Time
    try {
        Save-PLSettings $Root $Settings
        & $ApplySchedule -DataRoot $Root -Enabled $Enabled -IntervalHours $Interval -DailyTime $Time -WorkerPath $WorkerPath | Out-Null
    } catch {
        $failure = $_
        # Fail closed if registration/removal failed; user can retry to reconcile task.
        $Settings.autoEnabled = $false
        $Settings.intervalHours = $oldInterval
        $Settings.dailyTime = $oldTime
        Save-PLSettings $Root $Settings
        throw "Schedule change failed; automatic generation disabled in settings. $($failure.Exception.Message)"
    }
}

if ($NoGui) { return }
. (Join-Path $PSScriptRoot 'Codex.ps1')
Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()

$DataRoot = [IO.Path]::GetFullPath($DataRoot)
# One settings editor per root. Worker uses its own generation/history mutex.
$rootKey = $DataRoot.TrimEnd([char[]]'\/').ToUpperInvariant()
$sha = [Security.Cryptography.SHA256]::Create()
try { $mutexKey = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($rootKey))).Replace('-','') }
finally { $sha.Dispose() }
$mutex = New-Object Threading.Mutex($false, ('Local\ParallelLife.UI.' + $mutexKey))
$locked = $false
$appIcon = $null
try {
    try { $locked = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
    if (-not $locked) {
        [void][Windows.Forms.MessageBox]::Show('ParallelLife is already open for this data folder.')
        return
    }
    [void][IO.Directory]::CreateDirectory($DataRoot)
    Assert-PLDirectory $DataRoot
    foreach ($name in @('references','wallpapers')) {
        $dir = Join-Path $DataRoot $name
        [void][IO.Directory]::CreateDirectory($dir)
        Assert-PLDirectory $dir
    }
    $settings = Get-PLSettings $DataRoot
    $script:plManual = $null
    $script:plJobId = [guid]::Empty
    $script:plFeedback = $null
    $script:plCancelPending = $false
    $script:plCancelRequested = $false
    $script:plCurrent = $null
    $script:plPreviewPath = ''
    $script:plNotice = ''
    $script:plStatus = $null
    $script:plFingerprint = ''
    $script:plConsentError = ''

    $form = New-Object Windows.Forms.Form
    $version = Get-PLVersion $PSScriptRoot
    $form.Text = 'ParallelLife v' + $version
    try {
        $appIcon = [Drawing.Icon]::new((Join-Path $PSScriptRoot 'assets\ParallelLife.ico'))
        $form.Icon = $appIcon
    } catch {
        if ($CheckUi) { throw }
        # A missing/damaged optional icon must not stop generation.
    }
    $form.ClientSize = New-Object Drawing.Size(860, 630)
    $form.MinimumSize = New-Object Drawing.Size(720, 540)
    $form.BackColor = [Drawing.SystemColors]::Control
    $form.Font = New-Object Drawing.Font('Segoe UI',10)
    $form.StartPosition = 'CenterScreen'
    $form.AutoScaleMode = 'Dpi'
    $layout = New-Object Windows.Forms.TableLayoutPanel
    $layout.Dock = 'Fill'
    $layout.Padding = New-Object Windows.Forms.Padding(16)
    $layout.ColumnCount = 1
    $layout.RowCount = 5
    [void]$layout.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle('Percent',100)))
    [void]$layout.RowStyles.Add((New-Object Windows.Forms.RowStyle('Percent',100)))
    [void]$layout.RowStyles.Add((New-Object Windows.Forms.RowStyle('Absolute',48)))
    foreach ($i in 1..2) { [void]$layout.RowStyles.Add((New-Object Windows.Forms.RowStyle('AutoSize'))) }
    [void]$layout.RowStyles.Add((New-Object Windows.Forms.RowStyle('Absolute',48)))
    $form.Controls.Add($layout)
    $preview = New-Object Windows.Forms.PictureBox
    $preview.Dock = 'Fill'
    $preview.SizeMode = 'Zoom'
    $preview.BackColor = [Drawing.Color]::FromArgb(30,30,30)
    # Cover the preview viewport without stretching or changing the stored image.
    # The full image is still available through Preview.
    $preview.Add_Paint({
        param($sender,$eventArgs)
        if ($null -eq $sender.Image -or $sender.ClientSize.Width -le 0 -or $sender.ClientSize.Height -le 0) { return }
        $iw = [double]$sender.Image.Width; $ih = [double]$sender.Image.Height
        $w = [double]$sender.ClientSize.Width; $h = [double]$sender.ClientSize.Height
        $scale = [Math]::Max($w / $iw, $h / $ih)
        $sw = $w / $scale; $sh = $h / $scale
        $source = [Drawing.RectangleF]::new([single](($iw-$sw)/2),[single](($ih-$sh)/2),[single]$sw,[single]$sh)
        $dest = [Drawing.RectangleF]::new(0,0,[single]$w,[single]$h)
        $eventArgs.Graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
        $eventArgs.Graphics.DrawImage($sender.Image,$dest,$source,[Drawing.GraphicsUnit]::Pixel)
    })
    $preview.Add_Resize({ param($sender,$eventArgs) $sender.Invalidate() })
    $preview.AccessibleName = 'Last successfully applied wallpaper; click to see the full image'
    $preview.Cursor = [Windows.Forms.Cursors]::Hand
    $layout.Controls.Add($preview,0,0)
    $concept = New-Object Windows.Forms.Label
    $concept.Dock = 'Fill'
    $concept.AutoEllipsis = $true
    $concept.Padding = New-Object Windows.Forms.Padding(3,5,3,0)
    $concept.Text = 'No wallpaper generated yet.'
    $layout.Controls.Add($concept,0,1)

    function New-PLRow([int]$Index,$Parent = $layout) {
        $row = New-Object Windows.Forms.FlowLayoutPanel
        $row.Dock = 'Fill'
        $row.WrapContents = $true
        $row.AutoScroll = $false
        $row.AutoSize = $true
        $row.AutoSizeMode = 'GrowAndShrink'
        $row.Margin = New-Object Windows.Forms.Padding(0,3,0,3)
        $Parent.Controls.Add($row,0,$Index)
        return $row
    }
    function Add-PLButton($Row,[string]$Text,[int]$Width) {
        $button = New-Object Windows.Forms.Button
        $button.Text = $Text; $button.Width = $Width; $button.Height = 34
        Set-PLButtonStyle $button
        $Row.Controls.Add($button)
        return $button
    }
    function Add-PLLabel($Row,[string]$Text) {
        $label = New-Object Windows.Forms.Label
        $label.Text = $Text; $label.AutoSize = $true
        $label.Margin = New-Object Windows.Forms.Padding(3,8,3,3)
        $Row.Controls.Add($label)
        return $label
    }
    $actions = New-PLRow 2
    $generate = Add-PLButton $actions 'Generate' 132
    Set-PLButtonStyle $generate -Primary
    $openGallery = Add-PLButton $actions 'Gallery' 95
    $zoomCurrent = Add-PLButton $actions 'Preview' 95
    $toggleSettings = Add-PLButton $actions 'Settings' 110
    $cancel = Add-PLButton $actions 'Cancel' 82
    $cancel.Visible = $false
    $zoomCurrent.Enabled = $false
    $zoomCurrent.Add_Click({ Show-PLImagePreview $preview.Image $form })
    $preview.Add_Click({ Show-PLImagePreview $preview.Image $form })
    $feedbackRow = New-PLRow 3
    $like = Add-PLButton $feedbackRow 'Like' 75
    $dislike = Add-PLButton $feedbackRow 'Dislike' 75
    $clear = Add-PLButton $feedbackRow 'Clear rating' 100
    $favorite = Add-PLButton $feedbackRow 'Favorite' 100
    $ratingLabel = Add-PLLabel $feedbackRow ''
    # Settings is an owned window, not a row that steals the preview's height.
    $settingsForm = New-Object Windows.Forms.Form
    $settingsForm.Text = 'ParallelLife settings'
    $settingsForm.StartPosition = 'CenterParent'
    $settingsForm.ShowInTaskbar = $false
    $settingsForm.Font = $form.Font
    $settingsForm.Icon = $form.Icon
    $settingsForm.AutoScaleMode = 'Dpi'
    $settingsForm.ClientSize = New-Object Drawing.Size(700,300)
    $settingsForm.MinimumSize = New-Object Drawing.Size(600,280)
    $settingsLayout = New-Object Windows.Forms.TableLayoutPanel
    $settingsLayout.Dock = 'Fill'
    $settingsLayout.Padding = New-Object Windows.Forms.Padding(16)
    $settingsLayout.ColumnCount = 1
    $settingsLayout.RowCount = 4
    [void]$settingsLayout.ColumnStyles.Add((New-Object Windows.Forms.ColumnStyle('Percent',100)))
    foreach ($i in 0..2) { [void]$settingsLayout.RowStyles.Add((New-Object Windows.Forms.RowStyle('AutoSize'))) }
    [void]$settingsLayout.RowStyles.Add((New-Object Windows.Forms.RowStyle('Percent',100)))
    $settingsForm.Controls.Add($settingsLayout)
    $consentRow = New-PLRow 0 $settingsLayout
    $openRefs = Add-PLButton $consentRow 'References' 105
    $consent = Add-PLButton $consentRow 'Allow references' 150
    $consentLabel = Add-PLLabel $consentRow 'Consent required.'
    $scheduleRow = New-PLRow 1 $settingsLayout
    $auto = New-Object Windows.Forms.CheckBox
    $auto.Text = 'Automatic'; $auto.AutoSize = $true
    $auto.Margin = New-Object Windows.Forms.Padding(3,8,3,3)
    $auto.Checked = $settings.autoEnabled
    $scheduleRow.Controls.Add($auto)
    $interval = New-Object Windows.Forms.ComboBox
    $interval.DropDownStyle = 'DropDownList'; $interval.Width = 105
    foreach ($label in @('Every 6h','Every 12h','Daily','Weekly')) { [void]$interval.Items.Add($label) }
    $hours = @(6,12,24,168)
    $interval.SelectedIndex = [Array]::IndexOf($hours,[int]$settings.intervalHours)
    $scheduleRow.Controls.Add($interval)
    [void](Add-PLLabel $scheduleRow 'Daily time')
    $time = New-Object Windows.Forms.TextBox
    $time.Width = 58; $time.Text = $settings.dailyTime
    $time.AccessibleName = 'Daily local time HH:mm'
    $scheduleRow.Controls.Add($time)
    $saveSchedule = Add-PLButton $scheduleRow 'Save schedule' 115
    $codexRow = New-PLRow 2 $settingsLayout
    $chooseCodex = Add-PLButton $codexRow 'Choose Codex' 120
    $resetCodex = Add-PLButton $codexRow 'Use PATH' 85
    $codexLabel = Add-PLLabel $codexRow 'Codex: auto-detect'
    $status = New-Object Windows.Forms.Label
    $status.Dock = 'Fill'
    $status.Text = 'Ready.'
    $status.Padding = New-Object Windows.Forms.Padding(3,3,3,0)
    $layout.Controls.Add($status,0,4)
    $settingsForm.Add_FormClosing({
        param($sender,$eventArgs)
        if ($eventArgs.CloseReason -eq [Windows.Forms.CloseReason]::UserClosing) {
            $eventArgs.Cancel = $true
            $settingsForm.Hide()
        }
    })
    function Set-PLSettingsExpanded([bool]$Expanded) {
        if ($Expanded) {
            if (-not $settingsForm.Visible) { $settingsForm.Show($form) }
            $settingsForm.Activate()
        } else { $settingsForm.Hide() }
    }
    $toggleSettings.Add_Click({ Set-PLSettingsExpanded (-not $settingsForm.Visible) })
    $form.Add_Shown({
        if (-not (Test-PLConsent $settings $script:plFingerprint) -or $codexLabel.Text -like 'Codex not found*') {
            if (-not $CheckUi) { Set-PLSettingsExpanded $true }
        }
    })

    function Show-PLError([string]$Message) {
        [void][Windows.Forms.MessageBox]::Show($form,$Message,'ParallelLife','OK','Warning')
    }
    function Update-PLConsent {
        try {
            $script:plFingerprint = Get-PLFingerprint $DataRoot
            $script:plConsentError = ''
        } catch {
            $script:plFingerprint = ''
            $script:plConsentError = $_.Exception.Message
        }
        Sync-PLConsent $DataRoot $settings $script:plFingerprint
        $valid = Test-PLConsent $settings $script:plFingerprint
        $consent.Text = if ($valid) { 'Revoke consent' } else { 'Allow references' }
        $consentLabel.Text = if ($valid) { 'Allowed for these files.' }
            elseif ($script:plConsentError) { $script:plConsentError } else { 'Consent required.' }
        $consent.Enabled = $valid -or -not [string]::IsNullOrEmpty($script:plFingerprint)
    }
    function Update-PLPreview {
        $current = Get-PLCurrent $DataRoot
        if ($null -eq $current) {
            $script:plCurrent = $null
            if ($preview.Image) { $preview.Image.Dispose(); $preview.Image = $null }
            $script:plPreviewPath = ''
            $concept.Text = 'No wallpaper generated yet.'
            $ratingLabel.Text = ''
            return
        }
        if ($script:plPreviewPath -ne $current.Path) {
            $stream = [IO.File]::Open($current.Path,[IO.FileMode]::Open,[IO.FileAccess]::Read,
                ([IO.FileShare]::ReadWrite -bor [IO.FileShare]::Delete))
            try {
                $source = [Drawing.Image]::FromStream($stream)
                try { $bitmap = New-Object Drawing.Bitmap($source) } finally { $source.Dispose() }
            } finally { $stream.Dispose() }
            $oldImage = $preview.Image
            $preview.Image = $bitmap
            if ($oldImage) { $oldImage.Dispose() }
            $script:plPreviewPath = $current.Path
        }
        $script:plCurrent = $current.Record
        $concept.Text = [string]$current.Record.concept
        $favorite.Text = if ($current.Record.favorite) { 'Unfavorite' } else { 'Favorite' }
        $ratingLabel.Text = if ($current.Record.rating) { 'Rated: ' + $current.Record.rating } else { '' }
    }
    function Refresh-PLUI {
        $script:plStatus = $null
        $stateWarning = ''
        try { $script:plStatus = Read-PLStatus $DataRoot }
        catch { $stateWarning = 'Worker status unavailable.' }
        try {
            if ($script:plManual) {
                if ($script:plManual.HasExited) {
                    $script:plNotice = Get-PLJobResult $script:plStatus $script:plJobId $script:plManual.ExitCode
                    $script:plManual.Dispose()
                    $script:plManual = $null
                    $script:plCancelPending = $false
                } elseif ($script:plCancelPending) {
                    if (Request-PLCancel $DataRoot $script:plJobId) {
                        $script:plCancelPending = $false
                        $script:plNotice = 'Cancellation requested.'
                    }
                }
            }
            if ($script:plFeedback -and $script:plFeedback.HasExited) {
                $script:plNotice = if ($script:plFeedback.ExitCode -eq 0) { 'Feedback saved.' }
                    else { 'Feedback not saved. Retry when the worker is idle.' }
                $script:plFeedback.Dispose()
                $script:plFeedback = $null
            }
            try { Update-PLPreview }
            catch {
                $script:plCurrent = $null
                $concept.Text = 'Wallpaper preview unavailable.'
                $ratingLabel.Text = ''
                if ($preview.Image) { $preview.Image.Dispose(); $preview.Image = $null }
                $script:plPreviewPath = ''
            }
            $workerText = if ($script:plStatus) {
                [string]$script:plStatus.message
            } elseif ($stateWarning) { $stateWarning } else { 'Ready.' }
            if ($script:plManual -and (-not $script:plStatus -or $script:plStatus.jobId -ne $script:plJobId.ToString())) {
                $workerText = 'Starting manual generation...'
            }
            $status.Text = if ($script:plNotice) { $script:plNotice + [Environment]::NewLine + $workerText } else { $workerText }
        } catch { $status.Text = 'Could not refresh state: ' + $_.Exception.Message }
        $busy = $null -ne $script:plManual -or $null -ne $script:plFeedback
        $generate.Enabled = -not $busy
        $cancel.Visible = $null -ne $script:plManual
        $cancel.Enabled = $null -ne $script:plManual -and -not $script:plCancelRequested
        $zoomCurrent.Enabled = $null -ne $preview.Image
        foreach ($button in @($like,$dislike,$clear,$favorite)) {
            $button.Enabled = -not $busy -and $null -ne $script:plCurrent
        }
    }
    function Send-PLFeedback([string]$Rating) {
        if ($script:plManual -or $script:plFeedback -or -not $script:plCurrent) { return }
        try {
            $script:plFeedback = Start-PLWorker $DataRoot 'Feedback' ([guid]$script:plCurrent.id) $Rating
            $script:plNotice = 'Saving feedback...'
            Refresh-PLUI
        } catch { Show-PLError $_.Exception.Message }
    }
    function Update-PLCodexLabel {
        try {
            $path = Get-ParallelCodexExecutable $settings.codexPath
            $codexLabel.Text = 'Codex found'
            $codexLabel.AccessibleDescription = $path
        } catch {
            $codexLabel.Text = 'Codex not found - choose executable'
        }
    }
    $chooseCodex.Add_Click({
        $dialog = New-Object Windows.Forms.OpenFileDialog
        try {
            $dialog.Title = 'Select the installed native Codex CLI'
            $dialog.Filter = 'Codex CLI (codex.exe)|codex.exe'
            $dialog.CheckFileExists = $true
            if ($dialog.ShowDialog($form) -eq 'OK') {
                if ([IO.Path]::GetFileName($dialog.FileName) -ine 'codex.exe') { throw 'Select codex.exe, not a command shim.' }
                $settings.codexPath = $dialog.FileName
                Save-PLSettings $DataRoot $settings
                Update-PLCodexLabel
            }
        } catch { Show-PLError $_.Exception.Message }
        finally { $dialog.Dispose() }
    })
    $resetCodex.Add_Click({
        try {
            $settings.codexPath = ''
            Save-PLSettings $DataRoot $settings
            Update-PLCodexLabel
        } catch { Show-PLError $_.Exception.Message }
    })
    Update-PLCodexLabel
    $generate.Add_Click({
        try {
            Update-PLConsent
            if (-not (Test-PLConsent $settings $script:plFingerprint)) { Set-PLSettingsExpanded $true; throw 'Add reference photos and explicitly allow their use before generating.' }
            $script:plJobId = [guid]::NewGuid()
            $script:plManual = Start-PLWorker $DataRoot 'Manual' $script:plJobId ''
            $script:plCancelPending = $false
            $script:plCancelRequested = $false
            $script:plNotice = ''
            Refresh-PLUI
        } catch { Show-PLError $_.Exception.Message }
    })
    $cancel.Add_Click({
        if ($script:plManual -and -not $script:plManual.HasExited) {
            $script:plCancelPending = $true
            $script:plCancelRequested = $true
            $script:plNotice = 'Requesting cancellation...'
            Refresh-PLUI
        }
    })
    $openRefs.Add_Click({
        try {
            $dir = Join-Path $DataRoot 'references'
            Assert-PLDirectory $dir
            Invoke-Item -LiteralPath $dir
        } catch { Show-PLError $_.Exception.Message }
    })
    $openGallery.Add_Click({
        try {
            Show-PLGallery $DataRoot $form
        } catch { Show-PLError $_.Exception.Message }
    })
    $consent.Add_Click({
        try {
            Update-PLConsent
            if (Test-PLConsent $settings $script:plFingerprint) {
                Clear-PLConsent $settings
                Save-PLSettings $DataRoot $settings
            } else {
                if (-not $script:plFingerprint) { throw 'Add 1 to 5 reference photos first.' }
                $confirmedFingerprint = $script:plFingerprint
                $answer = [Windows.Forms.MessageBox]::Show($form,
                    'Allow the installed signed-in Codex CLI to send these reference photos to its generation service for personalized wallpaper? This is not offline processing. Consent covers only these file contents; changing them requires new consent.',
                    'Reference consent','YesNo','Question','Button2')
                if ($answer -eq 'Yes') {
                    if ((Get-PLFingerprint $DataRoot) -ne $confirmedFingerprint) { throw 'References changed. Review and consent again.' }
                    $settings.referenceConsent = $true
                    $settings.consentFingerprint = $confirmedFingerprint
                    Save-PLSettings $DataRoot $settings
                }
            }
            Update-PLConsent
        } catch { Show-PLError $_.Exception.Message }
    })
    $like.Add_Click({ Send-PLFeedback 'like' })
    $dislike.Add_Click({ Send-PLFeedback 'dislike' })
    $clear.Add_Click({ Send-PLFeedback 'clear' })
    $favorite.Add_Click({
        if ($script:plCurrent) {
            if ($script:plCurrent.favorite) { Send-PLFeedback 'unfavorite' } else { Send-PLFeedback 'favorite' }
        }
    })
    $saveSchedule.Add_Click({
        try {
            Update-PLConsent
            if ($auto.Checked -and -not (Test-PLConsent $settings $script:plFingerprint)) { throw 'Allow reference use before enabling automatic generation.' }
            $schedulePath = Join-Path $PSScriptRoot 'Schedule.ps1'
            $workerPath = Join-Path $PSScriptRoot 'Generate.ps1'
            if (-not [IO.File]::Exists($schedulePath)) { throw 'Schedule.ps1 is not installed yet.' }
            if ($auto.Checked -and -not [IO.File]::Exists($workerPath)) { throw 'Generate.ps1 is not installed yet.' }
            . $schedulePath
            Set-PLScheduleSettings $DataRoot $settings $auto.Checked $hours[$interval.SelectedIndex] $time.Text $workerPath {
                param($DataRoot,$Enabled,$IntervalHours,$DailyTime,$WorkerPath)
                Set-ParallelSchedule -DataRoot $DataRoot -Enabled $Enabled -IntervalHours $IntervalHours -DailyTime $DailyTime -WorkerPath $WorkerPath
            }
            $script:plNotice = 'Schedule saved.'
            Refresh-PLUI
        } catch {
            $auto.Checked = $settings.autoEnabled
            $interval.SelectedIndex = [Array]::IndexOf($hours,[int]$settings.intervalHours)
            $time.Text = $settings.dailyTime
            Show-PLError $_.Exception.Message
        }
    })
    $timer = New-Object Windows.Forms.Timer
    $timer.Interval = 900
    $timer.Add_Tick({ Refresh-PLUI })
    $form.Add_Activated({
        try { Update-PLConsent } catch { $consentLabel.Text = $_.Exception.Message }
    })
    $form.Add_FormClosing({
        param($sender,$eventArgs)
        if ($script:plCancelPending -and $script:plManual -and -not $script:plManual.HasExited) {
            try {
                if (-not (Request-PLCancel $DataRoot $script:plJobId)) {
                    $eventArgs.Cancel = $true
                    $status.Text = 'Waiting for the worker to create its cancellation directory.'
                    return
                }
            } catch {
                $eventArgs.Cancel = $true
                Show-PLError $_.Exception.Message
                return
            }
        }
        # Disposing process handles never terminates the worker.
        $timer.Stop()
    })
    Update-PLConsent
    Refresh-PLUI
    $timer.Start()
    try {
        if ($CheckUi) {
            $form.CreateControl()
            $form.PerformLayout()
            if ($version -eq 'dev' -or $form.Text -ne ('ParallelLife v' + $version) -or $null -eq $appIcon -or $form.Icon.Handle -ne $appIcon.Handle) { throw 'Application version or icon missing.' }
            Write-Output ('Application title and custom icon PASS: ' + $form.Text)
            if ($generate.Text -ne 'Generate' -or $layout.Controls.Count -ne 5) { throw 'Unexpected form structure.' }
            $timer.Stop()
            $form.Show(); [Windows.Forms.Application]::DoEvents()
            Set-PLSettingsExpanded $false
            $before = $preview.Bounds
            $toggleSettings.PerformClick()
            [Windows.Forms.Application]::DoEvents()
            if (-not $settingsForm.Visible -or -not $consentRow.Visible) { throw 'Settings did not open.' }
            if ($preview.Bounds -ne $before) { throw 'Settings resized the wallpaper preview.' }
            foreach ($row in @($actions,$feedbackRow,$consentRow,$scheduleRow,$codexRow)) {
                if ($row.AutoScroll -or $row.VerticalScroll.Visible -or $row.HorizontalScroll.Visible) { throw 'Unexpected action-row scrollbar.' }
            }
            Set-PLSettingsExpanded $false
            [Windows.Forms.Application]::DoEvents()
            if ($settingsForm.Visible) { throw 'Settings did not close.' }
            if ($preview.Bounds -ne $before) { throw 'Preview changed after closing settings.' }
            # At the smallest supported window all main actions must remain visible.
            $form.Size = $form.MinimumSize
            $form.PerformLayout()
            [Windows.Forms.Application]::DoEvents()
            foreach ($row in @($actions,$feedbackRow)) {
                foreach ($control in $row.Controls) {
                    if ($control.Visible -and ($control.Bottom -gt $row.ClientSize.Height -or $control.Right -gt $row.ClientSize.Width)) {
                        throw 'An action is clipped at the minimum window size.'
                    }
                }
            }
            if ($preview.Image) {
                if (-not $zoomCurrent.Enabled) { throw 'Preview button not enabled.' }
                if ($concept.Text -eq 'Synthetic preview') {
                    $render = [Drawing.Bitmap]::new($preview.Width,$preview.Height)
                    try {
                        $preview.DrawToBitmap($render,[Drawing.Rectangle]::new(0,0,$render.Width,$render.Height))
                        foreach ($point in @([Drawing.Point]::new(2,2),[Drawing.Point]::new(($render.Width-3),($render.Height-3)))) {
                            $pixel = $render.GetPixel($point.X,$point.Y)
                            if ($pixel.B -lt 180 -or $pixel.R -lt 60) { throw 'Preview contains letterbox bars instead of filling the viewport.' }
                        }
                    } finally { $render.Dispose() }
                }
                Show-PLImagePreview $preview.Image $form -CheckOnly
            }
            Show-PLGallery $DataRoot $form -CheckOnly
            Write-Output 'WinForms construction, settings toggles, preview and gallery PASS'
        } else { [void]$form.ShowDialog() }
    } finally {
        $timer.Dispose()
        if ($preview.Image) { $preview.Image.Dispose() }
        if ($script:plManual) { $script:plManual.Dispose() }
        if ($script:plFeedback) { $script:plFeedback.Dispose() }
        $settingsForm.Dispose()
        $form.Dispose()
    }
} catch {
    if ($CheckUi) { throw }
    [void][Windows.Forms.MessageBox]::Show($_.Exception.Message,'ParallelLife','OK','Error')
} finally {
    if ($locked) { $mutex.ReleaseMutex() }
    $mutex.Dispose()
    if ($appIcon) { $appIcon.Dispose() }
}
