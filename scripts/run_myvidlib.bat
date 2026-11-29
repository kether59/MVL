@echo off
REM Script de lancement MyVidLib pour Windows
cd /d "%~dp0\.."
python -m myvidlib.main
if errorlevel 1 pause
