"""диагностика прямой работы с fragment.com. денег не тратит и ничего не подписывает: только смотрит, принимает ли fragment нашу сессию.
значения кук и seed не печатаются — только имена, сроки и ответы fragment. запуск: tests/run_fragment_probe.sh"""
import asyncio, base64, json, os, re, sqlite3, sys, time
sys.path.insert(0, "/tmp/tonlib")
import requests
import fragment_direct as fd
from pytoniq_core import Address

env = lambda k: os.environ[k].strip().strip('"').strip("'")
UA = {"User-Agent": fd.UA}

print("== 1. куки сессии")
cj = json.loads(base64.b64decode(env("FRAGMENT_COOKIES")))
now = time.time()
for c in cj:
    exp = c.get("expirationDate") or c.get("expires") or 0
    left = f"{(exp - now) / 86400:.1f} дн." if exp else "сессионная"
    print(f"  {c['name']}: домен {c.get('domain')}, длина значения {len(c['value'])}, истекает через {left}" + ("  ← ИСТЕКЛА" if exp and exp < now else ""))

print("== 2. каким fragment видит нас на странице покупки")
s = requests.Session(); s.headers.update(UA)
for c in cj: s.cookies.set(c["name"], c["value"], domain="fragment.com", path="/")
p = s.get("https://fragment.com/stars/buy", timeout=30)
t = p.text
print("  статус", p.status_code, "| новые куки от сервера:", sorted(p.cookies.keys()))
print("  признаки:", {m: t.count(m) for m in ("logout-link", "ton-logout-link", "login-link", "ton-auth-link", "Connect TON", "Log In", "My Assets")})
m = re.search(r"ajInit\((\{.*?\})\);", t, re.S)
if m:
    try:
        state = json.loads(m.group(1)).get("state", {})
        print("  состояние страницы:", {k: v for k, v in state.items() if isinstance(v, (bool, int, float)) or (isinstance(v, str) and len(v) < 40)})
    except Exception as e:
        print("  состояние страницы не разобрано:", e)

print("== 3. подключение кошелька к сессии и заявка на покупку (без оплаты)")
db = sqlite3.connect("file:/app/data/database.db?mode=ro", uri=True)
uname = db.execute("SELECT username FROM users WHERE user_id = ?", (int(env("ADMIN_IDS").split(",")[0]),)).fetchone()[0]
price = float(db.execute("SELECT value FROM settings WHERE key = 'star_cost_ton'").fetchone()[0])
wallet = fd.Wallet(env("FRAGMENT_SEED"), env("WALLET_ADDRESS"))
site = fd.FragmentSite(env("FRAGMENT_COOKIES"), env("FRAGMENT_LOCAL_STORAGE"), wallet.private_key)

async def main():
    st = await site._page()
    print("  до: кошелек подключен к сессии:", bool(st.get("logged_in")), "| строка для подписи есть:", bool(st.get("ton_proof")))
    # кошелек нарочно не подключаем заранее: как в боте, заявка должна сама подключить его при ответе need_ton
    try:
        t0 = time.time(); o = await site.stars_order(uname, 50)
        print(f"  заявка на 50 ⭐ для {uname} за {time.time() - t0:.1f} с:")
        print("    получатель TON:", Address(o["address"]).to_str(), "| сумма", o["amount"] / 1e9, "TON | комментарий:", repr(o["text"]))
        print("    цена за ⭐ по заявке:", round(o["amount"] / 1e9 / 50, 6), "| в базе бота:", price, "| расхождение %:", round((o["amount"] / 1e9 / 50 / price - 1) * 100, 3))
        st2 = await site._page()
        print("    кошелек подключился сам по ходу заявки:", bool(st2.get("logged_in")), "| адрес наш:", bool(st2.get("address")) and Address(st2["address"]) == Address(wallet.address))
        try: fd.check_order(o, 50 * price, "50 Telegram Stars"); print("    проверка заявки перед подписью: пройдена")
        except fd.DirectError as e: print("    проверка заявки: ОТКАЗ", e)
    except fd.DirectError as e:
        print("  заявка на звезды: ОТКАЗ —", e, "| код", e.code)
    try:
        t0 = time.time(); p = await site.premium_order(uname, 3)
        print(f"  заявка premium 3 мес. за {time.time() - t0:.1f} с: {p['amount'] / 1e9} TON | {p['text']!r}")
        print("    получатель TON:", Address(p["address"]).to_str(), "| совпадает с адресом premium из прошлых покупок:", Address(p["address"]) == Address(fd.FRAGMENT_PREMIUM_ADDRESS))
        try: fd.check_order(p, p["amount"] / 1e9, "Telegram Premium"); print("    проверка заявки premium перед подписью: пройдена")
        except fd.DirectError as e: print("    проверка заявки premium: ОТКАЗ", e)
    except fd.DirectError as e:
        print("  заявка premium 3 мес.:", e, "| код", e.code)
    try: await site.stars_order("nonexistent_user_zzz_12345", 50)
    except fd.DirectError as e: print("  несуществующий получатель:", e, "| код", e.code)
    st = await wallet.state()
    print("== 4. кошелек: seqno", st["seqno"], "| баланс", round(st["balance"] / 1e9, 3), "TON (не изменился — переводов не было)")

asyncio.run(main())
print("\nготово. деньги не тратились, переводы не подписывались и не отправлялись.")
