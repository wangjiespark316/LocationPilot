#!/bin/bash
# 双击启动 LocationPilot
cd "$(dirname "$0")"

# 首次运行自动配置环境
if [ ! -x .venv/bin/python ]; then
  bash setup.sh
fi

# 关闭旧实例
lsof -ti:58765 2>/dev/null | xargs kill 2>/dev/null || true
sleep 1

echo "================================================"
echo "  LocationPilot 正在启动..."
echo "  浏览器将自动打开 http://127.0.0.1:58765"
echo "  关闭此窗口即停止服务"
echo "================================================"

# 稍等后打开浏览器
(sleep 2; open "http://127.0.0.1:58765") &

# 前台运行 Web 服务
# 优先用 .venv 的 Python：内含 cryptography，本地 CA / HTTPS 证书功能完整；
# 用系统 python3 时若缺 cryptography，HTTPS 会不可用、向导第 3 步验证做不了
if [ -x .venv/bin/python ]; then
  .venv/bin/python server.py
else
  python3 server.py
fi
