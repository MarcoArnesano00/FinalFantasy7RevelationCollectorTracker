@echo off
chcp 65001 >nul
title Monitor Collector's Edition - Final Fantasy VII Revelation
cd /d "%~dp0"
python monitor.py
pause
