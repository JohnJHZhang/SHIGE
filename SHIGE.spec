# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller 打包配置（拾格 · SHIGE，macOS + Windows 通用）。

要点：
1. bundle identifier 为 com.johnjhzhang.shige，版本号从 version.py 读取。
2. 内置浏览器插件（src/shige/extension）与图标资源（resources）整体打进应用。
3. 排除未使用的重依赖，控制产物体积。
"""

import sys
from pathlib import Path

# SPECPATH 已指向 spec 文件所在目录，不要再取一次 parent
ROOT = Path(SPECPATH)
sys.path.insert(0, str(ROOT / "src"))
from shige.version import (  # noqa: E402
    __app_file__,
    __bundle_id__,
    __version__,
)

APP_NAME = __app_file__      # .app 文件名：拾格 SHIGE.app
EXE_NAME = "SHIGE"           # 可执行文件名 / Windows exe 名

# 项目里没用到的重量级包，全部排除
EXCLUDES = [
    "numpy", "setuptools", "pkg_resources", "pip", "wheel",
    "pytest", "unittest", "pydoc", "doctest", "pdb",
    "matplotlib", "scipy", "pandas", "PyQt5", "PySide2",
    "IPython", "jedi", "lib2to3", "distutils",
]

# 资源：图标 + 内置扩展（保持 resources/... 目录结构）
datas = []
for icon in ("app.icns", "app.ico"):
    p = ROOT / "resources" / icon
    if p.exists():
        datas.append((str(p), "resources"))
icons_dir = ROOT / "resources" / "icons"
if icons_dir.is_dir():
    datas.append((str(icons_dir), "resources/icons"))
ext_dir = ROOT / "src" / "shige" / "extension"
if ext_dir.is_dir():
    datas.append((str(ext_dir), "resources/extension"))

a = Analysis(
    ["main.py"],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=["bs4", "soupsieve", "PIL._tkinter_finder"],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUDES,
    noarchive=False,
    optimize=1,
)

pyz = PYZ(a.pure)

IS_MAC = sys.platform == "darwin"

if IS_MAC:
    # macOS：onedir + BUNDLE，产出 .app
    exe = EXE(
        pyz,
        a.scripts,
        [],
        exclude_binaries=True,
        name=EXE_NAME,
        debug=False,
        bootloader_ignore_signals=False,
        strip=False,
        upx=False,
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
        upx=False,
        upx_exclude=[],
        name=EXE_NAME,
    )

    app = BUNDLE(
        coll,
        name=f"{APP_NAME}.app",
        icon=str(ROOT / "resources" / "app.icns") if (ROOT / "resources" / "app.icns").exists() else None,
        bundle_identifier=__bundle_id__,
        version=__version__,
        info_plist={
            "CFBundleName": "SHIGE",
            "CFBundleDisplayName": "拾格 · SHIGE",
            "CFBundleShortVersionString": __version__,
            "CFBundleVersion": __version__,
            "NSHighResolutionCapable": True,
            "NSRequiresAquaSystemAppearance": False,
            "LSMinimumSystemVersion": "11.0",
            "LSApplicationCategoryType": "public.app-category.utilities",
            "NSHumanReadableCopyright": "Copyright © 2026 JohnJHZhang",
        },
    )
else:
    # Windows：单文件 exe，产出 dist/SHIGE.exe
    exe = EXE(
        pyz,
        a.scripts,
        a.binaries,
        a.datas,
        [],
        name=EXE_NAME,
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
        icon=str(ROOT / "resources" / "app.ico") if (ROOT / "resources" / "app.ico").exists() else None,
    )
