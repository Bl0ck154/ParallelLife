' Run a PowerShell script with no console window at all (not even a flash).
' Used by the scheduled task: wscript.exe //B RunHidden.vbs <script.ps1> [arguments...]
Option Explicit
Dim shell, command, i, result, fso, launcher, hostExe
Set shell = CreateObject("WScript.Shell")
command = Chr(34) & shell.ExpandEnvironmentStrings("%SystemRoot%") & "\System32\WindowsPowerShell\v1.0\powershell.exe" & Chr(34) & _
    " -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File"
For i = 0 To WScript.Arguments.Count - 1
    command = command & " " & Chr(34) & WScript.Arguments(i) & Chr(34)
Next
' 0 = hidden window, True = wait, so the task's result is the worker's exit code.
result = shell.Run(command, 0, True)
' The scheduled legacy worker has exited and released its mutex. Reuse the
' Python launcher for unattended maintenance, preserving the worker result.
If WScript.Arguments.Count = 5 Then
    If LCase(WScript.Arguments(1)) = "-mode" And LCase(WScript.Arguments(2)) = "scheduled" And LCase(WScript.Arguments(3)) = "-dataroot" Then
        Set fso = CreateObject("Scripting.FileSystemObject")
        launcher = fso.BuildPath(fso.GetParentFolderName(WScript.ScriptFullName), "Start.vbs")
        hostExe = shell.ExpandEnvironmentStrings("%SystemRoot%") & "\System32\wscript.exe"
        On Error Resume Next
        shell.Run Chr(34) & hostExe & Chr(34) & " //B //Nologo " & Chr(34) & launcher & Chr(34) & " update-idle --data-root " & Chr(34) & WScript.Arguments(4) & Chr(34), 0, True
        On Error GoTo 0
    End If
End If
WScript.Quit result
