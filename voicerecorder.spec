# -*- mode: python ; coding: utf-8 -*-

block_cipher = None

a = Analysis(
    ['voiceRecorder_DS диктофон.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        'whisper',
        'torch',
        'torchaudio', 
        'sounddevice',
        'scipy.io.wavfile',
        'scipy._lib',
        'scipy._lib.messagestream',
        'scipy.sparse.csgraph._validation',
        'scipy.sparse._matrix',
        'scipy.special._ufuncs_cxx',
        'scipy.linalg.cython_blas',
        'scipy.linalg.cython_lapack',
        'scipy.integrate._ode',
        'scipy.integrate.lsoda',
        'scipy.integrate._dop',
        'scipy._lib._ccallback_c',
        'scipy.spatial.transform._rotation_groups',
        'win32gui',
        'keyboard',
        'numpy',
        'PyQt5.QtCore',
        'PyQt5.QtGui', 
        'PyQt5.QtWidgets'
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    icon=None,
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