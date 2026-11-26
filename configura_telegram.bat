@echo off
chcp 65001 >nul
title Configurazione Bot Telegram - Collector Monitor
cd /d "%~dp0"
python monitor.py --setup-telegram
pause
