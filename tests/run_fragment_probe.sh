#!/bin/sh
# диагностика сессии fragment.com внутри контейнера бота. денег не тратит, значения кук и seed не печатает
set -e
cd "$(dirname "$0")/.."
C=grace_stars_bot
docker exec "$C" sh -c 'mkdir -p /tmp/tonlib && (python -c "import sys; sys.path.insert(0, \"/tmp/tonlib\"); import pytoniq_core" 2>/dev/null || pip install -q --target /tmp/tonlib pytoniq-core 2>&1 | grep -v notice || true)'
docker cp fragment_direct.py "$C":/tmp/tonlib/fragment_direct.py
docker cp tests/fragment_probe.py "$C":/tmp/tonlib/fragment_probe.py
docker exec "$C" python /tmp/tonlib/fragment_probe.py
