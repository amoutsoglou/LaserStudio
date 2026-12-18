# -*- mode: python ; coding: utf-8 -*-


a = Analysis(
    ['laser_studio.py'],
    pathex=[],
    binaries=[],
    datas=[('lang', 'lang'), ('ls_extras.py', '.'), ('ls_i18n.py', '.'), ('ls_machines.py', '.'), ('ls_theme.py', '.')],
    hiddenimports=['serial', 'serial.tools.list_ports', 'numpy', 'PIL', 'PIL.Image', 'PIL.ImageOps', 'PIL.ImageTk', 'cv2', 'shapely', 'shapely.ops', 'shapely.geometry', 'skimage', 'skimage.morphology', 'skimage.filters', 'matplotlib', 'matplotlib.font_manager', 'ezdxf', 'potrace', 'sv_ttk', 'ls_extras', 'ls_i18n', 'ls_machines', 'ls_theme'],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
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
    name='LaserStudio',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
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
