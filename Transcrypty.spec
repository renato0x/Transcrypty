# -*- mode: python ; coding: utf-8 -*-

import os
import sys

_spec_dir = globals().get('SPECPATH') or os.getcwd()
if _spec_dir not in sys.path:
    sys.path.insert(0, _spec_dir)

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

from version import VERSION

block_cipher = None

datas = [('style.qss', '.')]
if os.path.exists('logo.ico'):
    datas.append(('logo.ico', '.'))
if os.path.exists('logo.png'):
    datas.append(('logo.png', '.'))
datas += collect_data_files('onnx_asr')

hiddenimports = list(collect_submodules('onnx_asr'))
if sys.platform == 'darwin':
    hiddenimports += [
        'pynput.keyboard._darwin',
        'pynput.mouse._darwin',
        'Quartz',
        'AppKit',
        'ApplicationServices',
    ]
elif sys.platform.startswith('linux'):
    hiddenimports += [
        'pynput.keyboard._xorg',
        'pynput.mouse._xorg',
        'Xlib',
    ]

a = Analysis(
    ['transcrypty.py'],
    pathex=[],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'PyQt6',
        'torch',
        'transformers',
        'scipy',
        'sympy',
        'jinja2',
        'tensorflow',
        'tensorboard',
        'matplotlib',
        'networkx',
        'pandas',
        'numpy.testing',
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)
pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe_icon = None
if sys.platform == 'win32' and os.path.exists('logo.ico'):
    exe_icon = 'logo.ico'
elif sys.platform == 'darwin' and os.path.exists('logo.icns'):
    exe_icon = 'logo.icns'

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='Transcrypty',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=(sys.platform == 'win32'),
    console=False,
    icon=exe_icon,
)
coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=(sys.platform == 'win32'),
    upx_exclude=[],
    name='Transcrypty',
)

if sys.platform == 'darwin':
    app = BUNDLE(
        coll,
        name='Transcrypty.app',
        icon='logo.icns' if os.path.exists('logo.icns') else None,
        bundle_identifier='com.renato0x.transcrypty',
        info_plist={
            'LSUIElement': True,
            'NSMicrophoneUsageDescription': (
                'Transcrypty needs microphone access to transcribe your speech locally.'
            ),
            'CFBundleShortVersionString': VERSION,
            'CFBundleVersion': VERSION,
            'NSHighResolutionCapable': True,
        },
    )
