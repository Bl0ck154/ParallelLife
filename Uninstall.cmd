@echo off
setlocal DisableDelayedExpansion
set "SCRIPT=%~dp0Uninstall.ps1"
cd /d "%TEMP%"
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy RemoteSigned -File "%SCRIPT%"
pause
