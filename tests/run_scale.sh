#!/bin/sh
# замер времени горячих функций на копии базы, умноженной в N раз (по умолчанию 1 5 25). боевая база не трогается
set -e
BASH_REMATCH=1
cd "$(dirname "$0")/.."
for k in ${@:-1 5 25}; do
  docker exec grace_stars_bot sh -c 'rm -rf /dev/shm/sc && mkdir -p /dev/shm/sc/data && cp /app/data/database.db /dev/shm/sc/data/ && cp /app/stars.jpg /app/*.py /dev/shm/sc/'
  for f in bot.py webapp_api.py partners.py api_partners.py; do docker exec -i grace_stars_bot sh -c "cat > /dev/shm/sc/$f" < "$f"; done
  docker exec -i grace_stars_bot sh -c "cd /dev/shm/sc && python - $k" < tests/scale_check.py
done
docker exec grace_stars_bot rm -rf /dev/shm/sc
