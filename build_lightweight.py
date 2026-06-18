#!/usr/bin/env python3
"""
Build script for creating lightweight portable executable of Voice Recorder
This version excludes heavy AI dependencies for faster startup and smaller size
"""
import os
import sys
import subprocess
import shutil

def create_lightweight_version():
    """Create a lightweight version without AI dependencies"""
    
    # Read the original file
    with open("voiceRecorder_DS диктофон.py", "r", encoding="utf-8") as f:
        content = f.read()
    
    # Create lightweight version
    lightweight_content = content.replace(
        "WHISPER_AVAILABLE = True",
        "WHISPER_AVAILABLE = False"
    ).replace(
        "try:\n    import whisper\n    WHISPER_AVAILABLE = True\nexcept ImportError:\n    WHISPER_AVAILABLE = False",
        "# Whisper disabled in lightweight build\nWHISPER_AVAILABLE = False"
    )
    
    # Write lightweight version
    with open("voiceRecorder_lightweight.py", "w", encoding="utf-8") as f:
        f.write(lightweight_content)
    
    return "voiceRecorder_lightweight.py"

def create_portable_package():
    """Create portable package with both versions"""
    
    # Create package structure
    os.makedirs("VoiceRecorder_Portable", exist_ok=True)
    os.makedirs("VoiceRecorder_Portable/lightweight", exist_ok=True)
    os.makedirs("VoiceRecorder_Portable/full", exist_ok=True)
    
    # Copy source files
    shutil.copy2("voiceRecorder_DS диктофон.py", "VoiceRecorder_Portable/full/")
    shutil.copy2("transcribe.py", "VoiceRecorder_Portable/full/")
    shutil.copy2("requirements.txt", "VoiceRecorder_Portable/")
    
    # Create lightweight version
    lightweight_file = create_lightweight_version()
    shutil.copy2(lightweight_file, "VoiceRecorder_Portable/lightweight/")
    
    # Create requirements for lightweight version
    lightweight_reqs = """PyQt5>=5.15.0
sounddevice>=0.4.0
numpy>=1.21.0
scipy>=1.7.0
keyboard>=0.13.0
pywin32>=227"""
    
    with open("VoiceRecorder_Portable/lightweight/requirements_light.txt", "w") as f:
        f.write(lightweight_reqs)
    
    # Create launchers
    create_launchers()
    
    # Create documentation
    create_portable_docs()

def create_launchers():
    """Create launcher scripts"""
    
    # Main launcher
    main_launcher = '''@echo off
title Voice Recorder Pro - Launcher
color 0A
echo.
echo  ╔══════════════════════════════════════════════════════════════╗
echo  ║                    Voice Recorder Pro                        ║
echo  ║                     Portable Edition                         ║
echo  ╚══════════════════════════════════════════════════════════════╝
echo.
echo  Choose your version:
echo.
echo  [1] Lightweight Version (Fast startup, no AI transcription)
echo  [2] Full Version (AI transcription, requires Python setup)
echo  [3] Setup Python Environment
echo  [4] Exit
echo.
set /p choice="Enter your choice (1-4): "

if "%choice%"=="1" goto lightweight
if "%choice%"=="2" goto full
if "%choice%"=="3" goto setup
if "%choice%"=="4" goto exit
goto main

:lightweight
echo.
echo Starting Lightweight Version...
cd lightweight
if exist "voiceRecorder_lightweight.py" (
    python voiceRecorder_lightweight.py
) else (
    echo ERROR: Lightweight version not found!
    pause
)
goto end

:full
echo.
echo Starting Full Version...
cd full
if exist "voiceRecorder_DS диктофон.py" (
    python "voiceRecorder_DS диктофон.py"
) else (
    echo ERROR: Full version not found!
    pause
)
goto end

:setup
echo.
echo Setting up Python environment...
echo Installing lightweight dependencies...
cd lightweight
pip install -r requirements_light.txt
echo.
echo Installing full dependencies...
cd ../
pip install -r requirements.txt
echo.
echo Setup complete!
pause
goto end

:exit
exit

:end
echo.
echo Application closed.
pause
'''
    
    with open("VoiceRecorder_Portable/VoiceRecorder_Launcher.bat", "w", encoding="utf-8") as f:
        f.write(main_launcher)
    
    # Quick lightweight launcher
    light_launcher = '''@echo off
title Voice Recorder Pro - Lightweight
cd /d "%~dp0\\lightweight"
python voiceRecorder_lightweight.py
'''
    
    with open("VoiceRecorder_Portable/Quick_Start_Lightweight.bat", "w", encoding="utf-8") as f:
        f.write(light_launcher)

def create_portable_docs():
    """Create documentation for portable version"""
    
    readme = '''# Voice Recorder Pro - Portable Edition

## Quick Start Options

### Option 1: Lightweight Version (Recommended for most users)
- Double-click "Quick_Start_Lightweight.bat"
- Fast startup, small memory footprint
- All recording features included
- No AI transcription (use external tools if needed)

### Option 2: Full Version (Advanced users)
- Use "VoiceRecorder_Launcher.bat" and select option 2
- Includes AI-powered transcription
- Requires Python setup and larger dependencies
- First-time setup may take several minutes

### Option 3: Manual Setup
1. Install Python 3.8+ from python.org
2. Run setup option in launcher or manually:
   ```
   pip install -r requirements.txt
   ```
3. Run the application

## Features

### Core Features (Both Versions)
- High-quality voice recording (WAV format)
- Global hotkeys (Ctrl+Alt+R/P/S)
- System tray integration
- Automatic silence detection
- Window title in filename
- Pause/resume functionality

### Full Version Additional Features
- AI speech-to-text transcription
- Multiple audio format support for transcription
- Automatic subtitle generation

## System Requirements
- Windows 10/11 (64-bit recommended)
- Python 3.8+ (for source version)
- Microphone
- 100MB free space (lightweight) / 2GB+ (full with AI models)

## File Structure
```
VoiceRecorder_Portable/
├── VoiceRecorder_Launcher.bat      # Main launcher with options
├── Quick_Start_Lightweight.bat     # Direct lightweight launcher
├── requirements.txt                 # Full version dependencies
├── README.txt                       # This file
├── lightweight/
│   ├── voiceRecorder_lightweight.py
│   └── requirements_light.txt
└── full/
    ├── voiceRecorder_DS диктофон.py
    └── transcribe.py
```

## Troubleshooting

### Python Not Found
- Install Python from python.org
- Make sure "Add to PATH" is checked during installation
- Restart command prompt after installation

### Permission Errors
- Run as Administrator if needed
- Check antivirus exclusions

### Slow Performance (Full Version)
- Use lightweight version for better performance
- AI models download on first transcription (1-2GB)

## Performance Comparison

| Feature | Lightweight | Full Version |
|---------|-------------|--------------|
| Startup Time | <2 seconds | 5-15 seconds |
| Memory Usage | ~50MB | ~500MB+ |
| File Size | ~20MB deps | ~2GB+ deps |
| Transcription | No | Yes (AI) |
| Recording Quality | Same | Same |

Choose the version that best fits your needs!
'''
    
    with open("VoiceRecorder_Portable/README.txt", "w", encoding="utf-8") as f:
        f.write(readme)

def main():
    print("🔨 Creating Voice Recorder Portable Package...")
    
    # Clean previous builds
    if os.path.exists("VoiceRecorder_Portable"):
        shutil.rmtree("VoiceRecorder_Portable")
    
    try:
        create_portable_package()
        print("✅ Portable package created successfully!")
        print("📁 Package location: VoiceRecorder_Portable/")
        print("🚀 Run VoiceRecorder_Launcher.bat to start")
        print("\n📋 Package includes:")
        print("   - Lightweight version (fast, no AI)")
        print("   - Full version (with AI transcription)")
        print("   - Setup scripts and documentation")
        
    except Exception as e:
        print(f"❌ Build failed: {e}")
        return 1
    
    return 0

if __name__ == "__main__":
    sys.exit(main())