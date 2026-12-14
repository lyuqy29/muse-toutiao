#!/usr/bin/env bash
# macOS / Linux 一键安装：建 venv → 装依赖 → 自检
# 用法：bash setup_mac.sh
set -euo pipefail
cd "$(dirname "$0")"

PY="${PYTHON:-python3}"
if ! command -v "$PY" >/dev/null 2>&1; then
  echo "✗ 找不到 python3。先装：https://www.python.org/downloads/ 或 brew install python"
  exit 1
fi

echo "使用解释器：$("$PY" -c 'import sys;print(sys.version.split()[0], sys.executable)')"

# venv 是必须的：Homebrew 的 python 受 PEP 668 保护，直接 pip install 会被拒
if [ ! -d .venv ]; then
  echo "→ 创建虚拟环境 .venv"
  "$PY" -m venv .venv
fi

VPY="./.venv/bin/python"
"$VPY" -m pip install --quiet --upgrade pip
echo "→ 安装依赖（Pillow / edge-tts / imageio-ffmpeg）"
"$VPY" -m pip install --quiet -r requirements.txt

echo
echo "=== 自检 ==="
set +e
"$VPY" scripts/bootstrap.py
BOOT=$?
set -e

echo
if [ $BOOT -ne 0 ]; then
  echo "自检没全过（退出码 $BOOT），按上面提示补。"
  exit $BOOT
fi

cat <<'EOF'
=== 下一步 ===

1) 出片（不需要登录）：
   ./.venv/bin/python scripts/run_pipeline.py --senior --script data/script_tomorrow.json

2) 校准字幕字号（换机必做一次，libass 的 pt→px 系数各平台不同）：
   ./.venv/bin/python scripts/measure_sub.py --video out/final.mp4
   如果提示要改，就 export COMPOSE_ASS_FS_RATIO=<建议值> 后重新渲染

3) 发布：
   ./.venv/bin/python scripts/publish_helper.py --pkg publish_pkg/<包名>
   （浏览器里扫码登录一次；登录态无法从别的机器拷过来）

EOF
