"""проверка API для партнёров на копии базы: маршруты по ключу, кабинет, админка, деньги. выдача, cryptobot и сеть подменены"""
import asyncio, json, os, sys, time
sys.path.insert(0, os.environ.get("CODE", "/tmp/code"))
import bot, webapp_api, api_partners as AP
from aiohttp.test_utils import TestServer, TestClient

R = []
def ok(name, cond, extra=""):
    R.append((name, bool(cond))); print(("  ok   " if cond else "  FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))

logs = []
async def fake_log(t, topic=None, *a, **k): logs.append((topic, t))
bot.log_to_group = fake_log
told = []
async def fake_tell(uid, text): told.append((uid, text))
AP._tell = fake_tell
async def rate(): return 112.0
bot.get_ton_rub = rate
async def fee(): return 0.0007
bot.get_network_fee_ton = fee
bot.get_star_cost_ton_db = lambda: 0.0100
bot.premium_ton = lambda m: {3: 9.5, 6: 13.0, 12: 23.0}[m]
bot.fragment_paused = lambda: False
MODE = {"r": "ok"}
FREE = []
async def fake_issue(username, amount, ctx=None, free=False, _try=0):
    FREE.append(free)
    await asyncio.sleep(0.05)
    if MODE["r"] == "ok":
        ctx["tx_hash"] = "h%d%s" % (amount, time.time()); ctx["cost_ton"] = amount * 0.0099; return True
    if MODE["r"] == "notfound":
        ctx["err_text"] = "recipient not found"; return False
    ctx["ambiguous"] = True; ctx["err_text"] = "timeout"; return False
async def fake_prem(username, months, ctx=None, _try=0, free=False):
    FREE.append(free)
    ctx["tx_hash"] = "p%d" % months; ctx["cost_ton"] = 9.4; return True
bot.issue_stars_via_fragment = fake_issue
bot.issue_premium_via_fragment = fake_prem

async def main():
    bot.init_db(); AP.init_tables(); webapp_api.B = bot; webapp_api.init_tables()
    owner = bot.db_query("SELECT user_id FROM users WHERE username LIKE '@%' AND user_id NOT IN (SELECT owner_id FROM api_partners) LIMIT 1", fetchone=True)[0]
    admin = bot.ADMIN_IDS[0]
    # --- админка: создание
    pid, why = AP.create_partner("@nonexistent_zzz", "his_bot", 5, admin); ok("несуществующий владелец — отказ", pid is None and why)
    pid, why = AP.create_partner(str(owner), "bad name", 5, admin); ok("плохой юзернейм бота — отказ", pid is None)
    pid, why = AP.create_partner(str(owner), "@test_stars_bot", "5", admin); ok("партнёр создан", pid, why)
    ok("второй партнёр тому же владельцу — отказ", AP.create_partner(str(owner), "x_other_bot", 5, admin)[0] is None)
    key = AP.new_key(pid, "test")
    ok("ключ находится", AP.partner_by_key(key)["id"] == pid)
    app = webapp_api.make_app()
    async with TestClient(TestServer(app)) as c:
        H = {"Authorization": "Bearer " + key}
        r = await c.get("/api/v1/me"); ok("без ключа — 401", r.status == 401)
        r = await c.get("/api/v1/me", headers={"Authorization": "Bearer gsk_wrong"}); ok("неверный ключ — 401", r.status == 401)
        r = await c.get("/api/v1/me", headers=H); d = await r.json(); ok("GET /me", r.status == 200 and d["partner"]["bot"] == "@test_stars_bot", d)
        r = await c.get("/api/v1/price?quantity=500", headers=H); d = await r.json()
        exp = (500 * 0.01 + 0.0007) * 1.05
        ok("цена 500 ⭐ = (fragment + сеть) × 1.05", abs(float(d["price_ton"]) - exp) < 1e-6, d)
        r = await c.get("/api/v1/price?type=premium&months=6", headers=H); d = await r.json(); ok("цена premium 6", abs(float(d["price_ton"]) - (13.0007 * 1.05)) < 1e-6, d)
        r = await c.get("/api/v1/price?quantity=10", headers=H); ok("цена: меньше 50 — 400", r.status == 400)
        body = {"type": "stars", "quantity": 100, "username": "durov", "external_id": "t-1", "sale_price_rub": 150}
        r = await c.post("/api/v1/orders", json=body, headers=H); d = await r.json(); ok("без депозита — 402", r.status == 402 and d["error"]["code"] == "insufficient_balance", d)
        # --- пополнение через cryptobot (замокан)
        bot.CRYPTOBOT_ENABLED = True
        class FakeResp:
            def __init__(s, data): s.data = data
            async def json(s, content_type=None): return s.data
            async def __aenter__(s): return s
            async def __aexit__(s, *a): pass
        INV = {}
        class FakeSess:
            def __init__(s, *a, **k): pass
            async def __aenter__(s): return s
            async def __aexit__(s, *a): pass
            def post(s, url, json=None, headers=None, **k):
                iid = str(1000 + len(INV)); INV[iid] = {"invoice_id": int(iid), "status": "active", "amount": json["amount"], "asset": json["asset"], "payload": json["payload"]}
                return FakeResp({"ok": True, "result": {"invoice_id": int(iid), "bot_invoice_url": "https://t.me/CryptoBot?start=IV" + iid}})
            def get(s, url, params=None, headers=None, **k):
                if url.endswith("getExchangeRates"):
                    return FakeResp({"ok": True, "result": [{"is_valid": True, "source": "TON", "target": "USD", "rate": "2.5"}]})
                return FakeResp({"ok": True, "result": {"items": [INV[i] for i in params["invoice_ids"].split(",") if i in INV]}})
        real_cs = AP.aiohttp.ClientSession
        AP.aiohttp.ClientSession = FakeSess
        try:
            r = await c.post("/api/v1/deposits", json={"amount_ton": 0.5}, headers=H); ok("пополнение меньше 1 TON — 400", r.status == 400)
            r = await c.post("/api/v1/deposits", json={"amount_ton": 3}, headers=H); d = await r.json(); ok("счёт cryptobot создан", d["ok"] and d["deposit"]["pay_url"].startswith("https://t.me/CryptoBot"), d)
            r2 = await c.post("/api/v1/deposits", json={"amount_ton": 3}, headers=H); d2 = await r2.json(); ok("повтор той же суммы — тот же счёт", d2["deposit"]["id"] == d["deposit"]["id"])
            for i in INV.values(): i["status"] = "paid"
            await AP.deposits_pass()
            ok("депозит зачислен 3 TON", abs(AP.ton(AP.partner(pid)["balance"]) - 3) < 1e-9, AP.partner(pid)["balance"])
            await AP.deposits_pass()
            ok("повторный опрос не зачисляет второй раз", abs(AP.ton(AP.partner(pid)["balance"]) - 3) < 1e-9)
            ok("лог пополнения в инфо", any("пополнил депозит" in t for _, t in logs))
            ok("владельцу пришло сообщение", any(u == owner and "пополнен" in t for u, t in told))
            AP._usd.update(ts=0, v=0)
            r = await c.post("/api/v1/deposits", json={"amount_usdt": 2}, headers=H); ok("USDT меньше 1 TON по курсу — 400", r.status == 400)
            r = await c.post("/api/v1/deposits", json={"amount_usdt": 10}, headers=H); d = await r.json(); ok("счёт в USDT создан", d.get("ok") and d["deposit"]["asset"] == "USDT", d)
            inv_u = [i for i in INV.values() if i["asset"] == "USDT"]; ok("в cryptobot ушёл счёт в USDT на 10.00", inv_u and inv_u[0]["amount"] == "10.00", inv_u)
            b_before = AP.partner(pid)["balance"]
            AP._usd.update(ts=time.time(), v=2.0)   # курс поменялся к моменту оплаты — зачисляем по новому
            for i in INV.values(): i["status"] = "paid"
            await AP.deposits_pass()
            got = AP.partner(pid)["balance"] - b_before
            ok("USDT зачислены в TON по курсу на момент оплаты (10 / 2.0 = 5 TON)", abs(got / AP.NANO - 5.0) < 1e-6, got)
            r = await c.get(f"/api/v1/deposits/{d['deposit']['id']}", headers=H); dd = (await r.json())["deposit"]
            ok("пополнение USDT: курс сохранён", dd["asset"] == "USDT" and dd["ton_usd_rate"] == 2.0 and dd["status"] == "paid", dd)
            ok("лог пополнения USDT с курсом", any("USDT → 5.0000 TON" in t for _, t in logs))
            AP.update_partner(pid, {"adjust": "-5", "note": "тест usdt"}, admin)
        finally:
            AP.aiohttp.ClientSession = real_cs
        # --- заказ
        r = await c.post("/api/v1/orders", json=body, headers=H); d = await r.json(); ok("заказ создан 201", r.status == 201 and d["order"]["status"] == "queued", d)
        oid = d["order"]["id"]; charge = float(d["order"]["price_ton"])
        ok("депозит уменьшился на цену", abs(AP.ton(AP.partner(pid)["balance"]) - (3 - charge)) < 1e-8)
        r = await c.post("/api/v1/orders", json=body, headers=H); d = await r.json(); ok("повтор с тем же external_id — тот же заказ, 200", r.status == 200 and d["order"]["id"] == oid and not d["created"])
        ok("повтор не списал второй раз", abs(AP.ton(AP.partner(pid)["balance"]) - (3 - charge)) < 1e-8)
        r = await c.post("/api/v1/orders", json={**body, "quantity": 200}, headers=H); ok("тот же external_id с другими параметрами — 409", r.status == 409)
        # очередь: выдача клиенту grace идёт — партнёр ждёт
        bot._inflight["n"] = 1
        task = asyncio.create_task(AP.worker())
        await asyncio.sleep(17)
        ok("пока выдаётся клиенту grace — заказ партнёра ждёт", AP.order(pid, oid)["status"] == "queued")
        bot._inflight["n"] = 0; AP._wake.set(); await asyncio.sleep(2.5)
        o = AP.order(pid, oid); ok("заказ выдан", o["status"] == "done" and o["tx_hash"], o)
        ok("реальная себестоимость записана", o["real_cost"] and o["rate_rub"] == 112.0)
        # уведомление: адрес во внутреннюю сеть не принимается
        okw = AP.set_webhook(pid, "http://example.com/x"); ok("webhook: только https", okw[1])
        okw = AP.set_webhook(pid, "https://127.0.0.1/x"); ok("webhook: не ip", okw[1])
        sec, why = AP.set_webhook(pid, "https://localhost.example.invalid/hook"); ok("webhook сохранён, выдан секрет", sec and sec.startswith("whsec_"), why)
        code, e = await AP.send_hook(AP.partner(pid), "ping", {}); ok("недоступный адрес — ошибка, без падения", code == 0 and e, (code, e))
        sent = []
        async def fake_send(p, ev, payload, order_id=None): sent.append((ev, payload)); return 200, None
        real_send = AP.send_hook; AP.send_hook = fake_send
        qa = bot.db_query("UPDATE api_orders SET hook_state = 'pending', hook_next = 0 WHERE id = ?", (oid,), commit=True)
        await AP.hooks_pass(); ok("webhook order.done отправлен", sent and sent[0][0] == "order.done" and sent[0][1]["order"]["status"] == "done", sent[:1])
        ok("hook_state = sent", AP.order(pid, oid)["hook_state"] == "sent")
        AP.send_hook = real_send
        # подпись
        sig = AP.sign("s3cr3t", 100, '{"a":1}'); import hmac, hashlib
        ok("подпись = hmac(secret, ts.body)", sig == hmac.new(b"s3cr3t", b'100.{"a":1}', hashlib.sha256).hexdigest())
        # отказ: получатель не найден — возврат
        MODE["r"] = "notfound"; b0 = AP.partner(pid)["balance"]
        r = await c.post("/api/v1/orders", json={**body, "external_id": "t-2"}, headers=H); o2 = (await r.json())["order"]["id"]
        await asyncio.sleep(2.5)
        o = AP.order(pid, o2); ok("отказ: статус failed, деньги вернулись", o["status"] == "failed" and AP.partner(pid)["balance"] == b0, (o["status"], AP.partner(pid)["balance"], b0))
        ok("отказ «не найден» в инфо не шумит", not any("#%d не выдан" % o2 in t for _, t in logs))
        r = await c.get(f"/api/v1/orders/t-2", headers=H); d = await r.json(); ok("заказ по external_id: failed, refunded", d["order"]["status"] == "failed" and d["order"]["refunded"])
        # неопределённый исход
        MODE["r"] = "amb"
        r = await c.post("/api/v1/orders", json={**body, "external_id": "t-3"}, headers=H); o3 = (await r.json())["order"]["id"]
        await asyncio.sleep(2.5)
        ok("таймаут fragment: заказ на проверке, деньги удержаны", AP.order(pid, o3)["status"] == "checking")
        r = await c.get(f"/api/v1/orders/{o3}", headers=H); ok("снаружи это processing", (await r.json())["order"]["status"] == "processing")
        async def found(n, t0, wait=0, **kw): return (t0 + 4, 1.0, "hamb")
        bot.find_stars_payment = found
        bot.db_query("UPDATE api_orders SET started_at = started_at - 400 WHERE id = ?", (o3,), commit=True)
        await AP._check_pass(); ok("отправка нашлась в кошельке — выдан", AP.order(pid, o3)["status"] == "done" and AP.order(pid, o3)["tx_hash"] == "hamb")
        ok("хэш API-выдачи считается занятым", "hamb" in bot.used_tx_hashes())
        # premium
        MODE["r"] = "ok"
        r = await c.post("/api/v1/orders", json={"type": "premium", "months": 3, "username": "someone", "external_id": "p-1"}, headers=H); d = await r.json()
        ok("premium: 402 если мало денег", r.status == 402, d)
        AP.update_partner(pid, {"adjust": "20", "note": "тест"}, admin)
        r = await c.post("/api/v1/orders", json={"type": "premium", "months": 3, "username": "someone", "external_id": "p-1"}, headers=H); ok("premium создан", r.status == 201)
        await asyncio.sleep(2.5); ok("premium выдан", AP.order(pid, ext_id="p-1")["status"] == "done")
        # лимит в минуту
        AP.update_partner(pid, {"rate": 1}, admin)
        r = await c.post("/api/v1/orders", json={**body, "external_id": "t-9"}, headers=H); ok("лимит заказов в минуту — 429", r.status == 429)
        AP.update_partner(pid, {"rate": 10}, admin)
        # max_price_ton
        r = await c.post("/api/v1/orders", json={**body, "external_id": "t-10", "max_price_ton": 0.5}, headers=H); ok("max_price_ton ниже цены — 409 price_changed", r.status == 409)
        # блок
        AP.update_partner(pid, {"status": "blocked"}, admin)
        r = await c.get("/api/v1/me", headers=H); ok("заблокированный партнёр — 403", r.status == 403)
        AP.update_partner(pid, {"status": "active"}, admin)
        # отзыв ключа
        k2 = AP.new_key(pid); kid = bot.db_query("SELECT MAX(id) FROM api_keys", fetchone=True)[0]; AP.revoke_key(pid, kid)
        r = await c.get("/api/v1/me", headers={"Authorization": "Bearer " + k2}); ok("отозванный ключ — 401", r.status == 401)
        r = await c.get("/api/v1/orders?limit=5", headers=H); d = await r.json(); ok("список заказов", len(d["orders"]) >= 3)
        r = await c.get("/docs-api"); ok("документация отдаётся", r.status == 200 and "grace" in (await r.text()))
        task.cancel()
    # --- кабинет, админка, прибыль
    dd = await AP.dash(AP.partner(pid), "30")
    ok("кабинет: выдано 2 заказа (звёзды + premium)… и прибыль по sale_price", dd["all"]["orders"] == 3 and dd["all"]["revenue_rub"] is not None, dd["all"])
    ok("кабинет: ≈ звёзд на депозит > 0", dd["stars_est"] > 0)
    pg = AP.orders_page(pid, "failed"); ok("операции: фильтр отказов", pg["found"] == 1)
    lst = AP.admin_list(); ok("админка: партнёр в списке, наш доход > 0", lst and lst[0]["our_profit"] > 0, lst[:1])
    a_rev, a_cost, n = AP.api_profit_rub(0)
    rev, cost, prof = bot.net_profit(0)
    ok("прибыль API в net_profit", n == 3 and a_rev > a_cost)
    ok("выдачи API идут с free=True (себестоимость не в прибыли grace)", FREE and all(FREE), FREE)
    # сводка за день — в топик API
    bot.db_query("UPDATE api_orders SET done_at = done_at - 86400 WHERE partner_id = ?", (pid,), commit=True)
    n_logs = len(logs); await AP.daily_summary()
    sm = [x for x in logs[n_logs:] if x[0] == bot.TOPIC_API]
    ok("сводка за день ушла в топик API", sm and "API-партнёры за" in sm[0][1] and "@test_stars_bot" in sm[0][1], logs[n_logs:])
    ok("все логи API — в топике API", all(t == bot.TOPIC_API for t, x in logs if "API" in x or "партнёр" in x), [(t, x[:60]) for t, x in logs if t != bot.TOPIC_API])
    bot.db_query("UPDATE api_orders SET done_at = done_at + 86400 WHERE partner_id = ?", (pid,), commit=True)
    # удаление
    bot.db_query("UPDATE api_orders SET status = 'queued' WHERE id = (SELECT MAX(id) FROM api_orders WHERE partner_id = ?)", (pid,), commit=True)
    okd, why, _ = await AP.delete_partner(pid, admin); ok("с заказом в работе удалить нельзя", not okd and why)
    bot.db_query("UPDATE api_orders SET status = 'done' WHERE partner_id = ? AND status = 'queued'", (pid,), commit=True)
    before = AP.api_profit_rub(0)
    okd, why, left = await AP.delete_partner(pid, admin); ok("партнёр удалён", okd, why)
    ok("ключ удалённого партнёра не работает", AP.partner_by_key(key) is None)
    ok("в списке админки его нет", all(x["id"] != pid for x in AP.admin_list()))
    ok("история осталась — прибыль в отчётах не изменилась", AP.api_profit_rub(0) == before)
    ok("лог удаления в инфо", any("удалён" in t for _, t in logs))
    ok("владельца можно завести снова", AP.create_partner(str(owner), "again_stars_bot", 5, admin)[0])
    fails = [n for n, c in R if not c]
    print(f"\n=== ИТОГО API: проверок {len(R)}, провалов {len(fails)}")
    sys.exit(1 if fails else 0)

asyncio.run(main())
