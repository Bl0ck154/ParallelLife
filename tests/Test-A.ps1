# Offline tests. Run with Windows PowerShell 5.1; no live CLI/model/network.
$ErrorActionPreference = 'Stop'
. (Join-Path (Split-Path -Parent $PSScriptRoot) 'Codex.ps1')

$windows = [Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT
if (-not $windows) {
    # Portable fake-runner checks only; Windows path syntax and process-tree
    # handling require Windows PowerShell. Do not change the production function.
    function Get-ParallelCodexLocalPath {
        param([string]$Path)
        if (-not [IO.Path]::IsPathRooted($Path)) { throw 'Expected an absolute local path.' }
        [IO.Path]::GetFullPath($Path)
    }
}

function Assert-A {
    param([bool]$Condition, [string]$Message)
    if (-not $Condition) { throw "FAIL: $Message" }
}
function Assert-AThrows {
    param([scriptblock]$Action, [string]$Expected)
    $caught = $null
    try { & $Action | Out-Null } catch { $caught = $_ }
    if ($null -eq $caught -or $caught.Exception.Message -notmatch $Expected) {
        throw "FAIL: expected $Expected; got $caught"
    }
}

$base = Join-Path ([IO.Path]::GetTempPath()) ('ParallelLife A ' + [char]0x0416 + ' ' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $base
function New-AJob {
    $dir = Join-Path $base ([guid]::NewGuid().ToString('N'))
    $null = New-Item -ItemType Directory -Path $dir
    $refs = @()
    foreach ($n in 1,2) {
        $path = Join-Path $dir ("reference $n " + [char]0x0416 + '.png')
        # The worker validates references; use only synthetic bytes in bridge tests.
        [IO.File]::WriteAllBytes($path, [byte[]](1,2,3))
        $refs += $path
    }
    @{
        JobDir = $dir; DirectorText = "Unmodified director " + [char]0x0416
        References = $refs; HistoryJson = '[{"concept":"old","rating":"like"}]'
        Width = 1920; Height = 1080; TimeoutSeconds = 7; CodexPath = ''
    }
}
try {
    Assert-A ((ConvertTo-ParallelCodexArgument '') -ceq '""') 'empty argument quoting'
    Assert-A ((ConvertTo-ParallelCodexArgument 'a b\') -ceq '"a b\\"') 'trailing backslash quoting'
    Assert-A ((ConvertTo-ParallelCodexArgument 'a"b') -ceq '"a\"b"') 'embedded quote quoting'
    $p = New-AJob
    $p.CodexPath = Join-Path $base 'missing\codex.exe'
    Assert-AThrows { Invoke-ParallelCodex @p } 'official native codex.exe'
    $npmRoot = Join-Path $base 'npm'
    $arch = if ($env:PROCESSOR_ARCHITEW6432) { $env:PROCESSOR_ARCHITEW6432 } else { $env:PROCESSOR_ARCHITECTURE }
    $target = if ($arch -eq 'ARM64') { 'aarch64-pc-windows-msvc' } else { 'x86_64-pc-windows-msvc' }
    $package = if ($arch -eq 'ARM64') { 'codex-win32-arm64' } else { 'codex-win32-x64' }
    $bin = Join-Path $npmRoot "node_modules\@openai\$package\vendor\$target\bin"
    [void][IO.Directory]::CreateDirectory($bin)
    $npmExe = Join-Path $bin 'codex.exe'
    [IO.File]::WriteAllBytes($npmExe,[byte[]](0))
    Assert-A ((Find-ParallelCodexInDirectory $npmRoot) -eq $npmExe) 'official npm layout discovered without PATH'
    $fakeExe = Join-Path $base 'codex.exe'
    [IO.File]::WriteAllBytes($fakeExe, [byte[]](0))
    $p.CodexPath = $fakeExe
    Assert-AThrows { Invoke-ParallelCodex @p } 'verify its version'
    Assert-A (-not (Test-Path (Join-Path $p.JobDir 'codex-schema.json'))) 'gate blocks before writes or process launch'

    # Replace the gate and subprocess only within this offline test scope.
    $originalProcess = (Get-Command Invoke-ParallelCodexProcess).ScriptBlock
    function Invoke-ParallelCodexProbe {
        param($Executable,$Arguments,$JobDir)
        if ($Arguments -contains '--version') { return 'codex-cli 0.163.0' }
        'Logged in using ChatGPT'
    }
    function Get-ParallelCodexHome { $base }
    Assert-A ((Get-ParallelCodexThreadId '{"type":"thread.started","thread_id":"12345678-1234-1234-1234-123456789abc"}') -eq '12345678-1234-1234-1234-123456789abc') 'trusted thread event'
    Assert-AThrows { Get-ParallelCodexThreadId '{"type":"thread.started","thread_id":"../outside"}' } 'Invalid Codex thread'
    $script:mode = 'success'
    $script:seen = $null
    $script:calls = 0
    function Invoke-ParallelCodexProcess {
        param([string]$Executable, [string[]]$Arguments, [string]$JobDir, [string]$Prompt, [int]$TimeoutSeconds, [switch]$CaptureThread)
        $script:calls++
        $script:seen = @{ Args=$Arguments; Prompt=$Prompt; Timeout=$TimeoutSeconds; Executable=$Executable }
        $json = '{"concept":"Fresh concept"}'
        switch ($script:mode) {
            'malformed' { $json = '{invalid' }
            'outside' { $json = '{"imageFile":"..\escape.png","concept":"test"}'.Replace('\','\\') }
            'absolute' { $json = '{"imageFile":"C:\\outside.png","concept":"test"}' }
            'emptyConcept' { $json = '{"concept":" "}' }
            'longConcept' { $json = '{"concept":"' + ('x' * 601) + '"}' }
            'wrongType' { $json = '{"concept":123}' }
            'extra' { $json = '{"concept":"test","extra":1}' }
            'oversize' { $json = 'x' * 16385 }
            'cancel' { [IO.File]::WriteAllText((Join-Path $JobDir 'cancel.request'),'') }
            'timeout' { throw [TimeoutException]::new('Codex generation timed out.') }
            'failure' { throw 'Codex CLI failed (exit 1).' }
        }
        if ($script:mode -ne 'noMetadata') {
            [IO.File]::WriteAllText((Join-Path $JobDir 'result.json'),$json)
        }
        $threadId = [guid]::NewGuid().ToString('D')
        $artifactDir = Join-Path (Join-Path $base 'generated_images') $threadId
        [void][IO.Directory]::CreateDirectory($artifactDir)
        if ($script:mode -ne 'missingImage') {
            $bytes = [byte[]](1,2,3)
            if ($script:mode -eq 'emptyImage') { $bytes = [byte[]]@() }
            $artifact = Join-Path $artifactDir 'call_1.png'
            [IO.File]::WriteAllBytes($artifact,$bytes)
            if ($script:mode -eq 'staleImage') { [IO.File]::SetLastWriteTimeUtc($artifact,[DateTime]::UtcNow.AddDays(-1)) }
            if ($script:mode -eq 'multipleImages') { [IO.File]::WriteAllBytes((Join-Path $artifactDir 'call_2.png'),$bytes) }
        }
        if (-not $CaptureThread) { throw 'Expected JSONL capture.' }
        $threadId
    }

    $p = New-AJob; $p.CodexPath = $fakeExe
    $result = @(Invoke-ParallelCodex @p)
    Assert-A ($result.Count -eq 1) 'exactly one output object'
    Assert-A ($result[0].ImagePath -ceq (Join-Path $p.JobDir 'wallpaper.png')) 'fixed job-local image'
    Assert-A ($result[0].Concept -ceq 'Fresh concept') 'concept'
    Assert-A (@($result[0].PSObject.Properties).Count -eq 2) 'frozen return interface'
    Assert-A ($script:calls -eq 1) 'single invocation'
    Assert-A ($script:seen.Prompt.StartsWith($p.DirectorText)) 'verbatim director'
    Assert-A ($script:seen.Prompt.Contains($p.HistoryJson)) 'history passed'
    Assert-A ($script:seen.Prompt.Contains('1920x1080')) 'dimensions passed'
    Assert-A ($script:seen.Timeout -eq 7) 'timeout passed'
    Assert-A ($script:seen.Executable -ceq $fakeExe) 'native exe path passed'
    Assert-A (@($script:seen.Args | Where-Object { $_ -eq '--image' }).Count -eq 2) 'two image flags'
    foreach ($r in $p.References) {
        Assert-A ($script:seen.Args -contains (Split-Path -Leaf $r)) 'relative reference attachment preserved'
        $encoded = ConvertTo-Json -InputObject $r -Compress
        Assert-A ($script:seen.Prompt.Contains($encoded)) 'exact staged path supplied to native image tool'
    }
    $schema = [IO.File]::ReadAllText((Join-Path $p.JobDir 'codex-schema.json')) | ConvertFrom-Json
    Assert-A (@($schema.properties.PSObject.Properties).Count -eq 1 -and $schema.required[0] -eq 'concept') 'concept only; no model-supplied output path'
    Assert-A ($script:seen.Args -contains 'default_permissions="parallel_life"') 'restricted permission profile'
    Assert-A ($script:seen.Args -contains '--json') 'official thread event mode'
    Assert-A ($script:seen.Args -notcontains 'danger-full-access') 'no bypass'
    Assert-AThrows { Invoke-ParallelCodex @p } 'Stale'

    $cases = @{
        malformed='malformed'; outside='invalid concept'; absolute='invalid concept';
        emptyConcept='invalid concept'; longConcept='invalid concept'; wrongType='invalid concept';
        extra='invalid concept'; oversize='invalid size'; noMetadata='metadata';
        missingImage='exactly one native image'; emptyImage='Invalid or stale'; staleImage='Invalid or stale'; multipleImages='exactly one native image'; cancel='cancelled';
        timeout='timed out'; failure='CLI failed'
    }
    foreach ($case in $cases.Keys) {
        $script:mode = $case
        $p = New-AJob; $p.CodexPath = $fakeExe
        Assert-AThrows { Invoke-ParallelCodex @p } $cases[$case]
    }
    $script:mode = 'success'
    $before = $script:calls
    $p = New-AJob; $p.CodexPath = $fakeExe
    [IO.File]::WriteAllText((Join-Path $p.JobDir 'cancel.request'),'')
    Assert-AThrows { Invoke-ParallelCodex @p } 'cancelled'
    $p = New-AJob; $p.CodexPath = $fakeExe
    $sibling = $p.JobDir + '-outside'
    $null = New-Item -ItemType Directory -Path $sibling
    $outside = Join-Path $sibling 'ref.png'
    [IO.File]::WriteAllBytes($outside,[byte[]](1))
    $p.References = @($outside)
    Assert-AThrows { Invoke-ParallelCodex @p } 'inside the job'
    $p.References = @()
    Assert-AThrows { Invoke-ParallelCodex @p } 'one to five'
    $p = New-AJob; $p.CodexPath = $fakeExe
    $p.References = @($p.References[0]) * 6
    Assert-AThrows { Invoke-ParallelCodex @p } 'one to five'
    $p = New-AJob; $p.CodexPath = $fakeExe
    $p.References = @($p.References[0],$p.References[0])
    Assert-AThrows { Invoke-ParallelCodex @p } 'Duplicate'
    $p = New-AJob; $p.CodexPath = $fakeExe
    $link = Join-Path $p.JobDir 'outside-link'
    $linkCreated = $false
    try {
        $kind = if ($windows) { 'Junction' } else { 'SymbolicLink' }
        $null = New-Item -ItemType $kind -Path $link -Target $sibling -ErrorAction Stop
        $linkCreated = $true
    } catch { Write-Output 'Reparse-point test SKIPPED: could not create synthetic link' }
    if ($linkCreated) {
        try {
            $p.References = @((Join-Path $link 'ref.png'))
            Assert-AThrows { Invoke-ParallelCodex @p } 'Reparse points'
        } finally {
            # Windows PowerShell 5.1 Remove-Item can throw on junctions.
            # Nonrecursive directory deletion unlinks the junction only.
            if ($windows) { [IO.Directory]::Delete($link, $false) }
            else { Remove-Item -LiteralPath $link -Force }
        }
    }
    $p = New-AJob; $p.CodexPath = $fakeExe; $p.HistoryJson = '{'
    Assert-AThrows { Invoke-ParallelCodex @p } 'History'
    Assert-A ($script:calls -eq $before) 'invalid jobs never launch'

    # Real subprocess lifecycle against a synthetic PowerShell child, not Codex.
    Set-Item Function:Invoke-ParallelCodexProcess $originalProcess
    $p = New-AJob
    $fakeScript = Join-Path $p.JobDir 'fake child.ps1'
    $source = @'
param([string]$Mode,[string]$Value)
$reader = [IO.StreamReader]::new([Console]::OpenStandardInput(),[Text.Encoding]::UTF8)
$inputText = $reader.ReadToEnd()
if ($Mode -eq 'timeout') { Start-Sleep -Seconds 30; exit 0 }
if ($Mode -eq 'cancel') {
    [IO.File]::WriteAllText((Join-Path $PWD 'cancel.request'),'')
    Start-Sleep -Seconds 30
}
if ($Mode -eq 'failure') { exit 19 }
if ($Mode -eq 'badconfig') { [Console]::Error.WriteLine('Error loading config.toml: private data must never appear'); exit 2 }
if ($Mode -eq 'sandbox') { [Console]::Error.WriteLine('Windows sandbox setup failed: private data must never appear'); exit 1 }
if ($Mode -eq 'quota') {
    [Console]::WriteLine('{"type":"thread.started","thread_id":"12345678-1234-1234-1234-123456789abc"}')
    [Console]::WriteLine('{"type":"turn.failed","error":{"message":"HTTP 429: private data must never appear"}}')
    exit 1
}
if ($Mode -eq 'thread') { [Console]::WriteLine('{"type":"thread.started","thread_id":"12345678-1234-1234-1234-123456789abc"}'); [Console]::WriteLine('discard subsequent output') }
if ($Mode -eq 'spam') {
    $line = 'x' * 1024
    for ($i=0; $i -lt 1024; $i++) { [Console]::WriteLine($line); [Console]::Error.WriteLine($line) }
}
[IO.File]::WriteAllText((Join-Path $PWD 'child-result.txt'),($Value + '|' + $inputText))
'@
    [IO.File]::WriteAllText($fakeScript,$source)
    $exe = if ($windows) { Join-Path $PSHOME 'powershell.exe' } else { Join-Path $PSHOME 'pwsh' }
    $argsBase = @('-NoProfile','-NonInteractive')
    if ($windows) { $argsBase += @('-ExecutionPolicy','Bypass') }
    $argsBase += @('-File',$fakeScript)
    $value = "argument with space " + [char]0x0416
    $prompt = "prompt " + [char]0x0416
    Invoke-ParallelCodexProcess -Executable $exe -Arguments ($argsBase + @('success',$value)) -JobDir $p.JobDir -Prompt $prompt -TimeoutSeconds 10
    Assert-A (([IO.File]::ReadAllText((Join-Path $p.JobDir 'child-result.txt'))) -ceq ($value + '|' + $prompt)) 'Unicode/spaces and UTF-8 stdin round-trip'
    Invoke-ParallelCodexProcess -Executable $exe -Arguments ($argsBase + @('spam',$value)) -JobDir $p.JobDir -Prompt $prompt -TimeoutSeconds 10
    Assert-AThrows { Invoke-ParallelCodexProcess -Executable $exe -Arguments ($argsBase + @('failure',$value)) -JobDir $p.JobDir -Prompt $prompt -TimeoutSeconds 10 } 'exit 19'
    foreach ($case in @(@('badconfig','before session start','configuration'),@('sandbox','before session start','sandbox'),@('quota','after session start','rate limit'))) {
        $caught = $null
        try { Invoke-ParallelCodexProcess -Executable $exe -Arguments ($argsBase + @($case[0],$value)) -JobDir $p.JobDir -Prompt $prompt -TimeoutSeconds 10 -CaptureThread }
        catch { $caught = $_.Exception }
        Assert-A ($null -ne $caught -and $caught.Message.Contains($case[1]) -and $caught.Message.Contains($case[2]) -and
                  -not $caught.Message.Contains('private data')) 'safe real-subprocess diagnostic'
    }
    $id = Invoke-ParallelCodexProcess -Executable $exe -Arguments ($argsBase + @('thread',$value)) -JobDir $p.JobDir -Prompt $prompt -TimeoutSeconds 10 -CaptureThread
    Assert-A ($id -eq '12345678-1234-1234-1234-123456789abc') 'subprocess JSONL thread capture'
    if (-not $windows) {
        Write-Output 'Test-A portable mock and subprocess I/O PASS; Windows paths and process-tree cancellation PENDING'
        return
    }
    Assert-AThrows { Invoke-ParallelCodexProcess -Executable $exe -Arguments ($argsBase + @('timeout',$value)) -JobDir $p.JobDir -Prompt $prompt -TimeoutSeconds 1 } 'timed out'
    Assert-AThrows { Invoke-ParallelCodexProcess -Executable $exe -Arguments ($argsBase + @('cancel',$value)) -JobDir $p.JobDir -Prompt $prompt -TimeoutSeconds 10 } 'cancelled'
    Write-Output 'Test-A PASS (offline, no real Codex calls)'
} finally {
    Remove-Item -LiteralPath $base -Recurse -Force -ErrorAction SilentlyContinue
}
