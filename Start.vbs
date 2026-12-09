Option Explicit
Dim shell, fso, root, launcher, script, command, failed, args, i, waitForExit, result
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = root
script = fso.BuildPath(root, "StartPython.pyw")
launcher = fso.BuildPath(root, ".venv\Scripts\pythonw.exe")
args = ""
For i = 0 To WScript.Arguments.Count - 1
    args = args & " " & Chr(34) & WScript.Arguments(i) & Chr(34)
Next
waitForExit = (WScript.Arguments.Count > 0)
If fso.FileExists(launcher) Then
    command = Chr(34) & launcher & Chr(34) & " " & Chr(34) & script & Chr(34)
Else
    command = "pythonw.exe " & Chr(34) & script & Chr(34)
End If
On Error Resume Next
result = shell.Run(command & args, 0, waitForExit)
failed = Err.Number
Err.Clear
If failed <> 0 Then
    result = shell.Run("pyw.exe -3 " & Chr(34) & script & Chr(34) & args, 0, waitForExit)
    failed = Err.Number
End If
On Error GoTo 0
If failed <> 0 And Not waitForExit Then
    MsgBox "Install Python 3.11 or newer with Tkinter, then install requirements.txt. See README.md.", 48, "ParallelLife"
End If

If failed <> 0 Then WScript.Quit 1
WScript.Quit result
