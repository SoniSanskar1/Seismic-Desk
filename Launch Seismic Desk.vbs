' Double-click to launch Seismic Desk Pro silently in the Windows System Tray (zero console window!)
Set WshShell = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
rootDir = fso.GetParentFolderName(WScript.ScriptFullName)
exePath = rootDir & "\dist\SeismicDesk.exe"
If fso.FileExists(exePath) Then
    WshShell.Run """" & exePath & """", 0, False
Else
    pyw = rootDir & "\.venv\Scripts\pythonw.exe"
    script = rootDir & "\desktop\tray_app.py"
    WshShell.Run """" & pyw & """ """ & script & """", 0, False
End If
