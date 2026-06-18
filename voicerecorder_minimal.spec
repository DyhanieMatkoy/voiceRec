# -*- mode: python ; coding: utf-8 -*-

import sys
from PyInstaller.building.build_main import Analysis, PYZ, EXE, COLLECT

block_cipher = None

# Minimal analysis focusing on core dependencies
a = Analysis(
    ['voiceRecorder_DS диктофон.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        # Core PyQt5
        'PyQt5.QtCore',
        'PyQt5.QtGui', 
        'PyQt5.QtWidgets',
        'PyQt5.sip',
        
        # Audio
        'sounddevice',
        'sounddevice._sounddevice',
        
        # Basic numpy/scipy (minimal)
        'numpy',
        'numpy.core',
        'numpy.core._multiarray_umath',
        'numpy.core._multiarray_tests',
        'numpy.linalg',
        'numpy.fft',
        'numpy.random',
        
        # Essential scipy only
        'scipy.io',
        'scipy.io.wavfile',
        'scipy._lib',
        'scipy._lib.messagestream',
        
        # Windows specific
        'win32gui',
        'win32api',
        'win32con',
        'pywintypes',
        'pythoncom',
        
        # Keyboard
        'keyboard',
        'keyboard._keyboard_event',
        'keyboard._canonical_names',
        
        # Whisper (optional, will fail gracefully if not available)
        'whisper',
        'torch',
    ],
    hookspath=['hooks'],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Exclude heavy/problematic modules
        'matplotlib',
        'pandas',
        'IPython',
        'jupyter',
        'notebook',
        'tkinter',
        'PIL',
        'cv2',
        'sklearn',
        'tensorflow',
        'keras',
        # Exclude problematic scipy modules
        'scipy.sparse.csgraph',
        'scipy.spatial.distance',
        'scipy.optimize',
        'scipy.interpolate',
        'scipy.signal',
        'scipy.stats',
        'scipy.ndimage',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='VoiceRecorder_Pro',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='VoiceRecorder_Pro',
)
