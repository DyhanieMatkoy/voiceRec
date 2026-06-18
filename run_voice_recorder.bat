@echo off
echo Starting Voice Recorder Pro...
cd /d "%~dp0"
if exist "dist\VoiceRecorder_Pro.exe" (
    start "" "dist\VoiceRecorder_Pro.exe"
) else if exist "voiceRecorder_DS диктофон.py" (
    echo Executable not found, running Python version...
    python "voiceRecorder_DS диктофон.py"
) else (
    echo Neither executable nor Python file found!
    pause
)