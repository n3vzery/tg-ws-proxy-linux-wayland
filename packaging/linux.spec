# -*- mode: python ; coding: utf-8 -*-

import os
import glob

from PyInstaller.utils.hooks import collect_submodules, collect_data_files

block_cipher = None

# Collect gi (PyGObject) submodules and data
gi_hiddenimports = collect_submodules('gi')
gi_datas = collect_data_files('gi')

# Collect GObject typelib files from the system
typelib_dirs = glob.glob('/usr/lib/*/girepository-1.0')
typelib_datas = []
for d in typelib_dirs:
    typelib_datas.append((d, 'gi_typelibs'))

# Explicitly collect Dbusmenu typelib and shared library (may be missed by glob)
dbusmenu_typelib_extra = []
dbusmenu_so_extra = []
for d in typelib_dirs:
    dbmenu_tl = os.path.join(d, 'Dbusmenu-0.4.typelib')
    if os.path.exists(dbmenu_tl):
        dbusmenu_typelib_extra.append(('gi_typelibs', dbmenu_tl, 'DATA'))
for lib_dir in glob.glob('/usr/lib/*/'):
    for so_name in ['libdbusmenu-glib.so.4', 'libdbusmenu-glib.so']:
        so_path = os.path.join(lib_dir, so_name)
        if os.path.exists(so_path):
            dbusmenu_so_extra.append(('', so_path, 'BINARY'))
            break

a = Analysis(
    [os.path.join(os.path.dirname(SPEC), os.pardir, 'linux.py')],
    pathex=[],
    binaries=dbusmenu_so_extra,
    datas=gi_datas + typelib_datas + dbusmenu_typelib_extra,
    hiddenimports=[
        'gi',
        '_gi',
        'gi.repository.GLib',
        'gi.repository.GObject',
        'gi.repository.Gtk',
        'gi.repository.Gdk',
        'gi.repository.Gio',
        'gi.repository.Adw',
        'gi.repository.AyatanaAppIndicator3',
        'gi.repository.Dbusmenu',
        'locale',
        'gettext',
        '_locale',
        'cryptography.hazmat.primitives.ciphers',
        'cryptography.hazmat.primitives.ciphers.algorithms',
        'cryptography.hazmat.primitives.ciphers.modes',
        'cryptography.hazmat.backends.openssl',
    ] + gi_hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        'PIL',
        'tkinter',
        'customtkinter',
        'pystray',
        'rumps',
    ],
    noarchive=False,
    cipher=block_cipher,
)

# Bundle icon as PNG for AppIndicator
icon_path = os.path.join(os.path.dirname(SPEC), os.pardir, 'icon.png')
if os.path.exists(icon_path):
    a.datas += [('icon.png', icon_path, 'DATA')]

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
