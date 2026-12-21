' Lamo LAN relay-ді терезесіз іске қосу (Mac сияқты басқа компьютерлер үшін тақта, порт 7787)
Set sh = CreateObject("WScript.Shell")
dir = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = dir
sh.Run "pythonw """ & dir & "\lan_relay.py""", 0, False
