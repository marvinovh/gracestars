#!/bin/sh
# проверка партнерских ботов на копии базы (в памяти контейнера), telegram подменен. боевая база и бот не трогаются
set -e
cd "$(dirname "$0")/.."
docker exec grace_stars_bot sh -c 'rm -rf /dev/shm/pbt && mkdir -p /dev/shm/pbt/data && cp /app/data/database.db /dev/shm/pbt/data/ && cp /app/stars.jpg /app/*.py /dev/shm/pbt/'
for f in bot.py webapp_api.py partners.py api_partners.py tests/partners_check.py; do docker exec -i grace_stars_bot sh -c "cat > /dev/shm/pbt/$(basename $f)" < "$f"; done
rc=0
docker exec -e PARTNER_KEY=test_partner_key_for_checks_only_123456 grace_stars_bot sh -c 'cd /dev/shm/pbt && python partners_check.py 2>&1' | grep -v "^INFO\|^WARNING\|Unclosed\|^connections\|^connector\|^client_session" || rc=$?
docker exec grace_stars_bot rm -rf /dev/shm/pbt
exit $rc
