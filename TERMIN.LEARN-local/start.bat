@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"
title TERMIN.LEARN — локальная версия

echo ============================================================
echo   TERMIN.LEARN — локальная LLM (Ollama + Qwen2.5 3B/7B)
echo ============================================================
echo.

rem Версия должна совпадать с APP_VERSION в config.py.
set "APP_VERSION=1.2.0"
set "EXPECTED_VARIANT=local"

netstat -ano | findstr ":5000" | findstr /I "LISTENING" >nul
if errorlevel 1 goto :start_app

rem На порту 5000 уже что-то запущено. Проверяем, что это та же версия.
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
call "%~dp0setup_local.bat" /auto
if errorlevel 1 (
    echo.
    echo Не удалось подготовить локальную версию.
    echo Исправьте проблему и запустите start.bat снова.
    echo.
    pause
    exit /b 1
)

echo.
echo Запускаю TERMIN.LEARN...
echo Адрес: http://127.0.0.1:5000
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
