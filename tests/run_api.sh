#!/bin/sh
# API для партнёров на копии базы в памяти контейнера (боевая база и живой бот не трогаются)
set -e
cd "$(dirname "$0")/.."
docker exec grace_stars_bot sh -c 'rm -rf /dev/shm/apit && mkdir -p /dev/shm/apit/data /dev/shm/apit/code/webapp && cp /app/data/database.db /dev/shm/apit/data/ && cp -r /app/webapp/. /dev/shm/apit/code/webapp/'
for f in bot.py webapp_api.py partners.py api_partners.py fragment_direct.py tests/api_check.py; do [ -f "$f" ] && docker exec -i grace_stars_bot sh -c "cat > /dev/shm/apit/code/$(basename $f)" < "$f"; done
docker exec -i grace_stars_bot sh -c 'cat > /dev/shm/apit/code/webapp/docs-api.html' < webapp/docs-api.html
docker exec -e CODE=/dev/shm/apit/code grace_stars_bot sh -c 'cd /dev/shm/apit && python /dev/shm/apit/code/api_check.py 2>&1 | grep -v "^INFO\|^WARNING:aiogram"'
