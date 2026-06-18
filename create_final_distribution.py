#!/usr/bin/env python3
"""
Create final comprehensive distribution package
"""
import os
import sys
import subprocess
import shutil
import zipfile

def create_distribution_package():
    """Create a complete distribution package with multiple options"""
    
    print("📦 Creating comprehensive Voice Recorder distribution...")
    
    # Create main distribution folder
    dist_name = "VoiceRecorder_Pro_Distribution"
    if os.path.exists(dist_name):
        shutil.rmtree(dist_name)
    
    os.makedirs(dist_name)
    os.makedirs(f"{dist_name}/Portable_Executable")
    os.makedirs(f"{dist_name}/Python_Source")
    os.makedirs(f"{dist_name}/Documentation")
    
    # Copy portable executable (no-AI version that works)
    if os.path.exists("dist/VoiceRecorder_NoAI"):
        shutil.copytree("dist/VoiceRecorder_NoAI", f"{dist_name}/Portable_Executable/VoiceRecorder_NoAI")
    
    if os.path.exists("dist/VoiceRecorder_Launcher.bat"):
        shutil.copy2("dist/VoiceRecorder_Launcher.bat", f"{dist_name}/Portable_Executable/")
    
    if os.path.exists("dist/TROUBLESHOOTING.txt"):
        shutil.copy2("dist/TROUBLESHOOTING.txt", f"{dist_name}/Portable_Executable/")
    
    # Copy Python source version
    source_files = [
        "voiceRecorder_DS диктофон.py",
        "transcribe.py", 
        "requirements.txt",
        "voiceRecorder_no_ai.py"
    ]
    
    for file in source_files:
        if os.path.exists(file):
            shutil.copy2(file, f"{dist_name}/Python_Source/")
    
    # Copy lightweight portable package
    if os.path.exists("VoiceRecorder_Portable"):
        shutil.copytree("VoiceRecorder_Portable", f"{dist_name}/Lightweight_Portable")
    
    # Copy documentation
    doc_files = [
        "README_VoiceRecorder.md",
        "DEPLOYMENT_GUIDE.md"
    ]
    
    for file in doc_files:
        if os.path.exists(file):
            shutil.copy2(file, f"{dist_name}/Documentation/")
    
    # Create main README
    create_main_readme(dist_name)
    
    # Create quick start scripts
    create_quick_start_scripts(dist_name)
    
    print(f"✅ Distribution package created: {dist_name}/")
    
    # Create ZIP archive
    create_zip_archive(dist_name)

def create_main_readme(dist_name):
    """Create main README for the distribution"""
    
    readme_content = '''# Voice Recorder Pro - Complete Distribution Package

## 🚀 QUICK START (Recommended)

### Option 1: Portable Executable (No Installation Required)
1. Go to `Portable_Executable/` folder
2. Run `VoiceRecorder_Launcher.bat`
3. Choose "No-AI Version" for maximum stability
4. Start recording with Ctrl+Alt+R

**✅ PROS:** No Python installation needed, works immediately
**❌ CONS:** No AI transcription, larger file size

### Option 2: Lightweight Portable (Python Required)
1. Install Python 3.8+ from python.org
2. Go to `Lightweight_Portable/` folder  
3. Run `Quick_Start_Lightweight.bat`
4. Fast startup, small footprint

**✅ PROS:** Fast, small, includes basic transcription
**❌ CONS:** Requires Python installation

### Option 3: Full Python Source (Advanced Users)
1. Install Python 3.8+ from python.org
2. Go to `Python_Source/` folder
3. Run: `pip install -r requirements.txt`
4. Run: `python "voiceRecorder_DS диктофон.py"`

**✅ PROS:** Full AI transcription, all features, customizable
**❌ CONS:** Complex setup, large dependencies

## 📁 Package Contents

```
VoiceRecorder_Pro_Distribution/
├── 🚀 START_HERE.bat                    # Quick launcher
├── 📖 README.txt                        # This file
├── 
├── 📦 Portable_Executable/              # Ready-to-run version
│   ├── VoiceRecorder_Launcher.bat       # Main launcher
│   ├── VoiceRecorder_NoAI/              # Stable executable
│   └── TROUBLESHOOTING.txt              # Help guide
│
├── 🐍 Python_Source/                    # Source code version
│   ├── voiceRecorder_DS диктофон.py     # Full version
│   ├── voiceRecorder_no_ai.py           # Lightweight version
│   ├── transcribe.py                    # Standalone transcription
│   └── requirements.txt                 # Dependencies
│
├── ⚡ Lightweight_Portable/             # Hybrid approach
│   ├── VoiceRecorder_Launcher.bat       # Multi-option launcher
│   ├── lightweight/                     # Fast version
│   └── full/                           # Full version
│
└── 📚 Documentation/                    # Detailed guides
    ├── README_VoiceRecorder.md          # User manual
    └── DEPLOYMENT_GUIDE.md              # Technical details
```

## 🎯 Which Version Should I Use?

### For Most Users: Portable Executable
- **Use if:** You want it to "just work" without setup
- **Best for:** Quick recordings, daily use, non-technical users
- **Features:** Recording, hotkeys, silence detection, system tray

### For Python Users: Lightweight Portable  
- **Use if:** You have Python and want balance of features/performance
- **Best for:** Developers, users who want some transcription
- **Features:** All recording features + basic transcription

### For Power Users: Full Python Source
- **Use if:** You want all features and don't mind complex setup
- **Best for:** Heavy transcription use, customization needs
- **Features:** Everything + full AI transcription + customization

## 🔧 Troubleshooting

### "scipy._cyutility" Error - SOLVED! ✅
- **Solution:** Use the Portable Executable (No-AI version)
- **Why:** Completely avoids problematic scipy dependencies
- **Alternative:** Use Lightweight Portable version

### Application Won't Start
1. Try different versions (Portable → Lightweight → Full)
2. Run as Administrator
3. Check antivirus exclusions
4. Read TROUBLESHOOTING.txt in each folder

### No Transcription Available
- **Portable Executable:** No transcription (by design for stability)
- **Lightweight:** Basic transcription available
- **Full Source:** Complete AI transcription with Whisper

## 📋 System Requirements

**Minimum (Portable Executable):**
- Windows 10/11 (64-bit)
- Microphone
- 100MB free space

**Recommended (Full Features):**
- Windows 10/11 (64-bit) 
- Python 3.8+
- 4GB RAM
- 2GB free space (for AI models)
- Internet connection (first transcription only)

## 🎤 Core Features (All Versions)

- **High-Quality Recording:** 44.1kHz WAV files
- **Global Hotkeys:** Ctrl+Alt+R (record), Ctrl+Alt+P (pause), Ctrl+Alt+S (stop)
- **Smart Filenames:** Includes timestamp and active window title
- **System Tray:** Minimizes to tray with notifications
- **Silence Detection:** Auto-pause on prolonged silence (configurable)
- **Pause/Resume:** Full control over recording sessions

## 🤖 AI Features (Source Versions Only)

- **Speech-to-Text:** Powered by OpenAI Whisper
- **Multiple Formats:** Supports WAV, MP3, M4A, FLAC, OGG
- **File Dialog:** Choose any audio file for transcription
- **Auto-Save:** Results saved as .txt files
- **Progress Indication:** Visual feedback during processing

## 🆘 Getting Help

1. **Check TROUBLESHOOTING.txt** in each version folder
2. **Try different versions** if one doesn't work
3. **Read Documentation/** for detailed guides
4. **Start with Portable Executable** for guaranteed compatibility

---

**Made with ❤️ for seamless voice recording and transcription**
'''
    
    with open(f"{dist_name}/README.txt", "w", encoding="utf-8") as f:
        f.write(readme_content)

def create_quick_start_scripts(dist_name):
    """Create quick start scripts"""
    
    # Main launcher
    main_script = '''@echo off
title Voice Recorder Pro - Distribution Launcher
color 0A
cls

echo.
echo  ╔══════════════════════════════════════════════════════════════╗
echo  ║                    Voice Recorder Pro                        ║
echo  ║                  Distribution Package                        ║
echo  ╚══════════════════════════════════════════════════════════════╝
echo.
echo  Choose your preferred version:
echo.
echo  [1] 🚀 Portable Executable ^(Recommended - No setup required^)
echo  [2] ⚡ Lightweight Portable ^(Python required^)  
echo  [3] 🐍 Full Python Source ^(Advanced users^)
echo  [4] 📚 View Documentation
echo  [5] Exit
echo.
set /p choice="Enter your choice (1-5): "

if "%choice%"=="1" goto portable
if "%choice%"=="2" goto lightweight
if "%choice%"=="3" goto source
if "%choice%"=="4" goto docs
if "%choice%"=="5" exit
goto start

:portable
echo.
echo Starting Portable Executable...
cd "Portable_Executable"
if exist "VoiceRecorder_Launcher.bat" (
    call VoiceRecorder_Launcher.bat
) else (
    echo ERROR: Portable version not found!
    pause
)
goto end

:lightweight
echo.
echo Starting Lightweight Portable...
cd "Lightweight_Portable"
if exist "VoiceRecorder_Launcher.bat" (
    call VoiceRecorder_Launcher.bat
) else (
    echo ERROR: Lightweight version not found!
    pause
)
goto end

:source
echo.
echo Opening Python Source folder...
echo Please follow instructions in Python_Source folder
start explorer "Python_Source"
goto end

:docs
echo.
echo Opening Documentation...
start explorer "Documentation"
goto end

:end
echo.
pause
'''
    
    with open(f"{dist_name}/START_HERE.bat", "w", encoding="utf-8") as f:
        f.write(main_script)

def create_zip_archive(dist_name):
    """Create ZIP archive of the distribution"""
    
    zip_name = f"{dist_name}.zip"
    
    print(f"📦 Creating ZIP archive: {zip_name}")
    
    with zipfile.ZipFile(zip_name, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(dist_name):
            for file in files:
                file_path = os.path.join(root, file)
                arc_path = os.path.relpath(file_path, os.path.dirname(dist_name))
                zipf.write(file_path, arc_path)
    
    print(f"✅ ZIP archive created: {zip_name}")
    print(f"📊 Archive size: {os.path.getsize(zip_name) / (1024*1024):.1f} MB")

def main():
    try:
        create_distribution_package()
        print("\n🎉 Complete distribution package ready!")
        print("📁 Users can now choose the version that works best for them")
        print("🚀 The portable executable solves all scipy dependency issues")
        return 0
    except Exception as e:
        print(f"❌ Distribution creation failed: {e}")
        return 1

if __name__ == "__main__":
    sys.exit(main())