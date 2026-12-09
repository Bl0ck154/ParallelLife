# Per-user bootstrap from the source checkout. No data or scheduler changes.
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot

function Find-Python {
    $probe = 'import sys, tkinter; assert sys.version_info >= (3, 11); print(sys.executable)'
    foreach ($name in @('py.exe', 'python.exe')) {
        $command = Get-Command $name -ErrorAction SilentlyContinue
        if (-not $command) { continue }
        $argsList = @('-c', $probe)
        if ($name -eq 'py.exe') { $argsList = @('-3') + $argsList }
        try {
            $result = & $command.Source @argsList 2>$null
            if ($LASTEXITCODE -eq 0 -and $result -and (Test-Path -LiteralPath $result -PathType Leaf)) {
                return $result
            }
        } catch { continue }
    }
}

function Get-Download($Url, $Path) {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source --fail --location --progress-bar --output $Path $Url
        if ($LASTEXITCODE -ne 0) { throw 'Download failed. Check the connection and retry.' }
    } else {
        Start-BitsTransfer -Source $Url -Destination $Path -DisplayName 'ParallelLife setup'
    }
}

# Used only where winget is missing (clean Windows 10): the official python.org installer,
# accepted only with a valid Python Software Foundation signature.
function Install-PythonDirect {
    if (-not [Environment]::Is64BitOperatingSystem) { throw 'Install Python 3.11+ (64-bit) with Tkinter from python.org, then retry Install.cmd.' }
    $name = 'python-3.12.10-amd64.exe'
    $installer = Join-Path $env:TEMP $name
    Write-Host 'winget is not available. Downloading the official Python 3.12 installer (about 27 MB)...'
    try {
        Get-Download "https://www.python.org/ftp/python/3.12.10/$name" $installer
        $signature = Get-AuthenticodeSignature -LiteralPath $installer
        if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'O=Python Software Foundation') {
            throw 'The downloaded Python installer is not signed by the Python Software Foundation and was discarded.'
        }
        Write-Host 'Installing Python for the current user...'
        $run = Start-Process -FilePath $installer -Wait -PassThru -ArgumentList @(
            '/quiet', 'InstallAllUsers=0', 'PrependPath=0', 'Include_launcher=0', 'Include_test=0', 'Include_doc=0', 'Include_tcltk=1', 'Include_pip=1')
        if ($run.ExitCode -ne 0) { throw 'Python installation failed. Retry or install Python from python.org.' }
    } finally {
        Remove-Item -LiteralPath $installer -Force -ErrorAction SilentlyContinue
    }
}

try {
    $python = Find-Python
    if (-not $python) {
        $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
        if ($winget) {
            Write-Host 'Installing official Python 3.12 for the current user...'
            & $winget.Source install --id Python.Python.3.12 --exact --scope user --source winget --accept-package-agreements --accept-source-agreements
            if ($LASTEXITCODE -ne 0) { throw 'Python installation failed. Retry or install Python from python.org.' }
        } else {
            Install-PythonDirect
        }
        $python = Join-Path $env:LOCALAPPDATA 'Programs\Python\Python312\python.exe'
        if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
            $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
            $python = Find-Python
        }
        if (-not $python) { throw 'Python was installed but could not be located. Reopen Install.cmd.' }
    }
    & $python -m parallellife.install
    if ($LASTEXITCODE -ne 0) { exit 1 }
    $venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    & $venv -c 'from parallellife.runtime import candidates; raise SystemExit(0 if candidates() else 1)'
    if ($LASTEXITCODE -ne 0) {
        $winget = Get-Command winget.exe -ErrorAction SilentlyContinue
        if ($winget) {
            $choice = Read-Host 'Codex CLI is missing. Install the official OpenAI package now? [Y/n]'
            if ($choice -notmatch '^(n|no)$') {
                & $winget.Source install --id OpenAI.Codex --exact --source winget --accept-package-agreements --accept-source-agreements
                if ($LASTEXITCODE -ne 0) { Write-Warning 'Codex installation did not finish. See https://github.com/openai/codex for official installation.' }
            }
        } else {
            Write-Host 'Install Codex from https://github.com/openai/codex if you want to generate wallpapers.'
        }
    }
    Start-Process -FilePath (Join-Path $env:SystemRoot 'System32\wscript.exe') -ArgumentList ('"' + (Join-Path $PSScriptRoot 'Start.vbs') + '"')
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
