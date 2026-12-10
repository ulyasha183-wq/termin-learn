@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title TERMIN.LEARN — облачная версия

echo ============================================================
echo   TERMIN.LEARN — облачный DeepSeek
echo ============================================================
echo.

rem Версия должна совпадать с APP_VERSION в config.py.
set "APP_VERSION=1.1.0"
set "EXPECTED_VARIANT=cloud"

netstat -ano | findstr ":5000" | findstr /I "LISTENING" >nul
if errorlevel 1 goto :start_app

set "RUNNING_VERSION="
set "RUNNING_VARIANT="
for /f "tokens=1,2" %%a in ('powershell -NoProfile -Command "$h = Invoke-RestMethod http://127.0.0.1:5000/api/health -TimeoutSec 2; $h.version + [char]32 + $h.variant" 2^>nul') do (
    set "RUNNING_VERSION=%%a"
    set "RUNNING_VARIANT=%%b"
)

if "%RUNNING_VERSION%"=="%APP_VERSION%" if "%RUNNING_VARIANT%"=="%EXPECTED_VARIANT%" goto :open_existing

echo.
echo ВНИМАНИЕ: порт 5000 занят другим приложением или старой версией.
if defined RUNNING_VERSION echo Обнаружено: %RUNNING_VERSION% - %RUNNING_VARIANT%
echo Ожидается: %APP_VERSION% - %EXPECTED_VARIANT%
echo.
echo Закройте окно старого приложения TERMIN.LEARN и запустите start.bat снова.
echo Если старое окно не найдено, завершите процесс, который слушает порт 5000:
netstat -ano | findstr ":5000"
echo.
pause
exit /b 1

:open_existing
echo Приложение уже запущено на http://127.0.0.1:5000
start "" "http://127.0.0.1:5000"
timeout /t 2 /nobreak >nul
exit /b 0

:start_app
echo [1/2] Проверяю Python...
set "PY_CMD="
where py >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
    where python >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)
if not defined PY_CMD goto :no_python

%PY_CMD% --version
if errorlevel 1 goto :no_python

if not exist ".venv\Scripts\python.exe" goto :create_venv
".venv\Scripts\python.exe" -m pip --version >nul 2>&1
if errorlevel 1 goto :recreate_venv
goto :install_deps

:create_venv
echo Создаю виртуальное окружение .venv...
%PY_CMD% -m venv ".venv"
if errorlevel 1 goto :venv_error
goto :install_deps

:recreate_venv
echo Обнаружено повреждённое окружение .venv — пересоздаю...
rmdir /s /q ".venv"
%PY_CMD% -m venv ".venv"
if errorlevel 1 goto :venv_error

:install_deps
".venv\Scripts\python.exe" -c "import flask, docx, openai, requests, openpyxl" >nul 2>&1
if not errorlevel 1 goto :launch

echo [2/2] Устанавливаю зависимости Python...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
if errorlevel 1 goto :pip_error
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto :pip_error
echo Зависимости установлены.

:launch
echo.
echo Запускаю TERMIN.LEARN...
echo Адрес: http://127.0.0.1:5000
echo API Key DeepSeek вводится в разделе «Настройки» приложения.
echo Браузер откроется автоматически после старта сервера.
echo Чтобы остановить приложение, закройте это окно или нажмите Ctrl+C.
echo.

start "" powershell -NoProfile -WindowStyle Hidden -Command "for($i=0;$i -lt 90;$i++){try{$r=Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:5000/api/health' -TimeoutSec 1; if($r.StatusCode -eq 200){Start-Process 'http://127.0.0.1:5000'; break}}catch{}; Start-Sleep -Milliseconds 500}"

".venv\Scripts\python.exe" app.py
if errorlevel 1 (
    echo.
    echo Приложение завершилось с ошибкой. Прокрутите окно вверх,
    echo чтобы увидеть сообщение Python.
    echo.
    pause
)
exit /b 0

:no_python
echo.
echo Python не найден.
echo Установите Python 3.10 или новее: https://www.python.org/downloads/windows/
echo При установке отметьте галочку "Add python.exe to PATH".
start "" "https://www.python.org/downloads/windows/"
pause
exit /b 1

:venv_error
echo.
echo Не удалось создать виртуальное окружение .venv.
echo Проверьте права на папку приложения и свободное место на диске.
pause
exit /b 1

:pip_error
echo.
echo Не удалось установить зависимости Python.
echo Проверьте подключение к интернету и запустите start.bat ещё раз.
pause
exit /b 1
