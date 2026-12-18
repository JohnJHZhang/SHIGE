"""入口脚本，PyInstaller 从这里启动。"""

from __future__ import annotations

import sys
from pathlib import Path

# 允许 `python main.py` 直接运行时找到包
sys.path.insert(0, str(Path(__file__).resolve().parent / "src"))

from shige.app import run  # noqa: E402

if __name__ == "__main__":
    run()
