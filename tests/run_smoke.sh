#!/bin/sh
# автоматическая проверка на копии базы: код берется из рабочей папки, живой бот и боевая база не трогаются
set -e
cd "$(dirname "$0")/.."
C=grace_stars_bot
docker exec "$C" sh -c 'rm -rf /tmp/smoke && mkdir -p /tmp/smoke/data && cp /app/data/database.db /tmp/smoke/data/ && cp /app/stars.jpg /tmp/smoke/ && cp /app/*.py /tmp/smoke/ && (cp -r /app/assets /tmp/smoke/ 2>/dev/null || true)'
docker cp bot.py "$C":/tmp/smoke/bot.py
docker cp webapp_api.py "$C":/tmp/smoke/webapp_api.py
docker cp partners.py "$C":/tmp/smoke/partners.py
docker cp api_partners.py "$C":/tmp/smoke/api_partners.py
docker cp tests/smoke.py "$C":/tmp/smoke/smoke.py
docker exec "$C" sh -c 'cd /tmp/smoke && python smoke.py 2>&1' | grep -v "Unclosed client session\|Unclosed connector\|^connections: \|^connector: \|^client_session: "
