@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" goto :not_installed
echo ИСОС-ИИ: http://127.0.0.1:5000
echo Чтобы остановить систему, закройте это окно.
echo.
".venv\Scripts\python.exe" run.py --browser
pause
exit /b 0

:not_installed
echo Система не установлена. Сначала запустите install.bat
pause
exit /b 1
