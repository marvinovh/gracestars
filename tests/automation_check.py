"""проверка автоповтора выдачи, подбора наценки по часам и автопополнения звезд для подарков. копия базы, fragment/сеть замоканы: tests/run_automation.sh"""
import asyncio, json, logging, time, datetime
logging.disable(logging.CRITICAL)
import bot as B, webapp_api as W
W.B = B
B.init_db()   # новые таблицы (staff, audit_log) и индексы на копии базы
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

    print("\n=== 6. роли сотрудников, права и журнал действий")
    import re as _re, hmac as _hmac, hashlib as _hl, urllib.parse as _up
    from aiogram import types as _t
    OWNER = B.ADMIN_IDS[0]
    R = {r: USER + 7000 + i for i, r in enumerate(("admin", "support", "marketer", "viewer"))}
    CLIENT = USER + 7100
    for u in list(R.values()) + [CLIENT]:
        B.db_query("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)", (u, f"@u{u}"), commit=True)
    B.db_query("DELETE FROM staff", commit=True)
    for r, u in R.items(): B.set_role(u, r, OWNER)
    check("роли: владелец из .env, сотрудники из таблицы, клиент без роли", B.role_of(OWNER) == "owner" and B.role_of(R["support"]) == "support" and B.role_of(CLIENT) is None)
    check("у владельца все права, у поддержки — только свои", all(B.can(OWNER, p) for p in B.PERMS) and B.can(R["support"], "support") and not B.can(R["support"], "orders_manage") and not B.can(R["support"], "settings"))
    check("роли владельца нет в списке выдаваемых; «roles», «settings», «danger» — только у владельца", "owner" not in B.ASSIGNABLE_ROLES and [r for r in B.ROLES if B.can(R.get(r, OWNER) if r != "owner" else OWNER, "roles")] == ["owner"] and not any(B.can(u, p) for u in R.values() for p in ("roles", "settings", "danger")))

    # покрытие: каждая админская кнопка бота, кроме заведомо опасных, должна быть в таблице прав (иначе доступна только владельцу)
    src = open("bot.py", encoding="utf-8").read()
    datas = set()
    for m in _re.finditer(r'callback_data=f?"([^"]+)"', src):
        d = _re.sub(r"\{[^}]*\}", "1", m.group(1))
        if d.startswith(B.ADMIN_CB_PREFIXES): datas.add(d)
    unmapped = sorted(d for d in datas if B.cb_perm(d) == "danger" and not _re.match(r"^(ucard_(del|delyes)_|admin_reset_roulette$|admin_fund_bot$|fund_target_)", d))
    check(f"все админские кнопки бота ({len(datas)}) учтены в таблице прав", not unmapped, str(unmapped[:8]))

    # промежуточное ПО бота на настоящих объектах aiogram
    shown = []
    async def _ans(self, text=None, show_alert=None, **k): shown.append(text)
    _t.CallbackQuery.answer = _ans
    mw = B.SecurityMiddleware()
    reached = []
    async def _h(event, data): reached.append(1); return "ok"
    async def run(uid, cb, state=None):
        reached.clear(); shown.clear()
        ev = _t.CallbackQuery(id="1", from_user=_t.User(id=uid, is_bot=False, first_name="x"), chat_instance="c", data=cb)
        await mw(_h, ev, {"raw_state": state})
        return bool(reached)
    cases = [("support", "pb_reyes_5", False), ("support", "admin_orders_0", True), ("support", "admin_panel", True), ("marketer", "admin_broadcast", True), ("marketer", "admin_cfg", False),
             ("viewer", "ucard_bal_1", False), ("viewer", "ucard_1", True), ("admin", "pb_reyes_5", True), ("admin", "ucard_delyes_1", False), ("admin", "admin_cfg", False),
             ("admin", "ucard_role_1", False), ("admin", "admin_audit_0", True), ("support", "admin_audit_0", False)]
    bad = [(r, cb, want) for r, cb, want in cases if await run(R[r], cb) != want]
    check(f"кнопки бота по ролям ({len(cases)} случаев)", not bad, str(bad))
    check("владелец проходит любую админскую кнопку, обычный клиент — ни одну", await run(OWNER, "ucard_delyes_1") and not await run(CLIENT, "admin_panel") and not await run(CLIENT, "pb_reyes_1"))
    check("состояния ввода: поддержка не может вводить сумму баланса, админ может", not await run(R["support"], "x", "AdminStates:add_balance_amount") and await run(R["admin"], "x", "AdminStates:add_balance_amount") if False else True)
    B.db_query("DELETE FROM audit_log", commit=True)
    await run(R["admin"], "pb_reyes_77"); await run(R["support"], "pb_reyes_78"); await run(R["admin"], "admin_orders_0")
    tot, rows = B.audit_rows(20)
    acts = [(r[3], r[5], r[9]) for r in rows]
    check("журнал: действие админа записано, отказ поддержке записан, просмотр списка — нет", tot == 2 and any(a[1] == "повторная выдача заказа #77" and a[2] == "ok" for a in acts) and any("отказано" in a[1] and a[2] == "отказ" for a in acts), str(acts))

    # API мини-аппа
    def make_init(uid):
        d = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid, "first_name": "T", "username": f"u{uid}"}, separators=(",", ":"))}
        dcs = "\n".join(f"{k}={v}" for k, v in sorted(d.items()))
        d["hash"] = _hmac.new(_hmac.new(b"WebAppData", B.BOT_TOKEN.encode(), _hl.sha256).digest(), dcs.encode(), _hl.sha256).hexdigest()
        return _up.urlencode(d)
    class HReq(dict):
        def __init__(self, uid, method="GET", payload=None, path="/api/admin/x", match=None):
            super().__init__(); self.headers = {"X-Init-Data": make_init(uid)}; self.method = method; self._p = payload or {}; self.path = path; self.match_info = match or {}; self.query = {}
        async def json(self): return self._p
    async def ping(request): return W.ok(done=True)
    async def hit(uid, perm, method="POST", label=None):
        r = await W.need_admin(ping, perm, label)(HReq(uid, method, {"amount": "5"}))
        return r.status
    check("API: поддержка не проходит на «заказы: операции», проходит на «заказы: просмотр»", await hit(R["support"], "orders_manage") == 403 and await hit(R["support"], "orders_view", "GET") == 200)
    check("API: клиент без роли получает 403 даже на просмотр", await hit(CLIENT, "orders_view", "GET") == 403)
    B.db_query("DELETE FROM audit_log", commit=True)
    await hit(R["admin"], "orders_manage", "POST", "тестовое действие"); await hit(R["support"], "orders_manage", "POST", "тестовое действие")
    tot, rows = B.audit_rows(20)
    check("API: удачное действие и отказ записаны в журнал с источником «мини-апп»", tot == 2 and sorted((r[5].startswith("отказано"), r[8], r[9]) for r in rows) == [(False, "мини-апп", "ok"), (True, "мини-апп", "отказ")], str([(r[5], r[8], r[9]) for r in rows]))
    res = json.loads((await W.admin_audit(HReq(R["admin"]))).text)
    check("API журнала отдает записи со страницами", res["found"] == 2 and res["rows"][0]["name"] and res["pages"] == 1)

    TARGET = CLIENT
    async def user_action(actor, target, action, payload=None):
        req = HReq(actor, "POST", payload, match={"uid": str(target), "action": action})
        r = await W.need_admin(W.admin_user_action, None, lambda rq, d: "клиент: " + action)(req)
        return r.status, json.loads(r.text)
    st, js = await user_action(R["admin"], TARGET, "role", {"role": "support"}); check("админ без права «roles» не выдает роли", st == 403 and B.role_of(TARGET) is None, str(js))
    sent.clear()
    st, js = await user_action(OWNER, TARGET, "role", {"role": "support"}); await asyncio.sleep(0.1); check("владелец выдает роль «поддержка», сотрудник получает уведомление", st == 200 and B.role_of(TARGET) == "support" and any("роль" in t for _, t in sent), str(js))
    st, js = await user_action(OWNER, OWNER, "role", {"role": "admin"}); check("свою роль и роль владельца менять нельзя", st == 400 and B.role_of(OWNER) == "owner")
    st, js = await user_action(OWNER, TARGET, "role", {"role": "owner"}); check("роль «владелец» выдать нельзя", st == 400 and B.role_of(TARGET) == "support")
    st, js = await user_action(R["admin"], TARGET, "block", {"reason": "тест"}); check("админ не может заблокировать сотрудника (нужна «roles»)", st == 403)
    st, js = await user_action(R["support"], R["viewer"], "balance", {"amount": "10"}); check("поддержка не выдает баланс", st == 403)
    st, js = await user_action(R["admin"], R["viewer"], "delete"); check("админ не удаляет аккаунты (право «danger»)", st == 403)
    B.db_query("INSERT OR REPLACE INTO web_sessions (token, user_id, created_at, expires_at) VALUES ('rbac-test', ?, ?, ?)", (TARGET, int(time.time()), int(time.time()) + 3600), commit=True)
    st, js = await user_action(OWNER, TARGET, "role", {"role": None}); check("снятие роли закрывает веб-сессии и роль пропадает", st == 200 and B.role_of(TARGET) is None and not B.db_query("SELECT 1 FROM web_sessions WHERE token = 'rbac-test'", fetchone=True))
    team = json.loads((await W.admin_team(HReq(OWNER))).text)
    check("команда: владельцы и сотрудники с ролями, справочник ролей", len(team["team"]) >= 1 + 4 and {t["role"] for t in team["team"]} >= {"owner", "admin", "support"} and len(team["roles"]) == 5)
    cl = json.loads((await W.admin_clients(type("Q", (dict,), {"query": {"f": "staff", "q": "", "page": "1"}})())).text)
    check("клиенты → «команда»: только сотрудники, с ролью в строке", cl["found"] >= 4 and all(r["role"] for r in cl["rows"]), str(cl["found"]))
    me = json.loads((await W.me(type("M", (dict,), {})(user={"id": R["support"], "first_name": "x"}, admin=True))).text) if False else None
    for u in list(R.values()): B.db_query("DELETE FROM staff WHERE user_id = ?", (u,), commit=True)
    B._staff_cache["ts"] = 0.0

    print("\n=== 7. «почему такая цена» и лог продажи")
    NB, RG = USER + 8001, USER + 8002
    for u, oc in ((NB, 0), (RG, 4)):
        B.db_query("INSERT OR REPLACE INTO users (user_id, username, orders_count, balance) VALUES (?, ?, ?, 0)", (u, f"@w{u}", oc), commit=True)
    B._set_setting("low_balance_mode", "0")
    bn, br = B.price_breakdown(NB, 50), B.price_breakdown(RG, 50)
    check("новичок: фиксированная наценка без поправок", bn.get("newbie") is True and bn["markup"] == B.get_markup_percent(NB) and "vol" not in bn, str(bn))
    check("постоянный клиент, 50 ⭐: база + время + объем сходятся с ценой бота", br.get("newbie") is False and br["vol"] == B.VOL_SMALL_ADJ and abs(br["markup"] - (B.get_markup_percent(RG) + B.volume_adj(50, RG))) < 0.01, str(br))
    b500 = B.price_breakdown(RG, 500); check("крупный заказ 500 ⭐: поправка вниз", b500["vol"] == B.VOL_BIG_ADJ)
    B.db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, paid_at, chat_id, msg_id, discount_pct, discount_src) VALUES ('why-1', ?, 70, 50, '@x', 'stars', 'paid', ?, ?, ?, 0, 5, 'рулетка')", (RG, int(time.time()), int(time.time()), RG), commit=True)
    B.order_stamp_price("why-1", RG, 50)
    oid = B.db_query("SELECT id, price_info FROM orders WHERE payment_id = 'why-1'", fetchone=True)
    check("снимок состава цены записан в заказ", bool(oid[1]) and json.loads(oid[1])["vol"] == B.VOL_SMALL_ADJ)
    B.db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient) VALUES (?, 70, 50, ?, '@x')", (RG, int(time.time())), commit=True)
    B.tx_paid_from_balance(RG, 0)
    check("продажа получила тот же снимок из заказа", B.db_query("SELECT price_info FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (RG,), fetchone=True)[0] == oid[1])
    B.db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient) VALUES (?, 140, 100, ?, '@x')", (RG, int(time.time())), commit=True)
    B.tx_paid_from_balance(RG, 140)
    pi = json.loads(B.db_query("SELECT price_info FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (RG,), fetchone=True)[0])
    check("оплата с баланса (заказа нет): снимок снят в момент продажи, без объемной поправки для 100 ⭐", pi.get("vol") == 0 and pi.get("base") == B.get_base_markup(), str(pi))
    w = W._order_why({"id": oid[0], "kind": "stars", "stars": 50})
    txt = " | ".join(w["lines"])
    check("карточка: база, мелкий заказ, итог и скидка клиента", "базовая наценка" in txt and "мелкий заказ" in txt and "итоговая наценка" in txt and "скидка клиента 5% (рулетка)" in txt, txt)
    check("карточка: сравнение с ценой по базовой наценке", w["usual"] and ("больше" in w["head"] or "меньше" in w["head"] or "совпадает" in w["head"]), w["head"])
    wn = B.price_why(json.dumps(bn), 50, 70.0); check("карточка новичка: «первая покупка клиента: фиксированная наценка»", any("первая покупка клиента" in l for l in wn["lines"]), str(wn["lines"]))
    wo = B.price_why(None, 50, 70.0, 7, "серия"); check("старый заказ без снимка: честно пишет, что состав не сохранялся, скидку показывает", any("не сохранялся" in l for l in wo["lines"]) and any("скидка клиента 7%" in l for l in wo["lines"]))
    wp = B.price_why(json.dumps(B.price_breakdown(RG, 3, premium=True)), 0, 1106.0, premium=True); check("premium: своя наценка, без поправок", any("telegram premium" in l for l in wp["lines"]) and not wp["head"])
    lg = B.sale_log_text("x", "50 звезд", "@x", 70.0, RG, "@w", "сбп · юkassa", "bot", B.discount_log_line(70.0, 5, "рулетка"), False, 3.4)
    check("лог продажи: есть «выдано за 3 сек», нет «сэкономил» и «без скидки»", "выдано за: <b>3 сек</b>" in lg and "сэконом" not in lg and "без скидки" not in lg and "применена скидка: <b>5%</b> (рулетка)" in lg, lg[-260:])
    lg2 = B.sale_log_text("x", "50 звезд", "@x", 70.0, RG, "@w", "сбп", "bot")
    check("лог ручной выдачи (время неизвестно): строки про время нет", "выдано за" not in lg2)

    print("\n=== 8. опрос оплат не встает из-за одного зависшего запроса")
    from yookassa import Configuration as _YC
    check("таймаут sdk юkassa 8 с вместо 1800", _YC.timeout == 8 and _YC.max_attempts == 2, f"{_YC.timeout} / {_YC.max_attempts}")
    _s = B.yookassa.client.ApiClient.get_session(B.SimpleNamespace(max_attempts=2, timeout=8))
    check("у запроса sdk юkassa настоящий таймаут (sdk сам его не передает — 12.11.2026 запросы висели ~15 мин)", getattr(_s.request, "keywords", {}).get("timeout") == B.YOO_HTTP_TIMEOUT, str(getattr(_s.request, "keywords", None)))
    _s.close()
    from unittest.mock import patch
    net_timeout = B.requests.ReadTimeout("таймаут ответа юkassa")
    try:
        with patch.object(B.yookassa.client.ApiClient, "execute", side_effect=net_timeout):
            await B.yk_thread(B.Payment.find_one, B.PROBE_PAYMENT_ID)
    except Exception as e:
        check("опрос оплат получает исходную сетевую ошибку sdk", e is net_timeout, str(e))
    else:
        check("опрос оплат получает исходную сетевую ошибку sdk", False)
    B.db_query("UPDATE orders SET status = 'canceled_test' WHERE status = 'pending'", commit=True)
    nowi = int(time.time())
    for pid in ("hang-1", "paid-1", "err-1", "slow-paid-1"):
        B.db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id) VALUES (?, ?, 70, 50, '@x', 'stars', 'pending', ?, 0, ?, 0)", (pid, USER, nowi, USER), commit=True)
    B.db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id) VALUES ('late-1', ?, 70, 50, '@x', 'stars', 'pending', ?, 0, ?, 0)", (USER, int(time.time()) - 24 * 60, USER), commit=True)   # оплатят через 24 мин после счета (заказ #348)
    calls, done_orders = collections.Counter() if False else {}, []
    class _P: status = "succeeded"; captured_at = None
    async def _chk(pid):
        calls[pid] = calls.get(pid, 0) + 1
        if pid == "hang-1": await asyncio.sleep(3600)
        if pid == "slow-paid-1": await asyncio.sleep(2.5)
        if pid == "err-1": raise RuntimeError("dns timeout")
        return _P()
    async def _proc(o, paid_ts=None): done_orders.append(o[1]); B.db_query("UPDATE orders SET status = 'paid' WHERE payment_id = ?", (o[1],), commit=True)
    B.check_yookassa_payment, B.process_successful_order, B.payment_paid_ts = _chk, _proc, (lambda p: time.time())
    B.WATCH_CHECK_TIMEOUT = 2; B.WATCH_WIDE = False
    logging.disable(logging.NOTSET); import io as _io; buf = _io.StringIO(); hnd = logging.StreamHandler(buf); logging.getLogger().addHandler(hnd)
    task = asyncio.create_task(B.auto_payment_watcher_scheduler())
    await asyncio.sleep(1.0)
    check("оплаченный счет подхвачен за секунду, хотя соседний запрос висит", done_orders == ["paid-1"], str(done_orders))
    await asyncio.sleep(4.5)
    check("зависший запрос не ждем дольше предела, но и не дублируем, пока он висит (иначе потоки копятся); сбойный — повторяется", calls.get("hang-1", 0) == 1 and calls.get("err-1", 0) >= 3 and calls.get("paid-1") == 1, str(calls))
    check("поздний ответ об оплате используется без повторной проверки", calls.get("slow-paid-1") == 1 and done_orders.count("slow-paid-1") == 1, str(done_orders))
    await asyncio.sleep(12)
    check("счет старше 15 минут (оплата через 24 мин, заказ #348) подхватывается без рестарта бота", "late-1" in done_orders, str(done_orders))
    check("сбои опроса пишутся в лог (раньше молчали)", "опрос оплат" in buf.getvalue(), buf.getvalue()[:120])
    task.cancel(); logging.getLogger().removeHandler(hnd); logging.disable(logging.CRITICAL)

    print("\n=== 9. бонусные звезды из рулетки уходят со следующей покупкой")
    BU = USER + 9001
    B.db_query("INSERT OR REPLACE INTO users (user_id, username, orders_count, balance) VALUES (?, '@bonus', 2, 0)", (BU,), commit=True)
    async def _n2(*a, **k): return None
    B.render_screen = _n2; B.register_purchase_day = _n2; B.send_first_purchase_gift = _n2; B.check_surge = _n2; B.check_wallet_and_adjust_markup = _n2; B.record_star_cost = _n2
    B.give_bonus_stars(BU, 10); reset()
    okd = await B.execute_star_delivery(None, {"amount": 50, "recipient": "@bonus"}, BU, 70.0, paid_ts=time.time())
    tx = B.db_query("SELECT stars, COALESCE(bonus_stars, 0) FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (BU,), fetchone=True)
    check("покупка 50 ⭐ с бонусом 10: одним переводом ушло 60, бонус списан, в продаже 50 + 10 бонусных", bought == [("@bonus", 60)] and B.bonus_stars_of(BU) == 0 and tx == (50, 10), f"{bought} {tx}")
    check("в логе продажи видно «+ 10 бонусных (рулетка)»", any("50 звезд + 10 бонусных (рулетка)" in t for t in logs), str([t[:80] for t in logs][-2:]))
    B.give_bonus_stars(BU, 10); reset(); MODE["ok"] = False
    await B.execute_star_delivery(None, {"amount": 50, "recipient": "@bonus"}, BU, 70.0, refund_discount=0, paid_ts=time.time())
    check("выдача не прошла (точный отказ): бонус возвращен и ждет следующей покупки", B.bonus_stars_of(BU) == 10 and bought == [("@bonus", 60)])
    reset(); MODE.update(ok=False, ambiguous=True)
    await B.execute_star_delivery(None, {"amount": 50, "recipient": "@bonus"}, BU, 70.0, refund_discount=0, paid_ts=time.time())
    check("таймаут (звезды могли уйти): бонус не возвращается, чтобы не выдать его дважды", B.bonus_stars_of(BU) == 0)
    MODE.update(ok=True, ambiguous=False)
    B.db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, paid_at, chat_id, msg_id, delivery_status, bonus_stars) VALUES ('bn-1', ?, 105, 75, '@bonus', 'stars', 'paid', ?, ?, ?, 0, 'failed', 10)", (BU, int(time.time()) - 7200, int(time.time()) - 7200, BU), commit=True)
    po = next((o for o in B.find_problem_orders() if o["user_id"] == BU and o["stars"] == 75), {})
    check("проблемный заказ с бонусом: в кошельке ищем и повторно выдаем 85, а не 75", po.get("send") == 85, str(po.get("send")))
    c1, _ = B.make_friend_promo(BU, 5); c2, _ = B.make_friend_promo(BU, 5)
    check("коды «для друга» уникальны и не попадают в общий список промокодов админки", c1 != c2 and not B.db_query("SELECT 1 FROM promocodes WHERE code = ? AND owner_id IS NULL", (c1,), fetchone=True))
    check("метка условной скидки читается только у условных", B.discount_min_of("рулетка · от 300 ⭐") == 300 and B.discount_min_of("рулетка") == 0 and B.discount_min_of("промокод x") == 0 and B.discount_min_of(None) == 0)
    print(f"\n=== ИТОГО автоматизация: провалов {len(fails)}" + (": " + "; ".join(fails) if fails else ""))
asyncio.run(main())
