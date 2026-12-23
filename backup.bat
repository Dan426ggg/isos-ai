@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto :not_installed
".venv\Scripts\python.exe" scripts\backup_db.py
pause
exit /b 0

:not_installed
echo Система не установлена. Сначала запустите install.bat
pause
exit /b 1
