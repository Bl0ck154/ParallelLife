Option Explicit
Dim shell, fso, root, launcher, script, command, failed
Set shell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
root = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = root
script = fso.BuildPath(root, "StartPython.pyw")
launcher = fso.BuildPath(root, ".venv\Scripts\pythonw.exe")
If fso.FileExists(launcher) Then
    command = Chr(34) & launcher & Chr(34) & " " & Chr(34) & script & Chr(34)
Else
    command = "pythonw.exe " & Chr(34) & script & Chr(34)
End If
On Error Resume Next
shell.Run command, 0, False
failed = Err.Number
Err.Clear
If failed <> 0 Then
    shell.Run "pyw.exe -3 " & Chr(34) & script & Chr(34), 0, False
    failed = Err.Number
End If
On Error GoTo 0
If failed <> 0 Then
    MsgBox "Install Python 3.11 or newer with Tkinter, then install requirements.txt. See README.md.", 48, "ParallelLife"
End If
