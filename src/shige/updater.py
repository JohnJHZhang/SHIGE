"""GitHub 版本更新检测。

只读公开 API（匿名可用，限额 60 次/小时），失败一律静默返回 None，
绝不阻塞或打断界面。优先查 releases/latest（能拿到 Release 名称与更新说明），
仓库没有 Release 时退回 tags 列表。
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import requests

from .version import (
    __latest_release_api__,
    __tags_api__,
    __version__,
)

_HEADERS = {
    "User-Agent": f"SHIGE-Updater/{__version__}",
    "Accept": "application/vnd.github+json",
}


@dataclass
class UpdateInfo:
    current: str
    latest: str = ""
    has_update: bool = False
    url: str = ""
    name: str = ""
    notes: str = ""
    published_at: str = ""
    error: str = ""


def parse_version(text: str) -> tuple[int, ...]:
    """把 'v3.0.0' / '3.0.0-beta' 之类解析成可比较的整数元组。"""
    nums = re.findall(r"\d+", text or "")
    if not nums:
        return (0,)
    parts = [int(n) for n in nums[:4]]
    while len(parts) < 3:
        parts.append(0)
    return tuple(parts)


def is_newer(latest: str, current: str) -> bool:
    return parse_version(latest) > parse_version(current)


def _get_json(url: str, timeout: float) -> object | None:
    try:
        resp = requests.get(url, headers=_HEADERS, timeout=timeout)
        if resp.status_code != 200:
            return None
        return resp.json()
    except (requests.RequestException, ValueError):
        return None


def check_update(current: str | None = None, timeout: float = 8.0) -> UpdateInfo:
    """查询 GitHub 最新版本。永远返回 UpdateInfo，失败时 error 非空。"""
    cur = current or __version__
    info = UpdateInfo(current=cur)

    data = _get_json(__latest_release_api__, timeout)
    if isinstance(data, dict) and data.get("tag_name"):
        info.latest = str(data.get("tag_name", "")).lstrip("v")
        info.name = str(data.get("name") or "")
        info.notes = str(data.get("body") or "")
        info.url = str(data.get("html_url") or "")
        info.published_at = str(data.get("published_at") or "")
        if (data.get("draft") is True) or (data.get("prerelease") is True):
            # 预发布不作为正式更新提醒
            info.has_update = False
            return info
        info.has_update = is_newer(info.latest, cur)
        return info

    tags = _get_json(__tags_api__, timeout)
    if isinstance(tags, list) and tags:
        best = ""
        for item in tags:
            tag = str((item or {}).get("name") or "")
            if not tag or "beta" in tag.lower() or "rc" in tag.lower():
                continue
            if not best or is_newer(tag, best):
                best = tag
        if best:
            info.latest = best.lstrip("v")
            info.has_update = is_newer(info.latest, cur)
            info.url = f"https://github.com/JohnJHZhang/WebScrapingTool/releases/tag/{best}"
            return info

    info.error = "unreachable"
    return info
