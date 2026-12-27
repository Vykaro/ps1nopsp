# -*- mode: python ; coding: utf-8 -*-
# PS1noPSP — criado pela Teto 💖
from PyInstaller.utils.hooks import collect_all

datas = [('ps1nopsp_logo.png', '.'), ('bundle', 'bundle')]
binaries = []
hiddenimports = []

# Dependências do pop-fe (importadas dinamicamente via runpy, por isso
# precisam ser declaradas explicitamente aqui).
for pkg in ('PIL', 'pycdlib', 'requests', 'Crypto', 'PyPDF2', 'rarfile'):
    pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
    datas += pkg_datas
    binaries += pkg_binaries
    hiddenimports += pkg_hidden

a = Analysis(
    ['ps1nopsp_gui.py'],
    pathex=[],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['yt_dlp', 'cv2', 'numpy', 'scipy'],
    noarchive=False,
    optimize=0,
)
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='PS1noPSP',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=['PS1noPSP.png'],
)
