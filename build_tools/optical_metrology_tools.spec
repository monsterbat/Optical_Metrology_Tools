# -*- mode: python ; coding: utf-8 -*-
# PyInstaller spec for Optical Metrology Tools (PySide6 window).
# Build from the project folder:  python -m PyInstaller build_tools/optical_metrology_tools.spec

import glob
import os

spec_root = os.path.abspath(os.path.join(SPECPATH, '..'))

# JMP scripts: opened in JMP and used as templates by src/io/jsl_scripts.py
jsl_files = [(p, 'scripts/jsl') for p in sorted(glob.glob(os.path.join(spec_root, 'scripts', 'jsl', '*.jsl')))]

a = Analysis(
    [os.path.join(spec_root, 'app', 'main_qt.py')],
    pathex=[spec_root],
    binaries=[],
    datas=jsl_files,
    hiddenimports=[
        # imported inside functions, listed so the build does not depend on how PyInstaller scans them
        'src.qt.main_window',
        'src.qt.theme',
        'src.qt.report_window',
        'src.qt.jmp_dialogs',
        'src.qt.drive_dialog',
        'gdown',
        'matplotlib.backends.backend_qtagg',
        'matplotlib.backends.backend_agg',
        'matplotlib.backends.backend_pdf',
        'scipy.special',
        'scipy.optimize',
        'scipy.stats',
        'openpyxl',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', '_tkinter', 'seaborn'],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Optical Metrology Tools',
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
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name='Optical Metrology Tools',
)

app = BUNDLE(
    coll,
    name='Optical Metrology Tools.app',
    icon=None,
    bundle_identifier='com.monsterbat.opticalmetrologytools',
    info_plist={
        'CFBundleName': 'Optical Metrology Tools',
        'CFBundleDisplayName': 'Optical Metrology Tools',
        'CFBundleShortVersionString': '1.0.0',
        'CFBundleVersion': '1.0.0',
        'NSPrincipalClass': 'NSApplication',
        'NSHighResolutionCapable': True,
    },
)
