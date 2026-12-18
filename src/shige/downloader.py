"""文件保存层（拾格 · SHIGE v3）。

在 v2 基础上新增：
1. 命名模板：{title} {index} {width} {height} {date} {name} {ext}，含 "/" 自动建子目录。
2. WebP 格式转换：保留原格式 / 转 JPG / 转 PNG（转换失败保留原文件）。
3. 单图保存（预览页与 Ctrl+点击 / 中键下载复用）。
4. 真实统计成败：逐张记录成功与失败原因，绝不谎报成功。
"""

from __future__ import annotations

import mimetypes
import re
from dataclasses import dataclass, field
from datetime import datetime
from io import BytesIO
from pathlib import Path
from urllib.parse import unquote, urlparse

from PIL import Image

from .scraper import fetch_image

# 各平台文件名非法字符 + 控制字符
_ILLEGAL = re.compile(r'[<>:"/\\|?*\x00-\x1f]')
_WS = re.compile(r"\s+")

# 魔数 → 扩展名，用于纠正没有扩展名或扩展名错误的地址
_MAGIC = (
    (b"\xff\xd8\xff", ".jpg"),
    (b"\x89PNG\r\n\x1a\n", ".png"),
    (b"GIF87a", ".gif"),
    (b"GIF89a", ".gif"),
    (b"BM", ".bmp"),
    (b"II*\x00", ".tiff"),
    (b"MM\x00*", ".tiff"),
)

_VALID_EXT = {
    ".jpg", ".jpeg", ".png", ".gif", ".bmp", ".webp",
    ".tiff", ".tif", ".svg", ".avif", ".ico",
}

DEFAULT_PATTERN = "{title}/{index}_{width}x{height}{ext}"
_PLACEHOLDER = re.compile(r"\{(title|index|width|height|date|name|ext)\}")


def sanitize_filename(name: str, max_len: int = 80) -> str:
    """把任意字符串变成跨平台安全的文件名片段。"""
    cleaned = _ILLEGAL.sub("_", name)
    cleaned = _WS.sub("_", cleaned).strip("._")
    cleaned = cleaned[:max_len]
    reserved = {
        "CON", "PRN", "AUX", "NUL",
        *{f"COM{i}" for i in range(1, 10)},
        *{f"LPT{i}" for i in range(1, 10)},
    }
    if cleaned.upper() in reserved:
        cleaned = f"_{cleaned}"
    return cleaned or "untitled"


def guess_extension(url: str, data: bytes | None = None, content_type: str = "") -> str:
    """优先用魔数判定真实格式，其次看 URL 路径与 Content-Type。"""
    if data:
        for magic, ext in _MAGIC:
            if data.startswith(magic):
                return ext
        # WebP: RIFF....WEBP
        if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
            return ".webp"
        if data[:4] == b"\x00\x00\x01\x00":
            return ".ico"
        if data[:4] == b"\x1aE\xdf\xa3":
            return ".webm"  # 视频流，后续按图片处理会失败，保留真实扩展
        if data[:1] == b"<" and b"<svg" in data[:2048].lower():
            return ".svg"

    # 只取路径部分，丢弃 ?query 和 #fragment
    path = urlparse(url).path
    suffix = Path(unquote(path)).suffix.lower()
    if suffix == ".jpeg":
        return ".jpg"
    if suffix in _VALID_EXT:
        return suffix

    ctype = (content_type or "").split(";")[0].strip().lower()
    if ctype in ("image/jpeg", "image/jpg"):
        return ".jpg"
    if ctype == "image/webp":
        return ".webp"
    if ctype == "image/png":
        return ".png"
    if ctype == "image/gif":
        return ".gif"
    if ctype in ("image/svg+xml",):
        return ".svg"
    if ctype == "image/avif":
        return ".avif"
    if ctype in ("image/x-icon", "image/vnd.microsoft.icon"):
        return ".ico"

    guessed = mimetypes.guess_extension(mimetypes.guess_type(url)[0] or "")
    if guessed and guessed.lower() in _VALID_EXT:
        return ".jpg" if guessed.lower() == ".jpeg" else guessed.lower()

    return ".jpg"


@dataclass
class SaveReport:
    ok: int = 0
    failed: int = 0
    errors: list[str] = field(default_factory=list)
    paths: list[Path] = field(default_factory=list)

    @property
    def total(self) -> int:
        return self.ok + self.failed


@dataclass
class ImageTask:
    """一张待保存图片的描述（界面与保存层之间的契约）。"""
    url: str
    title: str = ""
    index: int = 1
    width: int = 0
    height: int = 0
    ext: str = ""
    alt: str = ""

    @property
    def name(self) -> str:
        """URL 路径里的文件名（不含扩展名），供 {name} 变量使用。"""
        base = Path(unquote(urlparse(self.url).path)).stem
        return sanitize_filename(base or f"image_{self.index:03d}", max_len=40)


def coerce_task(item: "ImageTask | str", index: int, title: str = "") -> ImageTask:
    if isinstance(item, ImageTask):
        return item
    return ImageTask(url=str(item), title=title, index=index)


def render_pattern(
    pattern: str,
    title: str,
    index: int,
    width: int,
    height: int,
    ext: str,
    name: str = "",
    now: datetime | None = None,
) -> str:
    """按模板渲染相对保存路径（可能包含子目录）。

    模板里的 "/" 表示子目录；每段都会清洗非法字符；最终一段若缺少扩展名会自动补上。
    """
    stamp = (now or datetime.now()).strftime("%Y%m%d")
    values = {
        "title": sanitize_filename(title or "", max_len=60),
        "index": f"{index:03d}",
        "width": str(width or 0),
        "height": str(height or 0),
        "date": stamp,
        "name": sanitize_filename(name or f"image_{index:03d}", max_len=40),
        "ext": ext if ext.startswith(".") else f".{ext}" if ext else "",
    }
    raw = pattern or DEFAULT_PATTERN
    rendered = _PLACEHOLDER.sub(lambda m: values.get(m.group(1), ""), raw)
    rendered = rendered.replace("\\", "/").strip().strip("/")

    parts = [p for p in rendered.split("/") if p.strip()]
    if not parts:
        parts = [f"image_{index:03d}"]
    safe_parts = [sanitize_filename(p, max_len=70) for p in parts[:-1]]
    last = parts[-1]
    safe_last = sanitize_filename(last, max_len=120)
    if values["ext"] and not safe_last.lower().endswith(values["ext"].lower()):
        safe_last = f"{safe_last}{values['ext']}"
    if not safe_last.strip("._"):
        safe_last = f"image_{index:03d}{values['ext'] or '.jpg'}"
    return "/".join([*safe_parts, safe_last])


def _unique_path(directory: Path, stem: str, ext: str) -> Path:
    """重名时追加序号，绝不覆盖已有文件。"""
    candidate = directory / f"{stem}{ext}"
    counter = 1
    while candidate.exists():
        candidate = directory / f"{stem}_{counter}{ext}"
        counter += 1
    return candidate


def _unique_relative(directory: Path, rel: str) -> Path:
    """rel 可能带子目录，对最后一段做重名去重。"""
    parts = rel.replace("\\", "/").split("/")
    sub = directory.joinpath(*parts[:-1]) if len(parts) > 1 else directory
    stem, dot, ext = parts[-1].rpartition(".")
    if not dot:
        stem, ext = parts[-1], ""
    else:
        ext = "." + ext
    return _unique_path(sub, stem, ext)


def text_filename(title: str = "", url: str = "") -> str:
    """用页面标题派生出带时间戳的文件名。"""
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = sanitize_filename(title or "", max_len=50)
    if not base or base == "untitled":
        host = urlparse(url).netloc
        base = sanitize_filename(host or "page", max_len=40)
    return f"{base}_{stamp}.txt"


def save_text(directory: Path, text: str, title: str = "", url: str = "") -> Path:
    """写入文本，UTF-8 带 BOM 以便 Windows 记事本正确识别中文。"""
    directory.mkdir(parents=True, exist_ok=True)
    path = _unique_path(directory, text_filename(title, url)[:-4], ".txt")
    path.write_text(text, encoding="utf-8-sig")
    return path


def convert_image(data: bytes, src_ext: str, webp_mode: str) -> tuple[bytes, str]:
    """按 webp_mode 转换 WebP；其它格式或转换失败原样返回。"""
    mode = (webp_mode or "keep").lower()
    if mode not in ("jpg", "png") or src_ext.lower() != ".webp":
        return data, src_ext
    try:
        img = Image.open(BytesIO(data))
        buf = BytesIO()
        if mode == "jpg":
            if img.mode in ("RGBA", "LA", "P"):
                img = img.convert("RGBA")
                background = Image.new("RGB", img.size, (255, 255, 255))
                if img.mode == "RGBA":
                    background.paste(img, mask=img.split()[-1])
                else:
                    background.paste(img.convert("RGB"))
                img = background
            elif img.mode != "RGB":
                img = img.convert("RGB")
            img.save(buf, format="JPEG", quality=92, optimize=True)
            return buf.getvalue(), ".jpg"
        if img.mode not in ("RGB", "RGBA", "L", "LA"):
            img = img.convert("RGBA")
        img.save(buf, format="PNG", optimize=True)
        return buf.getvalue(), ".png"
    except Exception:
        return data, src_ext


def save_images(
    directory: Path,
    urls: "list[ImageTask | str]",
    on_progress: "callable | None" = None,
    pattern: str = DEFAULT_PATTERN,
    webp_mode: str = "keep",
    title: str = "",
) -> SaveReport:
    """逐张下载并按模板保存。urls 可为 ImageTask 或普通 URL 字符串。"""
    report = SaveReport()
    directory.mkdir(parents=True, exist_ok=True)
    total = len(urls)

    for index, entry in enumerate(urls, start=1):
        task = coerce_task(entry, index, title)
        data, ctype = fetch_image(task.url)
        if data is None:
            report.failed += 1
            report.errors.append(f"{task.url} -> download failed")
        else:
            try:
                ext = task.ext if task.ext in _VALID_EXT else guess_extension(task.url, data, ctype)
                data, ext = convert_image(data, ext, webp_mode)
                rel = render_pattern(
                    pattern=pattern,
                    title=task.title or title,
                    index=task.index or index,
                    width=task.width,
                    height=task.height,
                    ext=ext,
                    name=task.name,
                )
                path = _unique_relative(directory, rel)
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                report.ok += 1
                report.paths.append(path)
            except OSError as exc:
                report.failed += 1
                report.errors.append(f"{task.url} -> {exc}")

        if on_progress is not None:
            try:
                on_progress(index, total)
            except Exception:
                pass

    return report


def save_single_image(
    directory: Path,
    task: "ImageTask | str",
    pattern: str = DEFAULT_PATTERN,
    webp_mode: str = "keep",
    title: str = "",
) -> Path | None:
    """保存单张图片（界面快速下载），失败返回 None 并抛回错误信息由界面提示。"""
    report = save_images(directory, [task], pattern=pattern, webp_mode=webp_mode, title=title)
    if report.ok and report.paths:
        return report.paths[0]
    return None
