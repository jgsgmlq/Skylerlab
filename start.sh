#!/usr/bin/env bash
# 启动个人 AI 研究工作台：必要时创建 Python 虚拟环境，然后启动后端并打开浏览器。
#
#   ./start.sh            首次运行会创建 Python 虚拟环境并安装依赖
#   ./start.sh --no-open  启动后不打开浏览器
#
# 前端在 web/ 里，不打包，由后端的同一个进程提供。改了 web/ 里的文件，浏览器刷新一下就是新的。
# 模型和搜索接口的配置写在项目根目录的 .env 里，示例见 .env.example。

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"

OPEN=1
for arg in "$@"; do
  case "$arg" in
    --no-open) OPEN=0 ;;
    *) echo "未知参数：$arg（可用：--no-open）" >&2; exit 2 ;;
  esac
done

find_python() {
  for candidate in python3.12 python3.13 python3; do
    if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 12) else 1)' 2>/dev/null; then
      echo "$candidate"
      return 0
    fi
  done
  return 1
}

if [ ! -x backend/.venv/bin/python ]; then
  PYTHON="$(find_python)" || { echo "需要 Python 3.12 或更高版本。" >&2; exit 1; }
  echo "创建 Python 虚拟环境（backend/.venv）…"
  "$PYTHON" -m venv backend/.venv
  backend/.venv/bin/python -m pip install --quiet --upgrade pip
  backend/.venv/bin/python -m pip install --quiet -r backend/requirements.txt
fi

URL="http://127.0.0.1:${PORT:-8000}/"
echo "服务地址：${URL}（按 Ctrl+C 停止）"
if [ "$OPEN" -eq 1 ]; then
  (sleep 2 && open "$URL") &
fi
cd backend
exec .venv/bin/python -m app
