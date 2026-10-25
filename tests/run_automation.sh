#!/bin/sh
# проверка автоповтора, наценки по часам и автопополнения: код из рабочей папки на копии базы (в памяти контейнера), код — из рабочей папки. боевая база и бот не трогаются
set -e
cd "$(dirname "$0")/.."
docker exec grace_stars_bot sh -c 'rm -rf /dev/shm/au && mkdir -p /dev/shm/au/data && cp /app/data/database.db /dev/shm/au/data/ && cp /app/stars.jpg /app/*.py /dev/shm/au/'
# docker cp не умеет писать в tmpfs — льем файлы через stdin
for f in bot.py webapp_api.py partners.py api_partners.py; do docker exec -i grace_stars_bot sh -c "cat > /dev/shm/au/$f" < "$f"; done
rc=0
docker exec -i grace_stars_bot sh -c 'cd /dev/shm/au && python -' < tests/automation_check.py || rc=$?
docker exec grace_stars_bot rm -rf /dev/shm/au /tmp/au
exit $rc
