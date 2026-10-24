"""проверка рулетки на копии базы: настоящий обработчик /api/roulette/spin, сеть и выдача замоканы.
запуск: tests/run_roulette.sh (копия базы в памяти контейнера, боевая не трогается)"""
import asyncio, collections, json, logging, math, time
logging.disable(logging.CRITICAL)
import bot as B, webapp_api as W
W.B = B
B.init_db()               # новые колонки и таблицы на копии базы
B.cfg_apply_all()
B.roulette_migrate_v2()   # как при старте бота: в сохраненные шансы добавляются новые призы
fails = []
def check(name, cond, info=""):
    print(("  ok   " if cond else "  ПРОВАЛ ") + name + (f" — {info}" if info else ""))
    if not cond: fails.append(name)

sent, stars_out, logs = [], [], []
async def _noop(*a, **k): return None
async def _log(text, topic=None, **k): logs.append(text); return None
async def _sub(uid): return SUB["ok"]
async def _stars(username, amount, ctx=None, free=False, _try=0): stars_out.append((username, amount)); return STARS["ok"]
class FakeBot:
    async def send_message(self, uid, text, **k):
        if SEND["fail"]: raise RuntimeError("bot can't initiate conversation with a user")
        sent.append((uid, text))
SUB, STARS, SEND = {"ok": True}, {"ok": True}, {"fail": False}
gifts_out = []
async def _gift(uid, gid, text, reason=""): gifts_out.append((uid, gid, text)); return GIFT["res"]
GIFT = {"res": "sent"}
B.log_to_group, B.check_subscription, B.issue_stars_via_fragment, B.check_wallet_and_adjust_markup, B.bot, B.send_telegram_gift = _log, _sub, _stars, _noop, FakeBot(), _gift

class Req(dict):
    pass
def req(uid, username="tester"): return Req(user={"id": uid, "username": username})
async def spin(uid, username="tester"):
    r = await W.roulette_spin(req(uid, username))
    d = json.loads(r.text)
    d["_ok"] = r.status == 200 and "type" in d   # спин состоялся
    return d
U_NEW, U_BUY = 990000001, 990000002
def reset(uid, orders=0, bonus=0, last=0, discount=0, exp=None):
    B.db_query("INSERT OR IGNORE INTO users (user_id, username) VALUES (?, ?)", (uid, "tester"), commit=True)
    B.db_query("UPDATE users SET orders_count = ?, bonus_spins = ?, last_roulette_spin = ?, discount = ?, discount_expires = ?, discount_src = NULL, bonus_stars = 0, blocked = 0 WHERE user_id = ?", (orders, bonus, last, discount, exp, uid), commit=True)

async def main():
    odds = list(B.ROULETTE_ODDS); total = sum(c for _, _, c in odds)
    print("шансы (как в бою):", odds, "| пусто", 100 - total)
    # купонов на большой прогон не хватит — добавляем тестовые в копию
    for i in range(4000): B.db_query("INSERT OR IGNORE INTO vpn_coupons (code, tier) VALUES (?, ?)", (f"TEST{i}", "std" if i % 2 else "bypass"), commit=True)

    print("\n=== 1. шансы через настоящий обработчик")
    N = 4000
    for uid, orders, who in ((U_BUY, 3, "покупал"), (U_NEW, 0, "новичок")):
        cnt = collections.Counter()
        for _ in range(N):
            reset(uid, orders=orders)
            cnt[((await spin(uid))["type"])] += 0   # тип в ответе — после замен; считаем по истории ниже
        rows = B.db_query("SELECT prize_type, prize_val FROM roulette_history WHERE user_id = ?", (uid,), fetchall=True)
        got = collections.Counter((t, float(v)) for t, v in rows)
        exp = {(t, float(v)): c for t, v, c in odds}; exp[("nothing", 0.0)] = 100 - total
        if not orders:
            st = exp.pop(("stars", 50.0), 0); exp[("spin", 1.0)] = exp.get(("spin", 1.0), 0) + st / 2; exp[("discount", 7.0)] = exp.get(("discount", 7.0), 0) + st / 2
            for g in B.ROULETTE_GIFTS:   # подарки telegram новичкам не выдаются — вместо них спин
                for k in [k for k in exp if k[0] == g]: exp[("spin", 1.0)] += exp.pop(k)
        bad = []
        for k in sorted(set(exp) | set(got), key=str):
            e, g = exp.get(k, 0), got.get(k, 0) / len(rows) * 100
            sd = math.sqrt(max(e, 0.01) * (100 - e) / len(rows))
            if abs(g - e) > 4 * sd: bad.append(f"{k}: ожид {e}%, факт {g:.2f}%")
            print(f"       {who:8} {str(k):22} ожид {e:5.2f}%  факт {g:6.2f}%")
        check(f"шансы соблюдаются ({who}, {len(rows)} прокруток)", not bad and len(rows) == N, "; ".join(bad))
    check("новичку 50 ⭐ не выдаются никогда", not any(u == "@tester" and False for u, _ in stars_out) and B.db_query("SELECT COUNT(*) FROM roulette_history WHERE user_id = ? AND prize_type = 'stars'", (U_NEW,), fetchone=True)[0] == 0)
    n_st = B.db_query("SELECT COUNT(*) FROM roulette_history WHERE user_id = ? AND prize_type = 'stars'", (U_BUY,), fetchone=True)[0]
    check("каждый выигрыш 50 ⭐ → ровно одна выдача", n_st == len(stars_out) and all(a == 50 for _, a in stars_out), f"в истории {n_st}, выдач {len(stars_out)}")
    n_vpn = B.db_query("SELECT COUNT(*) FROM roulette_history WHERE user_id IN (?, ?) AND prize_type LIKE 'vpn%'", (U_NEW, U_BUY), fetchone=True)[0]
    n_cp = B.db_query("SELECT COUNT(*), COUNT(DISTINCT code) FROM vpn_coupons WHERE user_id IN (?, ?)", (U_NEW, U_BUY), fetchone=True)
    sent_vpn = [x for x in sent if "coupon_" in x[1]]
    check("каждый выигрыш vpn → один свой купон, без повторов", n_vpn == n_cp[0] == n_cp[1] == len(sent_vpn), f"в истории {n_vpn}, купонов {n_cp}, сообщений {len(sent)}")

    print("\n=== 2. правила")
    reset(U_BUY, orders=3); r1 = await spin(U_BUY); B.db_query("UPDATE users SET discount = 0, discount_expires = NULL, bonus_spins = 0 WHERE user_id = ?", (U_BUY,), commit=True)
    r2 = await spin(U_BUY)
    check("второй спин в те же сутки без бонуса — отказ", r1["_ok"] and not r2["_ok"], str(r2.get("error")))
    reset(U_BUY, orders=3, last=int(time.time()) - 86400 + 30); r = await spin(U_BUY)
    check("через 23 ч 59 мин 30 с — еще нельзя", not r["_ok"])
    reset(U_BUY, orders=3, last=int(time.time()) - 86401); r = await spin(U_BUY)
    check("через 24 ч — можно", r["_ok"])
    reset(U_BUY, orders=3, bonus=2, last=int(time.time())); r = await spin(U_BUY)
    b = B.db_query("SELECT bonus_spins, last_roulette_spin FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)
    check("бонусный спин тратится (2 → 1, +1 если выпал спин), таймер суток не сдвигается", r["_ok"] and b[0] == 1 + (r["type"] == "spin") and time.time() - b[1] < 5, f"осталось {b[0]}, приз {r.get('type')}")
    reset(U_BUY, orders=3, bonus=3, last=0); r = await spin(U_BUY)
    b = B.db_query("SELECT bonus_spins FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)[0]
    check("когда есть и бесплатный, и бонусные — сначала тратится бесплатный", r["_ok"] and b == 3 + (r["type"] == "spin"), f"бонусных {b}")
    reset(U_BUY, orders=3, bonus=5, discount=5, exp=int(time.time()) + 86400); r = await spin(U_BUY)
    b = B.db_query("SELECT bonus_spins, last_roulette_spin FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)
    check("пока действует скидка с таймером — крутить нельзя, спины не тратятся", not r["_ok"] and b == (5, 0), str(r.get("error"))[:60])
    reset(U_BUY, orders=3, discount=5, exp=int(time.time()) - 10); r = await spin(U_BUY)
    check("просроченная скидка не блокирует", r["_ok"])
    reset(U_BUY, orders=3); r = await spin(U_BUY, username=None)
    check("без @username — отказ, спин не тратится", not r["_ok"] and B.db_query("SELECT last_roulette_spin FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)[0] == 0)
    SUB["ok"] = False; reset(U_BUY, orders=3); r = await spin(U_BUY); SUB["ok"] = True
    check("без подписки — просят подписаться, спин не тратится", r.get("need_sub") and B.db_query("SELECT last_roulette_spin FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)[0] == 0)

    print("\n=== 3. принудительные призы")
    real = B.roll_roulette_prize
    async def forced(uid, prize, **kw):
        reset(uid, **kw); B.roll_roulette_prize = lambda hp: prize
        try: return await spin(uid)
        finally: B.roll_roulette_prize = real
    r = await forced(U_BUY, ("discount", 7), orders=3)
    d = B.db_query("SELECT discount, discount_expires, discount_src FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)
    check("скидка 7% выдана на DISCOUNT_TTL_DAYS", d[0] == 7 and abs(d[1] - time.time() - B.DISCOUNT_TTL_DAYS * 86400) < 5 and r["lock"], f"{d}")
    r = await forced(U_BUY, ("discount", 3), orders=3, discount=10)   # промокод-скидка без срока
    d = B.db_query("SELECT discount, discount_expires FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)
    check("меньшая скидка не затирает большую (промокод 10% без срока)", d == (10, None), f"{d} | {r['text']}")
    # --- новые призы
    r = await forced(U_BUY, ("discount_fast", 7), orders=3)
    d = B.db_query("SELECT discount, discount_expires, discount_src FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)
    check("скидка на 2 часа: выдана со сроком 2 ч и блокирует рулетку", d[0] == 7 and abs(d[1] - time.time() - B.DISC_FAST_HOURS * 3600) < 5 and r["lock"], str(d))
    r = await forced(U_BUY, ("discount_min", 7), orders=3)
    d = B.db_query("SELECT discount, discount_src FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)
    check("скидка от 300 ⭐: записана с условием", d[0] == 7 and B.discount_min_of(d[1]) == B.DISC_MIN_STARS, str(d))
    check("…на 100 ⭐ не действует, на 300 ⭐ действует, в таблицах без объема не показывается", B.current_discount_info(U_BUY, 100)[0] == 0 and B.current_discount_info(U_BUY, 300)[0] == 7 and B.current_discount_info(U_BUY)[0] == 0 and B.get_user_discount(U_BUY) == 0)
    p100 = (await W.stars_price(U_BUY, 100)); p300 = (await W.stars_price(U_BUY, 300))
    check("цена в мини-аппе: 100 ⭐ без скидки, 300 ⭐ со скидкой 7%", p100[1] == 0 and p300[1] == 7, f"{p100[1:]} {p300[1:]}")
    r = await forced(U_BUY, ("discount_min", 7), orders=3, discount=5)
    d = B.db_query("SELECT discount FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)
    check("условная скидка не затирает уже имеющуюся обычную", d[0] == 5 and "оставляем" in r["text"], r["text"])
    r = await forced(U_BUY, ("bonus_stars", 10), orders=3); r2 = await forced(U_NEW, ("bonus_stars", 10), orders=0)
    check("+10 ⭐ к покупке: копятся у покупавшего и у новичка", B.bonus_stars_of(U_BUY) == 10 and B.bonus_stars_of(U_NEW) == 10 and "покупк" in r["text"])
    n0 = len(sent); r = await forced(U_BUY, ("friend", 5), orders=3)
    pc = B.db_query("SELECT code, type, value, uses_left, owner_id, new_only FROM promocodes WHERE owner_id = ? ORDER BY rowid DESC LIMIT 1", (U_BUY,), fetchone=True)
    check("скидка для друга: личный промокод на 1 активацию, только новым; ссылка в ответе и в чате", pc and pc[1:] == ("discount", 5.0, 1, U_BUY, 1) and "share/url" in str(r.get("link")) and r.get("link_text") and len(sent) == n0 + 1 and pc[0] in sent[-1][1], str(pc))
    gifts_out.clear(); r = await forced(U_BUY, ("gift_heart", 15), orders=3)
    check("подарок-сердечко: отправлен нужный подарок без подписи", gifts_out == [(U_BUY, B.GIFT_HEART_ID, "")] and "сердечко" in r["title"], str(gifts_out))
    gifts_out.clear(); GIFT["res"] = "queued"; r = await forced(U_BUY, ("gift_bear", 15), orders=3); GIFT["res"] = "sent"
    check("мишка при нехватке звезд бота: в очереди, человеку так и пишем", gifts_out and gifts_out[0][1] == B.GIFT_BEAR_ID and "очеред" in r["text"], r["text"])
    GIFT["res"] = "failed"; r = await forced(U_BUY, ("gift_bear", 15), orders=3); GIFT["res"] = "sent"
    b = B.db_query("SELECT bonus_spins FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)[0]
    check("telegram отказал в подарке → бонусный спин, в истории «спин»", r["type"] == "spin" and b == 1 and B.db_query("SELECT prize_type FROM roulette_history WHERE user_id = ? ORDER BY id DESC LIMIT 1", (U_BUY,), fetchone=True)[0] == "spin")
    B.roll_roulette_prize = real
    check("новичку подарок не выпадает никогда (вместо него спин)", all(B.roll_roulette_prize(False)[0] not in B.ROULETTE_GIFTS for _ in range(20000)))
    n0 = len(sent); r = await forced(U_BUY, ("vpn_std", 1), orders=3)
    check("vpn: купон выдан, ссылка ушла в чат и вернулась в ответе", len(sent) == n0 + 1 and "coupon_" in sent[-1][1] and "coupon_" in str(r.get("link")), f"link={str(r.get('link'))[:40]}")
    SEND["fail"] = True; logs.clear(); r = await forced(U_BUY, ("vpn_bypass", 1), orders=3); SEND["fail"] = False
    check("vpn, бот не может написать человеку: ссылка в ответе + алерт админу", "coupon_" in str(r.get("link")) and any("купон" in l and "cakewatch" in l for l in logs), f"текст: {r.get('text')}")
    B.db_query("UPDATE vpn_coupons SET user_id = 1 WHERE tier = 'std' AND user_id IS NULL", commit=True)
    B.roll_roulette_prize = real
    got = collections.Counter()
    for _ in range(400):
        reset(U_BUY, orders=3); got[(await spin(U_BUY))["type"]] += 1
    check("купоны std кончились → vpn_std больше не выпадает, вместо него спин", got["vpn_std"] == 0 and got["spin"] > 0, dict(got))
    STARS["ok"] = False; logs.clear(); r = await forced(U_BUY, ("stars", 50), orders=3); STARS["ok"] = True
    check("50 ⭐, сбой выдачи: человеку — «напишите в поддержку», админу — алерт", "поддержк" in r["text"] and any("cakewatch" in l for l in logs), r["text"])
    # параллельные запросы одного человека
    reset(U_BUY, orders=3, bonus=1); B.roll_roulette_prize = lambda hp: ("discount", 5)
    async def slow_log(text, topic=None, **k): await asyncio.sleep(0.05)
    B.log_to_group = slow_log
    rs = await asyncio.gather(spin(U_BUY), spin(U_BUY), spin(U_BUY)); B.log_to_group = _log; B.roll_roulette_prize = real
    n_ok = sum(1 for x in rs if x["_ok"])
    b = B.db_query("SELECT bonus_spins FROM users WHERE user_id = ?", (U_BUY,), fetchone=True)[0]
    check("три одновременных запроса → один спин, бонусный не обходит блок скидки", n_ok == 1 and b == 1, f"прошло {n_ok}, бонусных осталось {b}")
    print(f"\n=== ИТОГО рулетка: провалов {len(fails)}" + (": " + "; ".join(fails) if fails else ""))
asyncio.run(main())
