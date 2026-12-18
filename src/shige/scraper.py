"""网页抓取与解析层，完全不依赖任何 GUI。

相比 v2 的增强：
1. 图片提取覆盖懒加载属性（data-src / data-original / data-lazy-src …）、
   srcset（取最大候选）、内联 background-image，以及 og:image。
2. 每张图记录提示宽高（HTML 属性 / srcset 描述符）与 alt，供筛选与命名使用。
3. 正文提取与编码回退逻辑保持不变：优先 <article>/<main>，剔除噪声容器。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0.0.0 Safari/537.36"
)

DEFAULT_HEADERS = {
    "User-Agent": USER_AGENT,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
}

# 正文提取时要剔除的噪声容器
NOISE_TAGS = (
    "script", "style", "noscript", "nav", "footer", "header", "aside",
    "form", "iframe", "svg", "button", "template",
)

# 正文候选容器，按优先级排列
CONTENT_SELECTORS = ("article", "main", "[role=main]", "#content", ".content", ".post", ".article")

MAX_IMAGES = 200
REQUEST_TIMEOUT = 15

# 懒加载属性：真图通常在这些属性里，src 只是占位图
_LAZY_ATTRS = (
    "data-original", "data-src", "data-lazy-src", "data-lazy", "data-url",
    "data-echo", "data-actualsrc", "data-croporisrc", "data-highres",
    "data-full-url", "data-image", "data-img",
)
_SRCSET_ATTRS = ("srcset", "data-srcset")
_BG_URL = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.I)


class FetchError(Exception):
    """抓取失败，message 直接用于界面提示。"""


@dataclass
class ImageRef:
    url: str
    alt: str = ""
    hint_w: int = 0
    hint_h: int = 0
    source: str = "img"  # img / bg / og


@dataclass
class FetchResult:
    url: str
    title: str
    text: str
    images: list[str] = field(default_factory=list)
    refs: list[ImageRef] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.refs and self.images:
            self.refs = [ImageRef(url=u) for u in self.images]
        if not self.images and self.refs:
            self.images = [r.url for r in self.refs]

    @property
    def char_count(self) -> int:
        return len(re.sub(r"\s+", "", self.text))

    @property
    def image_count(self) -> int:
        return len(self.images)

    def ref_map(self) -> dict[str, ImageRef]:
        return {r.url: r for r in self.refs}


def normalize_url(raw: str) -> str:
    """补全协议、去掉首尾空白。用户只输 example.com 也能用。"""
    url = (raw or "").strip()
    if not url:
        raise FetchError("empty url")
    if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", url):
        url = "https://" + url
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise FetchError(f"unsupported scheme: {parsed.scheme}")
    if not parsed.netloc:
        raise FetchError("invalid url")
    return url


def _decode(response: requests.Response) -> str:
    """按响应头 → apparent_encoding → utf-8 的顺序确定编码。"""
    raw = response.content
    header_charset = None
    ctype = response.headers.get("Content-Type", "")
    m = re.search(r"charset=([\w\-]+)", ctype, re.I)
    if m:
        header_charset = m.group(1).strip().lower()

    candidates: list[str] = []
    if header_charset and header_charset not in ("iso-8859-1", "latin-1"):
        candidates.append(header_charset)
    apparent = getattr(response, "apparent_encoding", None)
    if apparent:
        candidates.append(apparent.lower())
    candidates.extend(["utf-8", "gb18030", "big5"])

    seen = set()
    for enc in candidates:
        if enc in seen:
            continue
        seen.add(enc)
        try:
            return raw.decode(enc)
        except (UnicodeDecodeError, LookupError):
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_text(soup: BeautifulSoup) -> str:
    """先剔除噪声节点，再优先从正文容器取文本，最后回退整页。"""
    for tag in soup.find_all(NOISE_TAGS):
        tag.decompose()

    root = None
    for selector in CONTENT_SELECTORS:
        try:
            found = soup.select_one(selector)
        except Exception:
            found = None
        if found is not None:
            root = found
            break

    target = root if root is not None else soup

    text = target.get_text(separator="\n", strip=True)
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if not stripped:
            continue
        if len(stripped) < 2 and not stripped.isalnum():
            continue
        lines.append(stripped)
    return "\n".join(lines)


def _largest_from_srcset(srcset: str) -> tuple[str, int, int]:
    """从 srcset 里挑宽高最大的候选，返回 (url, w, h)。"""
    best_url = ""
    best_w = 0
    best_h = 0
    best_score = -1
    for part in srcset.split(","):
        tokens = part.strip().split()
        if not tokens:
            continue
        candidate = tokens[0]
        w = h = 0
        for tk in tokens[1:]:
            if tk.endswith("w") and tk[:-1].isdigit():
                w = int(tk[:-1])
            elif tk.endswith("x"):
                try:
                    # 像素密度描述符，按 100 倍折算优先级
                    w = int(float(tk[:-1]) * 100)
                except ValueError:
                    pass
        score = w or 1
        if score > best_score:
            best_score = score
            best_url, best_w, best_h = candidate, w, h
    return best_url, best_w, best_h


def _parse_int(value: object) -> int:
    try:
        return max(0, int(float(str(value).strip())))
    except (TypeError, ValueError):
        return 0


def _extract_images(soup: BeautifulSoup, base_url: str) -> list[ImageRef]:
    """收集图片：去重、过滤协议、补全相对路径，并尽量记录提示宽高。"""
    seen: set[str] = set()
    refs: list[ImageRef] = []

    def add(candidate: str, alt: str = "", hint_w: int = 0, hint_h: int = 0,
            source: str = "img") -> None:
        candidate = (candidate or "").strip()
        if not candidate or candidate.lower().startswith(("data:", "javascript:", "about:", "blob:")):
            return
        full = urljoin(base_url, candidate)
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https"):
            return
        if full in seen:
            return
        if len(refs) >= MAX_IMAGES:
            return
        seen.add(full)
        refs.append(ImageRef(url=full, alt=alt or "", hint_w=hint_w, hint_h=hint_h, source=source))

    # 1) 普通 <img>：懒加载属性 > srcset > src
    for img in soup.find_all("img"):
        alt = str(img.get("alt") or "").strip()
        hint_w = _parse_int(img.get("width"))
        hint_h = _parse_int(img.get("height"))

        chosen = ""
        for attr in _LAZY_ATTRS:
            val = str(img.get(attr) or "").strip()
            if val and not val.lower().startswith("data:"):
                chosen = val
                break

        if not chosen:
            for attr in _SRCSET_ATTRS:
                val = str(img.get(attr) or "").strip()
                if val:
                    cand, cw, ch = _largest_from_srcset(val)
                    if cand:
                        chosen = cand
                        hint_w = max(hint_w, cw)
                        hint_h = max(hint_h, ch)
                        break

        if not chosen:
            chosen = str(img.get("src") or "").strip()

        add(chosen, alt=alt, hint_w=hint_w, hint_h=hint_h, source="img")

    # 2) 内联 style 的 background-image
    for node in soup.find_all(style=True):
        style = str(node.get("style") or "")
        if "url(" not in style.lower():
            continue
        for m in _BG_URL.finditer(style):
            add(m.group(1), source="bg")

    # 3) og:image 兜底（往往是分享大图）
    for meta in soup.find_all("meta"):
        prop = str(meta.get("property") or meta.get("name") or "").lower()
        if prop in ("og:image", "og:image:url", "twitter:image"):
            add(str(meta.get("content") or ""), source="og")

    return refs


def _extract_title(soup: BeautifulSoup, url: str) -> str:
    og = soup.find("meta", attrs={"property": "og:title"})
    if og and og.get("content"):
        return str(og.get("content")).strip()
    if soup.title and soup.title.string:
        return soup.title.string.strip()
    h1 = soup.find("h1")
    if h1:
        return h1.get_text(strip=True)
    return urlparse(url).netloc


def fetch(url: str, timeout: int = REQUEST_TIMEOUT) -> FetchResult:
    """抓取并解析一个页面。所有网络异常统一包成 FetchError。"""
    target = normalize_url(url)

    try:
        response = requests.get(
            target,
            headers=DEFAULT_HEADERS,
            timeout=timeout,
            verify=True,
            allow_redirects=True,
        )
        response.raise_for_status()
    except requests.exceptions.SSLError as exc:
        raise FetchError(f"SSL certificate error: {exc}") from exc
    except requests.exceptions.Timeout as exc:
        raise FetchError(f"request timed out after {timeout}s") from exc
    except requests.exceptions.ConnectionError as exc:
        raise FetchError("connection failed, check the URL or network") from exc
    except requests.exceptions.HTTPError as exc:
        status = getattr(exc.response, "status_code", "?")
        raise FetchError(f"HTTP {status}") from exc
    except requests.exceptions.RequestException as exc:
        raise FetchError(str(exc)) from exc

    html = _decode(response)
    soup = BeautifulSoup(html, "html.parser")

    final_url = response.url or target
    title = _extract_title(soup, final_url)

    # 顺序很重要：图片必须在正文清洗之前提取
    refs = _extract_images(soup, final_url)
    text = _extract_text(soup)

    return FetchResult(url=final_url, title=title, text=text,
                       images=[r.url for r in refs], refs=refs)


def fetch_image_bytes(url: str, timeout: int = 10) -> bytes | None:
    """下载单张图片的原始字节，失败返回 None（供预览与保存复用）。"""
    data = fetch_image(url, timeout=timeout)[0]
    return data


def fetch_image(url: str, timeout: int = 10) -> tuple[bytes | None, str]:
    """下载图片，返回 (字节, Content-Type)。失败时字节为 None。"""
    try:
        resp = requests.get(
            url,
            headers={**DEFAULT_HEADERS, "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"},
            timeout=timeout,
            verify=True,
        )
        resp.raise_for_status()
        if not resp.content:
            return None, ""
        return resp.content, resp.headers.get("Content-Type", "")
    except requests.exceptions.RequestException:
        return None, ""
