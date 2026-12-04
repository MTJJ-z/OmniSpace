@echo off
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0serve-static.ps1" -Open
if errorlevel 1 pause
