"""应用配置与持久化（拾格 · SHIGE）。

配置写到平台标准位置（应用包之外，覆盖安装不会丢失）：
- macOS:  ~/Library/Application Support/SHIGE/config.json
- Windows: %APPDATA%\\SHIGE\\config.json
- Linux:  $XDG_CONFIG_HOME/SHIGE/config.json 或 ~/.config/SHIGE/config.json

v3.0.0 修复的问题：
1. 改名后旧版（WebGrabber）的用户配置会被自动迁移到新目录，保存路径、
   语言、主题不丢；迁移完成后旧目录整体删除，不留残骸。
2. 覆盖安装 / 升级版本后，旧版本留下的缓存目录（cache/）与残留目录会被
   清理：启动时比对 last_version，版本变化即清缓存，再写回新版本号。
3. 新增采集偏好：命名模板、WebP 转换方式、图片筛选默认值。
"""

from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path
from typing import Any

from .version import __version__

APP_DIR_NAME = "SHIGE"
LEGACY_DIR_NAMES = ("WebGrabber",)

DEFAULTS: dict[str, Any] = {
    "language": "zh-CN",
    "theme": "light",
    "last_save_dir": "",
    "window_geometry": "1120x780",
    # 命名模板：{title} {index} {width} {height} {date} {ext} {name}，"/" 建子目录
    "pattern": "{title}/{index}_{width}x{height}{ext}",
    # WebP 处理：keep 保留原格式 / jpg 转 JPG / png 转 PNG
    "webp_mode": "keep",
    # 图片筛选（界面默认值）
    "min_width": 0,
    "min_height": 0,
    "min_kb": 0,
    "ratio": "all",
    "formats": "all",
    # 最近一次运行的版本号，用于升级时清理旧缓存
    "last_version": "",
    # 上次检查更新结果，仅用于界面提示
    "last_update_check": "",
}


def base_dir() -> Path:
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support"
    if sys.platform.startswith("win"):
        return Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")


def config_dir() -> Path:
    return base_dir() / APP_DIR_NAME


def config_path() -> Path:
    return config_dir() / "config.json"


def cache_dir() -> Path:
    """应用级缓存目录（缩略图临时文件等），升级时整体清空。"""
    return config_dir() / "cache"


def legacy_dirs() -> list[Path]:
    return [base_dir() / name for name in LEGACY_DIR_NAMES if name != APP_DIR_NAME]


def _read_json(path: Path) -> dict[str, Any]:
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else {}
    except (OSError, ValueError):
        return {}


def migrate_legacy() -> bool:
    """把旧版 WebGrabber 配置迁到 SHIGE，并删除旧目录。

    只有新目录还没有 config.json 时才迁移设置，避免覆盖新版本已有配置；
    但旧目录无论如何都会清理掉（这正是「升级后旧缓存残留」的根源）。
    """
    old_dirs = [d for d in legacy_dirs() if d.exists()]
    if not old_dirs:
        return False

    migrated = False
    if not config_path().exists():
        for old in old_dirs:
            data = _read_json(old / "config.json")
            if data:
                fresh = dict(DEFAULTS)
                for key in DEFAULTS:
                    if key in data:
                        fresh[key] = data[key]
                fresh["last_version"] = "__legacy__"
                try:
                    config_dir().mkdir(parents=True, exist_ok=True)
                    config_path().write_text(
                        json.dumps(fresh, ensure_ascii=False, indent=2),
                        encoding="utf-8",
                    )
                    migrated = True
                except OSError:
                    pass
                break

    for old in old_dirs:
        try:
            shutil.rmtree(old, ignore_errors=True)
        except OSError:
            pass
    return migrated


def purge_cache() -> int:
    """清空缓存目录，返回被清前的条目数。"""
    target = cache_dir()
    if not target.exists():
        return 0
    count = 0
    try:
        for child in list(target.iterdir()):
            count += 1
            try:
                if child.is_dir() and not child.is_symlink():
                    shutil.rmtree(child, ignore_errors=True)
                else:
                    child.unlink(missing_ok=True)
            except OSError:
                pass
    except OSError:
        pass
    return count


class Settings:
    """极简配置容器，读写失败一律静默回退到默认值，不打断应用启动。"""

    def __init__(self) -> None:
        self._data: dict[str, Any] = dict(DEFAULTS)
        self.purged_cache = False
        self.migrated_legacy = False
        try:
            self.migrated_legacy = migrate_legacy()
        except Exception:
            pass
        self.load()
        self._cleanup_on_upgrade()

    def load(self) -> None:
        parsed = _read_json(config_path())
        for key in DEFAULTS:
            if key in parsed:
                self._data[key] = parsed[key]

    def _cleanup_on_upgrade(self) -> None:
        """版本变化（覆盖安装 / 升级）时清空旧版本缓存并刷新版本标记。"""
        stored = str(self._data.get("last_version") or "")
        if stored == __version__:
            return
        # 无论是否首次运行，缓存都是可丢弃的临时数据
        self.purged_cache = purge_cache() > 0
        self._data["last_version"] = __version__
        self.save()

    def save(self) -> None:
        try:
            cfg = config_path()
            cfg.parent.mkdir(parents=True, exist_ok=True)
            tmp = cfg.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(self._data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
            os.replace(tmp, cfg)
        except OSError:
            pass

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, DEFAULTS.get(key, default))

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value

    def __getitem__(self, key: str) -> Any:
        return self.get(key)

    def __setitem__(self, key: str, value: Any) -> None:
        self.set(key, value)
