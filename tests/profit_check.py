"""проверка справочного учета подарков бота: запись стоимости, подгрузка истории и то, что в чистую прибыль они НЕ входят. сеть замокана: tests/run_profit.sh"""
import asyncio, logging, time
logging.disable(logging.CRITICAL)
import bot as B, webapp_api as W
W.B = B
B.init_db()
fails = []
def check(name, cond, info=""):
    print(("  ok   " if cond else "  ПРОВАЛ ") + name + (f" — {info}" if info else ""))
    if not cond: fails.append(name)
logs = []
async def _log(text, topic=None, **k): logs.append(text)
B.log_to_group = _log
async def _noop(*a, **k): return None
B.check_bot_star_balance = _noop
now = int(time.time())
B._set_setting("last_ton_rub", "100"); B._set_setting("star_cost_ton", "0.0125")   # 1,25 ₽ за звезду
B._set_setting("ton_cost_rate", "100")   # с 29.10 подарки по курсу закупки TON — ставим его равным рынку
U = 990500001
B.db_query("INSERT OR IGNORE INTO users (user_id, username, created_at) VALUES (?, 'giftuser', ?)", (U,now), commit=True)
B.db_query("DELETE FROM gift_costs", commit=True)
SENT = {"err": None, "have": 1000, "price": 15}
async def _pick(g): return "gid", SENT["price"]
async def _have(): return SENT["have"]
async def _send(uid, gift, text): return SENT["err"]
B.gift_pick, B.bot_stars_amount, B.gift_send_api = _pick, _have, _send

async def main():
    print("=== 1. стоимость отправленного подарка")
    p0 = B.net_profit(now - 5, now + 600)[2]
    check("до подарка расход на подарки = 0", B.gift_expense(now - 5, now + 600) == 0)
    r = await B.send_telegram_gift(U, "gid", "тест", reason="за первую покупку")
    check("подарок отправлен", r == "sent")
    row = B.db_query("SELECT user_id, stars, cost_rub, reason FROM gift_costs", fetchall=True)
    check("записан расход: 15 ⭐ × 1,25 ₽ = 18,75 ₽", len(row) == 1 and row[0][1] == 15 and abs(row[0][2] - 18.75) < 0.01 and row[0][0] == U, str(row))
    p1 = B.net_profit(now - 5, now + 600)[2]
    check("чистая прибыль уменьшилась ровно на стоимость подарка (18,75 ₽)", abs((p0 - p1) - 18.75) < 0.01, f"{p0} → {p1}")
    check("подарки вычитаются из прибыли (по умолчанию)", B.bonus_expense(now - 5, now + 600) == (0, 18.75) and abs(B.gift_expense(now - 5, now + 600) - 18.75) < 0.01)
    B._set_setting("gifts_in_profit", "0")
    check("выключатель: подарки не в прибыли", B.bonus_expense(now - 5, now + 600) == (0, 0))
    B._set_setting("gifts_in_profit", "1")
    SENT["err"] = "Bad Request: user blocked"
    r = await B.send_telegram_gift(U, "gid", "тест", reason="")
    check("отказ telegram — расхода нет", r == "failed" and B.db_query("SELECT COUNT(*) FROM gift_costs", fetchone=True)[0] == 1)
    SENT["err"] = None; SENT["have"] = 3
    r = await B.send_telegram_gift(U, "gid", "тест", reason="")
    check("не хватило звезд бота — подарок в очереди, расхода пока нет", r == "queued" and B.db_query("SELECT COUNT(*) FROM gift_costs", fetchone=True)[0] == 1)
    SENT["have"] = 1000; B.LOW_STARS_LIMIT = 10
    await B.flush_gift_queue()
    check("подарок из очереди отправлен — расход записан", B.db_query("SELECT COUNT(*) FROM gift_costs", fetchone=True)[0] == 2)

    print("=== 2. подарки не попадают в прибыль клиента")
    ins = W.user_insights(U, True)
    check("в прибыли клиента подарки ему не вычитаются", ins["profit"]["free"] == 0 and not any("подарк" in x["name"] for x in ins["profit"]["free_parts"]), str(ins["profit"]["free_parts"]))

    print("=== 3. подгрузка истории подарков")
    B.db_query("DELETE FROM gift_costs", commit=True); B.db_query("DELETE FROM settings WHERE key IN ('gift_costs_backfilled')", commit=True)
    B.db_query("INSERT INTO star_costs (stars, cost_rub, created_at, free) VALUES (100, 130.0, ?, 0)", (now - 5 * 86400,), commit=True)   # 1,30 ₽ за звезду на тот момент
    B._set_setting("gift_costs_since", str(now - 100))
    TX = [{"date": now - 5 * 86400 + 60, "amount": 15, "receiver": {"transaction_type": "gift_purchase", "type": "user", "user": {"id": 111}}},
          {"date": now - 4 * 86400, "amount": 15, "receiver": {"transaction_type": "gift_purchase", "type": "user", "user": {"id": 222}}},
          {"date": now - 3 * 86400, "amount": 100, "source": {"transaction_type": "invoice_payment", "type": "user", "user": {"id": 1}}},
          {"date": now - 50, "amount": 15, "receiver": {"transaction_type": "gift_purchase", "type": "user", "user": {"id": 333}}}]   # после gift_costs_since — пишется вживую, не подгружается
    state = {"fail": True}
    async def fake_tg(method, payload, _retry=False):
        if state["fail"]: return None, "network: TimeoutError"
        return {"transactions": TX if payload["offset"] == 0 else []}, None
    B.tg_api = fake_tg
    await B.backfill_gift_costs()
    check("ошибка api — ничего не записано и флаг не ставится (повтор при следующем запуске)", B.db_query("SELECT COUNT(*) FROM gift_costs", fetchone=True)[0] == 0 and not B._setting("gift_costs_backfilled"))
    state["fail"] = False
    await B.backfill_gift_costs()
    rows = B.db_query("SELECT user_id, stars, cost_rub FROM gift_costs ORDER BY created_at", fetchall=True)
    check("подгружены только прошлые подарки (2 из 4: пополнение и свежий подарок — нет)", len(rows) == 2 and [r[0] for r in rows] == [111, 222], str(rows))
    check("стоимость по ставке ближайшей по времени записи себестоимости (первый подарок — ровно 15 ⭐ × 1,30 ₽ = 19,50 ₽, второй — по другой ближайшей записи)", abs(rows[0][2] - 19.5) < 0.01 and 10 < rows[1][2] < 40, str(rows))
    check("итог записан в инфо", any("учет подарков" in t for t in logs))
    await B.backfill_gift_costs()
    check("повторный запуск ничего не дублирует", B.db_query("SELECT COUNT(*) FROM gift_costs", fetchone=True)[0] == 2)
    print()
    print(f"=== ИТОГО учет подарков: провалов {len(fails)}" + ("" if not fails else " — " + "; ".join(fails)))
asyncio.run(main())
