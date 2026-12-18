"""图片智能筛选规则（参考 Fatkun 浏览器插件的筛选能力）。

- 尺寸过滤：最小宽 / 最小高（像素）
- 体积过滤：最小文件体积（KB）
- 比例过滤：全部 / 横图 / 竖图 / 方图 / 长图
- 格式过滤：全部 / JPG / PNG / WebP / GIF / SVG / AVIF / BMP / ICO

尺寸未知（0）时不做尺寸/比例判定，避免把 SVG 或尚未拿到尺寸的图误杀。
"""

from __future__ import annotations

from dataclasses import dataclass

RATIO_KEYS = ("all", "landscape", "portrait", "square", "tall")
FORMAT_KEYS = ("all", "jpg", "png", "webp", "gif", "svg", "avif", "bmp", "ico")

_RATIO_ALIASES = {
    "image/jpeg": "jpg", "image/jpg": "jpg", ".jpeg": "jpg", ".jpg": "jpg",
    "image/png": "png", ".png": "png",
    "image/webp": "webp", ".webp": "webp",
    "image/gif": "gif", ".gif": "gif",
    "image/svg+xml": "svg", ".svg": "svg",
    "image/avif": "avif", ".avif": "avif",
    "image/bmp": "bmp", ".bmp": "bmp",
    "image/x-icon": "ico", "image/vnd.microsoft.icon": "ico", ".ico": "ico",
}


def normalize_format(value: str) -> str:
    """把 MIME / 扩展名归一成 jpg/png/webp/…，未知返回空串。"""
    key = (value or "").strip().lower()
    if key in _RATIO_ALIASES:
        return _RATIO_ALIASES[key]
    if key.startswith("."):
        key = key[1:]
    return _RATIO_ALIASES.get(key, key if key in FORMAT_KEYS else "")


def classify_ratio(width: int, height: int) -> str:
    """把宽高归入 横图 / 竖图 / 方图 / 长图。"""
    if width <= 0 or height <= 0:
        return ""
    ratio = width / height
    if ratio >= 1.1:
        return "landscape"
    if height / width >= 2.0:
        return "tall"
    if 0.9 <= ratio <= 1.1:
        return "square"
    return "portrait"


@dataclass
class ImageFilter:
    min_width: int = 0
    min_height: int = 0
    min_kb: int = 0
    ratio: str = "all"
    formats: str = "all"  # all 或逗号分隔的格式集合，如 "jpg,png,webp"

    def format_set(self) -> set[str]:
        if not self.formats or self.formats == "all":
            return set()
        return {normalize_format(x) for x in self.formats.split(",") if x.strip()}

    def match(self, width: int = 0, height: int = 0, size_bytes: int = 0, fmt: str = "") -> bool:
        norm = normalize_format(fmt)
        wanted = self.format_set()
        if wanted and norm and norm not in wanted:
            return False

        if size_bytes > 0 and self.min_kb > 0 and size_bytes < self.min_kb * 1024:
            return False

        if width > 0 and self.min_width > 0 and width < self.min_width:
            return False
        if height > 0 and self.min_height > 0 and height < self.min_height:
            return False

        if self.ratio and self.ratio != "all" and width > 0 and height > 0:
            if classify_ratio(width, height) != self.ratio:
                return False
        return True
