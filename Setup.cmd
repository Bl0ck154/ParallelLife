@echo off
setlocal DisableDelayedExpansion
set "APP=%LOCALAPPDATA%\Programs\ParallelLife"
set "REPO=https://github.com/Bl0ck154/ParallelLife.git"
set "PATH=%LOCALAPPDATA%\Programs\Git\cmd;%ProgramFiles%\Git\cmd;%PATH%"
where git.exe >nul 2>nul
if not errorlevel 1 goto git_ready
where winget.exe >nul 2>nul
if errorlevel 1 goto no_git
winget install --id Git.Git --exact --scope user --source winget --accept-package-agreements --accept-source-agreements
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
