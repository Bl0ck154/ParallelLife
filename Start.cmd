@echo off
setlocal DisableDelayedExpansion
start "" "%SystemRoot%\System32\wscript.exe" "%~dp0Start.vbs"
exit /b
