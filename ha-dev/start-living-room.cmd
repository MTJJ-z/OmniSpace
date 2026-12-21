@echo off
cd /d "%~dp0"
wsl.exe -e python3 examples/first_room/open_air.py
if errorlevel 1 pause
