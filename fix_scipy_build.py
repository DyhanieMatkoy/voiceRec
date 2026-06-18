#!/usr/bin/env python3
"""
Fix scipy dependencies for PyInstaller build
"""
import os
import sys
import subprocess
import shutil

def main():
    print("🔧 Building Voice Recorder with scipy fixes...")
    
    # Clean previous builds
    if os.path.exists("dist"):
        shutil.rmtree("dist")
    if os.path.exists("build"):
        shutil.rmtree("build")
    
    # Use the updated spec file with scipy fixes
    cmd = [
        "pyinstaller",
        "voicerecorder.spec",
        "--clean"
    ]
    
    try:
        result = subprocess.run(cmd, check=True, capture_output=True, text=True)
        print("✅ Build successful!")
        print(f"📁 Application created: dist/VoiceRecorder_Pro/")
        
        # Create portable launcher
        create_portable_launcher()
        
        print("\n📦 Fixed portable distribution ready!")
        print("🚀 Run dist/VoiceRecorder_Portable.bat to start")
        
    except subprocess.CalledProcessError as e:
        print(f"❌ Build failed: {e}")
        print(f"Error output: {e.stderr}")
        return 1
    
    return 0

def create_portable_launcher():
    """Create a portable launcher batch file"""
    launcher_content = '''@echo off
title Voice Recorder Pro
cd /d "%~dp0"

echo.
echo  ╔══════════════════════════════════════════════════════════════╗
echo  ║                    Voice Recorder Pro                        ║
echo  ║                   Starting Application...                    ║
echo  ╚══════════════════════════════════════════════════════════════╝
echo.

if exist "VoiceRecorder_Pro\\VoiceRecorder_Pro.exe" (
    echo Loading libraries and AI models...
    echo This may take a moment on first run...
    echo.
    start "" "VoiceRecorder_Pro\\VoiceRecorder_Pro.exe"
    echo.
    echo Application started! Check system tray if window doesn't appear.
    timeout /t 3 >nul
) else (
    echo ERROR: VoiceRecorder_Pro.exe not found!
    echo Please ensure the VoiceRecorder_Pro folder exists.
    echo.
    pause
)
'''
    
    with open("dist/VoiceRecorder_Portable.bat", "w", encoding="utf-8") as f:
        f.write(launcher_content)
    
    # Create troubleshooting guide
    troubleshoot_content = '''# Voice Recorder Pro - Troubleshooting

## Common Issues and Solutions

### 1. "ModuleNotFoundError: No module named 'scipy._cyutility'"
This has been fixed in the latest build. If you still see this error:
- Delete the VoiceRecorder_Pro folder
- Re-extract/rebuild the application
- Run as Administrator if needed

### 2. Slow Startup
- First run takes longer (loading AI models)
- Subsequent runs should be faster
- Consider using the lightweight version for faster startup

### 3. Antivirus Warnings
- Large executables may trigger false positives
- Add the folder to antivirus exclusions
- The application is safe - it's just bundled with many libraries

### 4. Application Doesn't Start
- Check if it's running in system tray
- Try running VoiceRecorder_Pro.exe directly
- Check Windows Event Viewer for error details
- Run from command prompt to see error messages

### 5. Transcription Not Working
- Requires internet connection for first-time model download
- Models are ~1-2GB and download automatically
- Check firewall/proxy settings
- Ensure sufficient disk space

### 6. Recording Issues
- Check microphone permissions in Windows Settings
- Ensure microphone is not used by other applications
- Try running as Administrator

## Performance Tips
- Close other audio applications before recording
- Use SSD storage for better performance
- Ensure adequate RAM (4GB+ recommended for full version)

## Getting Help
- Check the README.txt for detailed instructions
- Verify system requirements are met
- Try the lightweight version if full version has issues
'''
    
    with open("dist/TROUBLESHOOTING.txt", "w", encoding="utf-8") as f:
        f.write(troubleshoot_content)

if __name__ == "__main__":
    sys.exit(main())