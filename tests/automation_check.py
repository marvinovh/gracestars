"""проверка автоповтора выдачи, подбора наценки по часам и автопополнения звезд для подарков. копия базы, fragment/сеть замоканы: tests/run_automation.sh"""
import asyncio, json, logging, time, datetime
logging.disable(logging.CRITICAL)
import bot as B, webapp_api as W
W.B = B
B.cfg_apply_all()
fails = []
def check(name, cond, info=""):
    print(("  ok   " if cond else "  ПРОВАЛ ") + name + (f" — {info}" if info else ""))
    if not cond: fails.append(name)

logs, sent, bought = [], [], []
MODE = {"ok": True, "ambiguous": False, "prior": None}
async def _log(text, topic=None, **k): logs.append(text)
async def _noop(*a, **k): return None
async def _buy(username, amount, ctx=None, free=False, _try=0):
    bought.append((username, amount))
    if ctx is not None:
        if not MODE["ok"]: ctx["err_text"] = "тестовая ошибка fragment"; ctx["ambiguous"] = MODE["ambiguous"]
        else: ctx["tx_hash"] = "ab" * 32
    return MODE["ok"]
async def _prior(o): return MODE["prior"]
class FakeBot:
    async def send_message(self, uid, text, **k): sent.append((uid, text))
    async def create_invoice_link(self, **k): return "https://t.me/$fake_invoice"
B.log_to_group, B.issue_stars_via_fragment, B.issue_premium_via_fragment, B._prior_payment, B.bot = _log, _buy, _buy, _prior, FakeBot()
B.ask_review = _noop
async def _stats(*a, **k): return None
USER = 990100001
B.db_query("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, 'tester')", (USER,), commit=True)
IDS = iter(range(1, 10_000))
def order(age=300, status="failed", premium=False, stars=111):
    now = int(time.time())
    B.db_query("INSERT INTO orders (user_id, amount_rub, stars, recipient, created_at, paid_at, status, pay_type, delivery_status, payment_id, pay_method, chat_id, msg_id) VALUES (?, 150, ?, '@tester', ?, ?, 'paid', ?, ?, ?, 'sbp', ?, 0)",
               (USER, 12 if premium else stars, now - age, now - age, "premium" if premium else "stars", status, f"auto:{next(IDS)}", USER), commit=True)
    return B.db_query("SELECT MAX(id) FROM orders", fetchone=True)[0]
def state(oid): return B.db_query("SELECT delivery_status, COALESCE(resolved, 0), COALESCE(resolution, '') FROM orders WHERE id = ?", (oid,), fetchone=True)
def txn(oid_user_stars): return B.db_query("SELECT COUNT(*) FROM transactions WHERE user_id = ? AND stars = ?", (USER, oid_user_stars), fetchone=True)[0]
def reset(): logs.clear(); sent.clear(); bought.clear(); MODE.update(ok=True, ambiguous=False, prior=None)

async def main():
    print("=== 1. автоповтор выдачи")
    B._set_setting("pb_retry_since", "0")
    o_old = order(age=400, stars=111)           # был до включения — первый проход только ставит метку
    reset(); await B.problem_auto_retry()
    check("первый запуск только ставит метку, старые сбои не трогает", not bought and state(o_old)[0] == "failed")
    since = int(time.time()) - 3600; B._set_setting("pb_retry_since", str(since - 86400))
    B.db_query("UPDATE orders SET paid_at = paid_at - 8 * 3600, created_at = created_at - 8 * 3600 WHERE id = ?", (o_old,), commit=True)
    o1 = order(age=300, stars=121)
    reset(); await B.problem_auto_retry()
    check("недавний однозначный сбой → одна повторная покупка", bought == [("@tester", 121)], str(bought))
    st = state(o1)
    check("заказ закрыт как выданный автоповтором, продажа записана", st[0] == "ok" and st[1] == 1 and "автоповтор" in st[2] and txn(121) == 1, str(st))
    check("клиенту ушло «отправлено», в инфо — лог автоповтора", any("121 звезд" in t for _, t in sent) and any("автоповтор" in t and "выдан" in t for t in logs))
    reset(); await B.problem_auto_retry()
    check("повторный проход ничего не покупает", not bought)

    o2 = order(age=300, stars=122); B.mark_ambiguous(o2)
    reset(); await B.problem_auto_retry()
    check("неопределенный исход (таймаут) — автоповтор запрещен", not bought and state(o2)[0] == "failed")
    o3 = order(age=300, stars=123)
    reset(); MODE["prior"] = ("x", 1.0, "ff" * 32, 0)
    await B.problem_auto_retry()
    check("в кошельке уже есть оплата заказа — не покупаем второй раз", not bought and state(o3)[0] == "failed")
    o4 = order(age=20, stars=124)
    reset(); await B.problem_auto_retry()
    check("слишком свежий заказ (до 90 с) — ждем", not bought and state(o4)[0] == "failed")
    o5 = order(age=7 * 3600, stars=125)
    B._set_setting("pb_retry_since", str(int(time.time()) - 86400))
    reset(); await B.problem_auto_retry()
    check("старше 6 часов — только вручную", not bought)
    o6 = order(age=300, stars=126)
    reset(); MODE["ok"] = False
    await B.problem_auto_retry()
    check("повтор не помог: одна попытка, заказ остается проблемным, в инфо алерт с @cakewatch", len(bought) == 1 and state(o6)[0] == "failed" and any("не помог" in t and "cakewatch" in t for t in logs))
    reset(); MODE["ok"] = False; await B.problem_auto_retry()
    check("и вторую попытку на тот же заказ бот не делает", not bought)
    o7 = order(age=300, stars=127)
    reset(); MODE.update(ok=False, ambiguous=True); await B.problem_auto_retry()
    check("таймаут при повторе: заказ помечается неопределенным, алерт «проверьте кошелек»", any("проверьте кошелек" in t for t in logs) and o7 in B._json_list("pb_ambiguous"))
    o8 = order(age=300, premium=True)
    reset(); await B.problem_auto_retry()
    check("premium повторяется тем же путем", bought == [("@tester", 12)] and state(o8)[0] == "ok", str(bought))
    o9 = order(age=300, stars=129)
    B._set_setting("fragment_paused", "net"); reset(); await B.problem_auto_retry(); B._set_setting("fragment_paused", "0")
    check("пока fragment на паузе — не пытается", not bought and state(o9)[0] == "failed")
    B._set_setting("pb_autoretry", "0"); reset(); await B.problem_auto_retry(); B._set_setting("pb_autoretry", "1")
    check("выключатель pb_autoretry=0 работает", not bought)
    B.mark_ambiguous(o9); B.mark_ambiguous(o4)   # эти ждали своего часа (пауза, свежесть) — исключаем из последней проверки
    o10 = order(age=300, status="", stars=130)
    reset(); await B.problem_auto_retry()
    check("заказ без отметки «failed» (бот перезапускался посреди выдачи) — не трогаем", not bought)

    print("\n=== 2. наценка по часам по статистике")
    r = json.loads((await W.admin_hours_suggest({})).text)
    print(f"       на копии боевой базы: покупок {r['total']}, enough={r['enough']}" + (f", изменится часов: {r['changed']}" if r["enough"] else ""))
    if r["enough"]:
        check("24 значения в диапазоне −3…+2", len(r["hours"]) == 24 and all(-3 <= v <= 2 for v in r["hours"]), str(r["hours"]))
    # синтетика: все покупки — в 20:00 мск → этот час +2, самые далекие — минус
    B.db_query("DELETE FROM transactions WHERE user_id = ?", (USER,), commit=True)
    base = datetime.datetime.now(B.MSK).replace(hour=20, minute=30, second=0, microsecond=0) - datetime.timedelta(days=3)
    B.db_query("DELETE FROM transactions WHERE created_at >= ?", (int(time.time()) - 30 * 86400,), commit=True)
    for i in range(150):
        B.db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient) VALUES (?, 100, 50, ?, '@x')", (USER + 1000 + i, int((base + datetime.timedelta(minutes=i % 20)).timestamp())), commit=True)
    r = json.loads((await W.admin_hours_suggest({})).text)
    check("пик в 20:00 → час 20 получает +2, час 08 — минимум", r["enough"] and r["hours"][20] == 2 and r["hours"][8] == min(r["hours"]) < 0, str(r.get("hours")))
    B.db_query("DELETE FROM transactions WHERE created_at >= ?", (int(time.time()) - 30 * 86400,), commit=True)
    r = json.loads((await W.admin_hours_suggest({})).text)
    check("мало покупок (<100) — предложения нет, честно говорит почему", r["enough"] is False and r["total"] < 100)

    print("\n=== 3. автопополнение звезд для подарков")
    admin = B.ADMIN_IDS[0]
    B.db_query("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, 'adm')", (admin,), commit=True)
    B.db_query("UPDATE users SET username = COALESCE(NULLIF(username, ''), 'adm') WHERE user_id = ?", (admin,), commit=True)
    B.GIFT_AUTOTOPUP = 0; B._set_setting("gift_topup_ts", "0"); reset()
    await B.gift_autotopup(10)
    check("выключено (по умолчанию) — ничего не покупает", not bought)
    B.GIFT_AUTOTOPUP = 1; B.GIFT_TOPUP_STARS = 100; reset()
    await B.gift_autotopup(10)
    check("включено и звезд мало → покупает на аккаунт админа ровно GIFT_TOPUP_STARS", len(bought) == 1 and bought[0][1] == 100, str(bought))
    check("админу ушло сообщение с кнопкой-счетом, в топик подарков — лог", len(sent) == 1 and sent[0][0] == admin and any("автопополнение" in t for t in logs))
    reset(); await B.gift_autotopup(10)
    check("повторно в течение 6 часов — не покупает", not bought)
    B._set_setting("gift_topup_ts", "0"); reset(); MODE["ok"] = False
    await B.gift_autotopup(10)
    check("сбой покупки: алерт с @cakewatch, счет админу не шлется", len(bought) == 1 and not sent and any("не вышло" in t and "cakewatch" in t for t in logs))
    reset(); await B.gift_autotopup(10)
    check("после сбоя тоже ждет 6 часов (не долбит fragment)", not bought)
    B._set_setting("gift_topup_ts", "0"); reset(); MODE.update(ok=False, ambiguous=True)
    await B.gift_autotopup(10)
    check("таймаут: алерт «звезды могли уйти», без повторов", any("могли уйти" in t for t in logs) and len(bought) == 1)
    B._set_setting("gift_topup_ts", "0"); reset(); await B.gift_autotopup(500)
    MODE.update(ok=True, ambiguous=False)
    # check_bot_star_balance сама вызывает автопополнение только когда звезд меньше порога
    async def _amt(): return 10
    B.bot_stars_amount = _amt; B._set_setting("gift_topup_ts", "0"); reset()
    await B.check_bot_star_balance()
    check("check_bot_star_balance при малом балансе запускает автопополнение", len(bought) == 1)
    async def _amt2(): return 500
    B.bot_stars_amount = _amt2; B._set_setting("gift_topup_ts", "0"); reset()
    await B.check_bot_star_balance()
    check("при нормальном балансе — нет", not bought)

    print("\n=== 4. устойчивость к наплыву")
    from aiogram.exceptions import TelegramRetryAfter
    from aiogram.client.session.aiohttp import AiohttpSession
    calls = {"n": 0, "fail": 2}
    async def fake_req(self, bot, method, timeout=None):
        calls["n"] += 1
        if calls["n"] <= calls["fail"]: raise TelegramRetryAfter(method=method, message="Too Many Requests", retry_after=0)
        return "ok"
    orig = AiohttpSession.make_request; AiohttpSession.make_request = fake_req
    try:
        r = await B.RetrySession().make_request(None, object())
        check("429 от telegram: сессия ждет и повторяет запрос (2 отказа → успех на 3-й)", r == "ok" and calls["n"] == 3, str(calls))
        calls.update(n=0, fail=5)
        try: await B.RetrySession().make_request(None, object()); got = "нет ошибки"
        except TelegramRetryAfter: got = "ошибка"
        check("после 3 попыток отдает ошибку, а не крутится бесконечно", got == "ошибка" and calls["n"] == 3, str(calls))
    finally: AiohttpSession.make_request = orig
    B.db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('cache_probe', 'a')", commit=True)
    a = B._setting("cache_probe")
    B.db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('cache_probe', 'b')", commit=True)
    check("кэш настроек: запись через db_query видна сразу, а не через 2 с", a == "a" and B._setting("cache_probe") == "b")
    B._set_setting("cache_probe", "c"); check("_set_setting тоже сбрасывает кэш", B._setting("cache_probe") == "c")
    check("отсутствующий ключ → default", B._setting("нет_такого_ключа", "def") == "def")

    print("\n=== 5. настройки профиля в мини-аппе (быстрая покупка, оповещение о цене, пополнение)")
    class PReq(dict):
        def __init__(self, uid, payload=None): super().__init__(user={"id": uid, "username": "tester", "first_name": "T"}); self._p = payload or {}; self.query = {}; self.match_info = {}
        async def json(self): return self._p
    async def call(fn, uid, payload=None): return json.loads((await fn(PReq(uid, payload))).text)
    P = USER + 5000
    B.db_query("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, 'ptest')", (P,), commit=True)
    B.db_query("UPDATE users SET fast_buy = 0 WHERE user_id = ?", (P,), commit=True)
    r = await call(W.profile, P)
    check("профиль отдает fast_buy, alert, price_now, лимиты пополнения", r.get("fast_buy") is False and r.get("alert") is None and r.get("price_now", 0) > 0 and r.get("min_topup") and r.get("max_topup"), str({k: r.get(k) for k in ("fast_buy", "alert", "price_now", "min_topup")}))
    r = await call(W.profile_fast_buy, P); check("быстрая покупка включается", r.get("fast_buy") is True and B.get_user(P)[11] == 1)
    r = await call(W.profile_fast_buy, P); check("и выключается", r.get("fast_buy") is False and not B.get_user(P)[11])
    now = r0 = (await call(W.profile, P))["price_now"]
    r = await call(W.profile_alert, P, {"price": str(round(now * 0.97, 2)).replace(".", ",")})
    check("оповещение о цене сохраняется (ниже текущей, запятая принимается)", r.get("alert") and B.get_price_alert(P) and abs(B.get_price_alert(P)[0] - r["alert"]) < 1e-9, str(r))
    r = await call(W.profile_alert, P, {"price": str(now + 1)}); check("порог выше текущей цены — отказ, прежний порог остается", "error" in r and B.get_price_alert(P) is not None, str(r))
    r = await call(W.profile_alert, P, {"price": "0.3"}); check("слишком низкая цена — отказ", "error" in r)
    r = await call(W.profile_alert, P, {"price": "abc"}); check("не число — отказ", "error" in r)
    r = await call(W.profile_alert, P, {"price": ""}); check("пустое значение выключает оповещение", r.get("alert") is None and B.get_price_alert(P) is None)
    class Pay: id = "test-pay-1"; confirmation = type("C", (), {"confirmation_url": "https://pay.example/1"})()
    made = []
    async def _yoo(amount, desc, method="sbp", user_id=None): made.append((amount, method, user_id)); return Pay()
    async def _sub_ok(uid): return True
    async def _sub_no(uid): return False
    B.create_yookassa_payment, B.check_subscription = _yoo, _sub_ok
    r = await call(W.topup, P, {"amount": "10"}); check("пополнение меньше минимума — отказ, счет не создается", "error" in r and not made)
    r = await call(W.topup, P, {"amount": str(B.MAX_TOPUP + 1)}); check("пополнение больше максимума — отказ", "error" in r and not made)
    B.check_subscription = _sub_no
    r = await call(W.topup, P, {"amount": "200"}); check("без подписки на канал — просит подписаться, счет не создается", r.get("need_sub") and not made)
    B.check_subscription = _sub_ok
    r = await call(W.topup, P, {"amount": "200"})
    o = B.db_query("SELECT pay_type, status, amount_rub, chat_id, msg_id, via FROM orders WHERE payment_id = 'test-pay-1'", fetchone=True)
    check("счет на пополнение: карта РФ, 200 ₽, ссылка в ответе, заказ topup/pending записан", r.get("pay_url") == "https://pay.example/1" and made == [(200, "bank_card", P)] and o == ("topup", "pending", 200.0, P, 0, "miniapp"), f"{r} {o}")
    print(f"\n=== ИТОГО автоматизация: провалов {len(fails)}" + (": " + "; ".join(fails) if fails else ""))
asyncio.run(main())
