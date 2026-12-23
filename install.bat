@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
echo ==========================================
echo   Установка ИСОС-ИИ
echo ==========================================
echo.

set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)" >nul 2>&1 && set "PY=python"
if not defined PY goto :no_python

if exist ".venv\Scripts\python.exe" goto :venv_ok
echo [1/4] Создание виртуального окружения .venv
%PY% -m venv .venv
if errorlevel 1 goto :fail
:venv_ok
set "VPY=.venv\Scripts\python.exe"

echo [2/4] Установка зависимостей из requirements.txt (около 1-2 ГБ)
"%VPY%" -m pip install --upgrade pip >nul
"%VPY%" -m pip install -r requirements.txt
if errorlevel 1 goto :fail

echo [3/4] Загрузка языковой модели (около 470 МБ, только при первой установке)
"%VPY%" -c "import torch" >nul 2>&1
if errorlevel 1 goto :no_vcredist
"%VPY%" -c "from app.semantic import _model; _model()"
if errorlevel 1 goto :no_model

:db
echo [4/4] Подготовка базы данных
"%VPY%" -c "from app.web import create_app; create_app()"
if errorlevel 1 goto :fail
echo.
echo Установка завершена. Для запуска системы используйте start.bat
pause
exit /b 0

:no_python
echo [Ошибка] Не найден Python 3.10 или новее.
echo Установите Python с https://www.python.org/downloads/
echo (при установке отметьте пункт "Add python.exe to PATH") и запустите install.bat повторно.
pause
exit /b 1

:no_vcredist
echo.
echo [Ошибка] Библиотека PyTorch не загружается. Установите Microsoft Visual C++ Redistributable:
echo     https://aka.ms/vs/17/release/vc_redist.x64.exe
echo затем перезагрузите компьютер и запустите install.bat повторно.
pause
exit /b 1

:no_model
echo.
echo [Ошибка] Языковая модель не загружена. Проверьте подключение к интернету и запустите install.bat повторно.
pause
exit /b 1

:fail
echo.
echo [Ошибка] Установка прервана. Сообщение об ошибке приведено выше.
pause
exit /b 1
