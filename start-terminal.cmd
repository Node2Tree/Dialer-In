@echo off
cd /d "%~dp0"
python src\main.py --terminal-port COM3
if errorlevel 1 pause
