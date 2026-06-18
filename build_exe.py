#!/usr/bin/env python3
"""
Build script for creating portable executable of Voice Recorder
"""
import os
import sys
import subprocess
import shutil

def create_portable_launcher():
    """Create a portable launcher batch file"""
    launcher_content = '''@echo off
title Voice Recorder Pro
cd /d "%~dp0"

echo Starting Voice Recorder Pro...
echo.

if exist "VoiceRecorder_Pro\\VoiceRecorder_Pro.exe" (
    echo Loading application...
    start "" "VoiceRecorder_Pro\\VoiceRecorder_Pro.exe"
    echo Application started successfully!
) else (
    echo ERROR: VoiceRecorder_Pro.exe not found!
    echo Please ensure the VoiceRecorder_Pro folder is in the same directory.
    pause
)
'''
    
    with open("dist/VoiceRecorder_Portable.bat", "w", encoding="utf-8") as f:
        f.write(launcher_content)
    
    # Create README for portable version
    readme_content = '''# Voice Recorder Pro - Portable Version

## Quick Start
1. Double-click "VoiceRecorder_Portable.bat" to start the application
2. Or navigate to VoiceRecorder_Pro folder and run VoiceRecorder_Pro.exe directly

## Features
- Voice recording with hotkeys (Ctrl+Alt+R/P/S)
- Automatic silence detection (configurable)
- AI-powered transcription (requires internet for first-time model download)
- System tray integration
- Multiple audio format support

## Folder Structure
- VoiceRecorder_Pro/          # Application files
- VoiceRecorder_Portable.bat  # Launcher script
- README_Portable.txt         # This file

## System Requirements
- Windows 10/11 (64-bit)
- Microphone for recording
- ~2GB free space for AI models (downloaded automatically)
- Internet connection (first run only, for Whisper model download)

## Troubleshooting
- If antivirus blocks the app, add folder to exclusions
- First transcription may take 1-2 minutes (downloading AI model)
- Subsequent transcriptions are much faster
'''
    
    with open("dist/README_Portable.txt", "w", encoding="utf-8") as f:
        f.write(readme_content)

def main():
    print("🔨 Building Voice Recorder executable...")
    
    # Clean previous builds
    if os.path.exists("dist"):
        shutil.rmtree("dist")
    if os.path.exists("build"):
        shutil.rmtree("build")
    
    # PyInstaller command with better scipy support
    cmd = [
        "pyinstaller",
        "--onedir",  # Changed from --onefile for better performance
        "--windowed",
        "--name=VoiceRecorder_Pro",
        "--hidden-import=whisper",
        "--hidden-import=torch",
        "--hidden-import=torchaudio", 
        "--hidden-import=sounddevice",
        "--hidden-import=scipy.io.wavfile",
        "--hidden-import=scipy._lib",
        "--hidden-import=scipy._lib.messagestream",
        "--hidden-import=scipy.sparse.csgraph._validation",
        "--hidden-import=scipy.sparse._matrix",
        "--hidden-import=scipy.special._ufuncs_cxx",
        "--hidden-import=scipy.linalg.cython_blas",
        "--hidden-import=scipy.linalg.cython_lapack",
        "--hidden-import=scipy.integrate._ode",
        "--hidden-import=scipy.integrate.lsoda",
        "--hidden-import=scipy.integrate._dop",
        "--hidden-import=scipy._lib._ccallback_c",
        "--hidden-import=scipy.spatial.transform._rotation_groups",
        "--hidden-import=win32gui",
        "--hidden-import=keyboard",
        "--collect-submodules=scipy",
        "--collect-submodules=numpy",
        "--collect-data=whisper",
        "voiceRecorder_DS диктофон.py"
    ]
    
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True)
        print("✅ Build successful!")
        print(f"📁 Executable created: dist/VoiceRecorder_Pro/")
        
        # Create portable launcher
        create_portable_launcher()
        
        print("\n📦 Portable distribution ready in 'dist' folder!")
        print("📋 Run VoiceRecorder_Portable.bat to start the application")
        
    except subprocess.CalledProcessError as e:
        print(f"❌ Build failed: {e}")
        print(f"Error output: {e.stderr}")
        return 1
    
    return 0

if __name__ == "__main__":
    sys.exit(main())