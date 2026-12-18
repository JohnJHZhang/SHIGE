@echo off
REM Windows 构建脚本（拾格 · SHIGE） (在 Windows 机器上双击或 cmd 里执行)
REM 用法: scripts\build_windows.bat
setlocal enabledelayedexpansion

cd /d "%~dp0.."

echo ==^> 检查 Python
python -V
if errorlevel 1 (
    echo !! 未找到 python，请先安装 Python 3.10+ 并加入 PATH
    exit /b 1
)

echo ==^> 安装依赖
python -m pip install --quiet --upgrade pip
python -m pip install --quiet -r requirements.txt pyinstaller
if errorlevel 1 (
    echo !! 依赖安装失败
    exit /b 1
)

for /f "delims=" %%v in ('python -c "import sys;sys.path.insert(0,''src'');from shige.version import __version__;print(__version__)"') do set VERSION=%%v
echo ==^> 版本: %VERSION%

echo ==^> 打包
python -m PyInstaller --noconfirm SHIGE.spec
if errorlevel 1 (
    echo !! 打包失败
    exit /b 1
)

if not exist "dist\SHIGE.exe" (
    echo !! 未找到 exe
    exit /b 1
)

if not exist 发布包 mkdir 发布包
copy /y "dist\SHIGE.exe" "发布包\SHIGE-%VERSION%-windows-x64.exe" >nul
echo ==^> 产物: 发布包\SHIGE-%VERSION%-windows-x64.exe

echo ==^> 完成
endlocal
