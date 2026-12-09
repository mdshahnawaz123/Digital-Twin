@echo off
rem Starts Masterplan Twin on this PC (http://127.0.0.1:8810) - same as scripts\start.ps1
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1"
pause
