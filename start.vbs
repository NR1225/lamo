' Lamo: serverdi konsol terezesiz iske qosady (server ozi brauzerdi ashady).
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.Run "pythonw.exe -I """ & dir & "\server.py""", 0, False
