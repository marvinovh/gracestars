#!/usr/bin/env bash
# деплой на сервере: вызывается из github actions по ssh (ключ ограничен этой командой) или руками.
# обновляет код из origin/main и пересобирает только затронутые сервисы.
set -euo pipefail
cd /root/grace

notify() {   # сообщение в инфо-топик группы логов (токен и id берем из .env)
  local BOT_TOKEN LOG_GROUP_ID TOPIC_INFO
  BOT_TOKEN=$(grep -E '^BOT_TOKEN=' .env | head -1 | cut -d= -f2- | tr -d "\"'")
  LOG_GROUP_ID=$(grep -E '^LOG_GROUP_ID=' .env | head -1 | cut -d= -f2- | tr -d "\"'")
  TOPIC_INFO=$(grep -E '^TOPIC_INFO=' .env | head -1 | cut -d= -f2- | tr -d "\"'")
  [ -n "${BOT_TOKEN:-}" ] && [ -n "${LOG_GROUP_ID:-}" ] || return 0
  curl -s -o /dev/null --max-time 10 "https://api.telegram.org/bot${BOT_TOKEN}/sendMessage" \
    --data-urlencode "chat_id=${LOG_GROUP_ID}" --data-urlencode "message_thread_id=${TOPIC_INFO:-1706}" \
    --data-urlencode "parse_mode=HTML" --data-urlencode "text=$1" || true
}

exec 9>/tmp/grace-deploy.lock
flock -n 9 || { echo "деплой уже идет"; exit 1; }

if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
  echo "на сервере есть незакоммиченные правки — деплой отменен"
  notify "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> деплой отменен: на сервере есть незакоммиченные правки"
  exit 1
fi

git fetch -q origin main
OLD=$(git rev-parse HEAD); NEW=$(git rev-parse origin/main)
if [ "$OLD" = "$NEW" ]; then
  echo "сервер уже на ${NEW:0:7} — пересборка не нужна"
  exit 0
fi
if git merge-base --is-ancestor "$NEW" "$OLD"; then
  echo "сервер впереди origin/main (${OLD:0:7}) — нечего обновлять"
  exit 0
fi
git merge --ff-only -q origin/main

CHANGED=$(git diff --name-only "$OLD" "$NEW")
SERVICES=""
echo "$CHANGED" | grep -q '^scraper/' && SERVICES="$SERVICES scraper"
echo "$CHANGED" | grep -qE '^(shop/nginx\.conf|docker-compose\.yml)' && SERVICES="$SERVICES site"   # статика сайта (shop/public) смонтирована — ей пересборка не нужна
echo "$CHANGED" | grep -qvE '^(scraper/|shop/|\.github/|README\.md|CLAUDE\.md|\.gitignore|deploy\.sh)' && SERVICES="$SERVICES bot"
echo "изменения ${OLD:0:7}..${NEW:0:7}, пересобираю:${SERVICES:- ничего}"

if [ -n "$SERVICES" ]; then
  docker compose up -d --build $SERVICES
  echo "$SERVICES" | grep -q site && docker compose restart site
  if echo "$SERVICES" | grep -q bot; then
    for i in $(seq 1 30); do
      docker logs --since 2m grace_stars_bot 2>&1 | grep -q "Start polling" && break
      sleep 2
    done
    if ! docker logs --since 2m grace_stars_bot 2>&1 | grep -q "Start polling"; then
      notify "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch деплой ${NEW:0:7}: бот не запустился, проверьте логи"
      exit 1
    fi
  fi
fi
MSG=$(git log -1 --pretty=%s "$NEW" | sed 's/&/\&amp;/g; s/</\&lt;/g; s/>/\&gt;/g')
notify "<tg-emoji emoji-id='5323266149805240687'>⚽️</tg-emoji> деплой <code>${NEW:0:7}</code>: ${MSG}"
echo "готово"
