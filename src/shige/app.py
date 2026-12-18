"""CustomTkinter 界面层（拾格 · SHIGE v3）。

设计：简约风格 —— 浅底、细线、少圆角、单一强调色（琥珀 #F19A1B，取自 logo）。
结构与能力：
- 左侧固定导航：应用 logo + 名称；「采集 / 浏览器插件 / 偏好设置 / 关于」页切换；
  左下角常驻作者 ID、GitHub、个人网站与版本号（有新版本时版本号处高亮提示）。
- 采集页：网址输入 → 文字 / 图片双视图；图片网格支持单击选中、Shift 连选、
  双击预览（←/→ 翻页，Esc 关闭）、Ctrl/⌘+点击或中键快速下载。
- 图片筛选：最小宽高、最小体积、长宽比、格式；筛选只影响当前展示，不重复下载。
- 所有网络操作在后台线程，主线程只做 UI；线程通信走队列 + 代际号丢弃过期结果。
"""

from __future__ import annotations

import queue
import sys
import threading
import tkinter as tk
import webbrowser
from concurrent.futures import ThreadPoolExecutor, as_completed
from io import BytesIO
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk
from PIL import Image

from . import downloader, extinstall, filters, scraper, updater
from .i18n import LANG_DISPLAY, LANGS, tr
from .paths import app_icon_file
from .settings import Settings, purge_cache
from .version import (
    __app_name_zh__,
    __author__,
    __github__,
    __releases_url__,
    __repo__,
    __version__,
    __version_label__,
    __website__,
)

# 配色：取自 logo（深海军蓝 + 琥珀）
ACCENT = "#F19A1B"
ACCENT_HOVER = "#D98810"
ACCENT_SOFT = "#FFF4E0"
BG_LIGHT = "#FBFAF8"
BG_DARK = "#111418"
CARD_LIGHT = "#FFFFFF"
CARD_DARK = "#1B1F26"
SIDE_LIGHT = "#F3F1EC"
SIDE_DARK = "#0D1014"
LINE_LIGHT = "#E7E3DA"
LINE_DARK = "#2A2F38"
TEXT_MUTED = ("#7A7568", "#8B93A1")
TEXT_RED = "#E5484D"

THUMB = 132
COLUMNS = 4
SIDEBAR_WIDTH = 204


class ShigeApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()

        self.settings = Settings()
        self.current_lang: str = self.settings.get("language")
        if self.current_lang not in LANGS:
            self.current_lang = "zh-CN"
        self.save_path: Path | None = None

        # 当前抓取结果
        self.result: scraper.FetchResult | None = None
        self.ref_map: dict[str, scraper.ImageRef] = {}
        self.image_urls: list[str] = []
        self.image_vars: dict[str, tk.IntVar] = {}
        self.image_cards: dict[str, ctk.CTkFrame] = {}
        self.image_meta: dict[str, dict] = {}
        self._thumbs: list[ctk.CTkImage] = []
        self._visible: list[str] = []
        self._last_click_index: int | None = None
        self._filter = filters.ImageFilter(
            min_width=int(self.settings.get("min_width") or 0),
            min_height=int(self.settings.get("min_height") or 0),
            min_kb=int(self.settings.get("min_kb") or 0),
            ratio=str(self.settings.get("ratio") or "all"),
            formats=str(self.settings.get("formats") or "all"),
        )
        self._cur_ratio = self._filter.ratio
        self._cur_formats = self._filter.formats
        self._cur_webp = str(self.settings.get("webp_mode") or "keep")

        # 预览浮层
        self._preview: ctk.CTkToplevel | None = None
        self._preview_index = 0
        self._preview_imgs: list[str] = []
        self._preview_img: ctk.CTkImage | None = None

        # 后台任务 → 主线程通信
        self._queue: queue.Queue = queue.Queue()
        self._busy = False
        self._generation = 0

        # 本地接收桥（插件推送）
        self._bridge = extinstall.CollectBridge(on_collect=self._on_extension_push)

        self.title(self._t("title"))
        self.geometry(self.settings.get("window_geometry") or "1120x780")
        self.minsize(960, 660)
        self.configure(fg_color=(BG_LIGHT, BG_DARK))
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        icon = app_icon_file()
        if icon is not None:
            try:
                if str(icon).lower().endswith(".ico"):
                    self.iconbitmap(str(icon))
                else:
                    self._icon_img = tk.PhotoImage(file=str(icon))
                    self.iconphoto(True, self._icon_img)
            except Exception:
                pass

        self._build_ui()
        self._apply_theme(self.settings.get("theme") == "dark", save=False)
        self._restore_save_dir()
        self._start_bridge()
        self.after(120, self._kick_update_check)
        self.after(80, self._poll_queue)

        if self.settings.migrated_legacy or self.settings.purged_cache:
            self.after(400, self._announce_upgrade)

        # 快捷键
        self.bind("<Left>", lambda e: self._preview_key("left"))
        self.bind("<Right>", lambda e: self._preview_key("right"))
        self.bind("<Escape>", lambda e: self._preview_key("close"))

    # ================================================================ 基础工具
    def _t(self, key: str, **kw) -> str:
        return tr(self.current_lang, key, **kw)

    @staticmethod
    def _open_url(url: str) -> None:
        try:
            webbrowser.open(url)
        except Exception:
            pass

    def _announce_upgrade(self) -> None:
        if self.settings.migrated_legacy:
            self._status(self._t("migrated"))
        elif self.settings.purged_cache:
            self._status(self._t("cache_purged"))

    def _kick_update_check(self) -> None:
        """启动后后台检查 GitHub 版本，结果只更新侧栏版本号区域。"""
        if self.settings.get("last_update_check") == "off":
            return
        self.side_version.configure(text=f"{__version_label__} · {self._t('up_checking')}")
        threading.Thread(target=self._update_worker, daemon=True).start()

    def _update_worker(self) -> None:
        try:
            info = updater.check_update()
            self._queue.put(("update_info", info))
        except Exception:
            pass

    # ================================================================ 界面构建
    def _build_ui(self) -> None:
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_sidebar()

        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color="transparent")
        self.content.grid(row=0, column=1, sticky="nsew")
        self.content.grid_columnconfigure(0, weight=1)
        self.content.grid_rowconfigure(0, weight=1)

        self.page_grab = ctk.CTkFrame(self.content, corner_radius=0, fg_color="transparent")
        self.page_ext = ctk.CTkFrame(self.content, corner_radius=0, fg_color="transparent")
        self.page_set = ctk.CTkFrame(self.content, corner_radius=0, fg_color="transparent")
        self.page_about = ctk.CTkFrame(self.content, corner_radius=0, fg_color="transparent")
        for page in (self.page_grab, self.page_ext, self.page_set, self.page_about):
            page.grid(row=0, column=0, sticky="nsew")

        self._build_grab_page()
        self._build_ext_page()
        self._build_settings_page()
        self._build_about_page()
        self.show_page("grab")

    # ---------------------------------------------------------------- 侧边栏
    def _build_sidebar(self) -> None:
        side = ctk.CTkFrame(
            self, width=SIDEBAR_WIDTH, corner_radius=0,
            fg_color=(SIDE_LIGHT, SIDE_DARK),
        )
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        side.grid_rowconfigure(2, weight=1)
        side.grid_columnconfigure(0, weight=1)

        # 品牌区：logo + 名称
        head = ctk.CTkFrame(side, corner_radius=0, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=18, pady=(22, 20))
        logo = self._load_logo(30)
        if logo is not None:
            self._logo_img = logo
            ctk.CTkLabel(head, image=logo, text="").grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 10))
        self.side_title = ctk.CTkLabel(
            head, text=self._t("app_name"), font=("Arial", 15, "bold"), anchor="w",
        )
        self.side_title.grid(row=0, column=1, sticky="w")
        self.side_sub = ctk.CTkLabel(
            head, text="v" + __version__, font=("Arial", 10),
            text_color=TEXT_MUTED, anchor="w",
        )
        self.side_sub.grid(row=1, column=1, sticky="w", pady=(1, 0))

        # 导航
        nav = ctk.CTkFrame(side, corner_radius=0, fg_color="transparent")
        nav.grid(row=1, column=0, sticky="ew", padx=12)
        nav.grid_columnconfigure(0, weight=1)
        self._nav_buttons: dict[str, ctk.CTkButton] = {}
        for row, (key, label_key) in enumerate(
            (("grab", "nav_grab"), ("ext", "nav_ext"), ("set", "nav_set"), ("about", "nav_about"))
        ):
            btn = ctk.CTkButton(
                nav, text=self._t(label_key), anchor="w", height=36, corner_radius=8,
                fg_color="transparent", hover_color=("#E9E5DC", "#232830"),
                text_color=("#2D2A24", "#E8EAEE"), font=("Arial", 13),
                command=lambda k=key: self.show_page(k),
            )
            btn.grid(row=row, column=0, sticky="ew", pady=2)
            self._nav_buttons[key] = btn

        # 底部：作者 / GitHub / 网站 / 版本号（有更新时高亮）
        foot = ctk.CTkFrame(side, corner_radius=0, fg_color="transparent")
        foot.grid(row=3, column=0, sticky="ew", padx=18, pady=(0, 16))
        foot.grid_columnconfigure(0, weight=1)

        sep = ctk.CTkFrame(foot, height=1, corner_radius=0, fg_color=(LINE_LIGHT, LINE_DARK))
        sep.grid(row=0, column=0, sticky="ew", pady=(0, 12))

        self.side_author = ctk.CTkLabel(
            foot, text=f"©{__author__}", font=("Arial", 11), anchor="w",
        )
        self.side_author.grid(row=1, column=0, sticky="w")

        self.side_github = self._link_label(foot, "github.com/JohnJHZhang", __github__)
        self.side_github.grid(row=2, column=0, sticky="w", pady=(5, 0))

        self.side_website = self._link_label(foot, "johnjhzhang.com", __website__)
        self.side_website.grid(row=3, column=0, sticky="w", pady=(3, 0))

        # 版本号（可点击：有新版本时打开 Release，否则检查更新）
        self.side_version = self._link_label(
            foot, __version_label__, __releases_url__, muted=True,
        )
        self.side_version.grid(row=4, column=0, sticky="w", pady=(9, 0))

        self.side_update = ctk.CTkLabel(
            foot, text="", font=("Arial", 10), anchor="w",
            text_color=ACCENT, cursor="hand2", justify="left", wraplength=168,
        )
        self.side_update.grid(row=5, column=0, sticky="w", pady=(2, 0))
        self.side_update.bind("<Button-1>", lambda _e: self._on_update_click())

    def _link_label(self, parent, text: str, url: str, muted: bool = False) -> ctk.CTkLabel:
        label = ctk.CTkLabel(
            parent, text=text, font=("Arial", 11), anchor="w",
            text_color=TEXT_MUTED if muted else ACCENT, cursor="hand2",
        )
        label.bind("<Button-1>", lambda _e, u=url: self._open_url(u))

        def _enter(_e, lb=label):
            lb.configure(font=("Arial", 11, "underline"))

        def _leave(_e, lb=label):
            lb.configure(font=("Arial", 11))

        label.bind("<Enter>", _enter)
        label.bind("<Leave>", _leave)
        return label

    @staticmethod
    def _load_logo(size: int) -> ctk.CTkImage | None:
        try:
            from .paths import resource_path

            p = resource_path("icons", f"logo_{size if size in (32, 64, 128, 256) else 64}.png")
            img = Image.open(p).convert("RGBA")
            img.thumbnail((size, size), Image.Resampling.LANCZOS)
            return ctk.CTkImage(light_image=img, dark_image=img, size=(size, size))
        except Exception:
            return None

    def show_page(self, key: str) -> None:
        pages = {
            "grab": self.page_grab, "ext": self.page_ext,
            "set": self.page_set, "about": self.page_about,
        }
        for k, page in pages.items():
            if k == key:
                page.tkraise()
        for k, btn in self._nav_buttons.items():
            if k == key:
                btn.configure(fg_color=(ACCENT_SOFT, "#2B2318"), text_color=(ACCENT, ACCENT))
            else:
                btn.configure(fg_color="transparent", text_color=("#2D2A24", "#E8EAEE"))

    # ---------------------------------------------------------------- 采集页
    def _build_grab_page(self) -> None:
        page = self.page_grab
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(3, weight=1)

        # 标题区
        head = ctk.CTkFrame(page, corner_radius=0, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 6))
        self.page_title = ctk.CTkLabel(
            head, text=self._t("nav_grab"), font=("Arial", 20, "bold"), anchor="w",
        )
        self.page_title.grid(row=0, column=0, sticky="w")
        self.page_tagline = ctk.CTkLabel(
            head, text=self._t("tagline"), font=("Arial", 12),
            text_color=TEXT_MUTED, anchor="w",
        )
        self.page_tagline.grid(row=1, column=0, sticky="w", pady=(2, 0))

        # URL 输入行
        bar = ctk.CTkFrame(page, corner_radius=0, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", padx=24, pady=(12, 8))
        bar.grid_columnconfigure(1, weight=1)

        self.url_label = ctk.CTkLabel(
            bar, text=self._t("url"), font=("Arial", 12), anchor="w",
        )
        self.url_label.grid(row=0, column=0, padx=(0, 8), sticky="w")

        self.url_entry = ctk.CTkEntry(
            bar, placeholder_text=self._t("url_ph"), height=38, corner_radius=10,
            border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
        )
        self.url_entry.grid(row=0, column=1, sticky="ew")
        self.url_entry.bind("<Return>", lambda _e: self.on_fetch())

        self.fetch_btn = ctk.CTkButton(
            bar, text=self._t("fetch"), width=96, height=38, corner_radius=10,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#1F1300",
            font=("Arial", 13, "bold"), command=self.on_fetch,
        )
        self.fetch_btn.grid(row=0, column=2, padx=(10, 0))

        # 工具条：语言 / 主题 / 保存目录 / 筛选 / 命名
        tools = ctk.CTkFrame(page, corner_radius=0, fg_color="transparent")
        tools.grid(row=2, column=0, sticky="ew", padx=24, pady=(0, 10))
        tools.grid_columnconfigure(6, weight=1)

        self.lang_label = ctk.CTkLabel(tools, text=self._t("lang"), font=("Arial", 11), text_color=TEXT_MUTED)
        self.lang_label.grid(row=0, column=0, padx=(0, 4))
        self.lang_menu = ctk.CTkOptionMenu(
            tools, values=[LANG_DISPLAY[k] for k in LANGS], width=104, height=30,
            corner_radius=8, font=("Arial", 11),
            fg_color=("#ECE8DF", "#262C35"), button_color=("#ECE8DF", "#262C35"),
            button_hover_color=("#ECE8DF", "#262C35"), text_color=("#3A362E", "#C9CFD8"),
            dropdown_fg_color=(CARD_LIGHT, CARD_DARK),
            dropdown_text_color=("#3A362E", "#C9CFD8"),
            command=self.on_language_change,
        )
        self.lang_menu.set(LANG_DISPLAY[self.current_lang])
        self.lang_menu.grid(row=0, column=1, padx=(0, 6))

        self.theme_switch = ctk.CTkSwitch(
            tools, text=self._t("theme"), width=44, height=20,
            font=("Arial", 11), command=self._on_theme_switch,
            progress_color=ACCENT,
        )
        if self.settings.get("theme") == "dark":
            self.theme_switch.select()
        self.theme_switch.grid(row=0, column=2, padx=(0, 10))

        self.dir_btn = ctk.CTkButton(
            tools, text=self._t("save_dir"), height=30, corner_radius=8,
            fg_color="transparent", hover_color=("#ECE8DF", "#262C35"),
            border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 11),
            width=92, command=self.on_select_folder,
        )
        self.dir_btn.grid(row=0, column=3, padx=(0, 8))

        self.dir_label = ctk.CTkLabel(
            tools, text=self._t("dir_unset"), font=("Arial", 11),
            text_color=TEXT_MUTED, anchor="w",
        )
        self.dir_label.grid(row=0, column=4, sticky="w")

        # Tab 切换：文字 / 图片
        self.tabview = ctk.CTkTabview(
            page, corner_radius=12, fg_color="transparent",
            segmented_button_selected_color=ACCENT,
            segmented_button_selected_hover_color=ACCENT_HOVER,
            segmented_button_unselected_color=("#EFEBE3", "#1F242C"),
            segmented_button_unselected_hover_color=("#ECE8DF", "#262C35"),
            segmented_button_fg_color=("#EFEBE3", "#1F242C"),
            text_color=("#3A362E", "#C9CFD8"),
        )
        self.tabview.grid(row=3, column=0, sticky="nsew", padx=24, pady=(0, 6))
        self.tab_text = self.tabview.add(self._t("tab_text"))
        self.tab_img = self.tabview.add(self._t("tab_img"))
        self._tab_names = {"text": self._t("tab_text"), "img": self._t("tab_img")}
        self.tabview.configure(anchor="nw")

        self._build_text_tab(self.tab_text)
        self._build_img_tab(self.tab_img)

        # 底部状态栏
        bottom = ctk.CTkFrame(page, corner_radius=0, fg_color="transparent")
        bottom.grid(row=4, column=0, sticky="ew", padx=24, pady=(0, 14))
        bottom.grid_columnconfigure(0, weight=1)
        self.status_label = ctk.CTkLabel(
            bottom, text="", font=("Arial", 11), text_color=TEXT_MUTED, anchor="w",
        )
        self.status_label.grid(row=0, column=0, sticky="w")

    def _build_text_tab(self, parent) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(1, weight=1)

        row = ctk.CTkFrame(parent, corner_radius=0, fg_color="transparent")
        row.grid(row=0, column=0, sticky="ew", pady=(6, 8))
        row.grid_columnconfigure(1, weight=1)

        self.download_text_btn = ctk.CTkButton(
            row, text=self._t("download_text"), height=32, width=104, corner_radius=8,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#1F1300",
            font=("Arial", 12, "bold"), command=self.on_download_text,
        )
        self.download_text_btn.grid(row=0, column=0, sticky="w")

        self.text_meta = ctk.CTkLabel(row, text="", font=("Arial", 11), text_color=TEXT_MUTED)
        self.text_meta.grid(row=0, column=1, sticky="w", padx=(12, 0))

        self.text_box = ctk.CTkTextbox(
            parent, wrap="word", corner_radius=10, font=("Arial", 13),
            fg_color=(CARD_LIGHT, CARD_DARK), border_width=1,
            border_color=(LINE_LIGHT, LINE_DARK),
        )
        self.text_box.grid(row=1, column=0, sticky="nsew")

    def _build_img_tab(self, parent) -> None:
        parent.grid_columnconfigure(0, weight=1)
        parent.grid_rowconfigure(2, weight=1)

        # 工具行一：选择 / 筛选 / 下载
        row = ctk.CTkFrame(parent, corner_radius=0, fg_color="transparent")
        row.grid(row=0, column=0, sticky="ew", pady=(6, 4))
        row.grid_columnconfigure(2, weight=1)

        self.select_all_btn = ctk.CTkButton(
            row, text=self._t("select_all"), height=30, width=78, corner_radius=8,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 11),
            command=self.on_toggle_select_all,
        )
        self.select_all_btn.grid(row=0, column=0, sticky="w")

        self.filter_btn = ctk.CTkButton(
            row, text=self._t("filter"), height=30, width=72, corner_radius=8,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 11),
            command=self._toggle_filter_panel,
        )
        self.filter_btn.grid(row=0, column=1, padx=(8, 0))

        self.img_meta = ctk.CTkLabel(row, text="", font=("Arial", 11), text_color=TEXT_MUTED)
        self.img_meta.grid(row=0, column=2, sticky="w", padx=(12, 0))

        self.download_img_btn = ctk.CTkButton(
            row, text=self._t("download_img"), height=30, width=104, corner_radius=8,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#1F1300",
            font=("Arial", 11, "bold"), command=self.on_download_images,
        )
        self.download_img_btn.grid(row=0, column=3, sticky="e")

        # 可折叠筛选面板
        self.filter_panel = ctk.CTkFrame(
            parent, corner_radius=10, fg_color=(CARD_LIGHT, CARD_DARK),
            border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
        )
        self.filter_panel.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        self._build_filter_panel(self.filter_panel)
        self.filter_panel.grid_remove()

        # 图片网格
        self.scroll_frame = ctk.CTkScrollableFrame(
            parent, corner_radius=10, fg_color=(CARD_LIGHT, CARD_DARK),
            border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
        )
        self.scroll_frame.grid(row=2, column=0, sticky="nsew")
        for col in range(COLUMNS):
            self.scroll_frame.grid_columnconfigure(col, weight=1)

    def _build_filter_panel(self, panel) -> None:
        panel.grid_columnconfigure(7, weight=1)
        pad = {"padx": (12, 4), "pady": 8}

        ctk.CTkLabel(panel, text=self._t("f_width"), font=("Arial", 11), text_color=TEXT_MUTED).grid(row=0, column=0, sticky="w", padx=(12, 4), pady=8)
        self.f_width = ctk.CTkEntry(panel, width=64, height=30, corner_radius=8)
        self.f_width.insert(0, str(self._filter.min_width or 0))
        self.f_width.grid(row=0, column=1, padx=(0, 10), pady=8)

        ctk.CTkLabel(panel, text=self._t("f_height"), font=("Arial", 11), text_color=TEXT_MUTED).grid(row=0, column=2, sticky="w", padx=(0, 4), pady=8)
        self.f_height = ctk.CTkEntry(panel, width=64, height=30, corner_radius=8)
        self.f_height.insert(0, str(self._filter.min_height or 0))
        self.f_height.grid(row=0, column=3, padx=(0, 10), pady=8)

        ctk.CTkLabel(panel, text=self._t("f_kb"), font=("Arial", 11), text_color=TEXT_MUTED).grid(row=0, column=4, sticky="w", padx=(0, 4), pady=8)
        self.f_kb = ctk.CTkEntry(panel, width=64, height=30, corner_radius=8)
        self.f_kb.insert(0, str(self._filter.min_kb or 0))
        self.f_kb.grid(row=0, column=5, padx=(0, 10), pady=8)

        ctk.CTkLabel(panel, text=self._t("f_ratio"), font=("Arial", 11), text_color=TEXT_MUTED).grid(row=0, column=6, sticky="w", padx=(0, 4), pady=8)
        self.f_ratio = ctk.CTkOptionMenu(
            panel, values=self._ratio_labels(), width=96, height=30, corner_radius=8,
            font=("Arial", 11), fg_color=("#ECE8DF", "#262C35"),
            button_color=("#ECE8DF", "#262C35"), text_color=("#3A362E", "#C9CFD8"),
            button_hover_color=("#ECE8DF", "#262C35"), dropdown_fg_color=(CARD_LIGHT, CARD_DARK),
            dropdown_text_color=("#3A362E", "#C9CFD8"),
        )
        self.f_ratio.set(self._ratio_display(self._filter.ratio))
        self.f_ratio.grid(row=0, column=7, sticky="w", padx=(0, 8), pady=8)
        self.f_ratio_values = self._ratio_labels()

        ctk.CTkLabel(panel, text=self._t("set_webp"), font=("Arial", 11), text_color=TEXT_MUTED).grid(row=1, column=0, sticky="w", padx=(12, 4), pady=(0, 10))
        self.webp_mode = ctk.CTkOptionMenu(
            panel, values=self._webp_labels(), width=132, height=30, corner_radius=8,
            font=("Arial", 11), fg_color=("#ECE8DF", "#262C35"),
            button_color=("#ECE8DF", "#262C35"), text_color=("#3A362E", "#C9CFD8"),
            button_hover_color=("#ECE8DF", "#262C35"), dropdown_fg_color=(CARD_LIGHT, CARD_DARK),
            dropdown_text_color=("#3A362E", "#C9CFD8"),
        )
        self.webp_mode.set(self._webp_display(str(self.settings.get("webp_mode") or "keep")))
        self.webp_mode.grid(row=1, column=1, columnspan=2, sticky="w", pady=(0, 10))
        self._webp_values = self._webp_labels()

        ctk.CTkLabel(panel, text=self._t("f_formats"), font=("Arial", 11), text_color=TEXT_MUTED).grid(row=1, column=3, sticky="w", padx=(0, 4), pady=(0, 10))
        self.f_format = ctk.CTkOptionMenu(
            panel, values=self._format_labels(), width=96, height=30, corner_radius=8,
            font=("Arial", 11), fg_color=("#ECE8DF", "#262C35"),
            button_color=("#ECE8DF", "#262C35"), text_color=("#3A362E", "#C9CFD8"),
            button_hover_color=("#ECE8DF", "#262C35"), dropdown_fg_color=(CARD_LIGHT, CARD_DARK),
            dropdown_text_color=("#3A362E", "#C9CFD8"),
        )
        self.f_format.set(self._format_display(self._filter.formats))
        self.f_format.grid(row=1, column=4, sticky="w", padx=(0, 8), pady=(0, 10))
        self._format_values = self._format_labels()

        self.f_apply_btn = ctk.CTkButton(
            panel, text=self._t("f_apply"), height=30, width=68, corner_radius=8,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#1F1300",
            font=("Arial", 11, "bold"), command=self.on_apply_filter,
        )
        self.f_apply_btn.grid(row=1, column=6, sticky="w", pady=(0, 10))
        self.f_reset_btn = ctk.CTkButton(
            panel, text=self._t("f_reset"), height=30, width=68, corner_radius=8,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 11),
            command=self.on_reset_filter,
        )
        self.f_reset_btn.grid(row=1, column=7, sticky="w", pady=(0, 10))

        # Tag 行：命名模板
        ctk.CTkLabel(panel, text=self._t("set_pattern"), font=("Arial", 11), text_color=TEXT_MUTED).grid(row=2, column=0, sticky="w", padx=(12, 4), pady=(0, 10))
        self.pattern_entry = ctk.CTkEntry(panel, height=30, corner_radius=8, font=("Arial", 11))
        self.pattern_entry.insert(0, str(self.settings.get("pattern") or downloader.DEFAULT_PATTERN))
        self.pattern_entry.grid(row=2, column=1, columnspan=6, sticky="ew", padx=(0, 8), pady=(0, 10))
        self.pattern_btn = ctk.CTkButton(
            panel, text=self._t("set_save"), height=30, width=68, corner_radius=8,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 11),
            command=self.on_apply_pattern,
        )
        self.pattern_btn.grid(row=2, column=7, sticky="w", pady=(0, 10))

    def _ratio_labels(self) -> list[str]:
        return [self._t("f_ratio_all"), self._t("f_ratio_landscape"), self._t("f_ratio_portrait"),
                self._t("f_ratio_square"), self._t("f_ratio_tall")]

    def _format_labels(self) -> list[str]:
        return [self._t("f_format_all"), "JPG", "PNG", "WebP", "GIF", "SVG", "AVIF", "BMP", "ICO"]

    def _webp_labels(self) -> list[str]:
        return [self._t("set_webp_keep"), self._t("set_webp_jpg"), self._t("set_webp_png")]

    def _ratio_display(self, key: str) -> str:
        mapping = {"all": 1, "landscape": 2, "portrait": 3, "square": 4, "tall": 5}
        return self._ratio_labels()[mapping.get(key, 1) - 1]

    def _format_display(self, key: str) -> str:
        labels = self._format_labels()
        if not key or key == "all":
            return labels[0]
        first = key.split(",")[0].upper()
        if first == "WEBP":
            first = "WebP"
        return first if first in labels else labels[0]

    def _webp_display(self, key: str) -> str:
        mapping = {"keep": 1, "jpg": 2, "png": 3}
        return self._webp_labels()[mapping.get(key, 1) - 1]

    def _toggle_filter_panel(self) -> None:
        if self.filter_panel.winfo_ismapped():
            self.filter_panel.grid_remove()
        else:
            self.filter_panel.grid()

    # ---------------------------------------------------------------- 插件页
    def _build_ext_page(self) -> None:
        page = self.page_ext
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(page, corner_radius=0, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 6))
        ctk.CTkLabel(head, text=self._t("ext_title"), font=("Arial", 20, "bold"), anchor="w").grid(row=0, column=0, sticky="w")
        ctk.CTkLabel(head, text=self._t("ext_desc"), font=("Arial", 12), text_color=TEXT_MUTED, anchor="w").grid(row=1, column=0, sticky="w", pady=(2, 0))

        body = ctk.CTkScrollableFrame(page, corner_radius=12, fg_color=(CARD_LIGHT, CARD_DARK),
                                      border_width=1, border_color=(LINE_LIGHT, LINE_DARK))
        body.grid(row=1, column=0, sticky="nsew", padx=24, pady=(12, 16))
        body.grid_columnconfigure(0, weight=1)

        def card(row: int, title_key: str, desc_key: str) -> ctk.CTkLabel:
            wrap = ctk.CTkFrame(body, corner_radius=10, fg_color=("#F7F5F0", "#151920"))
            wrap.grid(row=row, column=0, sticky="ew", padx=12, pady=(12 if row == 0 else 4, 4))
            wrap.grid_columnconfigure(0, weight=1)
            ctk.CTkLabel(wrap, text=self._t(title_key), font=("Arial", 14, "bold"), anchor="w").grid(row=0, column=0, sticky="w", padx=14, pady=(12, 2))
            desc = ctk.CTkLabel(wrap, text=self._t(desc_key), font=("Arial", 12), text_color=TEXT_MUTED,
                                anchor="w", justify="left", wraplength=720)
            desc.grid(row=1, column=0, sticky="w", padx=14, pady=(0, 12))
            return desc

        card(0, "ext_step1", "ext_step1_desc")
        # 扩展目录与操作
        dirbox = ctk.CTkFrame(body, corner_radius=10, fg_color=("#F7F5F0", "#151920"))
        dirbox.grid(row=1, column=0, sticky="ew", padx=12, pady=(0, 4))
        dirbox.grid_columnconfigure(0, weight=1)

        self.ext_dir_label = ctk.CTkLabel(dirbox, text="", font=("Arial", 11), text_color=TEXT_MUTED, anchor="w")
        self.ext_dir_label.grid(row=0, column=0, sticky="w", padx=14, pady=(12, 4))

        btnrow = ctk.CTkFrame(dirbox, fg_color="transparent")
        btnrow.grid(row=1, column=0, sticky="w", padx=10, pady=(0, 12))
        self.ext_install_btn = ctk.CTkButton(
            btnrow, text=self._t("ext_install"), height=36, corner_radius=9,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#1F1300",
            font=("Arial", 12, "bold"), command=self.on_install_extension,
        )
        self.ext_install_btn.grid(row=0, column=0, padx=(0, 8))
        self.ext_open_btn = ctk.CTkButton(
            btnrow, text=self._t("ext_open_page"), height=36, corner_radius=9,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 12),
            command=self.on_open_extensions_page,
        )
        self.ext_open_btn.grid(row=0, column=1, padx=(0, 8))
        self.ext_copy_btn = ctk.CTkButton(
            btnrow, text=self._t("ext_copy_path"), height=36, corner_radius=9,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 12),
            command=self.on_copy_ext_path,
        )
        self.ext_copy_btn.grid(row=0, column=2, padx=(0, 8))
        self.ext_open_dir_btn = ctk.CTkButton(
            btnrow, text=self._t("ext_open_dir"), height=36, corner_radius=9,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 12),
            command=self.on_open_ext_dir,
        )
        self.ext_open_dir_btn.grid(row=0, column=3, padx=(0, 8))

        self.ext_status_label = ctk.CTkLabel(dirbox, text="", font=("Arial", 11), text_color=TEXT_MUTED, anchor="w")
        self.ext_status_label.grid(row=2, column=0, sticky="w", padx=14, pady=(0, 10))

        card(2, "ext_step2", "ext_step2_desc")
        card(3, "ext_step3", "ext_step3_desc")
        self._refresh_ext_info()

    def _refresh_ext_info(self) -> None:
        ext_dir = extinstall.sync_extension()
        self.ext_dir_label.configure(text=self._t("ext_dir") + "：" + str(ext_dir or "-"))
        bridge = self._t("ext_bridge_on", port=extinstall.BRIDGE_PORT) if self._bridge.active else self._t("ext_bridge_off")
        self.ext_status_label.configure(text=f"{bridge}   ·   " + self._t("ext_id", id=extinstall.EXT_ID))

    def on_install_extension(self) -> None:
        ext_dir = extinstall.sync_extension()
        if not ext_dir:
            messagebox.showwarning(self._t("dlg_tip"), self._t("ext_dir") + " 缺失")
            return
        browsers = extinstall.detect_browsers()
        if not browsers:
            messagebox.showinfo(self._t("dlg_tip"), self._t("ext_no_browser"))
            extinstall.open_folder(ext_dir)
            return
        if extinstall.launch_with_extension(browsers[0], ext_dir):
            self._status(self._t("ext_started"))
            self._refresh_ext_info()
        else:
            messagebox.showerror(self._t("dlg_err"), self._t("ext_no_browser"))

    def on_open_extensions_page(self) -> None:
        browsers = extinstall.detect_browsers()
        extinstall.open_extensions_page(browsers[0] if browsers else None)
        self._copy_text(str(extinstall.extension_target()))
        self._status(self._t("ext_copied"))

    def on_copy_ext_path(self) -> None:
        self._copy_text(str(extinstall.extension_target()))
        self._status(self._t("ext_copied"))

    def on_open_ext_dir(self) -> None:
        ext_dir = extinstall.sync_extension()
        if ext_dir:
            extinstall.open_folder(ext_dir)

    def _copy_text(self, text: str) -> None:
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
        except tk.TclError:
            pass

    # ---------------------------------------------------------------- 设置页
    def _build_settings_page(self) -> None:
        page = self.page_set
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(page, corner_radius=0, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 6))
        ctk.CTkLabel(head, text=self._t("set_title"), font=("Arial", 20, "bold"), anchor="w").grid(row=0, column=0, sticky="w")

        body = ctk.CTkScrollableFrame(page, corner_radius=12, fg_color=(CARD_LIGHT, CARD_DARK),
                                      border_width=1, border_color=(LINE_LIGHT, LINE_DARK))
        body.grid(row=1, column=0, sticky="nsew", padx=24, pady=(12, 16))
        body.grid_columnconfigure(1, weight=1)

        def row_label(row: int, key: str) -> None:
            ctk.CTkLabel(body, text=self._t(key), font=("Arial", 12), anchor="w").grid(
                row=row, column=0, sticky="w", padx=(16, 12), pady=(14, 4))

        row_label(0, "set_theme")
        self.set_theme_switch = ctk.CTkSwitch(body, text="", progress_color=ACCENT, command=self._on_theme_switch)
        if self.settings.get("theme") == "dark":
            self.set_theme_switch.select()
        self.set_theme_switch.grid(row=0, column=1, sticky="w", pady=(14, 4))

        row_label(1, "set_lang")
        self.set_lang_menu = ctk.CTkOptionMenu(
            body, values=[LANG_DISPLAY[k] for k in LANGS], width=160, height=32, corner_radius=8,
            fg_color=("#ECE8DF", "#262C35"), button_color=("#ECE8DF", "#262C35"), text_color=("#3A362E", "#C9CFD8"),
            button_hover_color=("#ECE8DF", "#262C35"), dropdown_fg_color=(CARD_LIGHT, CARD_DARK),
            dropdown_text_color=("#3A362E", "#C9CFD8"), font=("Arial", 12),
            command=self.on_language_change,
        )
        self.set_lang_menu.set(LANG_DISPLAY[self.current_lang])
        self.set_lang_menu.grid(row=1, column=1, sticky="w", pady=(14, 4))

        row_label(2, "set_dir")
        dirrow = ctk.CTkFrame(body, fg_color="transparent")
        dirrow.grid(row=2, column=1, sticky="ew", pady=(14, 4))
        self.set_dir_entry = ctk.CTkEntry(dirrow, height=32, corner_radius=8, font=("Arial", 12))
        self.set_dir_entry.grid(row=0, column=0, sticky="ew")
        dirrow.grid_columnconfigure(0, weight=1)
        ctk.CTkButton(dirrow, text=self._t("dir_pick"), width=84, height=32, corner_radius=8,
                      fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
                      text_color=("#3A362E", "#C9CFD8"), font=("Arial", 11),
                      command=self.on_select_folder).grid(row=0, column=1, padx=(8, 0))
        if self.save_path is not None:
            self.set_dir_entry.insert(0, str(self.save_path))

        row_label(3, "set_pattern")
        self.set_pattern_entry = ctk.CTkEntry(body, height=34, corner_radius=8, font=("Arial", 12))
        self.set_pattern_entry.insert(0, str(self.settings.get("pattern") or downloader.DEFAULT_PATTERN))
        self.set_pattern_entry.grid(row=3, column=1, sticky="ew", pady=(14, 4))
        ctk.CTkLabel(body, text=self._t("set_pattern_tip"), font=("Arial", 11), text_color=TEXT_MUTED,
                     anchor="w", justify="left", wraplength=640).grid(row=4, column=1, sticky="w", pady=(0, 6))

        row_label(5, "set_webp")
        self.set_webp = ctk.CTkOptionMenu(
            body, values=self._webp_labels(), width=160, height=32, corner_radius=8,
            fg_color=("#ECE8DF", "#262C35"), button_color=("#ECE8DF", "#262C35"), text_color=("#3A362E", "#C9CFD8"),
            button_hover_color=("#ECE8DF", "#262C35"), dropdown_fg_color=(CARD_LIGHT, CARD_DARK),
            dropdown_text_color=("#3A362E", "#C9CFD8"), font=("Arial", 12),
        )
        self.set_webp.set(self._webp_display(str(self.settings.get("webp_mode") or "keep")))
        self.set_webp.grid(row=5, column=1, sticky="w", pady=(14, 4))
        self._set_webp_values = self._webp_labels()

        row_label(6, "set_cache")
        cacherow = ctk.CTkFrame(body, fg_color="transparent")
        cacherow.grid(row=6, column=1, sticky="w", pady=(14, 4))
        self.cache_btn = ctk.CTkButton(
            cacherow, text=self._t("set_cache_btn"), height=32, corner_radius=8,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 11), command=self.on_clear_cache,
        )
        self.cache_btn.grid(row=0, column=0)
        self.cache_info = ctk.CTkLabel(cacherow, text="", font=("Arial", 11), text_color=TEXT_MUTED)
        self.cache_info.grid(row=0, column=1, padx=(10, 0))

        saverow = ctk.CTkFrame(body, fg_color="transparent")
        saverow.grid(row=7, column=0, columnspan=2, sticky="w", padx=16, pady=(16, 16))
        self.save_settings_btn = ctk.CTkButton(
            saverow, text=self._t("set_save"), height=36, corner_radius=9, width=120,
            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#1F1300",
            font=("Arial", 12, "bold"), command=self.on_save_settings,
        )
        self.save_settings_btn.grid(row=0, column=0)

    def on_save_settings(self) -> None:
        self.settings["pattern"] = self.set_pattern_entry.get().strip() or downloader.DEFAULT_PATTERN
        self.settings["webp_mode"] = self._webp_key(self.set_webp.get())
        directory = self.set_dir_entry.get().strip()
        if directory:
            self.settings["last_save_dir"] = directory
            self.save_path = Path(directory)
        self.settings.save()
        self._status(self._t("set_saved"))

    def _webp_key(self, display: str) -> str:
        labels = self._webp_labels()
        for i, key in enumerate(("keep", "jpg", "png")):
            if labels[i] == display:
                return key
        return "keep"

    def on_clear_cache(self) -> None:
        n = purge_cache()
        self.cache_info.configure(text=self._t("set_cache_done", n=n))
        self._status(self._t("set_cache_done", n=n))

    # ---------------------------------------------------------------- 关于页
    def _build_about_page(self) -> None:
        page = self.page_about
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(1, weight=1)

        head = ctk.CTkFrame(page, corner_radius=0, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", padx=24, pady=(22, 6))
        ctk.CTkLabel(head, text=self._t("nav_about"), font=("Arial", 20, "bold"), anchor="w").grid(row=0, column=0, sticky="w")

        body = ctk.CTkFrame(page, corner_radius=12, fg_color=(CARD_LIGHT, CARD_DARK),
                            border_width=1, border_color=(LINE_LIGHT, LINE_DARK))
        body.grid(row=1, column=0, sticky="nsew", padx=24, pady=(12, 16))
        body.grid_columnconfigure(0, weight=1)

        logo = self._load_logo(64)
        if logo is not None:
            self._about_logo = logo
            ctk.CTkLabel(body, image=logo, text="").grid(row=0, column=0, sticky="w", padx=20, pady=(20, 6))

        ctk.CTkLabel(body, text=__app_name_zh__, font=("Arial", 18, "bold"), anchor="w").grid(row=1, column=0, sticky="w", padx=20)
        ctk.CTkLabel(body, text=self._t("about_version", v=__version__), font=("Arial", 12), text_color=TEXT_MUTED, anchor="w").grid(row=2, column=0, sticky="w", padx=20, pady=(2, 10))
        ctk.CTkLabel(body, text=self._t("about_desc"), font=("Arial", 12), text_color=TEXT_MUTED,
                     anchor="w", justify="left", wraplength=680).grid(row=3, column=0, sticky="w", padx=20, pady=(0, 14))

        self.about_update_btn = ctk.CTkButton(
            body, text=self._t("check_update"), height=34, corner_radius=9, width=120,
            fg_color="transparent", border_width=1, border_color=(LINE_LIGHT, LINE_DARK),
            text_color=("#3A362E", "#C9CFD8"), font=("Arial", 12),
            command=self.on_check_update_click,
        )
        self.about_update_btn.grid(row=4, column=0, sticky="w", padx=20, pady=(0, 12))

        self.about_update_label = ctk.CTkLabel(body, text="", font=("Arial", 12), text_color=TEXT_MUTED,
                                               anchor="w", justify="left", wraplength=680)
        self.about_update_label.grid(row=5, column=0, sticky="w", padx=20, pady=(0, 12))

        links = ctk.CTkFrame(body, corner_radius=0, fg_color="transparent")
        links.grid(row=6, column=0, sticky="w", padx=20, pady=(0, 20))
        for i, (text, url) in enumerate((
            (self._t("about_repo"), __repo__),
            ("GitHub", __github__),
            ("johnjhzhang.com", __website__),
            (f"©{__author__}", ""),
        )):
            if url:
                lb = self._link_label(links, text, url)
            else:
                lb = ctk.CTkLabel(links, text=text, font=("Arial", 12), anchor="w")
            lb.grid(row=0, column=i, padx=(0, 18))

    def on_check_update_click(self) -> None:
        self.about_update_label.configure(text=self._t("up_checking"))
        threading.Thread(target=self._update_worker, daemon=True).start()

    # ================================================================ 更新检测
    def _on_update_info(self, info: updater.UpdateInfo) -> None:
        self._last_update = info
        if info.has_update:
            self.side_version.configure(
                text=f"{__version_label__} → {info.latest}",
                text_color=ACCENT, font=("Arial", 11, "bold"),
            )
            self.side_update.configure(text="● " + self._t("up_click"))
            notes = (info.name or "").strip()
            about_text = self._t("up_new", v=info.latest)
            if notes:
                about_text += "\n" + notes
            if info.notes:
                about_text += "\n" + info.notes.strip()[:400]
            self.about_update_label.configure(text=about_text, text_color=ACCENT)
            self._update_url = info.url or __releases_url__
        else:
            self.side_version.configure(
                text=__version_label__, text_color=TEXT_MUTED, font=("Arial", 11),
            )
            self.side_update.configure(text="")
            self.about_update_label.configure(
                text=self._t("up_failed") if info.error else self._t("up_latest"),
                text_color=TEXT_MUTED,
            )
            self._update_url = __releases_url__

    def _on_update_click(self) -> None:
        url = getattr(self, "_update_url", __releases_url__)
        self._open_url(url)

    # ================================================================ 主题 / 语言
    def _apply_theme(self, dark: bool, save: bool = True) -> None:
        ctk.set_appearance_mode("dark" if dark else "light")
        self.configure(fg_color=(BG_DARK if dark else BG_LIGHT))
        if save:
            self.settings["theme"] = "dark" if dark else "light"
            self.settings.save()
        # 同步两处开关
        try:
            if dark and not self.theme_switch.get():
                self.theme_switch.select()
            elif not dark and self.theme_switch.get():
                self.theme_switch.deselect()
            if hasattr(self, "set_theme_switch"):
                if dark and not self.set_theme_switch.get():
                    self.set_theme_switch.select()
                elif not dark and self.set_theme_switch.get():
                    self.set_theme_switch.deselect()
        except Exception:
            pass

    def _on_theme_switch(self) -> None:
        # 两个开关任意一个被点击时，以「当前模式取反」为准，避免来源判断歧义
        self._apply_theme(not (ctk.get_appearance_mode() == "Dark"))

    def on_language_change(self, display: str) -> None:
        target = next((k for k, v in LANG_DISPLAY.items() if v == display), "zh-CN")
        if target == self.current_lang:
            return
        self.current_lang = target
        self.settings["language"] = target
        self.settings.save()
        self._refresh_texts()

    def _refresh_texts(self) -> None:
        self.title(self._t("title"))
        self.side_title.configure(text=self._t("app_name"))
        for key, label_key in (("grab", "nav_grab"), ("ext", "nav_ext"), ("set", "nav_set"), ("about", "nav_about")):
            self._nav_buttons[key].configure(text=self._t(label_key))
        self.page_title.configure(text=self._t("nav_grab"))
        self.page_tagline.configure(text=self._t("tagline"))
        self.url_label.configure(text=self._t("url"))
        self.url_entry.configure(placeholder_text=self._t("url_ph"))
        self.fetch_btn.configure(text=self._t("fetch"))
        self.lang_label.configure(text=self._t("lang"))
        self.theme_switch.configure(text=self._t("theme"))
        self.dir_btn.configure(text=self._t("save_dir"))
        if self.save_path is None:
            self.dir_label.configure(text=self._t("dir_unset"))
        self.download_text_btn.configure(text=self._t("download_text"))
        self.download_img_btn.configure(text=self._t("download_img"))
        self.select_all_btn.configure(text=self._t("select_all"))
        self.filter_btn.configure(text=self._t("filter"))
        self.f_apply_btn.configure(text=self._t("f_apply"))
        self.f_reset_btn.configure(text=self._t("f_reset"))
        self.pattern_btn.configure(text=self._t("set_save"))
        if hasattr(self, "webp_mode"):
            self.webp_mode.configure(values=self._webp_labels())
            self.webp_mode.set(self._webp_display(self._cur_webp))
        if hasattr(self, "f_ratio"):
            self.f_ratio_values = self._ratio_labels()
            self.f_ratio.configure(values=self.f_ratio_values)
            self.f_ratio.set(self._ratio_display(self._cur_ratio))
            self._format_values = self._format_labels()
            self.f_format.configure(values=self._format_values)
            self.f_format.set(self._format_display(self._cur_formats))
        # 插件页
        self.ext_install_btn.configure(text=self._t("ext_install"))
        self.ext_open_btn.configure(text=self._t("ext_open_page"))
        self.ext_copy_btn.configure(text=self._t("ext_copy_path"))
        self.ext_open_dir_btn.configure(text=self._t("ext_open_dir"))
        self._refresh_ext_info()
        # 设置页
        self.save_settings_btn.configure(text=self._t("set_save"))
        self.cache_btn.configure(text=self._t("set_cache_btn"))
        if hasattr(self, "set_webp"):
            self._set_webp_values = self._webp_labels()
            self.set_webp.configure(values=self._set_webp_values)
            self.set_webp.set(self._webp_display(self._cur_webp))
        if hasattr(self, "about_update_btn"):
            self.about_update_btn.configure(text=self._t("check_update"))
        # Tab 标题（rename 后旧名失效，需维护 _tab_names）
        try:
            active_index = self._active_tab_index()
            want_text = self._t("tab_text")
            want_img = self._t("tab_img")
            if self._tab_names["text"] != want_text:
                self.tabview.rename(self._tab_names["text"], want_text)
                self._tab_names["text"] = want_text
            if self._tab_names["img"] != want_img:
                self.tabview.rename(self._tab_names["img"], want_img)
                self._tab_names["img"] = want_img
            self.tabview.set(self._tab_names["img" if active_index == 1 else "text"])
        except Exception:
            pass

    def _active_tab_index(self) -> int:
        name = self.tabview.get()
        return 1 if name == self._tab_names["img"] else 0

    # ================================================================ 目录选择
    def _restore_save_dir(self) -> None:
        saved = self.settings.get("last_save_dir") or ""
        if saved and Path(saved).is_dir():
            self.save_path = Path(saved)
            self.dir_label.configure(text=self._ellipsis(saved))
            if hasattr(self, "set_dir_entry"):
                self.set_dir_entry.delete(0, "end")
                self.set_dir_entry.insert(0, saved)

    def on_select_folder(self) -> None:
        chosen = filedialog.askdirectory(initialdir=str(self.save_path or Path.home()))
        if not chosen:
            return
        self.save_path = Path(chosen)
        self.settings["last_save_dir"] = chosen
        self.settings.save()
        self.dir_label.configure(text=self._ellipsis(chosen))
        if hasattr(self, "set_dir_entry"):
            self.set_dir_entry.delete(0, "end")
            self.set_dir_entry.insert(0, chosen)

    @staticmethod
    def _ellipsis(text: str, limit: int = 40) -> str:
        return text if len(text) <= limit else "…" + text[-(limit - 1):]

    # ================================================================ 抓取
    def on_fetch(self) -> None:
        if self._busy:
            return
        raw = self.url_entry.get().strip()
        if not raw:
            messagebox.showwarning(self._t("dlg_tip"), self._t("no_url"))
            return

        self._set_busy(True, self._t("fetching"))
        self._generation += 1
        gen = self._generation
        self._clear_previews()

        def work() -> None:
            try:
                res = scraper.fetch(raw)
                self._queue.put(("fetch_ok", gen, res))
            except scraper.FetchError as exc:
                self._queue.put(("fetch_err", gen, str(exc)))
            except Exception as exc:
                self._queue.put(("fetch_err", gen, f"{type(exc).__name__}: {exc}"))

        threading.Thread(target=work, daemon=True).start()

    def _on_fetch_ok(self, gen: int, res: scraper.FetchResult) -> None:
        if gen != self._generation:
            return
        self.result = res
        self.ref_map = res.ref_map()
        self._set_busy(False)

        self.text_box.delete("1.0", "end")
        self.text_box.insert("1.0", res.text)
        self.text_meta.configure(text=f"{res.char_count} chars")

        self.image_urls = list(res.images)
        self.image_vars.clear()
        self.image_meta.clear()

        if not res.text and not res.images:
            self._status(self._t("empty_page"))
        else:
            self._status(self._t("success", texts=res.char_count, imgs=res.image_count))

        if res.images:
            self.tabview.set(self._tab_names["img"])
            self._load_thumbnails(gen, res.images)
        else:
            self.img_meta.configure(text=self._t("no_img"))

    def _on_fetch_err(self, gen: int, msg: str) -> None:
        if gen != self._generation:
            return
        self._set_busy(False)
        self._status(self._t("error", msg=msg))
        messagebox.showerror(self._t("dlg_err"), self._t("error", msg=msg))

    # ================================================================ 缩略图加载
    def _load_thumbnails(self, gen: int, urls: list[str]) -> None:
        self._status(self._t("loading_imgs"))
        self.img_meta.configure(text=self._t("img_loaded", loaded=0, total=len(urls)))

        def prepare(url: str) -> tuple[str, Image.Image | None, int, int, int, str]:
            data, ctype = scraper.fetch_image(url, timeout=8)
            if data is None:
                return url, None, 0, 0, 0, ""
            ext = downloader.guess_extension(url, data, ctype)
            fmt = filters.normalize_format(ext.lstrip("."))
            try:
                img = Image.open(BytesIO(data))
                w, h = img.size
                img.thumbnail((THUMB, THUMB), Image.Resampling.LANCZOS)
                return url, img.convert("RGBA"), w, h, len(data), fmt
            except Exception:
                # SVG 等 PIL 不支持格式：仍记录元数据（尺寸用提示值）
                ref = self.ref_map.get(url)
                return url, None, (ref.hint_w if ref else 0), (ref.hint_h if ref else 0), len(data), fmt

        def work() -> None:
            total = len(urls)
            with ThreadPoolExecutor(max_workers=8) as pool:
                futures = {pool.submit(prepare, u): i for i, u in enumerate(urls)}
                for fut in as_completed(futures):
                    if gen != self._generation:
                        pool.shutdown(wait=False, cancel_futures=True)
                        return
                    try:
                        url, img, w, h, size, fmt = fut.result()
                    except Exception:
                        continue
                    self._queue.put(("thumb_ok", gen, url, img, w, h, size, fmt))
            self._queue.put(("thumb_done", gen, total))

        threading.Thread(target=work, daemon=True).start()

    def _on_thumb_ok(self, gen: int, url: str, img: Image.Image | None, w: int, h: int, size: int, fmt: str) -> None:
        if gen != self._generation or url in self.image_meta:
            return
        ref = self.ref_map.get(url)
        info = {
            "url": url, "w": w, "h": h, "size": size, "fmt": fmt,
            "alt": (ref.alt if ref else ""), "img": img,
        }
        self.image_meta[url] = info

        if not self._filter.match(w, h, size, fmt):
            return
        self._visible.append(url)
        self._add_card(url, info, len(self._visible) - 1)

    def _add_card(self, url: str, info: dict, slot: int) -> None:
        row, col = divmod(slot, COLUMNS)
        frame = ctk.CTkFrame(self.scroll_frame, corner_radius=10, fg_color="transparent",
                             border_width=1, border_color=(LINE_LIGHT, LINE_DARK))
        frame.grid(row=row, column=col, padx=6, pady=6, sticky="n")

        img = info.get("img")
        if img is None:
            ctk_img = None
            label = ctk.CTkLabel(frame, text="SVG" if info.get("fmt") == "svg" else "—",
                                 width=THUMB, height=THUMB, font=("Arial", 14, "bold"),
                                 text_color=TEXT_MUTED)
        else:
            ctk_img = ctk.CTkImage(light_image=img, dark_image=img, size=(THUMB, THUMB))
            self._thumbs.append(ctk_img)
            label = ctk.CTkLabel(frame, image=ctk_img, text="", width=THUMB, height=THUMB)

        label.grid(row=0, column=0, padx=8, pady=(8, 4))

        var = tk.IntVar(value=1)
        self.image_vars[url] = var
        self.image_cards[url] = frame

        foot = ctk.CTkFrame(frame, corner_radius=0, fg_color="transparent")
        foot.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        foot.grid_columnconfigure(1, weight=1)

        chk = ctk.CTkCheckBox(
            foot, text=f"#{slot + 1}", variable=var, onvalue=1, offvalue=0,
            width=56, height=22, checkbox_width=16, checkbox_height=16,
            font=("Arial", 10), fg_color=ACCENT, hover_color=ACCENT_HOVER,
            border_color=("#B9B3A6", "#4A5160"),
        )
        chk.grid(row=0, column=0, sticky="w")

        w, h = info.get("w") or 0, info.get("h") or 0
        dims_text = f"{w}×{h}" if w and h else ""
        self._dims = getattr(self, "_dims", {})
        dims_label = ctk.CTkLabel(foot, text=dims_text, font=("Arial", 9), text_color=TEXT_MUTED)
        dims_label.grid(row=0, column=1, sticky="e")
        # 记录，筛选重排时更新文本
        info["dims_label"] = dims_label
        info["index_label"] = chk

        for widget in (frame, label):
            widget.bind("<Button-1>", lambda e, u=url, i=slot: self._on_card_click(e, u, i))
            widget.bind("<Double-Button-1>", lambda e, u=url: self._open_preview(u))
            widget.bind("<Button-2>", lambda e, u=url: self.quick_download(u))

    def _on_card_click(self, event, url: str, slot: int) -> None:
        ctrl = bool(event.state & 0x4)
        shift = bool(event.state & 0x1)
        var = self.image_vars.get(url)
        if var is None:
            return
        if ctrl:
            self.quick_download(url)
            return
        if shift and self._last_click_index is not None:
            a, b = sorted((self._last_click_index, slot))
            state = 1 - var.get()
            for u in self._visible[a:b + 1]:
                v = self.image_vars.get(u)
                if v is not None:
                    v.set(state)
        else:
            var.set(1 - var.get())
        self._last_click_index = slot

    def on_toggle_select_all(self) -> None:
        if not self._visible:
            return
        all_on = all(self.image_vars[u].get() == 1 for u in self._visible if u in self.image_vars)
        for u in self._visible:
            if u in self.image_vars:
                self.image_vars[u].set(1 if not all_on else 0)
        self.select_all_btn.configure(text=self._t("select_none") if not all_on else self._t("select_all"))

    def _clear_previews(self) -> None:
        for child in self.scroll_frame.winfo_children():
            child.destroy()
        self.result = None
        self.ref_map = {}
        self.image_urls = []
        self._visible = []
        self.image_vars.clear()
        self.image_cards.clear()
        self.image_meta.clear()
        self._thumbs.clear()
        self.text_box.delete("1.0", "end")
        self.text_meta.configure(text="")
        self.img_meta.configure(text="")
        self._last_click_index = None
        self._status("")

    # ================================================================ 筛选
    def on_apply_filter(self) -> None:
        def _int(widget) -> int:
            try:
                return max(0, int(str(widget.get()).strip() or 0))
            except ValueError:
                return 0

        ratio = self._ratio_key(self.f_ratio.get())
        fmt = self._format_key(self.f_format.get())
        webp_key = self._webp_key(self.webp_mode.get())
        self._filter = filters.ImageFilter(
            min_width=_int(self.f_width), min_height=_int(self.f_height),
            min_kb=_int(self.f_kb), ratio=ratio, formats=fmt,
        )
        self._cur_ratio = ratio
        self._cur_formats = fmt
        self._cur_webp = webp_key
        self.settings["min_width"] = self._filter.min_width
        self.settings["min_height"] = self._filter.min_height
        self.settings["min_kb"] = self._filter.min_kb
        self.settings["ratio"] = ratio
        self.settings["formats"] = fmt
        self.settings["webp_mode"] = webp_key
        self.settings.save()
        self._render_visible()
        self._status(self._t("f_filtered"))

    def on_reset_filter(self) -> None:
        self._filter = filters.ImageFilter()
        self.f_width.delete(0, "end"); self.f_width.insert(0, "0")
        self.f_height.delete(0, "end"); self.f_height.insert(0, "0")
        self.f_kb.delete(0, "end"); self.f_kb.insert(0, "0")
        self.f_ratio.set(self._ratio_display("all"))
        self.f_format.set(self._format_display("all"))
        self._cur_ratio = "all"
        self._cur_formats = "all"
        self.settings["min_width"] = 0
        self.settings["min_height"] = 0
        self.settings["min_kb"] = 0
        self.settings["ratio"] = "all"
        self.settings["formats"] = "all"
        self.settings.save()
        self._render_visible()

    def _ratio_key(self, label: str) -> str:
        labels = self._ratio_labels()
        for i, key in enumerate(("all", "landscape", "portrait", "square", "tall")):
            if labels[i] == label:
                return key
        return "all"

    def _format_key(self, label: str) -> str:
        labels = self._format_labels()
        if label == labels[0]:
            return "all"
        return label.lower()

    def _render_visible(self) -> None:
        for child in self.scroll_frame.winfo_children():
            child.destroy()
        self._visible = []
        self.image_cards.clear()
        total = len(self.image_meta)
        show = 0
        for url, info in self.image_meta.items():
            if not self._filter.match(info.get("w", 0), info.get("h", 0), info.get("size", 0), info.get("fmt", "")):
                continue
            self._visible.append(url)
            self._add_card(url, info, show)
            show += 1
        if total:
            self.img_meta.configure(
                text=self._t("img_filtered_meta", show=show, total=total) if show != total
                else self._t("img_meta", n=total)
            )

    def on_apply_pattern(self) -> None:
        self.settings["pattern"] = self.pattern_entry.get().strip() or downloader.DEFAULT_PATTERN
        self.settings["webp_mode"] = self._webp_key(self.webp_mode.get())
        self.settings.save()
        if hasattr(self, "set_pattern_entry"):
            self.set_pattern_entry.delete(0, "end")
            self.set_pattern_entry.insert(0, str(self.settings["pattern"]))
        self._status(self._t("set_saved"))

    # ================================================================ 预览
    def _open_preview(self, url: str) -> None:
        if not self._visible:
            return
        try:
            start = self._visible.index(url)
        except ValueError:
            self._visible.append(url)
            start = len(self._visible) - 1
        self._preview_imgs = list(self._visible)
        self._preview_index = start
        if self._preview is None or not self._preview.winfo_exists():
            self._preview = ctk.CTkToplevel(self)
            self._preview.configure(fg_color=("#14161A", "#0A0C0F"))
            self._preview.geometry("900x680")
            self._preview.minsize(640, 480)
            self._preview.protocol("WM_DELETE_WINDOW", self._close_preview)
            self._preview.title(self._t("img_open"))
            self._preview.grid_columnconfigure(0, weight=1)
            self._preview.grid_rowconfigure(0, weight=1)

            self._pv_label = ctk.CTkLabel(self._preview, text="", image=None)
            self._pv_label.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 4))

            bar = ctk.CTkFrame(self._preview, corner_radius=0, fg_color="transparent")
            bar.grid(row=1, column=0, sticky="ew", padx=16, pady=(0, 12))
            bar.grid_columnconfigure(2, weight=1)
            self._pv_prev_btn = ctk.CTkButton(bar, text="← " + self._t("pv_prev"), width=96, height=32, corner_radius=8,
                                              fg_color="transparent", border_width=1, border_color="#3A3F48",
                                              text_color="#E6E8EC", command=lambda: self._preview_step(-1))
            self._pv_prev_btn.grid(row=0, column=0)
            self._pv_next_btn = ctk.CTkButton(bar, text=self._t("pv_next") + " →", width=96, height=32, corner_radius=8,
                                              fg_color="transparent", border_width=1, border_color="#3A3F48",
                                              text_color="#E6E8EC", command=lambda: self._preview_step(1))
            self._pv_next_btn.grid(row=0, column=1, padx=(8, 0))
            self._pv_info = ctk.CTkLabel(bar, text="", font=("Arial", 11), text_color="#9AA1AC")
            self._pv_info.grid(row=0, column=2, padx=(16, 0))
            self._pv_dl_btn = ctk.CTkButton(bar, text=self._t("pv_download"), width=100, height=32, corner_radius=8,
                                            fg_color=ACCENT, hover_color=ACCENT_HOVER, text_color="#1F1300",
                                            font=("Arial", 11, "bold"),
                                            command=lambda: self.quick_download(self._preview_imgs[self._preview_index]))
            self._pv_dl_btn.grid(row=0, column=3, padx=(8, 0))
            self._pv_close_btn = ctk.CTkButton(bar, text=self._t("pv_close"), width=72, height=32, corner_radius=8,
                                               fg_color="transparent", border_width=1, border_color="#3A3F48",
                                               text_color="#E6E8EC", command=self._close_preview)
            self._pv_close_btn.grid(row=0, column=4, padx=(8, 0))

            self._preview.bind("<Left>", lambda _e: self._preview_step(-1))
            self._preview.bind("<Right>", lambda _e: self._preview_step(1))
            self._preview.bind("<Escape>", lambda _e: self._close_preview())
        else:
            self._preview.deiconify()
            self._preview.lift()
        self._preview.title(self._t("img_open"))
        self._pv_prev_btn.configure(text="← " + self._t("pv_prev"))
        self._pv_next_btn.configure(text=self._t("pv_next") + " →")
        self._pv_dl_btn.configure(text=self._t("pv_download"))
        self._pv_close_btn.configure(text=self._t("pv_close"))
        self._show_preview_frame()

    def _preview_step(self, delta: int) -> None:
        if not self._preview_imgs:
            return
        self._preview_index = (self._preview_index + delta) % len(self._preview_imgs)
        self._show_preview_frame()

    def _preview_key(self, action: str) -> None:
        if self._preview is None or not self._preview.winfo_exists():
            return
        if action == "left":
            self._preview_step(-1)
        elif action == "right":
            self._preview_step(1)
        else:
            self._close_preview()

    def _show_preview_frame(self) -> None:
        if not self._preview_imgs:
            return
        url = self._preview_imgs[self._preview_index]
        info = self.image_meta.get(url, {})
        big = info.get("img")
        if big is None:
            self._pv_label.configure(image=None, text="—", text_color="#9AA1AC")
        else:
            try:
                scale = min(860 / max(big.width, 1), 560 / max(big.height, 1), 4.0)
                size = (max(1, int(big.width * scale)), max(1, int(big.height * scale)))
                # 用原始字节重取更大预览尺寸：直接放大缓存的缩略图会糊，这里改用原图
                raw_img = self._fetch_preview_image(url)
                if raw_img is not None:
                    raw_img.thumbnail((860, 560), Image.Resampling.LANCZOS)
                    size = raw_img.size
                    self._preview_img = ctk.CTkImage(light_image=raw_img, dark_image=raw_img, size=size)
                    self._pv_label.configure(image=self._preview_img, text="")
                else:
                    self._pv_label.configure(image=None, text="—")
            except Exception:
                self._pv_label.configure(image=None, text="—")
        w, h = info.get("w") or 0, info.get("h") or 0
        dims = f"{w}×{h}  ·  " if w and h else ""
        size_kb = info.get("size") or 0
        kb = f"{size_kb / 1024:.0f} KB  ·  " if size_kb else ""
        self._pv_info.configure(
            text=f"{dims}{kb}{self._t('pv_index', i=self._preview_index + 1, total=len(self._preview_imgs))}"
        )

    def _fetch_preview_image(self, url: str) -> Image.Image | None:
        data, _ = scraper.fetch_image(url, timeout=10)
        if data is None:
            return None
        try:
            return Image.open(BytesIO(data)).convert("RGBA")
        except Exception:
            return None

    def _close_preview(self) -> None:
        if self._preview is not None:
            try:
                self._preview.withdraw()
            except Exception:
                pass

    # ================================================================ 保存
    def _make_task(self, url: str) -> downloader.ImageTask:
        info = self.image_meta.get(url, {})
        ref = self.ref_map.get(url)
        title = self.result.title if self.result else ""
        index = (self._visible.index(url) + 1) if url in self._visible else 1
        ext = downloader.guess_extension(url)
        return downloader.ImageTask(
            url=url, title=title, index=index,
            width=int(info.get("w") or 0), height=int(info.get("h") or 0),
            ext=ext, alt=(ref.alt if ref else ""),
        )

    def quick_download(self, url: str) -> None:
        if self.save_path is None:
            messagebox.showwarning(self._t("dlg_tip"), self._t("no_dir"))
            return
        directory = self.save_path
        task = self._make_task(url)
        pattern = str(self.settings.get("pattern") or downloader.DEFAULT_PATTERN)
        webp_mode = str(self.settings.get("webp_mode") or "keep")

        def work() -> None:
            try:
                path = downloader.save_single_image(directory, task, pattern=pattern, webp_mode=webp_mode)
                self._queue.put(("single_done", path))
            except Exception as exc:
                self._queue.put(("single_done", None, str(exc)))

        threading.Thread(target=work, daemon=True).start()

    def on_download_text(self) -> None:
        if self.save_path is None:
            messagebox.showwarning(self._t("dlg_tip"), self._t("no_dir"))
            return
        content = self.text_box.get("1.0", "end").rstrip("\n")
        if not content.strip():
            messagebox.showwarning(self._t("dlg_tip"), self._t("no_text"))
            return
        try:
            title = self.result.title if self.result else ""
            url = self.result.url if self.result else ""
            path = downloader.save_text(self.save_path, content, title, url)
        except OSError as exc:
            messagebox.showerror(self._t("dlg_err"), str(exc))
            return
        self._status(self._t("text_saved", name=path.name))

    def on_download_images(self) -> None:
        if self._busy:
            return
        if self.save_path is None:
            messagebox.showwarning(self._t("dlg_tip"), self._t("no_dir"))
            return
        if not self.image_vars:
            messagebox.showwarning(self._t("dlg_tip"), self._t("no_img"))
            return
        selected = [u for u in self._visible if u in self.image_vars and self.image_vars[u].get() == 1]
        if not selected:
            messagebox.showwarning(self._t("dlg_tip"), self._t("no_select"))
            return

        directory = self.save_path
        tasks = [self._make_task(u) for u in selected]
        pattern = str(self.settings.get("pattern") or downloader.DEFAULT_PATTERN)
        webp_mode = str(self.settings.get("webp_mode") or "keep")
        title = self.result.title if self.result else ""
        self._set_busy(True, self._t("download_img"))

        def work() -> None:
            def progress(done: int, total: int) -> None:
                self._queue.put(("progress", done, total))

            report = downloader.save_images(
                directory, tasks, on_progress=progress, pattern=pattern,
                webp_mode=webp_mode, title=title,
            )
            self._queue.put(("save_done", report))

        threading.Thread(target=work, daemon=True).start()

    def _on_save_done(self, report: downloader.SaveReport) -> None:
        self._set_busy(False)
        if report.failed == 0:
            self._status(self._t("img_saved", ok=report.ok))
        elif report.ok == 0:
            self._status(self._t("img_all_failed", fail=report.failed))
            messagebox.showerror(
                self._t("dlg_err"),
                self._t("img_all_failed", fail=report.failed) + "\n\n" + "\n".join(report.errors[:3]),
            )
        else:
            self._status(self._t("img_partial", ok=report.ok, fail=report.failed))

    # ================================================================ 线程通信
    def _poll_queue(self) -> None:
        try:
            while True:
                msg = self._queue.get_nowait()
                self._handle_message(msg)
        except queue.Empty:
            pass
        finally:
            self.after(80, self._poll_queue)

    def _handle_message(self, msg: tuple) -> None:
        kind = msg[0]
        if kind == "fetch_ok":
            self._on_fetch_ok(msg[1], msg[2])
        elif kind == "fetch_err":
            self._on_fetch_err(msg[1], msg[2])
        elif kind == "thumb_ok":
            _, gen, url, img, w, h, size, fmt = msg
            if gen == self._generation:
                self._on_thumb_ok(gen, url, img, w, h, size, fmt)
        elif kind == "thumb_done":
            _, gen, total = msg
            if gen == self._generation:
                loaded = len(self.image_meta)
                if total:
                    self.img_meta.configure(text=self._t("img_loaded", loaded=loaded, total=total))
                self._status(self._t("success", texts=self._char_count(), imgs=loaded))
        elif kind == "progress":
            _, done, total = msg
            self.status_label.configure(text=f"{done}/{total}")
        elif kind == "save_done":
            self._on_save_done(msg[1])
        elif kind == "single_done":
            path = msg[1]
            if path is None:
                self._status(self._t("single_failed"))
            else:
                self._status(self._t("single_saved", name=name_of(path)))
        elif kind == "update_info":
            self._on_update_info(msg[1])
        elif kind == "ext_push":
            self._apply_extension_push(msg[1])

    # ================================================================ 插件推送
    def _start_bridge(self) -> None:
        try:
            self._bridge.start()
        except Exception:
            pass

    def _on_extension_push(self, data: dict) -> None:
        """来自插件的采集结果（后台线程调用），转入队列由主线程处理。"""
        self._queue.put(("ext_push", data))

    def _apply_extension_push(self, data: dict) -> None:
        try:
            images = [u for u in (data.get("images") or []) if isinstance(u, str) and u.startswith("http")]
            url = str(data.get("url") or "")
            title = str(data.get("title") or "")
            text = str(data.get("text") or "")
            res = scraper.FetchResult(url=url, title=title, text=text, images=images)
            self._generation += 1
            gen = self._generation
            self._clear_previews()
            self.result = res
            self.ref_map = res.ref_map()
            if url:
                self.url_entry.delete(0, "end")
                self.url_entry.insert(0, url)
            self.text_box.insert("1.0", text)
            self.text_meta.configure(text=f"{res.char_count} chars")
            self.image_urls = list(images)
            if url or images:
                self.show_page("grab")
            if images:
                self.tabview.set(self._tab_names["img"])
                self._load_thumbnails(gen, images)
            else:
                self.img_meta.configure(text=self._t("no_img"))
            self._status(self._t("success", texts=res.char_count, imgs=len(images)))
        except Exception:
            pass

    # ================================================================ 杂项
    def _set_busy(self, busy: bool, status: str = "") -> None:
        self._busy = busy
        state = "disabled" if busy else "normal"
        self.fetch_btn.configure(state=state)
        self.download_img_btn.configure(state=state)
        if status:
            self._status(status)

    def _status(self, text: str) -> None:
        self.status_label.configure(text=text)

    def _char_count(self) -> int:
        return self.result.char_count if self.result else 0

    def _on_close(self) -> None:
        try:
            self.settings["window_geometry"] = self.geometry()
            self.settings.save()
        except Exception:
            pass
        try:
            self._bridge.stop()
        except Exception:
            pass
        finally:
            self.destroy()


def name_of(path: Path) -> str:
    return path.name


def run() -> None:
    """应用入口，含 Windows 高 DPI 修正。"""
    try:
        if sys.platform.startswith("win"):
            from ctypes import windll

            windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

    app = ShigeApp()
    app.mainloop()
