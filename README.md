# 拾格 · SHIGE

一款跨平台（macOS / Windows）的网页文字与图片采集桌面客户端。
输入网址即可提取页面**正文文字**与**全部图片**，支持筛选、命名模板、全屏预览，
并内置浏览器插件、GitHub 版本更新检测。

- 作者：©JohnJHZhang
- GitHub 仓库：https://github.com/JohnJHZhang/SHIGE
- 个人主页：https://github.com/JohnJHZhang
- 个人网站：https://johnjhzhang.com
- 当前版本：**v3.0.1**

---

## 一、功能

### 内容采集
- 输入网址自动补全协议，`example.com` 也能直接抓
- **正文智能提取**：优先识别 `article` / `main` 等正文容器，自动剔除导航栏、页脚、脚本、广告等 12 类噪声标签
- **图片批量提取**：抓取 `<img>`、懒加载属性（`data-src` / `data-original` / `data-lazy-src` 等）、`srcset` 最大候选、内联 `background-image` 与 `og:image`；自动补全相对路径、去重、过滤 base64 内联图
- 编码自适应：响应头 → 自动探测 → UTF-8 → GB18030 → Big5，中文站点不乱码

### 图片筛选与下载（参考 Fatkun 采集插件）
- **尺寸过滤**：最小宽 / 最小高（像素）
- **体积过滤**：最小文件体积（KB）
- **比例过滤**：全部 / 横图 / 竖图 / 方图 / 长图
- **格式过滤**：全部 / JPG / PNG / WebP / GIF / SVG / AVIF / BMP / ICO
- **WebP 转换**：保留原格式 / 转为 JPG / 转为 PNG
- **命名模板**：`{title}` 页面标题、`{index}` 序号、`{width}` `{height}` 像素、`{date}` 日期、`{name}` 原文件名、`{ext}` 扩展名，`/` 自动建子目录；默认 `{title}/{index}_{width}x{height}{ext}`
- 单击选中、**Shift 连选**、**双击全屏预览**（← / → 翻页，Esc 关闭）、**Ctrl/⌘+点击或中键快速下载单图**

### 预览与保存
- 文字预览框可直接编辑，保存的是你编辑后的内容
- 图片以缩略图网格展示，支持全选 / 取消全选
- 文字保存为「页面标题 + 时间戳」命名，UTF-8 BOM 编码，Windows 记事本打开无乱码
- 图片按真实格式（魔数判定）保存为 `.jpg` `.png` `.webp` `.gif` `.svg` `.avif` 等
- **真实成败统计**：部分图片下载失败会如实提示「已保存 X 张，失败 Y 张」，不再谎报成功

### 内置浏览器插件（一键安装）
- 程序内置自研 MV3 扩展「拾格 · SHIGE 采集助手」，可**一键**复制到用户目录并以加载扩展模式启动浏览器
- 支持：采集当前页 / 所有标签页（Alt+X / Option+X）、右键采集单图或页面、弹窗缩略图网格批量下载
- 扩展采集结果通过本地桥（`127.0.0.1:56595`）自动推送到桌面客户端
- 也可按界面指引手动「加载已解压的扩展程序」安装（扩展 ID：`nehankgbeendmjjnmcnojfmpgocbbadi`）

> 说明：出于安全策略，Chrome / Edge 不允许应用静默安装非商店扩展；
> 因此「一键安装」完成的是自动化程度最高的路径——写目录、探测浏览器、带扩展启动浏览器。

### 版本更新检测与缓存清理
- 启动后在后台查询 GitHub 最新 Release，**有新版本时在侧栏版本号位置高亮提示**（如 `v3.0.1 → v3.1.0`），点击直达发布页
- 关于页提供「检查更新」按钮
- **修复更新 / 覆盖安装后本地缓存不清除**：版本变化时自动清空 `cache/` 缓存目录并刷新版本标记；从旧版 `WebGrabber` 升级时自动迁移配置（保存目录、语言、主题不丢）并删除旧目录残留

### 界面
- **简约风格**：浅底、细线、少圆角，单一琥珀强调色取自新 logo；四页导航（采集 / 浏览器插件 / 偏好设置 / 关于）
- **左侧导航栏**，左下角常驻作者 ID、GitHub、个人网站与版本号，链接可点击直达
- 五语言界面：简体中文 / 繁體中文 / English / 日本語 / 한국어（含全部弹窗提示）
- 明暗双主题切换
- 语言、主题、保存目录、窗口尺寸、筛选偏好、命名模板自动记忆

### 性能与稳定性
- 全部网络请求在后台线程执行，采集时窗口不卡死、可继续操作
- 图片缩略图 8 线程并发加载，逐张流式出现
- 请求超时保护：页面 15 秒、单图 8 秒，失败有明确错误提示

---

## 二、安装与运行

### 直接使用（推荐）
- macOS：打开 `SHIGE-3.0.1-macOS-arm64.dmg`，把应用拖入「应用程序」
- Windows：运行 `SHIGE-3.0.1-windows-x64.exe`

### 从源码运行
```bash
pip install -r requirements.txt
python main.py
```

### 自行构建
```bash
# macOS → 产出 .app 与 .dmg
./scripts/build_macos.sh

# Windows → 产出 .exe
scripts\build_windows.bat
```

---

## 三、项目结构

```
SHIGE/
├── main.py                      程序入口
├── SHIGE.spec                   PyInstaller 打包配置（双平台通用）
├── requirements.txt             依赖清单
├── src/shige/
│   ├── version.py               版本号、作者、仓库地址（单一来源）
│   ├── paths.py                 资源定位（源码 / 打包通用）
│   ├── settings.py              配置持久化、旧版迁移、升级清缓存
│   ├── i18n.py                  五语言文案表（120 键）
│   ├── scraper.py               抓取与解析（纯逻辑，不依赖界面）
│   ├── filters.py               图片筛选规则
│   ├── downloader.py            命名模板、格式转换与图片保存
│   ├── updater.py               GitHub 版本更新检测
│   ├── extinstall.py            浏览器插件安装引导与本地接收桥
│   ├── extension/               内置 MV3 浏览器扩展（随应用打包）
│   └── app.py                   简约风格界面层
├── resources/                   应用图标（icns / ico / png）
├── scripts/
│   ├── build_macos.sh           macOS 构建
│   └── build_windows.bat        Windows 构建
└── 发布包/                       构建产物
```

---

## 四、更新说明

### v3.0.1
- GitHub 仓库更名为 `JohnJHZhang/SHIGE`（原 `WebScrapingTool`，旧地址自动重定向）
- 更新检测与关于页的仓库链接同步改为 `https://github.com/JohnJHZhang/SHIGE`
- 内置浏览器插件版本号同步至 `3.0.1`

### v3.0.0

### 新增
- 软件正式更名为 **拾格 · SHIGE**，本地项目目录更名为英文 `SHIGE/`，包名 `shige`
- 全新 **简约风格界面**：四页导航布局 + 琥珀强调色
- **图片智能筛选**：宽高、体积、长宽比、格式
- **命名模板**（变量 + 子目录）与 **WebP → JPG / PNG 转换**
- **全屏大图预览**（键盘翻页）与图片卡片交互（单击选中 / Shift 连选 / 双击预览 / 快速下载）
- **内置浏览器插件一键安装**与本地接收桥
- **GitHub 版本更新检测**，版本号处提示新版本
- 新 logo 图标（icns / ico / 应用内 logo 全套）

### 修复
| 问题 | 修复方式 |
|---|---|
| 更新版本或覆盖安装后本地缓存数据不清除 | 启动时比对版本号，变化即清空 `cache/`；旧版目录整体迁移并删除残留 |
| 旧版配置升级后丢失 | 自动把 `WebGrabber` 配置迁移到 `SHIGE` 配置目录 |
| 版本提示无更新渠道 | 侧栏版本号可点击，有新版本时高亮并可直达发布页 |

### 变更
- 版本号由 `v2.0.0` 提升至 `v3.0.0`
- 应用标识改为 `com.johnjhzhang.shige`，可执行名 `SHIGE`，`.app` 名 `拾格 SHIGE.app`
- 配置目录改为 `SHIGE`（macOS `~/Library/Application Support/SHIGE`，Windows `%APPDATA%\SHIGE`）

### 已知限制
- 仅支持服务端渲染页面；纯前端渲染的 SPA 站点需无头浏览器方案
- SVG 图片可保存但不生成位图缩略图（Pillow 限制）
- 浏览器插件受浏览器安全策略限制，无法静默安装，需通过引导方式加载
- macOS 版为 ad-hoc 签名，他人下载首次打开需右键「打开」放行

---

## 五、免责声明

本工具仅用于个人学习与内容归档，请遵守目标网站的 `robots.txt` 与服务条款，勿用于高频抓取或商业转载。使用产生的一切后果由使用者自行承担。
