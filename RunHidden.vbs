' Run a PowerShell script with no console window at all (not even a flash).
' Used by the scheduled task: wscript.exe //B RunHidden.vbs <script.ps1> [arguments...]
Option Explicit
Dim shell, command, i
Set shell = CreateObject("WScript.Shell")
command = Chr(34) & shell.ExpandEnvironmentStrings("%SystemRoot%") & "\System32\WindowsPowerShell\v1.0\powershell.exe" & Chr(34) & _
    " -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File"
For i = 0 To WScript.Arguments.Count - 1
    command = command & " " & Chr(34) & WScript.Arguments(i) & Chr(34)
Next
' 0 = hidden window, True = wait, so the task's result is the worker's exit code.
WScript.Quit shell.Run(command, 0, True)
