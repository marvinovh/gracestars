"""автоматический обход фронта (playwright в контейнере grace_scraper): все экраны мини-аппа, мобильной и десктопной админки на живом api.
только чтение: все запросы на изменение, кроме расчета цены, блокируются. запуск: tests/run_front.sh
провал — ошибка js, неудачный запрос к api, неподставленное {{...}} или undefined/NaN в тексте экрана."""
import asyncio, json, re, sys, urllib.parse
from playwright.async_api import async_playwright

BASE = "https://grace.richvpn.fun/"
init, token = open("/data/qa/initdata.txt").read().split("\n")[:2]
TG_URL = BASE + "#tgWebAppData=" + urllib.parse.quote(init) + "&tgWebAppVersion=8.0&tgWebAppPlatform=ios"
SAFE_POST = ("/api/checkout",)
BAD_TEXT = re.compile(r"\{\{|\bundefined\b|\bNaN\b|\[object Object\]|\bnull\b")
RESULTS = []

class Watch:
    def __init__(self, page):
        self.js, self.api, self.blocked = [], [], []
        page.on("pageerror", lambda e: self.js.append(str(e)[:200]))
        page.on("console", lambda m: self.js.append("console: " + m.text[:200]) if m.type == "error" and "Failed to load resource" not in m.text else None)
        page.on("response", lambda r: self.api.append(f"{r.status} {r.url.split('/api', 1)[1][:80]}") if "/api/" in r.url and r.status >= 400 else None)
    def take(self):
        out = self.js + ["api " + a for a in self.api]
        self.js, self.api = [], []
        return out

async def guard(route):
    """ничего не меняем на живом боте: любые не-GET запросы, кроме расчета цены, не доходят до сервера"""
    req = route.request
    path = "/api" + req.url.split("/api", 1)[1].split("?")[0]
    if path == "/api/review/offer":   # этот GET заводит строку оценки — на живой базе не трогаем
        return await route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True}))
    if req.method == "GET" or path in SAFE_POST:
        return await route.continue_()
    await route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "done": True, "blocked_by_test": True}))

async def visit(page, w, name, params=None, wait=1600, need=None):
    await page.evaluate("([n, p]) => App.go(n, p || {})", [name, params or {}])
    await page.wait_for_timeout(wait)
    info = await page.evaluate("""() => { const s = [...document.querySelectorAll('#app .scr')].pop(); const t = s ? s.innerText : '';
        return { name: App.curName, text: t, len: t.length, over: document.documentElement.scrollWidth > innerWidth + 1,
                 imgs: s ? [...s.querySelectorAll('img')].filter(i => i.complete && i.naturalWidth === 0 && i.getAttribute('src') && !/avatar/.test(i.src)).map(i => i.getAttribute('src')).slice(0, 3) : [] } }""")
    errs = w.take()
    if info["name"] != name: errs.append(f"экран не открылся (сейчас {info['name']})")
    if info["len"] < 20: errs.append("экран пустой")
    m = BAD_TEXT.search(info["text"])
    if m: errs.append("мусор в тексте: «" + info["text"][max(0, m.start() - 40):m.end() + 40].replace("\n", " ") + "»")
    if info["over"]: errs.append("горизонтальная прокрутка страницы")
    if info["imgs"]: errs.append("не загрузились картинки: " + ", ".join(info["imgs"]))
    if need and need.lower() not in info["text"].lower(): errs.append(f"нет ожидаемого текста «{need}»")
    RESULTS.append((name, errs))
    print(("  ok   " if not errs else "  FAIL ") + name + "".join("\n       " + e for e in errs), flush=True)
    return info

async def api_get(page, path):
    return await page.evaluate("p => api(p)", path)

async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--no-sandbox"])
        # ---------- мини-апп (телефон)
        print("=== мини-апп: клиент")
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        page = await ctx.new_page(); w = Watch(page)
        await page.route("**/api/**", guard)
        await page.goto(TG_URL); await page.wait_for_timeout(3500)
        me = await api_get(page, "/me")
        assert me.get("is_admin"), "тестовый вход должен быть админом"
        await visit(page, w, "Main", need="купить")
        quote = await page.evaluate("() => api('/checkout', { body: { kind: 'stars', amount: 100, to: 'self' } })")
        await visit(page, w, "Checkout", {"quote": quote}, need="способ оплаты")
        await visit(page, w, "Done", {"r": {"kind": "stars", "amount": 100, "recipient": "@tester", "status": "done", "tx": "abc", "sec": 12, "price": quote["price"]}})
        for n in ("Profile", "Referrals", "Roulette", "Plus", "Support"):
            await visit(page, w, n)
        prem = await page.evaluate("() => api('/checkout', { body: { kind: 'premium', months: 3, to: '@durov' } }).catch(e => ({ err: String(e.message || e) }))")
        w.take()   # отказ по premium для чужого аккаунта (уже есть подписка и т.п.) — не ошибка
        if prem.get("price"):
            await visit(page, w, "Checkout", {"quote": prem}, need="premium")
        print("=== мини-апп: админка")
        orders = await api_get(page, "/admin/orders")
        clients = await api_get(page, "/admin/clients")
        oid = next((r["id"] for r in orders.get("rows", []) if isinstance(r["id"], int)), None)   # карточка заказа открывается только у обычных заказов (оплаты grace plus — «P…»)
        uid = clients["rows"][0]["id"] if clients.get("rows") else None
        for n in ("admin/Home", "admin/Orders", "admin/Clients", "admin/Funnel", "admin/Delivery", "admin/Marketing", "admin/Settings", "admin/Support", "admin/Competitors", "admin/Audit", "admin/Partners"):
            await visit(page, w, n, wait=2000)
        await visit(page, w, "admin/Clients", {"f": "plus"}, need="подписчиков сейчас")
        tks = await api_get(page, "/admin/tickets")
        if tks.get("rows"): await visit(page, w, "admin/Ticket", {"id": tks["rows"][0]["id"]})
        print("=== мини-апп: повторное открытие (из кэша)")
        for n in ("Main", "Profile", "Referrals", "Roulette", "Plus", "admin/Home", "admin/Orders", "admin/Clients", "admin/Funnel", "admin/Delivery", "admin/Marketing", "admin/Settings", "admin/Support", "admin/Competitors", "admin/Audit", "admin/Partners"):
            await visit(page, w, n, wait=700)
        if oid: await visit(page, w, "admin/Order", {"id": oid})
        if uid:
            await visit(page, w, "admin/User", {"id": uid}, need="риск")
            await page.locator(".scr button", has_text="риск").last.click(); await page.wait_for_timeout(700)
            sheet = await page.evaluate("() => { const s = document.querySelector('.g-sheet'); return s ? s.innerText : '' }")
            errs = w.take() + ([] if "журнал баланса" in sheet.lower() else ["шторка «риск» не открылась"]) + (["мусор в шторке"] if BAD_TEXT.search(sheet) else [])
            RESULTS.append(("admin/User → шторка «риск»", errs)); print(("  ok   " if not errs else "  FAIL ") + "admin/User → шторка «риск»" + "".join("\n       " + e for e in errs))
            await page.evaluate("() => { const o = document.querySelector('#overlay'); if (o) o.innerHTML = ''; }")
            await page.locator(".scr button", has_text="аналитика").last.click(); await page.wait_for_timeout(700)
            sheet = await page.evaluate("() => { const s = document.querySelector('.g-sheet'); return s ? s.innerText : '' }")
            errs = w.take() + ([] if "привычки" in sheet.lower() and "воронка" in sheet.lower() else ["шторка «аналитика» не открылась"]) + (["мусор в шторке"] if BAD_TEXT.search(sheet) else [])
            RESULTS.append(("admin/User → шторка «аналитика»", errs)); print(("  ok   " if not errs else "  FAIL ") + "admin/User → шторка «аналитика»" + "".join("\n       " + e for e in errs))
        await ctx.close()
        # ---------- десктоп-админка (браузер)
        print("=== десктоп-админка")
        ctx = await b.new_context(viewport={"width": 1440, "height": 900})
        page = await ctx.new_page(); w = Watch(page)
        await page.route("**/api/**", guard)
        await page.goto(BASE); await page.evaluate("t => localStorage.setItem('grace_session', t)", token); await page.goto(BASE); await page.wait_for_timeout(3500)
        DESK = ("desk/Dashboard", "desk/Orders", "desk/Clients", "desk/Marketing", "desk/Settings", "desk/Competitors", "desk/Support", "desk/Audit", "desk/Partners")
        for n in DESK:
            await visit(page, w, n, wait=2200)
        await visit(page, w, "desk/Clients", {"f": "plus"}, wait=2200, need="подписчиков сейчас")
        print("=== десктоп: у каждой страницы свой адрес")
        PATHS = {"desk/Dashboard": "/dashboard", "desk/Orders": "/payments", "desk/Clients": "/clients", "desk/Marketing": "/marketing", "desk/Settings": "/settings", "desk/Competitors": "/competitors", "desk/Support": "/support", "desk/Audit": "/audit", "desk/Partners": "/partners"}
        errs = []
        for n, pth in PATHS.items():
            await page.evaluate("n => App.go(n, {})", n); await page.wait_for_timeout(500)
            got = await page.evaluate("() => location.pathname")
            if got != pth: errs.append(f"{n}: адрес {got}, ждали {pth}")
        # кнопка «назад»: возвращает на предыдущую страницу по адресу
        await page.go_back(); await page.wait_for_timeout(1500)
        got = await page.evaluate("() => [location.pathname, App.curName]")
        if got != ["/audit", "desk/Audit"]: errs.append(f"«назад»: {got}")
        # grace plus теперь фильтр в клиентах: старый адрес /plus открывает клиентов с этим фильтром
        await page.goto(BASE + "plus"); await page.wait_for_timeout(3000)
        got = await page.evaluate("() => [App.curName, App.cur && App.cur.state.f, location.pathname]")
        if got != ["desk/Clients", "plus", "/clients"]: errs.append(f"старый адрес /plus: {got}")
        # прямой заход по адресу и обновление страницы
        await page.goto(BASE + "payments"); await page.wait_for_timeout(3000)
        got = await page.evaluate("() => [location.pathname, App.curName]")
        if got != ["/payments", "desk/Orders"]: errs.append(f"заход по /payments: {got}")
        await page.reload(); await page.wait_for_timeout(3000)
        got = await page.evaluate("() => [location.pathname, App.curName]")
        if got != ["/payments", "desk/Orders"]: errs.append(f"обновление /payments: {got}")
        await page.goto(BASE + "orders"); await page.wait_for_timeout(3000)   # старый адрес открывает ту же страницу
        got = await page.evaluate("() => App.curName")
        if got != "desk/Orders": errs.append(f"старый адрес /orders: {got}")
        errs += w.take()
        RESULTS.append(("десктоп: адреса страниц", errs)); print(("  ok   " if not errs else "  FAIL ") + "десктоп: адреса страниц" + "".join("\n       " + e for e in errs))
        print("=== десктоп: повторное открытие (из кэша)")
        for n in DESK:
            await visit(page, w, n, wait=700)
        await page.evaluate("() => App.go('desk/Dashboard', {})"); await page.wait_for_timeout(1500)
        for label in ("вчера", "7 дней", "этот месяц", "всё время", "сегодня"):
            await page.locator(".scr button", has_text=label).first.click(); await page.wait_for_timeout(900)
            errs = w.take()
            RESULTS.append((f"desk/Dashboard период «{label}»", errs)); print(("  ok   " if not errs else "  FAIL ") + f"desk/Dashboard период «{label}»" + "".join("\n       " + e for e in errs))
        await page.evaluate("() => App.go('desk/Clients', {})"); await page.wait_for_timeout(2000)
        if await page.locator(".scr tbody tr").count():
            await page.locator(".scr tbody tr").first.click(); await page.wait_for_timeout(1500)
            t = await page.evaluate("() => [...document.querySelectorAll('#app .scr')].pop().innerText")
            errs = w.take() + ([] if "риск" in t.lower() else ["в карточке клиента нет кнопки «риск»"]) + (["мусор в карточке"] if BAD_TEXT.search(t) else [])
            RESULTS.append(("desk/Clients → карточка клиента", errs)); print(("  ok   " if not errs else "  FAIL ") + "desk/Clients → карточка клиента" + "".join("\n       " + e for e in errs))
            await page.locator(".scr button", has_text="аналитика").last.click(); await page.wait_for_timeout(700)
            sheet = await page.evaluate("() => { const s = document.querySelector('.g-sheet'); return s ? s.innerText : '' }")
            errs = w.take() + ([] if "привычки" in sheet.lower() and "воронка" in sheet.lower() else ["шторка «аналитика» не открылась"]) + (["мусор в шторке"] if BAD_TEXT.search(sheet) else [])
            RESULTS.append(("desk/Clients → шторка «аналитика»", errs)); print(("  ok   " if not errs else "  FAIL ") + "desk/Clients → шторка «аналитика»" + "".join("\n       " + e for e in errs))
        await ctx.close()
        # ---------- без входа: страница входа, а не данные
        print("=== без авторизации")
        ctx = await b.new_context(viewport={"width": 1440, "height": 900}); page = await ctx.new_page()
        codes = {}
        page.on("response", lambda r: codes.__setitem__(r.url.split("/api", 1)[1].split("?")[0], r.status) if "/api/admin" in r.url else None)
        await page.goto(BASE); await page.wait_for_timeout(2500)
        t = await page.evaluate("() => document.body.innerText")
        st = await page.evaluate("async () => (await fetch('/api/admin/summary?p=t')).status")
        errs = ([] if "войти через telegram" in t.lower() else ["нет страницы входа"]) + ([] if st in (401, 403) else [f"/api/admin/summary без входа отдает {st}"])
        RESULTS.append(("гость видит только вход, api админки закрыт", errs)); print(("  ok   " if not errs else "  FAIL ") + "гость видит только вход, api админки закрыт" + "".join("\n       " + e for e in errs))
        await b.close()

asyncio.run(main())
bad = [r for r in RESULTS if r[1]]
print(f"\n=== ИТОГО фронт: проверок {len(RESULTS)}, провалов {len(bad)}")
sys.exit(1 if bad else 0)
