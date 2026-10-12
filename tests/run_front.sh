#!/bin/sh
# обход фронта на живом api в режиме «только чтение». выдает себе вход админа на час и убирает его после проверки
set -e
cd "$(dirname "$0")/.."
mkdir -p scraper_data/qa
# подписанные initData мини-аппа и временная веб-сессия первого админа (токены не печатаются, файл в .gitignore)
docker exec -i grace_stars_bot sh -c 'cd /app && python -' > scraper_data/qa/initdata.txt <<'EOF'
import os, json, time, hmac, hashlib, secrets, sqlite3, urllib.parse
tok = os.environ["BOT_TOKEN"]
admin = int([x for x in os.environ["ADMIN_IDS"].split(",") if x.strip().isdigit()][0])
c = sqlite3.connect("data/database.db")
name = (c.execute("SELECT username FROM users WHERE user_id = ?", (admin,)).fetchone() or ["tester"])[0] or "tester"
d = {"auth_date": str(int(time.time())), "user": json.dumps({"id": admin, "first_name": "QA", "username": name.lstrip("@")}, separators=(",", ":"))}
dcs = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
d["hash"] = hmac.new(hmac.new(b"WebAppData", tok.encode(), hashlib.sha256).digest(), dcs.encode(), hashlib.sha256).hexdigest()
s = "qa" + secrets.token_hex(24)
c.execute("DELETE FROM web_sessions WHERE token LIKE 'qa%'")
c.execute("INSERT INTO web_sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)", (s, admin, int(time.time()), int(time.time()) + 3600))
c.commit()
print(urllib.parse.urlencode(d)); print(s)
EOF
chmod 600 scraper_data/qa/initdata.txt
cp tests/front_crawl.py scraper_data/qa/front_crawl.py
rc=0
docker exec grace_scraper python /data/qa/front_crawl.py || rc=$?
docker exec grace_stars_bot python -c "import sqlite3; c = sqlite3.connect('/app/data/database.db'); c.execute(\"DELETE FROM web_sessions WHERE token LIKE 'qa%'\"); c.commit()"
: > scraper_data/qa/initdata.txt
exit $rc
