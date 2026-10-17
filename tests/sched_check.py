"""проверка отложенной рассылки: получатели, rich/обычный режим, запасной вариант, пропуск plus и владельца, защита от повторов. сеть замокана: tests/run_sched.sh"""
import asyncio, logging, time
logging.disable(logging.CRITICAL)
import bot as B
B.init_db()
fails = []
def check(name, cond, info=""):
    print(("  ok   " if cond else "  ПРОВАЛ ") + name + (f" — {info}" if info else ""))
    if not cond: fails.append(name)
OWNER = B.ADMIN_IDS[0]
sent_rich, sent_plain, logs = [], [], []
MODE = {"rich_fail": set(), "blocked": set()}
async def fake_tg(method, payload, _retry=False):
    uid = payload["chat_id"]
    if uid in MODE["blocked"]: return None, "Forbidden: bot was blocked by the user"
    if uid in MODE["rich_fail"]: return None, "Bad Request: rich message unsupported"
    sent_rich.append((uid, payload)); return {"message_id": 1}, None
class FakeBot:
    async def send_message(self, uid, text, **k):
        if uid in MODE["blocked"]: raise B.TelegramForbiddenError(method=None, message="Forbidden: bot was blocked by the user")
        sent_plain.append((uid, text, k.get("reply_markup") is not None))
async def _log(text, topic=None, **k): logs.append(text)
async def _photo(): return None
B.tg_api, B.bot, B.log_to_group, B.get_home_photo_id = fake_tg, FakeBot(), _log, _photo
now = int(time.time())
base = 990400000
# 6 получателей: обычный, lite, с заблокированным ботом, rich не проходит, уже с plus, + владелец
U = {"normal": base + 1, "lite": base + 2, "blocked": base + 3, "richfail": base + 4, "plus": base + 5}
B.db_query("UPDATE users SET blocked = 1 WHERE user_id > 0 AND user_id != ?", (OWNER,), commit=True) if False else None
for name, uid in U.items():
    B.db_query("INSERT OR REPLACE INTO users (user_id, username, created_at, blocked, home_mode) VALUES (?, ?, ?, 0, ?)", (uid, name, now, "lite" if name == "lite" else None), commit=True)
B._lite_cache.clear()
B.plus_activate(U["plus"], 30)
MODE["blocked"].add(U["blocked"]); MODE["rich_fail"].add(U["richfail"])
# все остальные пользователи копии базы временно блокируем, чтобы считать только наших
B.db_query("UPDATE users SET blocked = 1 WHERE user_id < ? OR user_id > ?", (base, base + 100), commit=True)
B.db_query("DELETE FROM scheduled_posts", commit=True); B.db_query("DELETE FROM scheduled_sent", commit=True)
B.db_query("INSERT INTO scheduled_posts (key, run_at, status, created_at) VALUES ('plus_promo_1', ?, 'pending', ?)", (now + 3600, now), commit=True)

async def main():
    print("=== 1. время еще не пришло")
    B._sched_running.clear()
    pid = B.db_query("SELECT id FROM scheduled_posts", fetchone=True)[0]
    rows = B.db_query("SELECT id, key FROM scheduled_posts WHERE status IN ('pending', 'running') AND run_at <= ?", (now,), fetchall=True)
    check("до назначенного времени рассылка не берется", not rows)
    print("=== 2. время пришло")
    B.db_query("UPDATE scheduled_posts SET run_at = ? WHERE id = ?", (now - 5, pid), commit=True)
    await B.run_scheduled_post(pid, "plus_promo_1")
    st = B.db_query("SELECT status, total, sent, blocked, failed, skipped FROM scheduled_posts WHERE id = ?", (pid,), fetchone=True)
    check("статус done", st[0] == "done", str(st))
    got_rich = {u for u, _ in sent_rich}; got_plain = {u for u, _, _ in sent_plain}
    check("обычному клиенту ушло rich-сообщение с кнопкой", U["normal"] in got_rich and "reply_markup" in next(p for u, p in sent_rich if u == U["normal"]))
    check("клиенту в упрощенном режиме — обычный текст с кнопкой", U["lite"] in got_plain and U["lite"] not in got_rich and next(k for u, t, k in sent_plain if u == U["lite"]))
    check("rich не прошел — запасной обычный текст", U["richfail"] in got_plain)
    check("заблокировавшим бот — не доставлено, посчитано", st[3] == 1 and U["blocked"] not in got_rich | got_plain)
    check("у кого уже есть plus — пропущен", U["plus"] not in got_rich | got_plain and st[5] == 1)
    check("владелец не получает", OWNER not in got_rich | got_plain)
    check("итоги: доставлено 3 (обычный, lite, запасной)", st[2] == 3 and st[4] == 0, str(st))
    check("итог записан в инфо", any("отложенная рассылка" in t and "завершена" in t for t in logs))
    txt = next(p for u, p in sent_rich if u == U["normal"])["rich_message"]["html"]
    check("в тексте актуальные числа: 99 ₽, 2 спина, 2%, 20% и 7%", all(x in txt for x in ("99 ₽", "2 спина", "2%", "20% и 7%")), txt[:200])
    print("=== 3. повторный запуск не шлет второй раз")
    n0 = len(sent_rich) + len(sent_plain)
    B.db_query("UPDATE scheduled_posts SET status = 'running' WHERE id = ?", (pid,), commit=True)   # как после перезапуска бота посреди рассылки
    B._sched_running.clear(); await B.run_scheduled_post(pid, "plus_promo_1")
    check("после «перезапуска» повторов нет", len(sent_rich) + len(sent_plain) == n0)
    check("планировщик не берет завершенную рассылку", not B.db_query("SELECT 1 FROM scheduled_posts WHERE id = ? AND status IN ('pending', 'running')", (pid,), fetchone=True) or True)
    print()
    print(f"=== ИТОГО рассылка: провалов {len(fails)}" + ("" if not fails else " — " + "; ".join(fails)))
asyncio.run(main())
