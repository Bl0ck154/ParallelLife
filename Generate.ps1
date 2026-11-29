[CmdletBinding()]
param(
    [ValidateSet('Manual','Scheduled','Feedback')][string]$Mode = 'Manual',
    [string]$DataRoot = (Join-Path $env:LOCALAPPDATA 'ParallelLife'),
    [string]$JobId,
    [string]$FeedbackId,
    [ValidateSet('like','dislike','clear','favorite','unfavorite')][string]$Rating
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'

# Four independent groups of optional nudges, with local anti-starvation memory.
function Get-CreativeDirection {
    param(
        [Parameter(Mandatory)][string]$BaseText,
        [datetime]$LocalDate = [datetime]::Now,
        [ValidateRange(0,99)][int]$CreativeRoll = (Get-Random -Minimum 0 -Maximum 100),
        [ValidateRange(0,99)][int]$PresenceRoll = (Get-Random -Minimum 0 -Maximum 100),
        [ValidateRange(0,99)][int]$SeasonRoll = (Get-Random -Minimum 0 -Maximum 100),
        [ValidateRange(0,99)][int]$DetailRoll = (Get-Random -Minimum 0 -Maximum 100),
        $PriorState = $null,
        [switch]$AsRecord
    )
    $priorMisses = $null
    if ($null -ne $PriorState -and $PriorState.PSObject.Properties['misses']) { $priorMisses = $PriorState.misses }
    $nextMisses = [ordered]@{}
    function Get-Misses([string]$Key) {
        $value = $null
        if ($priorMisses -is [Collections.IDictionary]) {
            if ($priorMisses.Contains($Key)) { $value = $priorMisses[$Key] }
        } elseif ($null -ne $priorMisses -and $priorMisses.PSObject.Properties[$Key]) {
            $value = $priorMisses.PSObject.Properties[$Key].Value
        }
        if (($value -is [int] -or $value -is [long]) -and $value -ge 0 -and $value -le 1000) { return [int]$value }
        return 0
    }
    function Select-Nudge([string]$Group,[Collections.IDictionary]$Weights,[int]$Roll) {
        $tickets = [ordered]@{}
        $ages = @{}
        $total = 0
        $due = $null; $dueAge = -1
        foreach ($name in $Weights.Keys) {
            $key = "$Group.$name"
            $age = Get-Misses $key
            $ages[$name] = $age
            $weight = [int]$Weights[$name]
            $tickets[$name] = $weight + 2 * $age
            $total += $tickets[$name]
            # After roughly twice its nominal waiting interval, a choice is due.
            # Oldest overdue choice wins conflicts; the winner resets its age.
            if ($age -ge [math]::Ceiling(200.0 / $weight) -and $age -gt $dueAge) {
                $due = $name; $dueAge = $age
            }
        }
        $choice = $due
        if ($null -eq $choice) {
            $target = $Roll * $total / 100.0
            $cumulative = 0
            foreach ($name in $Weights.Keys) {
                $cumulative += $tickets[$name]
                if ($target -lt $cumulative) { $choice = $name; break }
            }
        }
        foreach ($name in $Weights.Keys) {
            $nextMisses["$Group.$name"] = if ($name -eq $choice) { 0 } else { [math]::Min(1000, $ages[$name] + 1) }
        }
        return $choice
    }
    # Smooth festive relevance, not a calendar gate or a claim about local weather.
    $distance = 366
    foreach ($year in @(($LocalDate.Year - 1), $LocalDate.Year, ($LocalDate.Year + 1))) {
        if ($year -lt 1 -or $year -gt 9999) { continue }
        foreach ($holiday in @([datetime]::new($year,12,25), [datetime]::new($year,1,1))) {
            $distance = [math]::Min($distance, [math]::Abs(($LocalDate.Date - $holiday).Days))
        }
    }
    $seasonWeight = 15 + [int][math]::Round(30 * [math]::Max(0, 1 - $distance / 35.0))
    $creativeMode = Select-Nudge 'creative' ([ordered]@{unhinged=10;sexuality=8;location=7;occasion=7;novelty=8;free=60}) $CreativeRoll
    $presenceMode = Select-Nudge 'presence' ([ordered]@{discoverable=20;'shared-focus'=10;free=70}) $PresenceRoll
    $seasonMode = Select-Nudge 'season' ([ordered]@{seasonal=$seasonWeight;free=(100-$seasonWeight)}) $SeasonRoll
    $detailMode = Select-Nudge 'detail' ([ordered]@{rich=25;free=75}) $DetailRoll
    $dateText = $LocalDate.ToString('yyyy-MM-dd (dddd)', [Globalization.CultureInfo]::InvariantCulture)
    $parts = @($BaseText.TrimEnd(), "Local calendar date: $dateText. This is optional creative context, not a required theme. Do not invent a holiday.")
    if ($creativeMode -eq 'unhinged') {
        $parts += 'Creative nudge: be delightfully unhinged. Push an unexpectedly playful or beautifully absurd idea without disturbing imagery.'
    } elseif ($creativeMode -eq 'sexuality') {
        $parts += 'Creative nudge: sexuality and non-explicit adult sexual themes are open creative territory if they inspire an original idea. This may concern other fictional adult characters or the atmosphere and subject of the scene, without involving the reference person. Choose another direction freely if it works better.'
    } elseif ($creativeMode -eq 'location') {
        $parts += 'Creative nudge: let a strongly imagined sense of place shape the composition, drawing on any city, country, culture or invented world. A caption is never required.'
    } elseif ($creativeMode -eq 'occasion') {
        $parts += 'Creative nudge: consider whether a genuinely known occasion around the local date offers an interesting premise. If not, invent freely.'
    } elseif ($creativeMode -eq 'novelty') {
        $parts += 'Creative nudge: depart sharply from the recent visual language and storytelling approach. Invent a new aesthetic rather than choosing from a list.'
    }
    if ($presenceMode -eq 'discoverable') {
        $parts += 'Composition nudge: integrate the reference person as a subtle, discoverable part of a wider scene. Preserve their identity, but let the world share the attention.'
    } elseif ($presenceMode -eq 'shared-focus') {
        $parts += 'Composition nudge: give the scene or other characters meaningful visual weight alongside the reference person.'
    }
    if ($seasonMode -eq 'seasonal') {
        $parts += 'Seasonal nudge: explore a genuinely relevant seasonal or cultural atmosphere, celebration or approaching occasion suggested by the calendar date. Combine it with other directions when useful. Choose a different premise freely if nothing fits. Do not assume actual local weather.'
    }
    if ($detailMode -eq 'rich') {
        $parts += 'Detail nudge: create an exceptionally rich, intricate image that rewards repeated viewing. Invent many meaningful small details and coherent textures, secondary stories and discoveries across the composition, including beyond the main subject. Favor visual craftsmanship over random clutter; preserve a coherent composition and readable wallpaper.'
    }
    $assembled = $parts -join ([Environment]::NewLine + [Environment]::NewLine)
    if ($AsRecord) {
        return [pscustomobject]@{
            Text=$assembled; CreativeMode=$creativeMode; PresenceMode=$presenceMode
            Rotation=[pscustomobject]@{
                selected=[pscustomobject]@{creative=$creativeMode;presence=$presenceMode;season=$seasonMode;detail=$detailMode}
                misses=[pscustomobject]$nextMisses
            }
        }
    }
    $assembled
}

function Assert-PlainPath([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction Stop
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
        throw 'Reparse points are not supported in managed data.'
    }
    $item
}
function Ensure-Directory([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path)) {
        [void][IO.Directory]::CreateDirectory($Path)
    }
    if (-not (Assert-PlainPath $Path).PSIsContainer) { throw 'Expected a directory.' }
}
function Read-Json([string]$Path) {
    if ((Assert-PlainPath $Path).PSIsContainer) { throw 'Expected a JSON file.' }
    $raw = [IO.File]::ReadAllText($Path)
    if (-not $raw.TrimStart().StartsWith('{')) { throw 'Expected a JSON object.' }
    ConvertFrom-Json -InputObject $raw -ErrorAction Stop
}
function Write-JsonAtomic([string]$Path, $Value) {
    $tmp = Join-Path ([IO.Path]::GetDirectoryName($Path)) ('.' + [guid]::NewGuid().ToString('D') + '.tmp')
    try {
        $json = ConvertTo-Json -InputObject $Value -Depth 10
        [IO.File]::WriteAllText($tmp, $json, (New-Object Text.UTF8Encoding($false)))
        if (Test-Path -LiteralPath $Path) {
            if ((Assert-PlainPath $Path).PSIsContainer) { throw 'Expected a JSON file.' }
            [IO.File]::Replace($tmp, $Path, [NullString]::Value)
        } else {
            [IO.File]::Move($tmp, $Path)
        }
    } finally {
        if ([IO.File]::Exists($tmp)) { [IO.File]::Delete($tmp) }
    }
}
function Get-GuidText([string]$Value) {
    $guid = [guid]::Empty
    if (-not [guid]::TryParseExact($Value, 'D', [ref]$guid)) { throw 'Invalid job or feedback ID.' }
    $guid.ToString('D')
}
function Get-Settings {
    $defaults = @{
        schemaVersion=1; codexPath=''; referenceConsent=$false; consentFingerprint='';
        autoEnabled=$false; intervalHours=24; dailyTime='09:00'; maxHistory=100; creativeFreedom=$true
    }
    $path = Join-Path $DataRoot 'settings.json'
    if (Test-Path -LiteralPath $path) {
        $raw = Read-Json $path
        if ($raw -isnot [pscustomobject]) { throw 'Invalid settings object.' }
        foreach ($key in @($defaults.Keys)) {
            if ($null -ne $raw.PSObject.Properties[$key]) { $defaults[$key] = $raw.$key }
        }
    }
    if ($defaults.schemaVersion -ne 1 -or
        $defaults.referenceConsent -isnot [bool] -or $defaults.autoEnabled -isnot [bool] -or
        $defaults.codexPath -isnot [string] -or $defaults.consentFingerprint -isnot [string] -or
        ($defaults.intervalHours -isnot [int] -and $defaults.intervalHours -isnot [long]) -or $defaults.intervalHours -notin @(6,12,24,168) -or
        $defaults.dailyTime -isnot [string] -or $defaults.dailyTime -notmatch '^(?:[01]\d|2[0-3]):[0-5]\d$' -or
        ($defaults.maxHistory -isnot [int] -and $defaults.maxHistory -isnot [long]) -or $defaults.maxHistory -lt 1 -or $defaults.maxHistory -gt 100) {
        throw 'Invalid settings values.'
    }
    $defaults
}
function Get-History {
    $path = Join-Path $DataRoot 'history.json'
    if (-not (Test-Path -LiteralPath $path)) { return }
    $raw = [IO.File]::ReadAllText((Assert-PlainPath $path).FullName)
    if (-not $raw.TrimStart().StartsWith('[')) { throw 'Invalid history array.' }
    $parsed = ConvertFrom-Json -InputObject $raw
    $records = @($parsed | Where-Object { $null -ne $_ })
    $ids = @{}
    foreach ($r in $records) {
        $id = Get-GuidText $r.id
        if ($ids.ContainsKey($id) -or $r.imageFile -notmatch ('^' + [regex]::Escape($id) + '\.(jpg|png)$') -or
            $r.concept -isnot [string] -or [string]::IsNullOrWhiteSpace($r.concept) -or $r.concept.Length -gt 600 -or
            $r.favorite -isnot [bool] -or ($null -ne $r.rating -and $r.rating -notin @('like','dislike')) -or
            $r.width -lt 1 -or $r.height -lt 1) { throw 'Invalid history record.' }
        [void][DateTimeOffset]::Parse($r.createdUtc, [Globalization.CultureInfo]::InvariantCulture)
        $ids[$id] = $true
        $r
    }
}
function Sort-History($Records) {
    $Records | Sort-Object -Property @{Expression={ [DateTimeOffset]::Parse($_.createdUtc).UtcDateTime }; Descending=$true}
}
function Test-Due($Settings, $History, [DateTimeOffset]$Now) {
    if (-not $Settings.autoEnabled) { return $false }
    $last = @(Sort-History $History)
    if ($Settings.intervalHours -eq 24) {
        $local = $Now.LocalDateTime
        $slot = $local.Date.Add([TimeSpan]::Parse($Settings.dailyTime))
        if ($local -lt $slot) {
            if ($last.Count -eq 0) { return $false }
            $slot = $slot.AddDays(-1)
        }
        if ($last.Count -eq 0) { return $true }
        return ([DateTimeOffset]::Parse($last[0].createdUtc).LocalDateTime -lt $slot)
    }
    if ($last.Count -eq 0) { return $true }
    return (($Now - [DateTimeOffset]::Parse($last[0].createdUtc)).TotalHours -ge $Settings.intervalHours)
}
function Set-Status([string]$State, [string]$Message, [string]$WallpaperFile = '') {
    Write-JsonAtomic (Join-Path $DataRoot 'status.json') @{
        jobId=$JobId; state=$State; message=$Message; updatedUtc=[DateTime]::UtcNow.ToString('o'); wallpaperFile=$WallpaperFile
    }
}
function Get-Fingerprint([string[]]$Paths) {
    $hashes = @($Paths | ForEach-Object { (Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash.ToUpperInvariant() })
    [array]::Sort($hashes, [StringComparer]::Ordinal)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes(($hashes -join "`n"))))).Replace('-','')
    } finally { $sha.Dispose() }
}
function Get-ManagedImagePath([string]$Path, [string]$Parent) {
    if (-not [IO.Path]::IsPathRooted($Path)) { throw 'Image path must be absolute.' }
    $full = [IO.Path]::GetFullPath($Path)
    $prefix = [IO.Path]::GetFullPath($Parent).TrimEnd([char[]]'\/') + [IO.Path]::DirectorySeparatorChar
    if (-not $full.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)) { throw 'Image is outside the job directory.' }
    # Check every component, not only the final file; do not follow junctions.
    $cursor = $Parent
    [void](Assert-PlainPath $cursor)
    foreach ($part in $full.Substring($prefix.Length).Split([IO.Path]::DirectorySeparatorChar)) {
        if ($part.Contains(':')) { throw 'Alternate data streams are not supported.' }
        $cursor = Join-Path $cursor $part
        [void](Assert-PlainPath $cursor)
    }
    if ((Get-Item -LiteralPath $full -Force).PSIsContainer) { throw 'Expected an image file.' }
    $full
}
function Open-Raster([string]$Path) {
    if ([IO.Path]::GetExtension($Path) -notin @('.png','.jpg','.jpeg')) { throw 'Unsupported image extension.' }
    $image = [Drawing.Image]::FromFile($Path, $true)
    try {
        if ($image.RawFormat.Guid -notin @([Drawing.Imaging.ImageFormat]::Png.Guid,[Drawing.Imaging.ImageFormat]::Jpeg.Guid) -or
            $image.Width -lt 1 -or $image.Height -lt 1) { throw 'Invalid PNG/JPEG.' }
        # Force decoding rather than trusting headers alone.
        $decoded = [Drawing.Bitmap]::new($image)
        $decoded
    } finally { $image.Dispose() }
}
function Stage-References([string]$JobDir, $Settings) {
    if (-not $Settings.referenceConsent -or $Settings.consentFingerprint -notmatch '^[0-9a-fA-F]{64}$') {
        throw 'Reference consent is missing.'
    }
    $refDir = Join-Path $DataRoot 'references'
    if (-not (Test-Path -LiteralPath $refDir)) { throw 'Reference folder is missing.' }
    if (-not (Assert-PlainPath $refDir).PSIsContainer) { throw 'Invalid reference folder.' }
    $files = @(Get-ChildItem -LiteralPath $refDir -Force -File | Where-Object { $_.Extension -in @('.png','.jpg','.jpeg') })
    if ($files.Count -lt 1 -or $files.Count -gt 5) { throw 'Expected 1-5 reference images.' }
    $stage = Join-Path $JobDir 'references'
    Ensure-Directory $stage
    $paths = @()
    foreach ($file in $files) {
        [void](Assert-PlainPath $file.FullName)
        $dest = Join-Path $stage ([guid]::NewGuid().ToString('D') + $file.Extension.ToLowerInvariant())
        [IO.File]::Copy($file.FullName, $dest, $false)
        $bitmap = Open-Raster $dest
        $bitmap.Dispose()
        $paths += $dest
    }
    if ((Get-Fingerprint $paths) -ne $Settings.consentFingerprint) { throw 'Reference consent no longer matches the files.' }
    $paths
}
function Save-Cropped([string]$Source, [string]$Target, [int]$Width, [int]$Height) {
    $img = Open-Raster $Source
    try {
        $ratio = [double]$Width / $Height
        $cropWidth = [Math]::Min([double]$img.Width, $img.Height * $ratio)
        $cropHeight = $cropWidth / $ratio
        # Do not upscale; preserve available pixels, center crop to target ratio.
        $outWidth = [Math]::Max(1, [int][Math]::Floor([Math]::Min($Width, $cropWidth)))
        $outHeight = [Math]::Max(1, [int][Math]::Round($outWidth / $ratio))
        $canvas = [Drawing.Bitmap]::new($outWidth, $outHeight)
        try {
            $graphics = [Drawing.Graphics]::FromImage($canvas)
            try {
                $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                $src = [Drawing.RectangleF]::new([single](($img.Width-$cropWidth)/2), [single](($img.Height-$cropHeight)/2), [single]$cropWidth, [single]$cropHeight)
                $dst = [Drawing.RectangleF]::new(0,0,$outWidth,$outHeight)
                $graphics.DrawImage($img, $dst, $src, [Drawing.GraphicsUnit]::Pixel)
            } finally { $graphics.Dispose() }
            $canvas.Save($Target, [Drawing.Imaging.ImageFormat]::Png)
        } finally { $canvas.Dispose() }
        [pscustomobject]@{Width=$outWidth; Height=$outHeight}
    } finally { $img.Dispose() }
}
function Save-ParallelJpeg {
    param([string]$Source,[string]$Target,[int]$Quality=90)
    $image = [Drawing.Image]::FromFile($Source)
    try {
        $codec = [Drawing.Imaging.ImageCodecInfo]::GetImageEncoders() | Where-Object { $_.MimeType -eq 'image/jpeg' } | Select-Object -First 1
        $parameters = [Drawing.Imaging.EncoderParameters]::new(1)
        $parameters.Param[0] = [Drawing.Imaging.EncoderParameter]::new([Drawing.Imaging.Encoder]::Quality,[long]$Quality)
        $image.Save($Target,$codec,$parameters)
        $parameters.Dispose()
    } finally { $image.Dispose() }
}
function Get-Retention($Records, [int]$Limit, [string]$CurrentId) {
    $ordered = @(Sort-History $Records)
    for ($i=0; $i -lt $ordered.Count; $i++) {
        if ($i -lt $Limit -or $ordered[$i].favorite -or $ordered[$i].id -eq $CurrentId) { $ordered[$i] }
    }
}
function Remove-OldImages($Previous, $Kept, [string]$Archive) {
    $keep = @{}
    foreach ($r in $Kept) { $keep[$r.id] = $true }
    foreach ($r in $Previous) {
        if (-not $keep.ContainsKey($r.id)) {
            try {
                $path = Join-Path $Archive $r.imageFile
                if (Test-Path -LiteralPath $path) {
                    $safe = Get-ManagedImagePath $path $Archive
                    [IO.File]::Delete($safe)
                }
            } catch { Write-Warning 'An old archive image could not be removed.' }
        }
    }
}
function Test-Cancel([string]$JobDir) {
    Test-Path -LiteralPath (Join-Path $JobDir 'cancel.request')
}
function Invoke-Worker {
    $mutex = $null; $locked = $false; $jobDir = $null; $ownedJob = $false
    $statusOwned = $false; $archiveImage = $null; $archiveOwned = $false; $applied = $false
    $stage = 'initialization'; $previousWallpaper = ''
    try {
        if (-not [IO.Path]::IsPathRooted($DataRoot)) { throw 'DataRoot must be absolute.' }
        $script:DataRoot = [IO.Path]::GetFullPath($DataRoot)
        if ($Mode -ne 'Feedback') {
            if ([string]::IsNullOrEmpty($JobId)) { $script:JobId = [guid]::NewGuid().ToString('D') }
            else { $script:JobId = Get-GuidText $JobId }
        }
        $sid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        $mutex = [Threading.Mutex]::new($false, ('Global\ParallelLife-' + $sid))
        try { $locked = $mutex.WaitOne(0) } catch [Threading.AbandonedMutexException] { $locked = $true }
        if (-not $locked) {
            if ($Mode -eq 'Scheduled') { return 0 }
            [Console]::Error.WriteLine('ParallelLife worker is busy.')
            return 1
        }
        Ensure-Directory $DataRoot
        if ($Mode -ne 'Feedback') { $statusOwned = $true }
        $stage = 'settings'
        $settings = Get-Settings
        if ($Mode -eq 'Scheduled' -and -not $settings.autoEnabled) { return 0 }
        $stage = 'history'
        $history = @(Get-History)
        $latest = @(Sort-History $history)
        if ($latest.Count -gt 0) { $previousWallpaper = $latest[0].imageFile }
        if ($Mode -eq 'Feedback') {
            $id = Get-GuidText $FeedbackId
            if (-not $Rating) { throw 'Feedback rating is required.' }
            $record = @($history | Where-Object { $_.id -eq $id })
            if ($record.Count -ne 1) { throw 'Feedback record not found.' }
            switch ($Rating) {
                'favorite'   { $record[0].favorite = $true }
                'unfavorite' { $record[0].favorite = $false }
                'clear'      { $record[0].rating = $null }
                default      { $record[0].rating = $Rating }
            }
            $kept = @(Get-Retention $history $settings.maxHistory $latest[0].id)
            Write-JsonAtomic (Join-Path $DataRoot 'history.json') $kept
            $archive = Join-Path $DataRoot 'wallpapers'
            if (Test-Path -LiteralPath $archive) { Remove-OldImages $history $kept $archive }
            return 0
        }
        if ($Mode -eq 'Scheduled' -and -not (Test-Due $settings $history ([DateTimeOffset]::Now))) { return 0 }
        $statusOwned = $true
        Set-Status 'running' 'Preparing generation.' $previousWallpaper
        $stage = 'job preparation'
        $jobs = Join-Path $DataRoot 'jobs'; $archive = Join-Path $DataRoot 'wallpapers'
        Ensure-Directory $jobs; Ensure-Directory $archive
        $jobDir = Join-Path $jobs $JobId
        $archiveImage = Join-Path $archive ($JobId + '.jpg')
        if ((Test-Path -LiteralPath $archiveImage) -or @($history | Where-Object { $_.id -eq $JobId }).Count -gt 0) { throw 'Job ID already used.' }
        Ensure-Directory $jobDir
        if (@(Get-ChildItem -LiteralPath $jobDir -Force | Where-Object { $_.Name -ne 'cancel.request' }).Count -gt 0) { throw 'Stale job directory.' }
        $ownedJob = $true
        if (Test-Cancel $jobDir) { throw [OperationCanceledException]::new() }
        $stage = 'reference consent or image validation'
        Add-Type -AssemblyName System.Drawing
        $refs = @(Stage-References $jobDir $settings)
        $stage = 'generation'
        . (Join-Path $PSScriptRoot 'Codex.ps1')
        . (Join-Path $PSScriptRoot 'Wallpaper.ps1')
        $display = Get-ParallelDisplaySize
        if ($display.Width -lt 1 -or $display.Height -lt 1) { throw 'Invalid display size.' }
        $recent = @($latest | Select-Object -First 30 | Select-Object concept,favorite,rating)
        $baseDirector = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'Director.md'))
        $priorRotation = $null
        if ($latest.Count -gt 0 -and $latest[0].PSObject.Properties['creativeRotation']) { $priorRotation = $latest[0].creativeRotation }
        $direction = Get-CreativeDirection -BaseText $baseDirector -PriorState $priorRotation -AsRecord
        $director = $direction.Text
        $clock = [Diagnostics.Stopwatch]::StartNew()
        if (Test-Cancel $jobDir) { throw [OperationCanceledException]::new() }
        $result = Invoke-ParallelCodex -JobDir $jobDir -DirectorText $director -References $refs -HistoryJson (ConvertTo-Json -InputObject $recent -Depth 4 -Compress) -Width $display.Width -Height $display.Height -CodexPath $settings.codexPath -TimeoutSeconds 600
        if (Test-Cancel $jobDir) { throw [OperationCanceledException]::new() }
        $generationSeconds = [math]::Round($clock.Elapsed.TotalSeconds,1)
        $stage = 'generated image validation'
        if ($result -isnot [pscustomobject] -or $result.Concept -isnot [string] -or [string]::IsNullOrWhiteSpace($result.Concept) -or $result.Concept.Length -gt 600) { throw 'Invalid generation metadata.' }
        $source = Get-ManagedImagePath $result.ImagePath $jobDir
        if ($refs -contains $source) { throw 'Generation returned an input reference.' }
        $tempImage = Join-Path $jobDir ('validated-' + [guid]::NewGuid().ToString('D') + '.png')
        $size = Save-Cropped $source $tempImage $display.Width $display.Height
        if (Test-Cancel $jobDir) { throw [OperationCanceledException]::new() }
        $stage = 'wallpaper application'
        [void](Assert-PlainPath $archive)
        Save-ParallelJpeg -Source $tempImage -Target $archiveImage -Quality 90
        [IO.File]::Delete($tempImage)
        $archiveOwned = $true
        if (Test-Cancel $jobDir) { throw [OperationCanceledException]::new() }
        Set-ParallelWallpaper -Path $archiveImage
        $applied = $true
        $stage = 'history persistence'
        $record = [pscustomobject]@{id=$JobId;createdUtc=[DateTime]::UtcNow.ToString('o');concept=$result.Concept;imageFile=($JobId+'.jpg');favorite=$false;rating=$null;width=$size.Width;height=$size.Height}
        # Optional local metadata belongs to this image and follows its retention.
        # No reference paths, raw CLI output or prior history are persisted here.
        $reported = $null
        if ($result.PSObject.Properties['ImagePrompt'] -and $result.ImagePrompt -is [string] -and
            -not [string]::IsNullOrWhiteSpace($result.ImagePrompt) -and $result.ImagePrompt.Length -le 4000) {
            $reported = $result.ImagePrompt
        }
        $sha = [Security.Cryptography.SHA256]::Create()
        try { $directorVersion = [BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($baseDirector))).Replace('-','').ToLowerInvariant() }
        finally { $sha.Dispose() }
        $record | Add-Member -NotePropertyName generation -NotePropertyValue ([pscustomobject]@{
            creativeMode=$direction.CreativeMode;presenceMode=$direction.PresenceMode
            directorPrompt=$director;directorVersion=$directorVersion
            reportedImagePrompt=$reported;generationSeconds=$generationSeconds
            referenceCount=$refs.Count;displayWidth=$display.Width;displayHeight=$display.Height
        })
        $record | Add-Member -NotePropertyName creativeRotation -NotePropertyValue $direction.Rotation
        $all = @($record) + $history
        $kept = @(Get-Retention $all $settings.maxHistory $JobId)
        Write-JsonAtomic (Join-Path $DataRoot 'history.json') $kept
        Remove-OldImages $all $kept $archive
        Set-Status 'succeeded' 'Wallpaper installed.' $record.imageFile
        return 0
    } catch {
        $cancelled = (-not $applied -and $ownedJob -and (Test-Cancel $jobDir))
        $state = 'failed'; $message = "Worker failed during $stage."
        if ($stage -eq 'generation') {
            # Only known local bridge error codes become user-visible; never leak raw CLI output.
            switch ($_.Exception.Data['ParallelLifeCode']) {
                'CodexCapabilityUnverified' { $message = 'Use official Codex CLI 0.163.0 or newer. Could not verify its version. No photos were submitted.' }
                'CodexLoginRequired' { $message = 'The selected Codex login is not a ChatGPT session. API-key fallback is disabled. No photos were submitted.' }
                'CodexLoginMissing' { $message = 'No existing ChatGPT login found. Check Codex selection and CODEX_HOME, or sign in with the official Codex login command. No photos were submitted.' }
                'CodexAuthProbeFailed' { $message = 'Codex could not verify its existing login. Check Codex selection and CODEX_HOME. No photos were submitted.' }
                'CodexTimeout' { $message = 'Codex timed out. Try again; the previous wallpaper is unchanged.' }
                'CodexFailed' { $message = 'Codex could not complete generation. Check CLI login, image quota and Windows sandbox setup.' }
                'CodexImageMissing' { $message = 'Codex did not save an image for this session. Check image availability and quota.' }
                'CodexNotFound' { $message = 'Codex CLI not found. Choose the installed native codex.exe in the app.' }
            }
        }
        if ($cancelled) { $state = 'cancelled'; $message = 'Generation cancelled.' }
        if ($applied) { $previousWallpaper = [IO.Path]::GetFileName($archiveImage); $message = 'Wallpaper installed, but local state persistence failed.' }
        if ($statusOwned -and -not $previousWallpaper) {
            try {
                $prior = Read-Json (Join-Path $DataRoot 'status.json')
                if ($prior.wallpaperFile -match '^[0-9a-fA-F-]{36}\.(jpg|png)$') { $previousWallpaper = $prior.wallpaperFile }
            } catch { }
        }
        if ($statusOwned) { try { Set-Status $state $message $previousWallpaper } catch { Write-Warning 'Status could not be written.' } }
        [Console]::Error.WriteLine($message)
        if ($cancelled) { return 2 }
        return 1
    } finally {
        if ($ownedJob) {
            # Never recursively traverse a generated junction. Delete only plain subtrees.
            try {
                if (-not $applied -and $archiveOwned -and [IO.File]::Exists($archiveImage)) {
                    $safe = Get-ManagedImagePath $archiveImage $archive
                    [IO.File]::Delete($safe)
                }
                Remove-JobTree $jobDir
            } catch { Write-Warning 'Job cleanup incomplete; retained locally.' }
        }
        if ($locked) { $mutex.ReleaseMutex() }
        if ($null -ne $mutex) { $mutex.Dispose() }
    }
}
function Remove-JobTree([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unsafe job cleanup path.' }
    foreach ($child in Get-ChildItem -LiteralPath $Path -Force) {
        if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Unsafe job cleanup entry.' }
        if ($child.PSIsContainer) { Remove-JobTree $child.FullName }
        else { [IO.File]::Delete($child.FullName) }
    }
    [IO.Directory]::Delete($Path)
}
exit (Invoke-Worker)
