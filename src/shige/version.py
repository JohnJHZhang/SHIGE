"""SHIGE 版本与作者信息的唯一来源。

打包脚本、spec、CI、界面、更新检测全部读取这里，避免多处硬编码不一致。
"""

__version__ = "3.0.0"
__version_label__ = "v3.0.0"

__app_name__ = "SHIGE"
__app_name_zh__ = "拾格 · SHIGE"      # 界面显示名 / CFBundleDisplayName
__app_file__ = "拾格 SHIGE"            # .app 文件名（去掉中点，避免路径怪异）
__tagline_zh__ = "网页文字与图片采集器"

__author__ = "JohnJHZhang"
__contact__ = "johnjhzhang@outlook.com"
__bundle_id__ = "com.johnjhzhang.shige"

__github__ = "https://github.com/JohnJHZhang"
__website__ = "https://johnjhzhang.com"
__repo_slug__ = "JohnJHZhang/WebScrapingTool"
__repo__ = f"https://github.com/{__repo_slug__}"
__releases_url__ = f"{__repo__}/releases"
__latest_release_api__ = f"https://api.github.com/repos/{__repo_slug__}/releases/latest"
__tags_api__ = f"https://api.github.com/repos/{__repo_slug__}/tags?per_page=20"
