@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "AUTO=0"
if /I "%~1"=="/auto" set "AUTO=1"

echo ============================================================
echo   Подготовка TERMIN.LEARN-local
echo ============================================================
echo.

rem ---------- Python и виртуальное окружение ----------
echo [1/3] Проверяю Python...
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
echo [2/3] Проверяю зависимости Python...
".venv\Scripts\python.exe" -c "import flask, docx, openai, requests, openpyxl" >nul 2>&1
if not errorlevel 1 goto :ollama
echo Устанавливаю зависимости Python...
".venv\Scripts\python.exe" -m pip install --upgrade pip --disable-pip-version-check -q
if errorlevel 1 goto :pip_error
".venv\Scripts\python.exe" -m pip install -r requirements.txt --disable-pip-version-check
if errorlevel 1 goto :pip_error
echo Зависимости установлены.

rem ---------- Ollama ----------
:ollama
echo [3/3] Проверяю Ollama...
set "OLLAMA_EXE="
where ollama >nul 2>&1
if not errorlevel 1 set "OLLAMA_EXE=ollama"
if not defined OLLAMA_EXE if exist "%LOCALAPPDATA%\Programs\Ollama\ollama.exe" set "OLLAMA_EXE=%LOCALAPPDATA%\Programs\Ollama\ollama.exe"
if not defined OLLAMA_EXE if exist "%ProgramFiles%\Ollama\ollama.exe" set "OLLAMA_EXE=%ProgramFiles%\Ollama\ollama.exe"
if not defined OLLAMA_EXE goto :no_ollama

"%OLLAMA_EXE%" list >nul 2>&1
if not errorlevel 1 goto :ollama_ready

echo Ollama установлен, но сервер не запущен. Запускаю...
start "Ollama" /min "%OLLAMA_EXE%" serve

set "OLLAMA_STARTED="
for /l %%i in (1,1,30) do (
    "%OLLAMA_EXE%" list >nul 2>&1
    if not errorlevel 1 (
        set "OLLAMA_STARTED=1"
        goto :ollama_ready
    )
    timeout /t 1 /nobreak >nul
)
if not defined OLLAMA_STARTED goto :ollama_start_error

:ollama_ready
echo Проверяю доступные модели...
set "MODEL_FOUND="
"%OLLAMA_EXE%" list | findstr /I /R /C:"^qwen2.5:3b " >nul
if not errorlevel 1 set "MODEL_FOUND=1"
"%OLLAMA_EXE%" list | findstr /I /R /C:"^qwen2.5:7b " >nul
if not errorlevel 1 set "MODEL_FOUND=1"

if not defined MODEL_FOUND (
    echo.
    echo Ни одна из моделей Qwen2.5 пока не загружена.
    echo Загрузите нужную модель вручную:
    echo   ollama pull qwen2.5:3b
    echo или
    echo   ollama pull qwen2.5:7b
    echo После загрузки выберите модель в настройках приложения.
    echo.
)

:model_ready
echo.
echo Готово: Ollama доступен. Модели автоматически не скачиваются.
echo Если нужной модели нет, загрузите её командой ollama pull ВАША_МОДЕЛЬ.
echo.
if "%AUTO%"=="0" pause
exit /b 0

rem ---------- Ошибки и подсказки ----------
:no_python
echo.
echo Python не найден.
echo Установите Python 3.10 или новее: https://www.python.org/downloads/windows/
echo При установке отметьте галочку "Add python.exe to PATH".
start "" "https://www.python.org/downloads/windows/"
if "%AUTO%"=="0" pause
exit /b 1

:venv_error
echo.
echo Не удалось создать виртуальное окружение .venv.
echo Проверьте права на папку приложения и свободное место на диске.
if "%AUTO%"=="0" pause
exit /b 1

:pip_error
echo.
echo Не удалось установить зависимости Python.
echo Проверьте подключение к интернету и запустите setup_local.bat ещё раз.
if "%AUTO%"=="0" pause
exit /b 1

:no_ollama
echo.
echo Ollama не найден.
echo Скачайте и установите Ollama для Windows по ссылке:
echo https://ollama.com/download/windows
echo.
echo После установки запустите setup_local.bat (или start.bat) снова.
start "" "https://ollama.com/download/windows"
if "%AUTO%"=="0" pause
exit /b 1

:ollama_start_error
echo.
echo Не удалось дождаться запуска сервера Ollama.
echo Запустите приложение Ollama вручную и повторите попытку.
echo Если Ollama уже запущен, проверьте http://localhost:11434
if "%AUTO%"=="0" pause
exit /b 1
