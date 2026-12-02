#!/bin/zsh
cd "$(dirname "$0")"
if ! nc -z 127.0.0.1 11111 >/dev/null 2>&1; then
  echo "OpenD is not listening on 127.0.0.1:11111. The site will still open and show 未连接."
fi
(sleep 0.8 && open "http://127.0.0.1:8000") &
exec .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
