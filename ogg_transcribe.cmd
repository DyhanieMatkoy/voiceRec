@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

if "%~1"=="" (
    echo Usage: ogg_transcribe.cmd ^<audio_file.ogg^>
    pause
    exit /b 1
)

python transcribe_queue.py "%~1"
set "RC=%errorlevel%"

echo.
echo Done. Press any key to close...
pause >nul
exit /b %RC%
