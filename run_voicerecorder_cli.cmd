@echo off
setlocal
cd /d "%~dp0"
chcp 65001 >nul

set "EXE=voicerecorder_cli.exe"
set "SRC=voicerecorder_cli.go"

if not exist "%EXE%" (
    if not exist "%SRC%" (
        echo Neither %EXE% nor %SRC% was found.
        exit /b 1
    )
    where go >nul 2>&1
    if errorlevel 1 (
        echo %EXE% is missing and Go is not available in PATH.
        exit /b 1
    )
    echo Building %EXE%...
    go build -o "%EXE%" "%SRC%"
    if errorlevel 1 exit /b 1
)

if "%~1"=="" (
    "%~dp0%EXE%" tui
) else (
    "%~dp0%EXE%" %*
)
exit /b %errorlevel%
