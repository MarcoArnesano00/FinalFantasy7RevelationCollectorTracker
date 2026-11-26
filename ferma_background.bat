@echo off
chcp 65001 >nul
echo Arresto dei processi di monitoraggio in background...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*monitor.py*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Monitor in background terminato.
pause
