# -*- mode: python ; coding: utf-8 -*-

import os
import glob

import certifi

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

block_cipher = None

certifi_cafile = certifi.where()

# Collect gi (PyGObject) submodules and data
gi_hiddenimports = collect_submodules('gi')
gi_datas = collect_data_files('gi')

# Collect pystray and PIL submodules
pystray_hiddenimports = collect_submodules('pystray')
pil_hiddenimports = collect_submodules('PIL')

# Collect GObject typelib files from the system
typelib_dirs = glob.glob('/usr/lib/*/girepository-1.0')
typelib_datas = []
for d in typelib_dirs:
    typelib_datas.append((d, 'gi_typelibs'))

a = Analysis(
    [os.path.join(os.path.dirname(SPEC), os.pardir, 'linux.py')],
    pathex=[],
    binaries=[],
    datas=gi_datas + typelib_datas,
    hiddenimports=[
        'httpx',
        'h2',
        'certifi',
        'pystray',
        'pystray._appindicator',
        'gi',
        '_gi',
        'gi.repository.GLib',
        'gi.repository.GObject',
        'gi.repository.Gtk',
        'gi.repository.Gdk',
        'gi.repository.Gio',
        'gi.repository.Adw',
        'gi.repository.AyatanaAppIndicator3',
        'gi.repository.AppIndicator3',
        'locale',
        'gettext',
        '_locale',
        'multiprocessing',
        'proxy._aes',
        'proxy.pool',
        'cryptography.hazmat.primitives.ciphers',
        'cryptography.hazmat.primitives.ciphers.algorithms',
        'cryptography.hazmat.primitives.ciphers.modes',
        'cryptography.hazmat.backends.openssl',
    ] + gi_hiddenimports + pystray_hiddenimports + pil_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'tkinter',
        'customtkinter',
        'rumps',
    ],
    noarchive=False,
    cipher=block_cipher,
)

# Bundle icon as PNG for AppIndicator
icon_path = os.path.join(os.path.dirname(SPEC), os.pardir, 'icon.png')
if os.path.exists(icon_path):
    a.datas += [('icon.png', icon_path, 'DATA')]

# Bundle the certifi CA bundle where httpx looks for it
a.datas += [('certifi/cacert.pem', certifi_cafile, 'DATA')]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='TgWsProxy',
    debug=False,
    bootloader_ignore_signals=False,
    strip=True,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
