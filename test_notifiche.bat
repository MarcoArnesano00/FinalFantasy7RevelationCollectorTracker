@echo off
chcp 65001 >nul
title Test Notifiche - Collector Monitor
cd /d "%~dp0"
python monitor.py --test
pause
