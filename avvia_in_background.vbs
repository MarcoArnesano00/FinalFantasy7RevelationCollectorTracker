Set WshShell = CreateObject("WScript.Shell")
strPath = CreateObject("Scripting.FileSystemObject").GetParentFolderName(WScript.ScriptFullName)
WshShell.CurrentDirectory = strPath
WshShell.Run "pythonw.exe """ & strPath & "\monitor.py""", 0, False
MsgBox "Monitor Multi-Store avviato in background!" & vbCrLf & vbCrLf & _
       "- Square Enix Store (IT/EU/FR/DE): controllo rapido ogni ~22s (PS5 + Collector)" & vbCrLf & _
       "- Altri 9 store: controllo automatico ogni 3 cicli" & vbCrLf & _
       "- Usa /status o /check su Telegram, leggi monitor.log o fermalo con ferma_background.bat.", _
       vbInformation, "Collector Monitor Attivo"
