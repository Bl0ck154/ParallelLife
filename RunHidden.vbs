' Existing installed Windows tasks call this entrypoint. The worker is Python.
' New/repaired tasks invoke Python directly.
Option Explicit
Dim shell, fso, root, launcher, command
If WScript.Arguments.Count <> 5 Then WScript.Quit 1
If LCase(WScript.Arguments(1)) <> "-mode" Or LCase(WScript.Arguments(2)) <> "scheduled" Or LCase(WScript.Arguments(3)) <> "-dataroot" Then WScript.Quit 1
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
launcher = fso.BuildPath(root, "Start.vbs")
command = Chr(34) & shell.ExpandEnvironmentStrings("%SystemRoot%") & "\System32\wscript.exe" & Chr(34) & " //B //Nologo " & Chr(34) & launcher & Chr(34) & " worker --mode scheduled --data-root " & Chr(34) & WScript.Arguments(4) & Chr(34)
WScript.Quit shell.Run(command, 0, True)
