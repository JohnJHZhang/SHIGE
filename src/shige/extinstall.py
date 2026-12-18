"""内置浏览器插件：资源同步、浏览器探测、一键安装引导与本地接收桥。

说明（重要，避免误解）：Chrome / Edge 出于安全限制，禁止应用程序“静默”安装
非商店的本地扩展。因此这里的「一键安装」= 程序自动完成所有能自动化的步骤：
  1. 把内置扩展复制到用户目录下的固定位置（应用包更新/移动后路径依然有效）；
  2. 检测本机已安装的 Chromium 系浏览器；
  3. 一键以「加载扩展模式」启动浏览器（--load-extension + 独立配置目录），
     或打开浏览器扩展管理页并附上「开发者模式 → 加载已解压的扩展程序」引导；
  4. 启动本地 HTTP 接收端口（127.0.0.1:56595），插件「采集当前页 / 采集所有标签页 /
     右键采集」的结果会实时推送到拾格客户端。

扩展通过 manifest 里的固定 key 获得稳定 ID：nehankgbeendmjjnmcnojfmpgocbbadi。
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import threading
import webbrowser
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .paths import resource_path
from .settings import config_dir
from .version import __version__

EXT_ID = "nehankgbeendmjjnmcnojfmpgocbbadi"
BRIDGE_HOST = "127.0.0.1"
BRIDGE_PORT = 56595


# ------------------------------------------------------------------ 扩展目录
def extension_target() -> Path:
    """扩展落到用户目录，按版本隔离，升级时旧版本目录一并替换。"""
    return config_dir() / "extension" / __version__


def sync_extension() -> Path:
    """把内置扩展复制到用户目录；返回扩展目录，失败返回空 Path。"""
    src = resource_path("extension")
    target = extension_target()
    if not src.exists():
        # 极端情况：源码运行且资源缺失时，尝试源码包内路径
        alt = Path(__file__).resolve().parent / "extension"
        if alt.exists():
            src = alt
        else:
            return Path()
    try:
        if (target / "manifest.json").exists() and (target / "background.js").exists():
            # 已同步过且完整，不重复拷贝
            pass
        else:
            if target.exists():
                shutil.rmtree(target, ignore_errors=True)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src, target)
        # 清理旧版本扩展目录
        ext_root = config_dir() / "extension"
        for child in ext_root.iterdir():
            if child.is_dir() and child.name != __version__:
                shutil.rmtree(child, ignore_errors=True)
        return target
    except OSError:
        return target if (target / "manifest.json").exists() else Path()


def extension_manifest_version() -> str:
    try:
        data = json.loads((extension_target() / "manifest.json").read_text(encoding="utf-8"))
        return str(data.get("version") or "")
    except (OSError, ValueError):
        return ""


# ------------------------------------------------------------------ 浏览器探测
@dataclass
class Browser:
    name: str
    exe: str
    scheme: str  # 扩展管理页 scheme，如 chrome:// / edge://
    bundled: bool = True  # 是否 Chromium 内核、支持 --load-extension


def _exists(path: str) -> bool:
    try:
        return bool(path) and Path(path).exists()
    except OSError:
        return False


def detect_browsers() -> list[Browser]:
    found: list[Browser] = []
    if sys.platform == "darwin":
        candidates = [
            ("Google Chrome", "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome", "chrome"),
            ("Microsoft Edge", "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge", "edge"),
            ("Brave", "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser", "brave"),
            ("Chromium", "/Applications/Chromium.app/Contents/MacOS/Chromium", "chrome"),
            ("Arc", "/Applications/Arc.app/Contents/MacOS/Arc", "chrome"),
            ("Google Chrome Canary", "/Applications/Google Chrome Canary.app/Contents/MacOS/Google Chrome Canary", "chrome"),
        ]
        home_apps = Path.home() / "Applications"
        for name, rel, scheme in candidates:
            exe = rel
            if not _exists(exe):
                # ~/Applications 下也可能有
                exe = str(home_apps / Path(rel).name)
                if not _exists(exe):
                    continue
            found.append(Browser(name=name, exe=exe, scheme=scheme))
    elif sys.platform.startswith("win"):
        env = os.environ
        roots = [env.get("PROGRAMFILES(X86)", ""), env.get("PROGRAMFILES", ""), env.get("LOCALAPPDATA", "")]
        rels = [
            ("Google Chrome", r"Google\Chrome\Application\chrome.exe", "chrome"),
            ("Microsoft Edge", r"Microsoft\Edge\Application\msedge.exe", "edge"),
            ("Brave", r"BraveSoftware\Brave-Browser\Application\brave.exe", "brave"),
            ("Chromium", r"Chromium\Application\chrome.exe", "chrome"),
        ]
        for name, rel, scheme in rels:
            for root in roots:
                if not root:
                    continue
                exe = str(Path(root) / rel)
                if _exists(exe):
                    found.append(Browser(name=name, exe=exe, scheme=scheme))
                    break
    else:
        for name, cmd, scheme in [
            ("Google Chrome", "google-chrome", "chrome"),
            ("Chromium", "chromium", "chrome"),
            ("Microsoft Edge", "microsoft-edge", "edge"),
            ("Brave", "brave-browser", "brave"),
        ]:
            exe = shutil.which(cmd)
            if exe:
                found.append(Browser(name=name, exe=exe, scheme=scheme))
    return found


def extensions_url(browser: Browser | None) -> str:
    if browser is None:
        return "chrome://extensions"
    if browser.scheme == "edge":
        return "edge://extensions"
    if browser.scheme == "brave":
        return "brave://extensions"
    return "chrome://extensions"


def open_extensions_page(browser: Browser | None) -> bool:
    """打开浏览器的扩展管理页。"""
    if browser is not None:
        try:
            subprocess.Popen([browser.exe, extensions_url(browser)])
            return True
        except OSError:
            pass
    try:
        webbrowser.open(extensions_url(browser))
        return True
    except Exception:
        return False


def launch_with_extension(browser: Browser, ext_dir: Path) -> bool:
    """以 --load-extension 启动浏览器，使用独立配置目录避免与正在运行的实例冲突。"""
    try:
        profile = config_dir() / "browser-profile"
        profile.mkdir(parents=True, exist_ok=True)
        cmd = [
            browser.exe,
            f"--load-extension={ext_dir}",
            f"--user-data-dir={profile}",
            "--no-first-run",
            "--no-default-browser-check",
            "chrome://extensions",
        ]
        subprocess.Popen(cmd)
        return True
    except OSError:
        return False


def open_folder(path: Path) -> None:
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif sys.platform.startswith("win"):
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
    except Exception:
        pass


# ------------------------------------------------------------------ 本地接收桥
class CollectBridge:
    """127.0.0.1:56595 上的轻量 HTTP 服务，接收插件推送的采集结果。"""

    def __init__(self, on_collect: "callable | None" = None, port: int = BRIDGE_PORT):
        self.on_collect = on_collect
        self.port = port
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.active = False
        self.error = ""

    def start(self) -> bool:
        if self.active:
            return True
        callback = self.on_collect

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_args):  # 静默日志
                return

            def _cors(self):
                self.send_header("Access-Control-Allow-Origin", "*")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Methods", "POST, OPTIONS")

            def do_OPTIONS(self):
                self.send_response(204)
                self._cors()
                self.end_headers()

            def do_GET(self):
                payload = json.dumps({"ok": True, "name": "SHIGE", "version": __version__}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self._cors()
                self.end_headers()
                self.wfile.write(payload)

            def do_POST(self):
                if not self.path.startswith("/api/collect"):
                    self.send_response(404)
                    self.end_headers()
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    raw = self.rfile.read(min(length, 5 * 1024 * 1024))
                    data = json.loads(raw.decode("utf-8", errors="replace") or "{}")
                except (ValueError, OSError):
                    data = {}
                if callable(callback):
                    try:
                        callback(data if isinstance(data, dict) else {})
                    except Exception:
                        pass
                body = b'{"ok":true}'
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self._cors()
                self.end_headers()
                self.wfile.write(body)

        try:
            ThreadingHTTPServer.allow_reuse_address = True
            self._server = ThreadingHTTPServer((BRIDGE_HOST, self.port), Handler)
            self._server.daemon_threads = True
            self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
            self._thread.start()
            self.active = True
            self.error = ""
            return True
        except OSError as exc:
            self.error = str(exc)
            self.active = False
            self._server = None
            return False

    def stop(self) -> None:
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception:
                pass
            self._server = None
        self.active = False
