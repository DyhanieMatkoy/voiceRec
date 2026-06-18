#!/usr/bin/env python3
"""
Fix the distribution package to ensure all launchers work correctly
"""
import os
import shutil

def fix_lightweight_launcher():
    """Fix the lightweight launcher to handle paths correctly"""
    
    launcher_content = '''@echo off
title Voice Recorder Pro - Launcher
color 0A
cls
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
echo Invalid choice, please try again.
goto start

:lightweight
echo.
echo Starting Lightweight Version...
cd /d "%~dp0\\lightweight"
if exist "voiceRecorder_lightweight.py" (
    echo Launching lightweight version...
    python voiceRecorder_lightweight.py
    if errorlevel 1 (
        echo.
        echo ERROR: Failed to start lightweight version.
        echo Make sure Python is installed and in your PATH.
        echo.
        pause
    )
) else (
    echo ERROR: Lightweight version not found!
    echo Expected file: %~dp0\\lightweight\\voiceRecorder_lightweight.py
    pause
)
goto end

:full
echo.
echo Starting Full Version...
cd /d "%~dp0\\full"
if exist "voiceRecorder_DS диктофон.py" (
    echo Checking Python installation...
    python --version >nul 2>&1
    if errorlevel 1 (
        echo ERROR: Python not found! Please install Python first.
        echo Download from: https://python.org
        pause
        goto end
    )
    echo Launching full version with AI transcription...
    python "voiceRecorder_DS диктофон.py"
    if errorlevel 1 (
        echo.
        echo ERROR: Failed to start full version.
        echo This might be due to missing dependencies.
        echo Try running setup first (option 3).
        echo.
        pause
    )
) else (
    echo ERROR: Full version not found!
    echo Expected file: %~dp0\\full\\voiceRecorder_DS диктофон.py
    echo Current directory: %CD%
    dir
    pause
)
goto end

:setup
echo.
echo Setting up Python environment...
echo.
echo Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found!
    echo Please install Python from https://python.org first.
    pause
    goto end
)

echo Installing lightweight dependencies...
cd /d "%~dp0\\lightweight"
if exist "requirements_light.txt" (
    pip install -r requirements_light.txt
) else (
    echo Warning: requirements_light.txt not found
)

echo.
echo Installing full dependencies...
cd /d "%~dp0"
if exist "requirements.txt" (
    pip install -r requirements.txt
    echo.
    echo Setup complete! You can now use both versions.
) else (
    echo Warning: requirements.txt not found
)
echo.
pause
goto end

:exit
exit /b 0

:end
echo.
echo Returning to main menu...
timeout /t 2 >nul
goto start
'''
    
    launcher_path = "VoiceRecorder_Pro_Distribution/Lightweight_Portable/VoiceRecorder_Launcher.bat"
    with open(launcher_path, "w", encoding="utf-8") as f:
        f.write(launcher_content)
    
    print(f"✅ Fixed launcher: {launcher_path}")

def create_quick_launchers():
    """Create individual quick launchers for each version"""
    
    # Quick lightweight launcher
    light_launcher = '''@echo off
title Voice Recorder Pro - Lightweight
echo Starting Lightweight Voice Recorder...
cd /d "%~dp0\\lightweight"
if exist "voiceRecorder_lightweight.py" (
    python voiceRecorder_lightweight.py
) else (
    echo ERROR: voiceRecorder_lightweight.py not found!
    pause
)
'''
    
    with open("VoiceRecorder_Pro_Distribution/Lightweight_Portable/Quick_Start_Lightweight.bat", "w", encoding="utf-8") as f:
        f.write(light_launcher)
    
    # Quick full launcher
    full_launcher = '''@echo off
title Voice Recorder Pro - Full Version
echo Starting Full Voice Recorder with AI...
echo.
echo Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python not found!
    echo Please install Python from https://python.org
    pause
    exit /b 1
)

cd /d "%~dp0\\full"
if exist "voiceRecorder_DS диктофон.py" (
    echo Launching application...
    python "voiceRecorder_DS диктофон.py"
) else (
    echo ERROR: voiceRecorder_DS диктофон.py not found!
    echo Current directory: %CD%
    dir
    pause
)
'''
    
    with open("VoiceRecorder_Pro_Distribution/Lightweight_Portable/Quick_Start_Full.bat", "w", encoding="utf-8") as f:
        f.write(full_launcher)
    
    print("✅ Created quick launchers")

def create_python_setup_script():
    """Create a dedicated Python setup script"""
    
    setup_script = '''@echo off
title Voice Recorder Pro - Python Setup
color 0E
cls
echo.
echo  ╔══════════════════════════════════════════════════════════════╗
echo  ║                 Python Environment Setup                     ║
echo  ╚══════════════════════════════════════════════════════════════╝
echo.

echo Step 1: Checking Python installation...
python --version >nul 2>&1
if errorlevel 1 (
    echo ❌ Python not found!
    echo.
    echo Please install Python 3.8+ from https://python.org
    echo Make sure to check "Add Python to PATH" during installation
    echo.
    echo After installing Python, run this script again.
    pause
    exit /b 1
) else (
    echo ✅ Python found:
    python --version
)

echo.
echo Step 2: Installing lightweight dependencies...
cd /d "%~dp0\\lightweight"
if exist "requirements_light.txt" (
    echo Installing from requirements_light.txt...
    pip install -r requirements_light.txt
    if errorlevel 1 (
        echo ⚠️ Some lightweight dependencies failed to install
    ) else (
        echo ✅ Lightweight dependencies installed
    )
) else (
    echo ⚠️ requirements_light.txt not found
)

echo.
echo Step 3: Installing full dependencies (this may take a while)...
cd /d "%~dp0"
if exist "requirements.txt" (
    echo Installing from requirements.txt...
    echo This includes AI libraries and may take 5-10 minutes...
    pip install -r requirements.txt
    if errorlevel 1 (
        echo ⚠️ Some full dependencies failed to install
        echo You can still use the lightweight version
    ) else (
        echo ✅ Full dependencies installed
    )
) else (
    echo ⚠️ requirements.txt not found
)

echo.
echo ═══════════════════════════════════════════════════════════════
echo Setup Complete!
echo.
echo You can now use:
echo - Lightweight version: Quick_Start_Lightweight.bat
echo - Full version: Quick_Start_Full.bat  
echo - Main launcher: VoiceRecorder_Launcher.bat
echo ═══════════════════════════════════════════════════════════════
echo.
pause
'''
    
    with open("VoiceRecorder_Pro_Distribution/Lightweight_Portable/Setup_Python.bat", "w", encoding="utf-8") as f:
        f.write(setup_script)
    
    print("✅ Created Python setup script")

def update_main_launcher():
    """Update the main distribution launcher"""
    
    main_launcher = '''@echo off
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
echo  [3] 🐍 Full Version ^(Python + AI libraries^)
echo  [4] 🔧 Setup Python Environment
echo  [5] 📚 View Documentation
echo  [6] Exit
echo.
set /p choice="Enter your choice (1-6): "

if "%choice%"=="1" goto portable
if "%choice%"=="2" goto lightweight
if "%choice%"=="3" goto full
if "%choice%"=="4" goto setup
if "%choice%"=="5" goto docs
if "%choice%"=="6" exit
echo Invalid choice, please try again.
goto start

:portable
echo.
echo Starting Portable Executable...
cd /d "%~dp0\\Portable_Executable"
if exist "VoiceRecorder_Launcher.bat" (
    call VoiceRecorder_Launcher.bat
) else (
    echo ERROR: Portable version not found!
    pause
)
goto end

:lightweight
echo.
echo Starting Lightweight Version...
cd /d "%~dp0\\Lightweight_Portable"
if exist "Quick_Start_Lightweight.bat" (
    call Quick_Start_Lightweight.bat
) else (
    echo ERROR: Lightweight version not found!
    pause
)
goto end

:full
echo.
echo Starting Full Version...
cd /d "%~dp0\\Lightweight_Portable"
if exist "Quick_Start_Full.bat" (
    call Quick_Start_Full.bat
) else (
    echo ERROR: Full version not found!
    pause
)
goto end

:setup
echo.
echo Opening Python Setup...
cd /d "%~dp0\\Lightweight_Portable"
if exist "Setup_Python.bat" (
    call Setup_Python.bat
) else (
    echo ERROR: Setup script not found!
    pause
)
goto end

:docs
echo.
echo Opening Documentation...
start explorer "%~dp0\\Documentation"
goto end

:end
echo.
pause
'''
    
    with open("VoiceRecorder_Pro_Distribution/START_HERE.bat", "w", encoding="utf-8") as f:
        f.write(main_launcher)
    
    print("✅ Updated main launcher")

def main():
    print("🔧 Fixing distribution package...")
    
    try:
        print("Step 1: Fixing lightweight launcher...")
        fix_lightweight_launcher()
        
        print("Step 2: Creating quick launchers...")
        create_quick_launchers()
        
        print("Step 3: Creating Python setup script...")
        create_python_setup_script()
        
        print("Step 4: Updating main launcher...")
        update_main_launcher()
        
        print("\n✅ Distribution package fixed!")
        print("📁 All launchers should now work correctly")
        print("🚀 Test with START_HERE.bat")
        
    except Exception as e:
        print(f"❌ Fix failed: {e}")
        import traceback
        traceback.print_exc()
        return 1
    
    return 0

if __name__ == "__main__":
    exit(main())