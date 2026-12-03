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
        prefetchCount=0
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
        ($defaults.maxHistory -isnot [int] -and $defaults.maxHistory -isnot [long]) -or $defaults.maxHistory -lt 1 -or $defaults.maxHistory -gt 100 -or
        ($defaults.prefetchCount -isnot [int] -and $defaults.prefetchCount -isnot [long]) -or $defaults.prefetchCount -lt 0 -or $defaults.prefetchCount -gt 3) {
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
        # Center crop to the screen ratio and resample to the screen size; Codex
        # images are a little smaller than Full HD. Never enlarge more than 2x.
        $outWidth = [Math]::Max(1, [int][Math]::Floor([Math]::Min($Width, $cropWidth * 2)))
        $outHeight = [Math]::Max(1, [int][Math]::Round($outWidth / $ratio))
        $canvas = [Drawing.Bitmap]::new($outWidth, $outHeight)
        try {
            $graphics = [Drawing.Graphics]::FromImage($canvas)
            try {
                $graphics.InterpolationMode = [Drawing.Drawing2D.InterpolationMode]::HighQualityBicubic
                $graphics.PixelOffsetMode = [Drawing.Drawing2D.PixelOffsetMode]::HighQuality
                $graphics.CompositingQuality = [Drawing.Drawing2D.CompositingQuality]::HighQuality
                $graphics.SmoothingMode = [Drawing.Drawing2D.SmoothingMode]::HighQuality
                $src = [Drawing.RectangleF]::new([single](($img.Width-$cropWidth)/2), [single](($img.Height-$cropHeight)/2), [single]$cropWidth, [single]$cropHeight)
                # Mirror edge pixels during resampling so the border has no dark halo.
                $attributes = [Drawing.Imaging.ImageAttributes]::new()
                try {
                    $attributes.SetWrapMode([Drawing.Drawing2D.WrapMode]::TileFlipXY)
                    $graphics.DrawImage($img, [Drawing.Rectangle]::new(0,0,$outWidth,$outHeight),
                        $src.X, $src.Y, $src.Width, $src.Height, [Drawing.GraphicsUnit]::Pixel, $attributes)
                } finally { $attributes.Dispose() }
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
function Get-WorkerFailureMessage($Exception, [string]$Stage) {
    $message = "Worker failed during $Stage."
    if ($Stage -eq 'generation') {
        # Only known local bridge error codes become user-visible; never leak raw CLI output.
        switch ($Exception.Data['ParallelLifeCode']) {
            'CodexCapabilityUnverified' { $message = 'Use official Codex CLI 0.163.0 or newer. Could not verify its version. No photos were submitted.' }
            'CodexLoginRequired' { $message = 'Sign in to Codex with ChatGPT using codex login. No photos were submitted.' }
            'CodexTimeout' { $message = 'Codex timed out. Try again; the previous wallpaper is unchanged.' }
            'CodexFailed' { $message = 'Codex could not complete generation. Check CLI login, image quota and Windows sandbox setup.' }
            'CodexImageMissing' { $message = 'Codex did not save an image for this session. Check image availability and quota.' }
            'CodexNotFound' { $message = 'Codex CLI not found. Choose the installed native codex.exe in the app.' }
        }
    }
    $message
}
function Get-QueuedItems([string]$QueueDir) {
    # Wallpapers prepared in advance: <id>.jpg plus <id>.json metadata, oldest first.
    if (-not (Test-Path -LiteralPath $QueueDir)) { return }
    if (-not (Assert-PlainPath $QueueDir).PSIsContainer) { throw 'Invalid queue folder.' }
    $items = foreach ($meta in @(Get-ChildItem -LiteralPath $QueueDir -Force -File -Filter '*.json')) {
        try {
            [void](Assert-PlainPath $meta.FullName)
            $item = ConvertFrom-Json -InputObject ([IO.File]::ReadAllText($meta.FullName)) -ErrorAction Stop
            $id = Get-GuidText $item.id
            $image = Join-Path $QueueDir ($id + '.jpg')
            if ($meta.BaseName -ne $id -or $item.imageFile -ne ($id + '.jpg') -or -not (Test-Path -LiteralPath $image -PathType Leaf) -or
                $item.concept -isnot [string] -or [string]::IsNullOrWhiteSpace($item.concept)) { continue }
            [void](Assert-PlainPath $image)
            [void][DateTimeOffset]::Parse($item.queuedUtc)
            $item
        } catch { Write-Warning 'Skipped an invalid prepared wallpaper.' }
    }
    @($items) | Sort-Object -Property @{Expression={ [DateTimeOffset]::Parse($_.queuedUtc).UtcDateTime }}
}
function New-GeneratedWallpaper {
    # One Codex generation into $Target (cropped JPEG). Returns its record without createdUtc.
    param($Settings, $Context, [string]$JobDir, [string]$Id, [string]$Target)
    $targetOwned = $false; $jobOwned = $false
    try {
        $script:Stage = 'job preparation'
        Ensure-Directory $JobDir
        # Never adopt or delete someone else's leftover job directory.
        if (@(Get-ChildItem -LiteralPath $JobDir -Force | Where-Object { $_.Name -ne 'cancel.request' }).Count -gt 0) { throw 'Stale job directory.' }
        $jobOwned = $true
        if (Test-Cancel $JobDir) { throw [OperationCanceledException]::new() }
        $script:Stage = 'reference consent or image validation'
        $refs = @(Stage-References $JobDir $Settings)
        $script:Stage = 'generation'
        . (Join-Path $PSScriptRoot 'Codex.ps1')
        $display = Get-ParallelDisplaySize
        if ($display.Width -lt 1 -or $display.Height -lt 1) { throw 'Invalid display size.' }
        $recent = @($Context | Select-Object -First 30 | Select-Object concept,favorite,rating)
        $baseDirector = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'Director.md'))
        $priorRotation = $null
        if ($Context.Count -gt 0 -and $Context[0].PSObject.Properties['creativeRotation']) { $priorRotation = $Context[0].creativeRotation }
        $direction = Get-CreativeDirection -BaseText $baseDirector -PriorState $priorRotation -AsRecord
        $director = $direction.Text
        $clock = [Diagnostics.Stopwatch]::StartNew()
        $result = Invoke-ParallelCodex -JobDir $JobDir -DirectorText $director -References $refs -HistoryJson (ConvertTo-Json -InputObject $recent -Depth 4 -Compress) -Width $display.Width -Height $display.Height -CodexPath $Settings.codexPath -TimeoutSeconds 360 -MaxAttempts 5
        if (Test-Cancel $JobDir) { throw [OperationCanceledException]::new() }
        $generationSeconds = [math]::Round($clock.Elapsed.TotalSeconds,1)
        $script:Stage = 'generated image validation'
        if ($result -isnot [pscustomobject] -or $result.Concept -isnot [string] -or [string]::IsNullOrWhiteSpace($result.Concept) -or $result.Concept.Length -gt 600) { throw 'Invalid generation metadata.' }
        $source = Get-ManagedImagePath $result.ImagePath $JobDir
        if ($refs -contains $source) { throw 'Generation returned an input reference.' }
        $tempImage = Join-Path $JobDir ('validated-' + [guid]::NewGuid().ToString('D') + '.png')
        $size = Save-Cropped $source $tempImage $display.Width $display.Height
        if (Test-Cancel $JobDir) { throw [OperationCanceledException]::new() }
        $script:Stage = 'image storage'
        if (Test-Path -LiteralPath $Target) { throw 'Image target already exists.' }
        Save-ParallelJpeg -Source $tempImage -Target $Target -Quality 90
        $targetOwned = $true
        $record = [pscustomobject]@{id=$Id;createdUtc=$null;concept=$result.Concept;imageFile=($Id+'.jpg');favorite=$false;rating=$null;width=$size.Width;height=$size.Height}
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
        $targetOwned = $false
        $record
    } finally {
        if ($targetOwned -and [IO.File]::Exists($Target)) { try { [IO.File]::Delete($Target) } catch { Write-Warning 'Partial image retained.' } }
        if ($jobOwned) {
            # A cancel marker left by the UI survives so the caller can see it.
            $cancelled = Test-Cancel $JobDir
            try { if (Test-Path -LiteralPath $JobDir) { Remove-JobTree $JobDir } } catch { Write-Warning 'Job cleanup incomplete; retained locally.' }
            if ($cancelled) { Ensure-Directory $JobDir; [IO.File]::WriteAllText((Join-Path $JobDir 'cancel.request'), '') }
        }
    }
}
function Save-History($Records, $Settings, [string]$CurrentId, [string]$Archive, $Previous) {
    $kept = @(Get-Retention $Records $Settings.maxHistory $CurrentId)
    Write-JsonAtomic (Join-Path $DataRoot 'history.json') $kept
    Remove-OldImages $Previous $kept $Archive
    $kept
}
function Invoke-Worker {
    $mutex = $null; $locked = $false; $jobDir = $null
    $statusOwned = $false; $archiveImage = $null; $archiveOwned = $false; $applied = $false
    $script:Stage = 'initialization'; $previousWallpaper = ''; $installed = ''
    $fromQueue = $false; $queueDir = $null; $archive = $null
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
        $script:Stage = 'settings'
        $settings = Get-Settings
        if ($Mode -eq 'Scheduled' -and -not $settings.autoEnabled) { return 0 }
        $script:Stage = 'history'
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
        $script:Stage = 'prepared wallpapers'
        $queueDir = Join-Path $DataRoot 'queue'
        $queued = @(Get-QueuedItems $queueDir)
        $due = ($Mode -ne 'Scheduled') -or (Test-Due $settings $history ([DateTimeOffset]::Now))
        if (-not $due -and $queued.Count -ge $settings.prefetchCount) { return 0 }
        $statusOwned = $true
        $jobs = Join-Path $DataRoot 'jobs'; $archive = Join-Path $DataRoot 'wallpapers'
        Ensure-Directory $jobs; Ensure-Directory $archive
        $jobDir = Join-Path $jobs $JobId
        if ((Test-Path -LiteralPath (Join-Path $archive ($JobId + '.jpg'))) -or @($history | Where-Object { $_.id -eq $JobId }).Count -gt 0) { throw 'Job ID already used.' }
        Add-Type -AssemblyName System.Drawing
        . (Join-Path $PSScriptRoot 'Wallpaper.ps1')
        if ($due) {
            if ($queued.Count -gt 0) {
                # Instant change: install the oldest wallpaper prepared in advance.
                $script:Stage = 'prepared wallpaper'
                Set-Status 'running' 'Switching to the next prepared wallpaper.' $previousWallpaper
                $item = $queued[0]
                $archiveImage = Join-Path $archive $item.imageFile
                [void](Assert-PlainPath $archive)
                [IO.File]::Move((Join-Path $queueDir $item.imageFile), $archiveImage)
                $archiveOwned = $true
                $record = $item | Select-Object -Property * -ExcludeProperty queuedUtc
                $queued = @($queued | Select-Object -Skip 1)
                $fromQueue = $true
            } else {
                Set-Status 'running' 'Preparing generation.' $previousWallpaper
                $archiveImage = Join-Path $archive ($JobId + '.jpg')
                $record = New-GeneratedWallpaper -Settings $settings -Context $latest -JobDir $jobDir -Id $JobId -Target $archiveImage
                $archiveOwned = $true
                $fromQueue = $false
            }
            $script:Stage = 'wallpaper application'
            Set-ParallelWallpaper -Path $archiveImage
            $applied = $true
            $script:Stage = 'history persistence'
            $record.createdUtc = [DateTime]::UtcNow.ToString('o')
            $all = @($record) + $history
            $history = @(Save-History $all $settings $record.id $archive $all)
            $latest = @(Sort-History $history)
            if ($fromQueue) { [IO.File]::Delete((Join-Path $queueDir ($record.id + '.json'))) }
            $installed = $record.imageFile
            Set-Status 'succeeded' 'Wallpaper installed.' $installed
        }
        # Stay ahead: top up the wallpapers prepared in advance.
        $current = if ($installed) { $installed } else { $previousWallpaper }
        $prepared = 0
        while ($queued.Count -lt $settings.prefetchCount) {
            if (Test-Cancel $jobDir) { throw [OperationCanceledException]::new() }
            $lead = if ($installed) { 'Wallpaper installed. ' } else { '' }
            Set-Status 'running' ($lead + "Preparing wallpaper $($queued.Count + 1) of $($settings.prefetchCount) in advance.") $current
            Ensure-Directory $queueDir
            $id = [guid]::NewGuid().ToString('D')
            $context = @()
            for ($i = $queued.Count - 1; $i -ge 0; $i--) { $context += $queued[$i] }
            $context += $latest
            try {
                $item = New-GeneratedWallpaper -Settings $settings -Context $context -JobDir $jobDir -Id $id -Target (Join-Path $queueDir ($id + '.jpg'))
            } catch [OperationCanceledException] {
                throw
            } catch {
                # Keep what is installed; hourly scheduled runs retry the top-up.
                $reason = Get-WorkerFailureMessage $_.Exception $script:Stage
                if ($installed -or -not $due) {
                    $state = if ($installed) { 'succeeded' } else { 'idle' }
                    Set-Status $state ($lead + "Next wallpaper not ready yet; retrying within an hour. $reason") $current
                    return 0
                }
                throw
            }
            $item | Add-Member -NotePropertyName queuedUtc -NotePropertyValue ([DateTime]::UtcNow.ToString('o'))
            Write-JsonAtomic (Join-Path $queueDir ($id + '.json')) $item
            $queued += $item
            $prepared++
        }
        $ready = "$($queued.Count) ready in advance."
        if ($installed) { Set-Status 'succeeded' ("Wallpaper installed. " + $ready) $installed }
        elseif ($prepared -gt 0) { Set-Status 'idle' ("Next wallpapers prepared. " + $ready) $current }
        return 0
    } catch {
        $cancelled = (-not $applied -and $jobDir -and (Test-Cancel $jobDir)) -or ($_.Exception -is [OperationCanceledException])
        $state = 'failed'; $message = Get-WorkerFailureMessage $_.Exception $script:Stage
        if ($cancelled) { $state = 'cancelled'; $message = 'Generation cancelled.' }
        if ($applied) {
            $previousWallpaper = [IO.Path]::GetFileName($archiveImage)
            if ($cancelled) { $state = 'succeeded'; $message = 'Wallpaper installed. Preparing in advance was cancelled.' }
            elseif ($script:Stage -eq 'history persistence') { $message = 'Wallpaper installed, but local state persistence failed.' }
        }
        if ($statusOwned -and -not $previousWallpaper) {
            try {
                $prior = Read-Json (Join-Path $DataRoot 'status.json')
                if ($prior.wallpaperFile -match '^[0-9a-fA-F-]{36}\.(jpg|png)$') { $previousWallpaper = $prior.wallpaperFile }
            } catch { }
        }
        if ($statusOwned) { try { Set-Status $state $message $previousWallpaper } catch { Write-Warning 'Status could not be written.' } }
        [Console]::Error.WriteLine($message)
        if ($applied) { return 0 }
        if ($cancelled) { return 2 }
        return 1
    } finally {
        try {
            if (-not $applied -and $archiveOwned -and $archiveImage -and [IO.File]::Exists($archiveImage) -and -not $fromQueue) {
                $safe = Get-ManagedImagePath $archiveImage $archive
                [IO.File]::Delete($safe)
            }
            if (-not $applied -and $fromQueue -and $archiveImage -and [IO.File]::Exists($archiveImage)) {
                # Put an uninstalled prepared wallpaper back in the queue.
                [IO.File]::Move($archiveImage, (Join-Path $queueDir ([IO.Path]::GetFileName($archiveImage))))
            }
            # Only a directory holding nothing but our cancel marker is ours to remove.
            if ($jobDir -and (Test-Path -LiteralPath $jobDir) -and
                @(Get-ChildItem -LiteralPath $jobDir -Force | Where-Object { $_.Name -ne 'cancel.request' }).Count -eq 0) { Remove-JobTree $jobDir }
        } catch { Write-Warning 'Job cleanup incomplete; retained locally.' }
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
