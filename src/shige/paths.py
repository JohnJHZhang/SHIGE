"""资源定位工具：源码运行与 PyInstaller 打包（macOS .app / Windows 单文件）都能找到资源。

PyInstaller 的 sys._MEIPASS 在不同平台指向不同目录：
- Windows 单文件：临时解压目录
- macOS BUNDLE：Contents/Frameworks
另外 macOS 上 datas 也可能落在 Contents/Resources，因此逐个候选探测。
"""

from __future__ import annotations

import sys
from pathlib import Path


def resource_path(*parts: str) -> Path:
    """返回 resources/ 下的资源路径，找不到时返回最可能的候选路径。"""
    rel = Path(*parts) if parts else Path()
    candidates: list[Path] = []

    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        base = Path(meipass)
        candidates.append(base / "resources" / rel)
        candidates.append(base / rel)

    if getattr(sys, "frozen", False):
        exe = Path(sys.executable).resolve()
        # macOS .app：exe 在 Contents/MacOS/，资源可能在 Contents/Resources 或 Contents/Frameworks
        contents = exe.parent.parent
        candidates.append(contents / "Resources" / "resources" / rel)
        candidates.append(contents / "Resources" / rel)
        candidates.append(contents / "Frameworks" / "resources" / rel)
        candidates.append(exe.parent / "resources" / rel)

    # 源码运行：src/shige/paths.py -> 项目根
    candidates.append(Path(__file__).resolve().parents[2] / "resources" / rel)

    for cand in candidates:
        if cand.exists():
            return cand
    return candidates[0]


def app_icon_file() -> Path | None:
    """窗口图标文件（.ico 优先用于 Windows，png 用于其它平台）。"""
    if sys.platform.startswith("win"):
        ico = resource_path("app.ico")
        if ico.exists():
            return ico
    png = resource_path("icons", "logo_256.png")
    return png if png.exists() else None
