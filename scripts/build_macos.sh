#!/usr/bin/env bash
# macOS / Linux 构建脚本（拾格 · SHIGE）
# 用法: ./scripts/build_macos.sh
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

PY="${PYTHON:-python3}"
if [ -x "/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14" ]; then
  PY="${PYTHON:-/Library/Frameworks/Python.framework/Versions/3.14/bin/python3.14}"
fi

echo "==> Python: $($PY -V)"
echo "==> 安装依赖"
$PY -m pip install --quiet --upgrade pip
$PY -m pip install --quiet -r requirements.txt pyinstaller

VERSION=$($PY -c "import sys;sys.path.insert(0,'src');from shige.version import __version__;print(__version__)")
echo "==> 版本: $VERSION"

echo "==> 打包"
$PY -m PyInstaller --noconfirm SHIGE.spec

APP="dist/拾格 SHIGE.app"
if [ -d "$APP" ]; then
  echo "==> 产物: $APP"
  du -sh "$APP"
  echo "==> 生成 DMG"
  mkdir -p 发布包
  DMG="发布包/SHIGE-${VERSION}-macOS-$(uname -m).dmg"
  rm -f "$DMG"
  if command -v hdiutil >/dev/null 2>&1; then
    hdiutil create -volname "SHIGE" -srcfolder "$APP" -ov -format UDZO "$DMG" >/dev/null
    echo "==> DMG: $DMG"
    du -sh "$DMG"
  else
    echo "!! 未找到 hdiutil，跳过 DMG（仅 macOS 可用）"
  fi
else
  echo "!! 未找到 .app，请检查打包日志"
  exit 1
fi

echo "==> 完成"
