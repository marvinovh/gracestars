"""автоматическая проверка бота на копии базы: планировщики, экраны, api, сквозные сценарии.
сеть запрещена и подменена, в telegram ничего не уходит. запуск: tests/run_smoke.sh (внутри контейнера, не в /app).
любое исключение и любая запись уровня ERROR в логах — провал проверки."""
import asyncio, inspect, json, logging, os, re, sys, time, traceback
from types import SimpleNamespace

assert os.path.realpath("data/database.db") != "/app/data/database.db", "только на копии базы"

class _Cap(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.rows = []
    def emit(self, r):
        try: self.rows.append((r.levelname, r.getMessage()[:300]))
        except Exception: pass
CAP = _Cap()
logging.getLogger().addHandler(CAP)
logging.getLogger().setLevel(logging.WARNING)

import aiohttp, requests
import bot, webapp_api as W
W.B = bot
bot.init_db()
bot.cfg_apply_all()
bot.RICH_BOT_TOKEN = ""   # рассылка радара в RICH VPN ходит в чужой бот — в тесте выключена
bot.balance_log_start()
bot._set_setting("fragment_direct", "0")   # в копии базы прямой путь выключаем: его переключение проверяется отдельно, с подменой

# --- сеть запрещена: все, что не подменено ниже, упадет с понятной ошибкой
class NoNet(Exception): pass
def _no_requests(self, method, url, *a, **k): raise NoNet(f"requests {method} {url}")
requests.Session.request = _no_requests
async def _no_aiohttp(self, method, url, *a, **k): raise NoNet(f"aiohttp {method} {url}")
aiohttp.ClientSession._request = _no_aiohttp

CALLS, GROUP = [], []
_ids = iter(range(10_000, 10_000_000))

class Fake:
    """объект telegram: заданные поля есть, любой метод — async и ничего не делает"""
    def __init__(self, **kw): self.__dict__.update(kw)
    def __getattr__(self, name):
        if name.startswith("__"): raise AttributeError(name)
        async def f(*a, **k):
            CALLS.append(name)
            return Fake(message_id=next(_ids), chat=Fake(id=(a[0] if a and isinstance(a[0], int) else 0)), photo=[Fake(file_id="p")], animation=Fake(file_id="a"),
                        document=Fake(file_id="d"), status="member", file_path="x", username="gracesapp", id=1, text="", caption="")
        return f

import datetime
from aiogram import types
from aiogram.client.session.base import BaseSession

def _tg_message(chat_id):
    return types.Message(message_id=next(_ids), date=datetime.datetime.now(datetime.timezone.utc), chat=types.Chat(id=int(chat_id or 1), type="private"), text="x",
                         photo=[types.PhotoSize(file_id="p", file_unique_id="u", width=1, height=1)],
                         animation=types.Animation(file_id="a", file_unique_id="u", width=1, height=1, duration=1),
                         document=types.Document(file_id="d", file_unique_id="u"))

class FakeSession(BaseSession):
    """вместо telegram: на любой метод отвечает правдоподобным объектом и запоминает вызов"""
    async def close(self): pass
    async def make_request(self, bot_, method, timeout=None):
        name = type(method).__name__
        CALLS.append(name)
        chat_id = getattr(method, "chat_id", None) or getattr(method, "user_id", None) or 1
        if name == "GetChatMember":
            return types.ChatMemberMember(user=types.User(id=int(method.user_id), is_bot=False, first_name="x"), status="member")
        if name == "GetMe":
            return types.User(id=8725680214, is_bot=True, first_name="grace", username="gracesapp")
        if name == "CreateInvoiceLink":
            return "https://t.me/$smoke"
        if name == "GetFile":
            return types.File(file_id="f", file_unique_id="u", file_path="x")
        if name in ("AnswerCallbackQuery", "DeleteMessage", "AnswerInlineQuery", "SetMyCommands", "SetChatMenuButton", "DeleteMessages", "SendChatAction"):
            return True
        res = _tg_message(chat_id if isinstance(chat_id, int) else 1)
        return res.as_(bot_)
    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield b""

bot.bot.session = FakeSession()
async def _log_to_group(text, topic_id=None):
    GROUP.append((topic_id, text)); return _tg_message(1)
bot.log_to_group = _log_to_group

_known = json.loads(bot._setting("known_gifts", "[]") or "[]")
TG = {"getAvailableGifts": {"gifts": [{"id": g, "star_count": 15, "sticker": {"file_id": "x"}} for g in _known]}, "getMyStarBalance": {"amount": 500}}
async def _tg_api(method, payload):
    CALLS.append("raw:" + method)
    return TG.get(method, {"message_id": next(_ids), "ok": True}), None
bot.tg_api = _tg_api
async def _rates(*a, **k): return 300.0, 3.3
bot.get_rates = _rates
async def _ton_rub(*a, **k): return 300.0
bot.get_ton_rub = _ton_rub
bot._set_setting("ton_cost_rate", 300.0)   # курс закупки TON = подменённому рынку: цены и себестоимость как раньше (с 29.10 цена идёт по курсу закупки)
async def _fee(*a, **k): return 0.0007
bot.get_network_fee_ton = _fee
async def _wallet(*a, **k): return 100.0
bot.get_ton_balance_raw = _wallet
WALLET_TXS = []
async def _txs(limit=30): return list(WALLET_TXS)
bot.fetch_wallet_out_txs = _txs
async def _sub(uid): return True
bot.check_subscription = _sub
bot.is_subscribed_strict = _sub

PAID = set()
_pay_n = iter(range(1, 10_000))
async def _create_payment(amount, desc, method="sbp", user_id=None, qr=False, return_url=None):
    assert amount > 0, amount
    conf = SimpleNamespace(confirmation_data="https://qr.nspk.ru/SMOKE") if qr else SimpleNamespace(confirmation_url="https://pay.example/x")
    return SimpleNamespace(id=f"smoke:{next(_pay_n)}", status="pending", confirmation=conf, crypto_label=None)
async def _check_payment(pid):
    return SimpleNamespace(id=pid, status="succeeded" if pid in PAID else "pending", captured_at=None)
bot.create_yookassa_payment, bot.check_yookassa_payment = _create_payment, _check_payment

FRAG = {"fail": False}
class FakeFragment:
    poll_timeout = 20
    def get_prices(self):
        return {"stars": {"price_per_star_ton": 0.0042, "price_with_commission_kyc": 0.0042, "price_with_commission_no_kyc": 0.00421},
                "commission_rate_with_kyc": 0, "commission_rate_no_kyc": 0.25,
                "premium": {str(m): {"price_ton": p, "price_with_commission_kyc": p, "price_with_commission_no_kyc": p} for m, p in ((3, 4.1), (6, 5.5), (12, 9.9))}}
    def get_queue_status(self): return {"ok": True}
    def check_premium_eligibility(self, u): return {"eligible": True}
    def buy_stars(self, wait=False, **k):
        if FRAG["fail"]: raise bot.FragmentServiceError("fragment лежит (тест)", 500, "FRAGMENT_ERROR")
        return SimpleNamespace(request_id="r1")
    def get_status(self, rid):
        from fragment_api.models import QueueStatus
        return SimpleNamespace(status=QueueStatus.COMPLETED, result={"success": True}, error=None)
    def _purchase_result_from_dict(self, d): return SimpleNamespace(success=True, transaction_hash=f"h{next(_ids)}", cost_ton=0.3, commission_ton=0)
    def buy_premium(self, **k):
        if FRAG["fail"]: raise bot.FragmentServiceError("fragment лежит (тест)", 500, "FRAGMENT_ERROR")
        return SimpleNamespace(success=True, transaction_hash=f"h{next(_ids)}", cost_ton=4.1, commission_ton=0)
bot.fragment_client = bot.fragment_client_premium = FakeFragment()

class State:
    def __init__(self, **d): self.d = dict(d)
    async def get_data(self): return dict(self.d)
    async def update_data(self, **k): self.d.update(k)
    async def set_data(self, d): self.d = dict(d)
    async def clear(self): self.d = {}
    async def set_state(self, s=None): self.d["__state"] = s
    async def get_state(self): return self.d.get("__state")

ADMIN = bot.ADMIN_IDS[0]
USER, FRIEND = 990001, 990002
q = lambda s, a=(): bot.db_query(s, a, fetchall=True)
def mkuser(uid, name, ref=None, balance=0.0):
    bot.db_query("INSERT OR REPLACE INTO users (user_id, username, referrer_id, created_at, balance) VALUES (?, ?, ?, ?, 0)", (uid, name, ref, int(time.time()) - 9 * 86400), commit=True)
    if balance: bot.balance_change(uid, balance, "admin", "smoke")
mkuser(USER, "@smoke_user", balance=5000.0)
mkuser(FRIEND, "@smoke_friend", ref=USER)

def _tg_user(uid):
    name = (bot.get_user(uid) or [0, None])[1]
    return types.User(id=uid, is_bot=False, first_name="Smoke", username=str(name or "smoke_user").lstrip("@"), language_code="ru")
def msg(text, uid=ADMIN):
    """настоящее сообщение aiogram от пользователя"""
    return types.Message(message_id=next(_ids), date=datetime.datetime.now(datetime.timezone.utc), chat=types.Chat(id=uid, type="private"), from_user=_tg_user(uid), text=text).as_(bot.bot)
def cb(data, uid=ADMIN):
    """настоящее нажатие кнопки aiogram под сообщением-фото бота"""
    m = types.Message(message_id=next(_ids), date=datetime.datetime.now(datetime.timezone.utc), chat=types.Chat(id=uid, type="private"), caption="x",
                      photo=[types.PhotoSize(file_id="p", file_unique_id="u", width=1, height=1)]).as_(bot.bot)
    return types.CallbackQuery(id="1", from_user=_tg_user(uid), chat_instance="x", data=data, message=m).as_(bot.bot)

RESULTS = []
SECTION = [""]
def section(name):
    SECTION[0] = name
    print(f"\n=== {name}", flush=True)

async def check(name, coro, expect_errors=False):
    """запускает проверку: исключение или ERROR в логах = провал"""
    n0 = len(CAP.rows)
    err = None
    try:
        await asyncio.wait_for(coro, 90)
    except NoNet as e:
        err = f"пошел в сеть: {e}"
    except Exception as e:
        tb = traceback.extract_tb(e.__traceback__)
        where = next((f"{os.path.basename(f.filename)}:{f.lineno} {f.name}" for f in reversed(tb) if os.path.basename(f.filename) in ("bot.py", "webapp_api.py")), "")
        err = f"{type(e).__name__}: {str(e)[:160]} @ {where}"
    logged = [m for lv, m in CAP.rows[n0:] if lv in ("ERROR", "CRITICAL")]
    if logged and not expect_errors and not err:
        err = "ошибка в логах: " + logged[0][:220]
    RESULTS.append((SECTION[0], name, err))
    print(("  ok   " if not err else "  FAIL ") + name + (f"\n       {err}" if err else ""), flush=True)
    return err is None

# ------------------------------------------------------------------ 1. планировщики: по несколько шагов каждого
class _Stop(BaseException): pass   # BaseException: планировщики ловят Exception и не должны проглотить остановку теста
_real_sleep = asyncio.sleep

async def run_scheduler(fn, steps=3):
    main_task = asyncio.current_task()
    n = 0
    async def fake_sleep(s, *a, **k):
        nonlocal n
        if asyncio.current_task() is main_task:
            n += 1
            if n > steps: raise _Stop()
        await _real_sleep(0)
    asyncio.sleep = fake_sleep
    try:
        await fn()
    except _Stop:
        pass
    finally:
        asyncio.sleep = _real_sleep
    await _real_sleep(0.05)   # даем фоновым задачам планировщика закончиться

def schedulers():
    src = inspect.getsource(bot.main)
    return [n for n in dict.fromkeys(re.findall(r"create_task\((\w+)\(\)\)", src)) if hasattr(bot, n)]

# ------------------------------------------------------------------ 2. обработчики кнопок
SRC = open(bot.__file__, encoding="utf-8").read()

def handlers():
    out = []
    for m in re.finditer(r'@dp\.callback_query\(F\.data(?: == "([^"]+)"|\.regexp\(r"([^"]+)"\)|\.startswith\((\(?"[^)]*)\))\)\n(?:@[^\n]*\n)*async def (\w+)\(([^)]*)\)', SRC):
        out.append({"exact": m.group(1), "regexp": m.group(2), "prefix": m.group(3), "fn": m.group(4), "state": "state" in m.group(5)})
    return out

def fresh_problem(premium=False):
    """оплаченный заказ без выдачи — для экранов «проблемные заказы»"""
    now = int(time.time())
    bot.db_query("INSERT INTO orders (user_id, amount_rub, stars, recipient, created_at, paid_at, status, pay_type, delivery_status, payment_id, pay_method, chat_id, msg_id) "
                 "VALUES (?, ?, ?, '@smoke_user', ?, ?, 'paid', ?, 'failed', ?, 'sbp', ?, 0)", (USER, 150.0, 12 if premium else 111, now - 4000, now - 4000, "premium" if premium else "stars", f"smoke:pb{next(_ids)}", USER), commit=True)
    return q("SELECT MAX(id) FROM orders")[0][0]

def sample(h, ctx):
    """данные кнопки для обработчика с шаблоном"""
    fn, rx = h["fn"], h["regexp"]
    if h["exact"]: return h["exact"]
    if h["prefix"]:
        p = re.findall(r'"([^"]+)"', h["prefix"])[0]
        tail = {"amount_": "100", "recipient_": "self", "pay_yoo_": "sbp", "pprem_": "sbp", "my_orders_": "0", "admin_orders_": "0", "admin_roulette_history_": "0",
                "promo_info_": ctx["promo"], "promo_del_": ctx["promo"], "promo_off_": ctx["promo"], "promo_adduse_": ctx["promo"], "promo_type_": "discount", "comp_set_": "0", "admin_wl_ok:": "nonce"}.get(p)
        return None if tail is None else p + tail
    s = rx.strip("^$")
    num = (str(ctx["problem"]()) if fn.startswith("pb_") else str(ctx["hold"]) if fn == "ref_hold_action" else str(ctx["tx"]) if fn.startswith("review") else
           str(ctx["flash"]) if fn.startswith("fl_") else "0" if fn in ("admin_problems", "cfg_rl_edit") else str(ctx["victim"] if "del" in fn or "block" in fn else USER))
    if fn == "ucard_orders": return f"ucard_orders_{USER}_0"
    if fn == "admin_users_list": return "admin_users_n_0"
    s = re.sub(r"\((\w+)(\|[^)]*)?\)", r"\1", s)
    s = s.replace("[1-5]", "5").replace("[nt]", "n").replace("[A-Z_]+", "MIN_STARS").replace(r"\d+", num)
    return s

async def call_handler(h, data, uid):
    fn = getattr(bot, h["fn"])
    st = State(amount=100, recipient="@smoke_user", final_price=145.0, pay_method="sbp", prem_months=3, prem_recipient="@smoke_user", prem_price=1500.0, prem_method="sbp",
               add_balance_target=USER, promo_code="smoketest")
    c = cb(data, uid)
    n0 = len(CALLS)
    await (fn(c, st) if h["state"] else fn(c))
    assert len(CALLS) > n0, "обработчик ничего не показал и не ответил"

# ------------------------------------------------------------------ 3. api
class Req(dict):
    def __init__(self, uid=ADMIN, query=None, match=None, body=None, username="smoke_user"):
        super().__init__(user={"id": uid, "username": username, "first_name": "Smoke"}, admin=uid in bot.ADMIN_IDS)
        self.query, self.match_info, self._body = query or {}, match or {}, body or {}
        self.headers, self.remote, self.method, self.path = {"X-Real-IP": "10.9.8.7", "User-Agent": "smoke"}, "127.0.0.1", "GET", "/api/smoke"
    async def json(self): return self._body

def api_gets():
    out = []
    for path, wrap, fn in re.findall(r'r\.add_get\("([^"]+)", (?:([AU])\()?(\w+)(?:, [^)]*)?\)?\)', open(W.__file__, encoding="utf-8").read()):
        if hasattr(W, fn) and path.startswith("/api/") and fn not in ("weblogin_poll", "site_login_poll"):
            out.append((path, wrap, fn))
    return out

def jtext(resp):
    return json.loads(resp.text) if getattr(resp, "text", None) else {}

# ------------------------------------------------------------------ запуск
async def main():
    # ---- планировщики
    section("планировщики (по 3 шага каждого)")
    for name in schedulers():
        await check(name, run_scheduler(getattr(bot, name)))
    section("отчеты")
    import datetime
    d0 = datetime.datetime.now(bot.MSK).replace(hour=0, minute=0, second=0, microsecond=0)
    y = d0 - datetime.timedelta(days=1)
    async def rep_day():
        t = await bot.build_daily_report(int(y.timestamp()), int(d0.timestamp()), y)
        assert "выручка" in t and len(t) > 200, t[:100]
    await check("дневной отчет за вчера", rep_day())
    await check("отправка дневного отчета с бэкапом базы", bot.send_daily_report())
    await check("месячный отчет (как 1-го числа: за прошлый месяц)", bot.send_monthly_report(d0.replace(day=1)))
    async def rep_month():
        t = await bot.build_monthly_report(int(d0.replace(day=1).timestamp()), int(time.time()))
        assert "выручка" in t and len(t) > 150, t[:100]
    await check("месячный отчет за текущий месяц", rep_month())

    section("старт и главный экран")
    async def start_new():
        n0 = len(CALLS)
        await bot.cmd_start(msg("/start", 990040), State())
        assert bot.get_user(990040) is not None and len(CALLS) > n0
    await check("/start нового пользователя: регистрация и главный экран", start_new())
    async def start_ref():
        await bot.cmd_start(msg(f"/start ref_{USER}", 990041), State())
        u = bot.get_user(990041); assert u and u[5] == USER, u
    await check("/start по реферальной ссылке: рефовод записан", start_ref())
    async def start_buy():
        st = State(); n0 = len(CALLS)
        await bot.cmd_start(msg("/start buy_100", USER), st)
        assert len(CALLS) > n0
    await check("/start buy_100 (кнопка из рассылки и inline)", start_buy())
    async def new_gift():
        TG["getAvailableGifts"]["gifts"].append({"id": "999000111", "star_count": 25, "upgrade_star_count": 100, "sticker": {}})
        asyncio.sleep = lambda s, *a, **k: _real_sleep(0)
        try:
            n0 = CALLS.count("SendMessage")
            await bot.check_new_gifts()
        finally:
            asyncio.sleep = _real_sleep
            TG["getAvailableGifts"]["gifts"].pop()
        users = q("SELECT COUNT(*) FROM users WHERE COALESCE(blocked, 0) = 0")[0][0]
        assert CALLS.count("SendMessage") - n0 == users, (CALLS.count("SendMessage") - n0, users)
        assert any("радар подарков" in x for _, x in GROUP)
    await check("радар: новый подарок → оповещение всем пользователям, строка в инфо", new_gift())

    # ---- сквозные сценарии
    section("покупка звезд: картой, с баланса, баланс + доплата")
    async def stars_card():
        st = State(amount=100, recipient="@smoke_friend")
        await bot.choose_payment_method(cb("x", FRIEND), st, FRIEND)
        price = st.d["final_price"]; assert price > 50, price
        await bot.process_pay_yookassa(cb("pay_yoo_sbp", FRIEND), st)
        o = q("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 1", (FRIEND,))[0]
        assert abs(o[3] - price) < 0.01 and o[6] == "stars"
        b0 = bot.get_user(USER)[2]
        PAID.add(o[1])
        await bot.process_successful_order(o, time.time())
        await _real_sleep(0.3)
        tx = q("SELECT amount_rub, stars, tx_hash, COALESCE(balance_rub, 0), log_msg_id FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (FRIEND,))[0]
        assert tx[1] == 100 and abs(tx[0] - price) < 0.01 and tx[3] == 0, tx
        assert q("SELECT delivery_status FROM orders WHERE id = ?", (o[0],))[0][0] == "ok"
        assert bot.get_user(FRIEND)[3] == 1
        bonus = bot.get_user(USER)[2] - b0
        assert abs(bonus - price * bot.REF_FIRST_PCT / 100) < 0.02, bonus   # рефбонус рефоводу USER
        assert bot.balance_history(USER)[0]["reason"] == "реферальный бонус"
        assert any(t == bot.TOPIC_BUY and "успешная продажа" in x for t, x in GROUP)
        assert q("SELECT COUNT(*) FROM star_costs WHERE created_at >= ?", (int(time.time()) - 5,))[0][0] >= 1
    await check("картой/СБП: счет → оплата → выдача → продажа, себестоимость, лог, рефбонус", stars_card())
    async def stars_balance():
        st = State(amount=50, recipient="@smoke_user")
        await bot.choose_payment_method(cb("x", USER), st, USER)
        price, b0 = st.d["final_price"], bot.get_user(USER)[2]
        await bot.process_pay_internal(cb("pay_internal", USER), st)
        await _real_sleep(0.3)
        tx = q("SELECT amount_rub, stars, COALESCE(balance_rub, 0) FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (USER,))[0]
        assert tx[1] == 50 and abs(tx[2] - price) < 0.01, tx                       # вся сумма — с баланса, в выручку не идет
        assert abs(b0 - bot.get_user(USER)[2] - price) < 0.02
        assert bot.balance_history(USER)[0]["reason"] == "покупка с баланса"
        assert not bot.balance_drift().get(USER)
    await check("с баланса: списание через журнал, продажа помечена как оплаченная балансом", stars_balance())
    async def stars_balance_fail():
        FRAG["fail"] = True
        try:
            st = State(amount=50, recipient="@smoke_user")
            await bot.choose_payment_method(cb("x", USER), st, USER)
            b0, n0 = bot.get_user(USER)[2], q("SELECT COUNT(*) FROM transactions WHERE user_id = ?", (USER,))[0][0]
            await bot.process_pay_internal(cb("pay_internal", USER), st)
            await _real_sleep(0.3)
            assert abs(bot.get_user(USER)[2] - b0) < 0.02, (b0, bot.get_user(USER)[2])   # деньги вернулись
            assert q("SELECT COUNT(*) FROM transactions WHERE user_id = ?", (USER,))[0][0] == n0
            assert bot.balance_history(USER)[0]["reason"] == "возврат"
        finally:
            FRAG["fail"] = False
            bot.db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('fragment_paused', '0')", commit=True)
    await check("с баланса при сбое fragment: автовозврат, продажи нет", stars_balance_fail(), expect_errors=True)
    async def stars_mix():
        mkuser(990003, "@smoke_mix", balance=40.0)
        st = State(amount=100, recipient="@smoke_mix")
        await bot.choose_payment_method(cb("x", 990003), st, 990003)
        price = st.d["final_price"]
        await bot.process_pay_mix(cb("pay_mix", 990003), st)
        await bot.process_pay_yookassa(cb("pay_yoo_sbp", 990003), st)
        o = q("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id, balance_part FROM orders WHERE user_id = 990003 ORDER BY id DESC LIMIT 1")[0]
        assert o[9] == 40.0 and abs(o[3] - (price - 40)) < 0.01, o
        PAID.add(o[1]); await bot.process_successful_order(o[:9], time.time()); await _real_sleep(0.3)
        tx = q("SELECT amount_rub, COALESCE(balance_rub, 0) FROM transactions WHERE user_id = 990003 ORDER BY id DESC LIMIT 1")[0]
        assert abs(tx[0] - price) < 0.01 and tx[1] == 40.0 and abs(bot.get_user(990003)[2]) < 0.01, tx
        assert bot.balance_history(990003)[0]["reason"] == "часть заказа с баланса"
    await check("баланс + доплата: счет на остаток, баланс списан при оплате", stars_mix())

    section("premium")
    async def prem_card():
        st = State(prem_months=3, prem_recipient="@smoke_user")
        await bot.premium_choose_payment(cb("x", FRIEND), st, FRIEND)
        await bot.premium_pay(cb("pprem_sbp", FRIEND), st)
        o = q("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id FROM orders WHERE user_id = ? AND pay_type = 'premium' ORDER BY id DESC LIMIT 1", (FRIEND,))[0]
        PAID.add(o[1]); await bot.process_successful_order(o, time.time()); await _real_sleep(0.3)
        tx = q("SELECT premium_months, stars, amount_rub FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (FRIEND,))[0]
        assert tx[0] == 3 and tx[1] == 0 and abs(tx[2] - o[3]) < 0.01, tx
    await check("premium картой: счет → оплата → выдача", prem_card())
    async def prem_balance():
        st = State(prem_months=3, prem_recipient="@smoke_user")
        await bot.premium_choose_payment(cb("x", USER), st, USER)
        b0, price = bot.get_user(USER)[2], st.d["prem_price"]
        await bot.premium_pay(cb("pprem_internal", USER), st); await _real_sleep(0.3)
        assert abs(b0 - bot.get_user(USER)[2] - price) < 0.02
        tx = q("SELECT premium_months, COALESCE(balance_rub, 0) FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (USER,))[0]
        assert tx[0] == 3 and abs(tx[1] - price) < 0.01, tx
    await check("premium с баланса", prem_balance())

    section("сбой выдачи и проблемные заказы")
    async def card_fail_then_fix():
        FRAG["fail"] = True
        try:
            st = State(amount=75, recipient="@smoke_user")
            await bot.choose_payment_method(cb("x", FRIEND), st, FRIEND)
            await bot.process_pay_yookassa(cb("pay_yoo_sbp", FRIEND), st)
            o = q("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id FROM orders WHERE user_id = ? ORDER BY id DESC LIMIT 1", (FRIEND,))[0]
            PAID.add(o[1]); await bot.process_successful_order(o, time.time() - 3000); await _real_sleep(0.2)
        finally:
            FRAG["fail"] = False
            bot.db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('fragment_paused', '0')", commit=True)
        assert any(p["id"] == o[0] for p in bot.find_problem_orders()), "заказ должен попасть в проблемные"
        await bot.pb_redeliver_do(cb(f"pb_reyes_{o[0]}")); await _real_sleep(0.2)
        assert not any(p["id"] == o[0] for p in bot.find_problem_orders())
        assert q("SELECT stars FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (FRIEND,))[0][0] == 75
    await check("картой при сбое fragment → проблемный заказ → «выдать повторно»", card_fail_then_fix(), expect_errors=True)
    async def auto_check():
        oid = fresh_problem()
        paid_at = q("SELECT paid_at FROM orders WHERE id = ?", (oid,))[0][0]
        WALLET_TXS[:] = [(paid_at + 30, int(111 * bot.get_star_cost_ton_db() * 1e9), f"hash{oid}")]
        await bot.problem_auto_check(); WALLET_TXS[:] = []
        r = q("SELECT resolved, delivery_status, resolution FROM orders WHERE id = ?", (oid,))[0]
        assert r[0] == 1 and r[1] == "ok" and "автоматически" in r[2], r
    await check("автопроверка: отправка есть в кошельке → заказ закрыт как выданный", auto_check())
    async def mark_done_and_refund():
        oid = fresh_problem(); await bot.pb_mark_ok(cb(f"pb_okyes_{oid}"))
        assert q("SELECT resolved, delivery_status FROM orders WHERE id = ?", (oid,))[0] == (1, "ok")
        oid = fresh_problem(); b0 = bot.get_user(USER)[2]
        await bot.pb_refund_do(cb(f"pb_rfyes_{oid}"))
        assert abs(bot.get_user(USER)[2] - b0 - 150.0) < 0.01 and bot.balance_history(USER)[0]["reason"] == "возврат"
    await check("«пометить выполненным» и «вернуть на баланс»", mark_done_and_refund())

    section("прямой путь fragment (подменен): переключение и откат")
    async def direct_paths():
        class DErr(Exception):
            def __init__(self, msg, sent=False, code=""):
                super().__init__(msg); self.sent, self.code = sent, code
        mode, calls, legacy = {"v": "ok"}, [], {"n": 0}
        async def fake_buy(site, wallet, kind, username, qty, expected, pay="ton"):
            calls.append((kind, username, qty, round(expected, 4)))
            if mode["v"] == "fail_before": raise DErr("заявка не создана", sent=False, code="X")
            if mode["v"] == "sent_unknown": raise DErr("перевод отправлен, сеть не ответила", sent=True, code="TIMEOUT")
            return SimpleNamespace(success=True, transaction_hash="directhash", cost_ton=expected, commission_ton=0)
        orig_mod, orig_buy_stars = bot.fragment_direct, FakeFragment.buy_stars
        def counting(self, wait=False, **k):
            legacy["n"] += 1; return orig_buy_stars(self, wait=wait, **k)
        FakeFragment.buy_stars = counting
        async def no_pace(*a): pass
        bot.fragment_direct = SimpleNamespace(DirectError=DErr, buy=fake_buy, Wallet=lambda *a: SimpleNamespace(private_key=b"k"), FragmentSite=lambda *a: object(), pace_toncenter=no_pace)
        bot._direct.clear()
        try:
            assert not bot.fragment_direct_on()                                   # по умолчанию выключено
            ctx = {}; assert await bot.issue_stars_via_fragment("@smoke_user", 50, ctx) and not calls and legacy["n"] == 1
            bot._set_setting("fragment_direct", "1"); assert bot.fragment_direct_on()
            ctx = {}; assert await bot.issue_stars_via_fragment("@smoke_user", 50, ctx)
            assert calls[-1][:3] == ("stars", "@smoke_user", 50) and ctx["tx_hash"] == "directhash" and legacy["n"] == 1   # старый путь не трогали
            mode["v"] = "fail_before"; ctx = {}
            assert await bot.issue_stars_via_fragment("@smoke_user", 50, ctx) and legacy["n"] == 2                          # до оплаты не дошло → откат на fragment-api
            mode["v"] = "sent_unknown"; ctx = {}
            assert not await bot.issue_stars_via_fragment("@smoke_user", 50, ctx) and ctx.get("ambiguous") and legacy["n"] == 2   # перевод мог уйти → второй раз не покупаем
            mode["v"] = "ok"; ctx = {}
            assert await bot.issue_premium_via_fragment("@smoke_user", 3, ctx) and calls[-1][0] == "premium" and ctx["tx_hash"] == "directhash"
        finally:
            bot.fragment_direct = orig_mod; FakeFragment.buy_stars = orig_buy_stars
            bot._set_setting("fragment_direct", "0"); bot._set_setting("fragment_paused", "0")
    await check("выключено → старый путь; включено → напрямую; сбой до оплаты → откат; неопределенный исход → без повторной покупки", direct_paths(), expect_errors=True)

    section("рефералка: придержка спорного бонуса")
    async def ref_hold():
        mkuser(990010, "@smoke_ref"); mkuser(990011, "@smoke_kid", ref=990010)
        bot.db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient) VALUES (990011, 100, 70, ?, '@smoke_ref')", (int(time.time()),), commit=True)
        rid, bonus = bot.update_user_stats(990011, 100.0, 70); await _real_sleep(0.05)
        h = bot.ref_holds_of(990010)
        assert bonus == 0 and len(h) == 1 and bot.get_user(990010)[2] == 0
        assert bot.risk_scan(True)[990010]["level"] == "high"
        await bot.ref_hold_decide(h[0]["id"], True, ADMIN)
        assert abs(bot.get_user(990010)[2] - h[0]["amount"]) < 0.01 and not bot.balance_drift().get(990010)
    await check("реферал купил на аккаунт рефовода → бонус придержан → начислен админом", ref_hold())

    section("баланс: остальные источники изменений")
    async def bal_promo():
        bot.db_query("INSERT OR REPLACE INTO promocodes (code, type, value, uses_left) VALUES ('smokebal', 'balance', 33, 5)", commit=True)
        await bot.cmd_start(msg("/start promo_smokebal", 990042), State())
        assert abs(bot.get_user(990042)[2] - 33) < 0.01 and bot.balance_history(990042)[0]["reason"] == "промокод", bot.balance_history(990042)
    await check("промокод на баланс", bal_promo())
    async def bal_topup():
        bot.db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id) VALUES ('smoke:topup', ?, 200, 0, '', 'topup', 'pending', ?, 0, ?, 0)", (990042, int(time.time()), 990042), commit=True)
        o = q("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id FROM orders WHERE payment_id = 'smoke:topup'")[0]
        await bot.process_successful_order(o, time.time())
        assert abs(bot.get_user(990042)[2] - 233) < 0.01 and bot.balance_history(990042)[0]["reason"] == "пополнение"
    await check("пополнение баланса", bal_topup())
    async def bal_admin():
        b0 = bot.get_user(USER)[2]
        await bot.admin_add_balance_amount_step(msg("50", ADMIN), State(add_balance_target=USER))
        assert abs(bot.get_user(USER)[2] - b0 - 50) < 0.01 and bot.balance_history(USER)[0]["reason"] == "изменено админом"
    await check("выдача баланса админом в боте", bal_admin())
    async def bal_reward():
        a = next(x for x in W.ACHIEVEMENTS if x["reward"][0] == "balance")
        orig = W.achievements_for
        W.achievements_for = lambda uid: [dict(x, done=True) for x in orig(uid)]
        try:
            b0 = bot.get_user(990042)[2]
            r = jtext(await W.achievement_claim(Req(990042, body={"key": a["key"]})))
        finally:
            W.achievements_for = orig
        assert abs(bot.get_user(990042)[2] - b0 - a["reward"][1]) < 0.01 and bot.balance_history(990042)[0]["reason"] == "награда за достижение", r
    await check("награда за достижение на баланс", bal_reward())

    section("отзывы")
    async def review():
        n0 = CALLS.count("SendMessage")
        await bot.ask_review(USER, delay=0)
        tx = q("SELECT MAX(id) FROM transactions WHERE user_id = ?", (USER,))[0][0]
        assert q("SELECT 1 FROM reviews WHERE tx_id = ?", (tx,)) and CALLS.count("SendMessage") == n0 + 1
        await bot.review_rate(cb(f"rv_{tx}_5", USER), State())
        assert q("SELECT rating FROM reviews WHERE tx_id = ?", (tx,))[0][0] == 5
    await check("вопрос об оценке после покупки и оценка 5", review())

    # ---- api
    section("api мини-аппа и админки: все GET")
    some_order = q("SELECT MAX(id) FROM orders")[0][0]
    promo = (q("SELECT code FROM promocodes WHERE deleted_at IS NULL LIMIT 1") or [("",)])[0][0]
    ticket = (q("SELECT MAX(id) FROM tickets") or [(None,)])[0][0] if q("SELECT name FROM sqlite_master WHERE name = 'tickets'") else None
    for path, wrap, fn in api_gets():
        match = {"uid": str(USER), "oid": str(some_order), "ref": f"o{some_order}", "code": promo, "tid": str(ticket or 1), "nonce": "x"}
        if ("{code}" in path and not promo) or ("{tid" in path and not ticket):
            continue
        uid = ADMIN if wrap == "A" else USER
        variants = [{}]
        if fn in ("admin_summary",): variants = [{"p": p} for p in ("t", "y", "7", "m", "30", "a")]
        if fn in ("admin_funnel",): variants = [{"p": p, "v": v} for p in ("t", "7", "30", "a") for v in ("all", "bot", "miniapp")]
        if fn in ("admin_delivery",): variants = [{"p": p} for p in ("24", "7", "30")]
        if fn in ("admin_orders",): variants = [{}, {"f": "problem"}, {"f": "paid"}]
        if fn in ("admin_clients",): variants = [{}, {"f": "susp"}, {"f": "refs"}, {"sort": "spent"}, {"q": "smoke"}]
        if fn == "shop": variants = [{}, {"open": "1"}]
        if fn in ("custom_price", "site_price"): variants = [{"n": "120"}]
        if fn == "site_recipient": variants = [{"u": "smoke_user"}, {"u": "x"}]
        for v in variants:
            async def one(fn=fn, v=v, uid=uid, match=match):
                r = await getattr(W, fn)(Req(uid, query=v, match=match))
                status = getattr(r, "status", 200)
                assert status < 500, f"http {status}"
                assert status == 200 or fn in ("admin_ticket", "order_status"), f"http {status}: {getattr(r, 'text', '')[:120]}"
            await check(f"GET {path}" + (f" {v}" if v else ""), one())

    section("api: покупка в мини-аппе")
    async def api_buy():
        r = jtext(await W.checkout(Req(USER, body={"kind": "stars", "amount": 60, "to": "self"})))
        assert r.get("price", 0) > 30 and any(m["id"] == "internal" for m in r["methods"]), r
        p = jtext(await W.pay(Req(USER, body={"kind": "stars", "amount": 60, "to": "self", "method": "internal"})))
        assert p.get("order", "").startswith("j"), p
        for _ in range(40):
            s = jtext(await W.order_status(Req(USER, match={"ref": p["order"]})))
            if s.get("status") in ("done", "failed"): break
            await _real_sleep(0.1)
        assert s.get("status") == "done", s
        p = jtext(await W.pay(Req(FRIEND, username="smoke_friend", body={"kind": "stars", "amount": 60, "to": "self", "method": "sbp"})))
        assert p.get("order", "").startswith("o") and p.get("pay_url"), p
        s = jtext(await W.order_status(Req(FRIEND, match={"ref": p["order"]})))
        assert s.get("status") == "waiting", s
        o = jtext(await W.review_offer_api(Req(USER)))
        assert "tx" in o or o.get("ok") is not None, o
    await check("checkout → оплата с баланса → статус «готово»; счет СБП → «ждем оплату»", api_buy())
    async def api_user_actions():
        r = jtext(await W.admin_user_action(Req(ADMIN, match={"uid": str(USER), "action": "balance"}, body={"amount": "25"})))
        assert "balance" in r and bot.balance_history(USER)[0]["reason"] == "изменено админом", r
        assert jtext(await W.admin_user(Req(ADMIN, match={"uid": str(USER)})))["risk"]["ledger"]
        assert jtext(await W.admin_user_action(Req(ADMIN, match={"uid": str(USER), "action": "ref_freeze"})))["frozen"] is True
        assert jtext(await W.admin_user_action(Req(ADMIN, match={"uid": str(USER), "action": "ref_freeze"})))["frozen"] is False
        assert jtext(await W.admin_user_action(Req(ADMIN, match={"uid": str(USER), "action": "risk_clear"}))).get("done")
    await check("админка: выдать баланс, заморозка бонусов, «всё чисто», журнал в карточке", api_user_actions())
    async def site_flow():
        # сайт: вход через бота → токен X-Site → тот же api мини-аппа, заказ помечен via='site', СБП с QR
        nonce = jtext(await W.site_login_start(Req(USER)))["nonce"]
        assert jtext(await W.site_login_poll(Req(USER, match={"nonce": nonce})))["status"] == "wait"
        async def _noop(*a, **k): return None
        cb = SimpleNamespace(from_user=SimpleNamespace(id=USER), answer=_noop, message=SimpleNamespace(edit_text=_noop, edit_reply_markup=_noop))
        await W.confirm_site_login(cb, nonce, True)
        tok = jtext(await W.site_login_poll(Req(USER, match={"nonce": nonce})))["token"]
        assert jtext(await W.site_login_poll(Req(USER, match={"nonce": nonce}))).get("error") == "expired"   # токен отдается один раз
        rq = Req(USER, body={"kind": "stars", "amount": 50, "to": "smoke_user", "method": "sbp", "qr": True})
        rq.headers = {**rq.headers, "X-Site": tok}
        u, adm = W.auth(rq)
        assert u and u["id"] == USER and adm is False, (u, adm)
        r = jtext(await W.need_user(W.pay)(rq))
        assert r.get("qr", "").startswith("https://qr.nspk.ru/") and r["order"].startswith("o"), r
        assert q("SELECT via FROM orders WHERE id = ?", (int(r["order"][1:]),))[0][0] == "site"
        bad = Req(USER); bad.headers = {**bad.headers, "X-Site": "nope"}
        assert W.auth(bad) == (None, False)
        assert jtext(await W.site_shop(Req(USER)))["packs"]
    await check("сайт: вход через бота, токен, оплата СБП с QR, канал заказа", site_flow())
    async def promo_field():
        # поле «промокод» на странице оплаты: та же активация, что promo_ в боте; цена после него со скидкой
        bot.db_query("INSERT OR IGNORE INTO promocodes (code, type, value, uses_left, used_count) VALUES ('smokepay', 'discount', 10, 5, 0)", commit=True)
        bot.db_query("DELETE FROM promo_uses WHERE code = 'smokepay'", commit=True)
        bot.db_query("UPDATE users SET discount = 0, discount_src = NULL WHERE user_id = ?", (USER,), commit=True)
        before = jtext(await W.checkout(Req(USER, body={"kind": "stars", "amount": 500, "to": "smoke_user"})))["price"]
        r = jtext(await W.promo_apply(Req(USER, body={"code": " SmokePay "})))
        assert "скидку 10%" in r.get("msg", "") and r.get("code") == "SMOKEPAY" and r.get("effect") == "−10%", r
        after = jtext(await W.checkout(Req(USER, body={"kind": "stars", "amount": 500, "to": "smoke_user"})))
        assert after["discount"] == 10 and after["price"] < before, (before, after)
        assert after["promo"] == {"code": "SMOKEPAY", "pct": 10}, after.get("promo")   # поле на странице оплаты покажет «промокод применён»
        assert "уже активировали" in jtext(await W.promo_apply(Req(USER, body={"code": "smokepay"})))["error"]
        assert "неверный" in jtext(await W.promo_apply(Req(USER, body={"code": "nope_zz"})))["error"]
        assert "неверный" in jtext(await W.promo_apply(Req(USER, body={"code": "'; drop"})))["error"]
        bot.db_query("UPDATE users SET discount = 0, discount_src = NULL WHERE user_id = ?", (USER,), commit=True)
    await check("промокод на странице оплаты: скидка в цене, повтор и неверный код", promo_field())

    # ---- экраны бота
    section("кнопки бота: все обработчики")
    bot.db_query("INSERT OR IGNORE INTO promocodes (code, type, value, uses_left) VALUES ('smoketest', 'discount', 5, 10)", commit=True)
    try: bot.db_query("INSERT INTO flash_sales (title, pct, segment, starts_at, ends_at, active) VALUES ('smoke', 5, 'all', ?, ?, 1)", (int(time.time()), int(time.time()) + 3600), commit=True)
    except Exception: pass
    flash = (q("SELECT MAX(id) FROM flash_sales") or [(0,)])[0][0] or 0
    mkuser(990020, "@smoke_ref2"); mkuser(990021, "@smoke_kid2", ref=990020); mkuser(990030, "@smoke_victim")
    bot.db_query("INSERT INTO ref_holds (referrer_id, referee_id, amount, reason, created_at) VALUES (990020, 990021, 5, 'тест', ?)", (int(time.time()),), commit=True)
    ctx = {"promo": "smoketest", "problem": lambda: fresh_problem(), "hold": q("SELECT MAX(id) FROM ref_holds")[0][0], "tx": q("SELECT MAX(id) FROM transactions WHERE user_id = ?", (USER,))[0][0],
           "flash": flash, "victim": 990030}
    hs = handlers()
    print(f"  найдено обработчиков: {len(hs)}")
    skipped = []
    order = sorted(hs, key=lambda h: ("del" in h["fn"], h["fn"]))   # удаление аккаунта — в самом конце
    for h in order:
        data = sample(h, ctx)
        if data is None or h["fn"] in ("cb_web_login",):
            skipped.append(h["fn"]); continue
        admin_side = data.startswith(bot.ADMIN_CB_PREFIXES)
        expect = h["fn"] in ("pb_redeliver_do",) and False
        await check(f"{h['fn']}  [{data}]", call_handler(h, data, ADMIN if admin_side else USER), expect_errors=expect)
    if skipped: print("  пропущены (нужны внешние данные):", ", ".join(skipped))

    section("диалоги с вводом текста (кнопка → сообщение)")
    tx_user = q("SELECT MAX(id) FROM transactions WHERE user_id = ?", (USER,))[0][0]
    bot.db_query("INSERT OR IGNORE INTO reviews (user_id, tx_id, created_at, rating, rated_at) VALUES (?, ?, ?, 5, ?)", (USER, tx_user, int(time.time()), int(time.time())), commit=True)
    by_fn = {h["fn"]: h for h in hs}
    bot.db_query("UPDATE users SET fast_buy = 1 WHERE user_id = ?", (USER,), commit=True)   # быстрый ввод числа работает только с включенной быстрой покупкой
    FLOWS = {   # имя: шаги (c — кнопка, m — сообщение; функция; данные/текст; от кого)
        "свое количество звезд": [("m", "process_custom_amount", "120", USER)],
        "свой получатель": [("m", "process_custom_recipient", "@durov", USER)],
        "premium другому": [("m", "premium_recipient_text", "@durov", USER)],
        "пополнение: сумма": [("c", "topup_start", "topup_start", USER), ("m", "topup_amount", "200", USER)],
        "текст отзыва": [("c", "review_text_start", f"rvt_{tx_user}", USER), ("m", "review_text_save", "все отлично, быстро", USER)],
        "оповещение о цене": [("c", "price_alert_set", None, USER), ("m", "price_alert_threshold", "1,3", USER)],
        "/lite и /rich": [("m", "cmd_lite", "/lite", USER), ("m", "cmd_rich", "/rich", USER)],
        "быстрый ввод числа клиентом": [("m", "handle_quick_number_input", "100", USER)],
        "число от админа → счёт СБП": [("m", "handle_quick_number_input", "50", ADMIN)],
        "админ: цена конкурента": [("c", "admin_comp_set", "comp_set_0", ADMIN), ("m", "admin_comp_price", "1,45", ADMIN)],
        "админ: настройка MIN_STARS": [("c", "cfg_edit_start", "cfg_edit_MIN_STARS", ADMIN), ("m", "cfg_edit_value", str(bot.MIN_STARS), ADMIN)],
        "админ: наценка по часам": [("c", "cfg_hours_edit", None, ADMIN), ("m", "cfg_hours_value", "18-18 1", ADMIN)],
        "админ: шанс рулетки": [("c", "cfg_rl_edit", "cfg_rl_0", ADMIN), ("m", "cfg_rl_chance", "1", ADMIN)],
        "админ: новая акция": [("c", "fl_new", None, ADMIN), ("m", "fl_title", "смоук", ADMIN), ("m", "fl_pct", "5", ADMIN), ("c", "fl_seg", "fl_seg_all", ADMIN), ("m", "fl_hours", "2", ADMIN), ("c", "fl_go", "fl_go_0", ADMIN)],
        "админ: подарок вручную": [("c", "admin_send_gift_start", None, ADMIN), ("m", "admin_send_gift_user_id", str(USER), ADMIN), ("m", "admin_send_gift_text", "привет", ADMIN)],
        "админ: выдать баланс": [("c", "admin_add_balance_start", None, ADMIN), ("m", "admin_add_balance_user_step", str(USER), ADMIN), ("m", "admin_add_balance_amount_step", "10", ADMIN)],
        "админ: счет на пополнение бота": [("c", "admin_fund_bot_start", None, ADMIN), ("m", "admin_fund_bot_target", str(USER), ADMIN), ("m", "admin_fund_bot_amount", "50", ADMIN)],
        "админ: базовая наценка": [("c", "admin_change_markup_start", None, ADMIN), ("m", "admin_change_markup_process", str(bot.get_base_markup()), ADMIN)],
        "админ: сброс рулетки": [("c", "admin_reset_roulette_start", None, ADMIN), ("m", "admin_reset_roulette_process", str(USER), ADMIN)],
        "админ: новый промокод": [("c", "promo_add_start", None, ADMIN), ("c", "promo_type_selected", "promo_type_discount", ADMIN), ("m", "promo_val_step", "5", ADMIN), ("m", "promo_uses_step", "3", ADMIN), ("m", "promo_deadline_step", bot.streak_today().strftime("%d.%m.%Y"), ADMIN), ("m", "promo_code_step", "smokenew", ADMIN)],
        "админ: добавить активации": [("c", "promo_add_uses_start", "promo_adduse_smoketest", ADMIN), ("m", "promo_add_uses_process", "2", ADMIN)],
        "админ: рассылка (до подтверждения)": [("c", "admin_broadcast_start", None, ADMIN), ("m", "admin_broadcast_msg_received", "тест рассылки", ADMIN)],
        "админ: поиск пользователя": [("c", "admin_user_search_start", None, ADMIN), ("m", "admin_user_search", "smoke", ADMIN)],
        "админ: сообщение пользователю": [("c", "ucard_message", f"ucard_msg_{USER}", ADMIN), ("m", "ucard_message_send", "привет", ADMIN)],
        "админ: блокировка с причиной": [("c", "ucard_block", "ucard_block_990021", ADMIN), ("m", "ucard_block_reason", "тест", ADMIN)],
    }
    for title, steps in FLOWS.items():
        async def flow(steps=steps):
            st = State(amount=100, recipient="@smoke_user", prem_months=3)
            for kind, fn, data, uid in steps:
                f = getattr(bot, fn)
                ev = cb(data or by_fn[fn]["exact"], uid) if kind == "c" else msg(data, uid)
                n0 = len(CALLS)
                await (f(ev, st) if "state" in inspect.signature(f).parameters else f(ev))
                assert len(CALLS) > n0, f"{fn}: ничего не показал и не ответил"
            await _real_sleep(0.2)
        await check(title, flow())
    assert bot.block_reason(990021) is not None, "блокировка с причиной не сработала"
    assert q("SELECT 1 FROM promocodes WHERE code = 'smokenew'"), "промокод из диалога не создан"
    async def promo_lifecycle():
        tomorrow = bot.streak_today() + datetime.timedelta(days=1)
        deadline = int(datetime.datetime.combine(tomorrow, datetime.time(), bot.MSK).timestamp())
        assert q("SELECT expires_at FROM promocodes WHERE code = 'smokenew'") == [(deadline,)]
        st = State()
        await bot.promo_set_active(cb("promo_off_smokenew", ADMIN), st)
        assert not (await bot.apply_promo_code(USER, "smoke_user", "smokenew"))[0]
        assert "неверный" in jtext(await W.promo_apply(Req(USER, body={"code": "smokenew"})))["error"]
        assert q("SELECT uses_left, used_count FROM promocodes WHERE code = 'smokenew'") == [(3, 0)]
        await bot.promo_set_active(cb("promo_on_smokenew", ADMIN), st)
        assert (await bot.apply_promo_code(USER, "smoke_user", "smokenew"))[0]
        assert q("SELECT uses_left, used_count FROM promocodes WHERE code = 'smokenew'") == [(2, 1)]
        bot.db_query("UPDATE promocodes SET expires_at = ? WHERE code = 'smokenew'", (int(time.time()),), commit=True)
        assert "истекший" in (await bot.apply_promo_code(USER, "smoke_user", "smokenew"))[1]
        bot.db_query("UPDATE users SET discount = 0, discount_src = NULL WHERE user_id = ?", (USER,), commit=True)
    await check("промокод: срок по мск, деактивация, включение и истечение", promo_lifecycle())

    async def desktop_promo():
        day = bot.streak_today().strftime("%d.%m.%Y")
        code = "smoke-desk"
        data = {"code": code, "type": "discount", "value": 5, "uses": 3}
        assert (await W.admin_promo_create(Req(ADMIN, body={**data, "deadline": "31.02.2099"}))).status == 400
        assert jtext(await W.admin_promo_create(Req(ADMIN, body={**data, "deadline": day})))["link"].endswith(code)
        match = {"code": code}
        bot.db_query("INSERT INTO web_sessions (token, user_id, created_at, expires_at) VALUES ('smoke-desk', ?, ?, ?)",
                     (ADMIN, int(time.time()), int(time.time()) + 60), commit=True)
        async def change(active):
            request = Req(ADMIN, match=match, body={"active": active})
            request.method = "POST"
            request.headers["X-Session"] = "smoke-desk"
            return await W.need_admin(W.admin_promo_active, "marketing")(request)
        assert (await change(False)).status == 200
        info = jtext(await W.admin_promo_info(Req(ADMIN, match=match)))
        assert info["deactivated"] and info["deadline"].startswith(day) and info["left"] == 3, info
        assert "неверный" in jtext(await W.promo_apply(Req(FRIEND, body={"code": code})))["error"]
        assert (await change(True)).status == 200
        bot.db_query("UPDATE promocodes SET expires_at = ? WHERE code = ?", (int(time.time()), code), commit=True)
        assert (await change(True)).status == 409
    await check("десктоп-админка: создание промокода со сроком, управление статусом", desktop_promo())

    section("api: запросы на изменение")
    pend = q("SELECT id FROM orders WHERE status = 'pending' AND user_id = ? ORDER BY id DESC LIMIT 1", (FRIEND,))
    POSTS = [
        ("review_rate_api", USER, {}, {"tx": 0, "rating": 5}), ("review_text_api", USER, {}, {"tx": tx_user, "text": "супер"}),
        ("order_check", FRIEND, {"ref": f"o{pend[0][0]}" if pend else "o0"}, {}), ("support_send", USER, {}, {"text": "тестовый вопрос"}),
        ("roulette_spin", USER, {}, {}), ("admin_funnel_toggle", ADMIN, {}, {}), ("admin_funnel_toggle", ADMIN, {}, {}),
        ("admin_promo_create", ADMIN, {}, {"code": "smokeapi", "type": "discount", "value": 5, "uses": 3}), ("admin_promo_delete", ADMIN, {"code": "smokeapi"}, {}),
        ("admin_flash_create", ADMIN, {}, {"title": "смоук api", "pct": 5, "hours": 1, "segment": "all", "notify": True}),
        ("admin_broadcast", ADMIN, {}, {"text": "тест рассылки", "filter": "all"}), ("admin_odds", ADMIN, {}, {}), ("admin_roulette_reset", ADMIN, {}, {"uid": USER}),
        ("admin_fund", ADMIN, {}, {"target": str(USER), "amount": 50}), ("admin_settings_save", ADMIN, {}, {}),
        ("admin_user_action", ADMIN, {"uid": str(USER), "action": "message"}, {"text": "привет"}),
        ("admin_user_action", ADMIN, {"uid": "990021", "action": "unblock"}, {}),
        ("admin_order_action", ADMIN, {"oid": str(fresh_problem()), "action": "refund"}, {}),
        ("admin_order_action", ADMIN, {"oid": str(fresh_problem()), "action": "resolve"}, {}),
        ("admin_order_action", ADMIN, {"oid": str(fresh_problem()), "action": "redeliver"}, {}),
    ]
    for fn, uid, match, body_ in POSTS:
        async def post(fn=fn, uid=uid, match=match, body_=body_):
            if fn == "admin_flash_stop": match = {"sid": str(q("SELECT MAX(id) FROM flash_sales")[0][0])}
            r = await getattr(W, fn)(Req(uid, match=match, body=body_))
            assert getattr(r, "status", 200) < 500, f"http {r.status}: {getattr(r, 'text', '')[:150]}"
            await _real_sleep(0.3)
        await check(f"POST {fn} {match or ''} {json.dumps(body_, ensure_ascii=False)[:60]}", post())
    await check("POST admin_flash_stop", W.admin_flash_stop(Req(ADMIN, match={"sid": str(q("SELECT MAX(id) FROM flash_sales")[0][0])})))

    section("целостность после всех проверок")
    async def integrity():
        drift = {u: v for u, v in bot.balance_drift().items()}
        assert not drift, f"баланс не сходится с журналом: {drift}"
        neg = q("SELECT user_id, balance FROM users WHERE balance < -0.01")
        assert not neg, f"отрицательный баланс: {neg}"
        dup = q("SELECT tx_hash, COUNT(*) FROM transactions WHERE tx_hash IS NOT NULL AND tx_hash != '' GROUP BY tx_hash HAVING COUNT(*) > 1")
        assert not dup, f"один хэш у нескольких продаж: {dup}"
    await check("балансы сходятся с журналом, нет отрицательных, хэши не дублируются", integrity())

asyncio.run(main())
bad = [r for r in RESULTS if r[2]]
print(f"\n=== ИТОГО: проверок {len(RESULTS)}, провалов {len(bad)}")
for s, n, e in bad:
    print(f"  [{s}] {n}\n      {e}")
warn = sorted({m for lv, m in CAP.rows if lv == "WARNING"})
print(f"\nпредупреждений в логах (не провал): {len(warn)}")
for m in warn[:25]: print("  -", m[:200])
sys.exit(1 if bad else 0)
