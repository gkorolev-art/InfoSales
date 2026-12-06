#!/bin/zsh
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -x .venv/bin/python ]]; then
  echo "Сначала установите зависимости по инструкции README.md."
  read -r "reply?Нажмите Enter, чтобы закрыть окно. "
  exit 1
fi
echo "InfoSales: http://127.0.0.1:8000"
echo "Оставьте это окно открытым. Для остановки нажмите Ctrl+C."
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers
