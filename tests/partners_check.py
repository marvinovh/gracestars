"""проверка партнерских ботов на копии базы: шифрование токена, маршрутизация сообщений, наценка, начисления, вебхук, оболочка бота.
telegram подменен (FakeSession), сеть не нужна"""
import asyncio, datetime, itertools, json, time, sys, hmac, hashlib, urllib.parse
sys.path.insert(0, ".")
import bot as B
import partners, webapp_api
from aiogram import Bot, types
from aiogram.client.session.base import BaseSession
from aiogram.client.default import DefaultBotProperties

B.init_db(); B.cfg_apply_all(); B.OWNER_AT_COST = 0
webapp_api.B = B
fails = 0
def check(name, cond, extra=""):
    global fails
    print(("  ok   " if cond else "  FAIL ") + name + (f"  ({extra})" if extra and not cond else ""))
    if not cond:
        fails += 1

_ids = itertools.count(1000)
SENT = []   # (бот, метод, chat_id, текст, разметка)
class FakeSession(BaseSession):
    async def close(self): pass
    async def make_request(self, bot_, method, timeout=None):
        name = type(method).__name__
        SENT.append((bot_.id, name, getattr(method, "chat_id", None), getattr(method, "text", None) or getattr(method, "caption", None), getattr(method, "reply_markup", None)))
        if name == "GetMe":
            return types.User(id=bot_.id, is_bot=True, first_name="test shop", username="test_shop_bot")
        if name == "GetChatMember":
            return types.ChatMemberMember(user=types.User(id=int(method.user_id), is_bot=False, first_name="x"), status="member")
        if name in ("AnswerCallbackQuery", "SetWebhook", "SetMyCommands", "SetChatMenuButton"):
            return True
        cid = getattr(method, "chat_id", 1)
        return types.Message(message_id=next(_ids), date=datetime.datetime.now(datetime.timezone.utc), chat=types.Chat(id=cid if isinstance(cid, int) else 1, type="private"), text="x").as_(bot_)
    async def stream_content(self, url, headers=None, timeout=30, chunk_size=65536, raise_for_status=True):
        yield b""

B._main_bot.session = FakeSession()
async def fake_log(text, topic=None): SENT.append(("log", topic, None, text, None))
B.log_to_group = fake_log
PB, OWNER = 999000111, 1790338771
# OWNER здесь — обычный покупатель (скидки, призы); «владельцы по себестоимости» в тесте выключены
TOKEN = f"{PB}:AAH" + "x" * 32
_orig_make = partners.make_bot
partners.make_bot = lambda t: Bot(token=t, session=FakeSession(), default=DefaultBotProperties(parse_mode="HTML"))

async def main():
    print("=== токен")
    e = partners.enc(TOKEN)
    check("шифрование и расшифровка", partners.dec(e) == TOKEN and TOKEN not in e)

    print("=== подключение")
    okp, res = await partners.register(OWNER, TOKEN)
    check("бот подключен", okp, res)
    check("бот запущен (вебхук, меню)", PB in B._pb_bots and any(s[1] == "SetWebhook" for s in SENT))
    check("кривой токен отклонен", not (await partners.register(OWNER, "abc"))[0])
    row = B.pb_row(PB)
    check("наценка по умолчанию", row["markup"] == partners.PB_DEFAULT_MARKUP)
    B.db_query("UPDATE partner_bots SET markup = 10 WHERE id = ?", (PB,), commit=True)

    print("=== маршрутизация сообщений")
    SENT.clear()
    kb = types.InlineKeyboardMarkup(inline_keyboard=[[types.InlineKeyboardButton(text="a", callback_data="x", icon_custom_emoji_id="5323458882167676451"),
                                                      types.InlineKeyboardButton(text="b", web_app=types.WebAppInfo(url="https://grace.richvpn.fun/?page=roulette"))]])
    tok = B.CUR_PB.set(PB)
    await B.bot.send_message(555, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> привет", reply_markup=kb)
    await B.bot.send_message(-100123, "лог")
    await B.bot.send_photo(chat_id=555, photo=types.FSInputFile("stars.jpg"), caption="<b>фото</b>")
    B.CUR_PB.reset(tok)
    await B.bot.send_message(555, "основной")
    s0, s1, s2, s3 = SENT[0], SENT[1], SENT[2], SENT[3]
    check("человеку — от партнерского бота", s0[0] == PB and s0[2] == 555)
    check("кастомные эмодзи убраны", "tg-emoji" not in (s0[3] or "") and "😩" in s0[3])
    btns = s0[4].inline_keyboard[0]
    check("иконки кнопок убраны", btns[0].icon_custom_emoji_id is None)
    check("ссылка мини-аппа с меткой партнера", btns[1].web_app.url.endswith(f"&pb={PB}"), btns[1].web_app.url)
    check("группа логов — от основного бота", s1[0] == B._main_bot.id)
    check("фото партнеру → текстом", s2[0] == PB and s2[1] == "SendMessage" and "фото" in s2[3])
    check("вне контекста — основной бот", s3[0] == B._main_bot.id)

    print("=== цена")
    tok = B.CUR_PB.set(PB)
    B.db_query("UPDATE partner_bots SET markup = 0 WHERE id = ?", (PB,), commit=True)
    p0, _, _ = await webapp_api.stars_price(OWNER, 500); pr0 = await B.premium_price_rub(3)
    B.db_query("UPDATE partner_bots SET markup = 10 WHERE id = ?", (PB,), commit=True)
    p1, _, _ = await webapp_api.stars_price(OWNER, 500); pr1 = await B.premium_price_rub(3)
    B.CUR_PB.reset(tok)
    check("звёзды: +10% партнеру", abs(p1 / p0 - 1.10) < 1e-6, f"{p0} {p1}")
    check("premium: +10% партнеру", pr0 and pr1 and abs(pr1 / pr0 - 1.10) < 0.01, f"{pr0} {pr1}")
    check("доля партнера в цене", abs(partners.cut_of(p1, PB) - (p1 - p0)) < 0.02)

    print("=== начисления и вывод")
    p_before = B.net_profit(0)[2]
    oid = B.db_insert("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, delivery_status, pb_id, pb_cut) VALUES (?, ?, ?, ?, ?, 'stars', 'paid', ?, 'ok', ?, ?)",
                      ("pbtest1", 555, 110.0, 100, "@x", int(time.time()), PB, 10.0))
    partners.reconcile(); partners.reconcile()
    b = partners.balance(PB)
    check("начислено один раз", b["earn"] == 10.0, b)
    check("в прибыли grace — расход", abs((p_before - B.net_profit(0)[2]) - 10.0) < 0.01)
    B.db_query("INSERT INTO partner_payouts (bot_id, owner_id, amount, status, created_at) VALUES (?, ?, 6, 'pending', ?)", (PB, OWNER, int(time.time())), commit=True)
    check("заявка резервирует сумму", partners.balance(PB)["avail"] == 4.0)

    print("=== вебхук и оболочка бота")
    sec = B.db_query("SELECT secret FROM partner_bots WHERE id = ?", (PB,), fetchone=True)[0]
    upd = {"update_id": 1, "message": {"message_id": 1, "date": int(time.time()), "chat": {"id": 777001, "type": "private"},
           "from": {"id": 777001, "is_bot": False, "first_name": "Тест", "username": "pb_tester"}, "text": f"/start ref_{OWNER}"}}
    check("чужой секрет — отказ", not await partners.handle_update(PB, "bad", "bad", upd))
    SENT.clear()
    check("свой секрет — принято", await partners.handle_update(PB, sec, sec, upd))
    await asyncio.sleep(0.5)
    tok = B.CUR_PB.set(PB)
    u = B.get_user(777001)
    src = (B.db_query("SELECT source FROM users WHERE user_id = 777001", fetchone=True) or [""])[0]
    B.CUR_PB.reset(tok)
    check("пользователь заведен в таблице бота партнера с рефоводом", u is not None and u[5] == OWNER, u)
    check("источник — партнер", src.startswith("партнер"))
    check("в таблице grace его нет", B.get_user(777001) is None)
    check("приветствие от партнерского бота", any(s[0] == PB and s[2] == 777001 for s in SENT))
    check("кнопка «купить» ведет в мини-апп партнера", any(s[4] and any(b.web_app and f"pb={PB}" in b.web_app.url for r in s[4].inline_keyboard for b in r) for s in SENT if s[0] == PB))
    SENT.clear()
    upd2 = {"update_id": 2, "message": {"message_id": 2, "date": int(time.time()), "chat": {"id": OWNER, "type": "private"},
            "from": {"id": OWNER, "is_bot": False, "first_name": "own"}, "text": "/panel"}}
    await partners.handle_update(PB, sec, sec, upd2); await asyncio.sleep(0.3)
    check("панель владельцу", any(s[0] == PB and s[2] == OWNER and "панель партнера" in (s[3] or "") for s in SENT))
    SENT.clear()
    upd3 = dict(upd2, update_id=3); upd3["message"] = dict(upd2["message"], **{"chat": {"id": 777001, "type": "private"}, "from": {"id": 777001, "is_bot": False, "first_name": "x"}})
    await partners.handle_update(PB, sec, sec, upd3); await asyncio.sleep(0.3)
    check("панель не владельцу — не показывается", not any("панель партнера" in (s[3] or "") for s in SENT))

    print("=== рассылка владельца")
    def cbu(i, uid, data):
        return {"update_id": i, "callback_query": {"id": str(i), "from": {"id": uid, "is_bot": False, "first_name": "x"}, "chat_instance": "c", "data": data,
                "message": {"message_id": 50 + i, "date": int(time.time()), "chat": {"id": uid, "type": "private"}, "text": "x"}}}
    SENT.clear()
    await partners.handle_update(PB, sec, sec, cbu(20, 777001, "pb_bcast")); await asyncio.sleep(0.3)
    check("рассылка не владельцу — отказ", not any(s[1] == "SendMessage" and "пришлите сообщение для рассылки" in (s[3] or "") for s in SENT))
    SENT.clear()
    await partners.handle_update(PB, sec, sec, cbu(21, OWNER, "pb_bcast")); await asyncio.sleep(0.3)
    check("рассылка: просим сообщение", any(s[0] == PB and s[2] == OWNER and "пришлите сообщение для рассылки" in (s[3] or "") for s in SENT), SENT[-2:])
    SENT.clear()
    m = {"update_id": 22, "message": {"message_id": 222, "date": int(time.time()), "chat": {"id": OWNER, "type": "private"},
         "from": {"id": OWNER, "is_bot": False, "first_name": "own"}, "text": "скидки сегодня!"}}
    await partners.handle_update(PB, sec, sec, m); await asyncio.sleep(0.3)
    prev = [s for s in SENT if s[1] == "CopyMessage"]
    check("превью владельцу с кнопкой мини-аппа", prev and prev[0][2] == OWNER and f"pb={PB}" in prev[0][4].inline_keyboard[0][0].web_app.url, SENT)
    check("спрашиваем подтверждение", any("отправляем?" in (s[3] or "") for s in SENT))
    SENT.clear()
    await partners.handle_update(PB, sec, sec, cbu(23, OWNER, "pb_bcast_go")); await asyncio.sleep(1.0)
    cp = [s for s in SENT if s[1] == "CopyMessage"]
    check("разослано людям бота (не владельцу)", cp and all(s[2] != OWNER for s in cp) and any(s[2] == 777001 for s in cp), cp)
    check("отчёт владельцу", any(s[2] == OWNER and "рассылка готова" in (s[3] or "") for s in SENT))
    check("лог в инфо с текстом", any(s[0] == "log" and "скидки сегодня" in (s[3] or "") for s in SENT))
    SENT.clear()
    await partners.handle_update(PB, sec, sec, cbu(24, OWNER, "pb_bcast")); await asyncio.sleep(0.3)
    check("вторая рассылка сразу — нельзя (раз в 12 ч)", any(s[1] == "AnswerCallbackQuery" and "не чаще" in (s[3] or "") for s in SENT), SENT)

    print("=== вход в мини-апп партнера")
    data = {"auth_date": str(int(time.time())), "user": json.dumps({"id": 777001, "first_name": "x"})}
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(data.items()))
    data["hash"] = hmac.new(hmac.new(b"WebAppData", TOKEN.encode(), hashlib.sha256).digest(), dcs.encode(), hashlib.sha256).hexdigest()
    init = urllib.parse.urlencode(data)
    check("подпись токеном партнера верна", webapp_api.check_init_data(init, TOKEN) is not None)
    class Req(dict):
        headers = {"X-Init-Data": init, "X-Pb": str(PB)}
    r = Req()
    u, adm = webapp_api.auth(r)
    check("без подписи telegram — вход запрещен (партнер не может войти за других)", u is None)
    class Req2(dict):
        headers = {"X-Init-Data": init}
    check("initData партнера не пускает в основной мини-апп", webapp_api.auth(Req2())[0] is None)

async def main2():
    print("=== уведомления партнерским людям — проход планировщика в контексте бота")
    tok = B.CUR_PB.set(PB)
    B.db_query("UPDATE users SET last_roulette_spin = ?, roulette_notified = 0 WHERE user_id = 777001", (int(time.time()) - 86400 - 60,), commit=True)
    B.CUR_PB.reset(tok)
    SENT.clear()
    _h = B.ROULETTE_NOTIFY_HOURS; B.ROULETTE_NOTIFY_HOURS = range(0, 24)
    await B.in_pbs(B._roulette_ready_pass)
    B.ROULETTE_NOTIFY_HOURS = _h
    check("«рулетка доступна» — от партнерского бота", any(x[0] == PB and x[2] == 777001 for x in SENT), SENT[-2:])
    check("«grace» в тексте заменено названием", all("grace" not in (x[3] or "").lower() for x in SENT if x[0] == PB))
    await B.bot.send_message(777001, "x")
    check("вне контекста — основной бот", SENT[-1][0] == B._main_bot.id)

    print("=== призы и скидки раздельно")
    B.grant_discount(OWNER, 10, "рулетка")
    tok = B.CUR_PB.set(PB)
    if not B.get_user(OWNER): B.register_user(OWNER, "@own", None)
    d_pb = B.current_discount_info(OWNER)[0]
    B.grant_discount(OWNER, 3, "рулетка")
    d_pb2 = B.current_discount_info(OWNER)[0]
    B.CUR_PB.reset(tok)
    check("скидка из grace не действует в боте партнера", d_pb == 0, d_pb)
    check("приз в боте партнера — только там", d_pb2 == 3 and B.current_discount_info(OWNER)[0] == 10)

    print("=== продажа в партнерском боте помечается")
    tok = B.CUR_PB.set(PB)
    B.db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient) VALUES (?, ?, ?, ?, ?)", (777001, 70.0, 50, int(time.time()), "@pb_tester"), commit=True)
    B.CUR_PB.reset(tok)
    B.db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient) VALUES (?, ?, ?, ?, ?)", (777001, 69.0, 50, int(time.time()), "@pb_tester"), commit=True)
    r = B.db_query("SELECT pb_id FROM transactions WHERE user_id = 777001 ORDER BY id", fetchall=True)
    check("в контексте партнера — pb_id, вне — пусто", [x[0] for x in r][-2:] == [PB, None], r)

    print("=== копилка недели партнера")
    check("выключена по умолчанию", B.team_status(777001, PB) is None)
    B.db_query("UPDATE partner_bots SET team_on = 1, team_goal = 40 WHERE id = ?", (PB,), commit=True)
    t = B.team_status(777001, PB)
    check("своя цель и прогресс только его покупок", t and t["target"] == 40 and t["progress"] >= 50 and t["mine"] == 50, t)
    tg = B.team_status(777001)
    check("в grace — без покупок партнера", tg["mine"] == 69 // 69 * 50 if tg else False, tg)

    print("=== отдельный кошелек партнерского бота")
    g0 = B.get_user(OWNER)[2]
    tok = B.CUR_PB.set(PB)
    if not B.get_user(OWNER): B.register_user(OWNER, "@own", None)
    check("в боте партнера баланс grace не виден", B.get_user(OWNER)[2] == 0)
    B.balance_change(OWNER, 25, "admin", "тест")
    pbv = B.get_user(OWNER)[2]
    B.CUR_PB.reset(tok)
    check("начисление в боте партнера — в его кошелек", pbv == 25 and B.pb_balance(OWNER, PB) == 25)
    check("баланс grace не изменился", B.get_user(OWNER)[2] == g0)
    check("сверка журнала grace не сломалась", OWNER not in B.balance_drift())

    print("=== лог продажи")
    tok = B.CUR_PB.set(PB)
    t1 = B.sale_log_text("x", "50 звезд", "@a", 70, 1, "@b", "сбп", "miniapp", "", False)
    B.CUR_PB.reset(tok)
    t0 = B.sale_log_text("x", "50 звезд", "@a", 70, 1, "@b", "сбп", "miniapp", "", False)
    check("в логе продажи — через какого партнерского бота", "test_shop_bot" in t1 and "партнерского бота" not in t0, t1[-160:])

    print("=== админка")
    info = partners.admin_info(OWNER)
    mine = [b for b in info if b["id"] == PB]
    check("бот в карточке владельца", mine and mine[0]["orders"] >= 1, mine)
    check("владелец в фильтре партнеров", OWNER in partners.owners())

asyncio.run(main())
asyncio.run(main2())
print(f"\n=== ИТОГО партнеры: провалов {fails}")
sys.exit(1 if fails else 0)
