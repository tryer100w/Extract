#!/usr/bin/env bash
# 启动 MQ consumer 进程
# 用法: bash scripts/run_consumer.sh
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"

if [[ ! -d "$BACKEND_DIR/.venv" ]]; then
    echo "[run_consumer] 未检测到 backend/.venv,请先 python -m venv backend/.venv && pip install -r backend/requirements.txt"
    exit 1
fi

# shellcheck disable=SC1091
source "$BACKEND_DIR/.venv/bin/activate"

cd "$BACKEND_DIR"
python -m app.consumer_main