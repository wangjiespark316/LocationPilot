#!/bin/bash
# LocationPilot 首次环境配置
# 用 uv 安装独立 Python 3.13（系统自带的 Python 3.14 缺少开发头文件，无法编译依赖）
set -euo pipefail
cd "$(dirname "$0")"

PYBIN=".venv/bin/python"
if [ -x "$PYBIN" ] && "$PYBIN" -c "import pymobiledevice3" 2>/dev/null; then
  echo "环境已就绪（pymobiledevice3 已安装）。"
  exit 0
fi

echo "==> 首次配置：准备 Python 3.13 运行环境（仅需一次）"
BOOT="/tmp/lp_uv_bootstrap"
rm -rf "$BOOT"
python3 -m venv "$BOOT"
# uv 为预编译二进制，无需 C 编译；国内走阿里云镜像
"$BOOT/bin/pip" install -q -i https://mirrors.aliyun.com/pypi/simple/ uv
UV="$BOOT/bin/uv"

echo "==> 下载独立 Python 3.13"
"$UV" python install 3.13
echo "==> 创建虚拟环境"
"$UV" venv --python 3.13 .venv
echo "==> 安装 pymobiledevice3"
"$UV" pip install --python "$PYBIN" -i https://mirrors.aliyun.com/pypi/simple/ -r requirements.txt

echo "==> 下载 go-ios（设备检测用）"
if [ ! -x bin/ios ]; then
  mkdir -p bin
  # --fail：HTTP 错误直接失败，不把错误页当 zip 存下来；解压前先验压缩包完整性
  curl -fL -o bin/go-ios-mac.zip "https://github.com/danielpaulus/go-ios/releases/download/v1.3.2/go-ios-mac.zip"
  (cd bin && unzip -tq go-ios-mac.zip && unzip -o go-ios-mac.zip && chmod +x ios)
fi

echo "==> 配置完成"
"$PYBIN" -m pymobiledevice3 version
