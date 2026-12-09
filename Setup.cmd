@echo off
setlocal DisableDelayedExpansion
set "APP=%LOCALAPPDATA%\Programs\ParallelLife"
set "REPO=https://github.com/Bl0ck154/ParallelLife.git"
set "PATH=%LOCALAPPDATA%\Programs\Git\cmd;%ProgramFiles%\Git\cmd;%PATH%"
where git.exe >nul 2>nul
if not errorlevel 1 goto git_ready
where winget.exe >nul 2>nul
if errorlevel 1 goto bundled_git
winget install --id Git.Git --exact --scope user --source winget --accept-package-agreements --accept-source-agreements
where git.exe >nul 2>nul
if not errorlevel 1 goto git_ready
:bundled_git
set "SELF=%~f0"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -Command "$t = [IO.File]::ReadAllText($env:SELF); Invoke-Expression $t.Substring($t.LastIndexOf('#PS-GIT'))"
where git.exe >nul 2>nul
if errorlevel 1 goto no_git
:git_ready
if exist "%APP%\.git\HEAD" goto existing
if exist "%APP%" goto conflict
git clone --branch main --single-branch "%REPO%" "%APP%"
if errorlevel 1 goto failed
goto install
:existing
set "ORIGIN="
for /f "delims=" %%U in ('git -C "%APP%" remote get-url origin 2^>nul') do set "ORIGIN=%%U"
if /I not "%ORIGIN%"=="%REPO%" goto conflict
set "BRANCH="
for /f "delims=" %%B in ('git -C "%APP%" branch --show-current 2^>nul') do set "BRANCH=%%B"
if not "%BRANCH%"=="main" goto conflict
for /f "delims=" %%S in ('git -C "%APP%" status --porcelain --untracked-files^=all') do goto conflict
:install
call "%APP%\Install.cmd"
exit /b %errorlevel%
:no_git
echo Install Git from https://git-scm.com/download/win and run Setup again.
goto failed
:conflict
echo The installation folder contains a different or modified checkout. No files were overwritten.
:failed
echo Setup could not finish.
pause
exit /b 1

#PS-GIT  (run by the bundled_git step above; never reached by cmd.exe)
# Portable Git without winget: MinGit from the official Git for Windows release,
# accepted only when its SHA-256 matches the checksum published in the release notes.
$ErrorActionPreference = 'Stop'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
try {
    if (-not [Environment]::Is64BitOperatingSystem) { throw '64-bit Windows is required.' }
    $release = Invoke-RestMethod -Uri 'https://api.github.com/repos/git-for-windows/git/releases/latest' -Headers @{ 'User-Agent' = 'setup' }
    $asset = $release.assets | Where-Object { $_.name -like 'MinGit-*-busybox-64-bit.zip' } | Select-Object -First 1
    if (-not $asset -or $release.body -notmatch ([regex]::Escape($asset.name) + '\s*\|\s*([0-9a-fA-F]{64})')) { throw 'No verifiable portable Git package was found.' }
    $expected = $Matches[1]
    $zip = Join-Path $env:TEMP $asset.name
    $dest = Join-Path $env:LOCALAPPDATA 'Programs\Git'
    Write-Host 'Git was not found and winget is not available. Downloading portable Git (about 45 MB)...'
    $curl = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curl) {
        & $curl.Source --fail --location --progress-bar --output $zip $asset.browser_download_url
        if ($LASTEXITCODE -ne 0) { throw 'Download failed. Check the connection and retry.' }
    } else {
        Start-BitsTransfer -Source $asset.browser_download_url -Destination $zip -DisplayName 'ParallelLife setup'
    }
    if ((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash -ne $expected) { throw 'Checksum mismatch; the download was discarded.' }
    Write-Host 'Unpacking Git...'
    New-Item -ItemType Directory -Force -Path $dest | Out-Null
    $tar = Get-Command tar.exe -ErrorAction SilentlyContinue
    if ($tar) { & $tar.Source -xf $zip -C $dest; if ($LASTEXITCODE -ne 0) { throw 'Unpacking failed.' } }
    else { Expand-Archive -LiteralPath $zip -DestinationPath $dest -Force }
    Remove-Item -LiteralPath $zip -Force
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
