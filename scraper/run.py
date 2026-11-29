# фоновый парсер цен конкурентов через telegram web (сессия в /data/profile).
# раз в INTERVAL минут обходит ботов и пишет цену за 1 звезду в /out/prices.json (бот читает файл только на чтение).
import asyncio, json, os, random, re, time, traceback
from urllib.parse import parse_qs, urlsplit
from playwright.async_api import async_playwright

INTERVAL = int(os.environ.get("SCRAPE_INTERVAL_MIN", "180")) * 60
AMOUNT = 500
OUT = "/out/prices.json"

def num(s: str) -> float:
    return float(re.sub(r"[^\d.,]", "", s).replace(",", "."))

def last_num(pattern, t):
    found = re.findall(pattern, t)
    if not found:
        raise ValueError("сумма не найдена на странице: " + re.sub(r"\s+", " ", t)[:120])
    return num(found[-1]) / AMOUNT

# все цены берутся с последнего экрана перед оплатой (страница платёжки / кнопка «оплатить»), платёж не создаётся
def parse_colt(t):   # страницы Colt/Stars901: разные подписи суммы у платежных провайдеров
    for pat in (r"Общая сумма\s*([\d\s.,]+)\s*₽", r"Сумма к оплате\s*([\d\s.,]+)\s*₽", r"Сумма:\s*([\d\s.,]+)\s*RUB", r"\bStars\s+([\d\s.,]+)\s*₽"):
        if re.search(pat, t, re.I):
            return last_num(re.compile(pat, re.I), t)
    raise ValueError("сумма не найдена на странице: " + re.sub(r"\s+", " ", t)[:120])
def parse_fish(t):   # с 25.10.2026 «Proceed to payment» ничего не создаёт (кнопки «Pay N RUB» нет) — цена из карточки заказа после выбора количества:
    # С 18.11 бот ведёт на split.tg. Цена СБП — из публичного расчёта формы сайта.
    if t.lstrip().startswith("{"):
        quote = json.loads(t)
        message = quote.get("message") or {}
        if quote.get("ok") is not True or message.get("currency") != "RUB":
            raise ValueError("Split не вернул расчёт в RUB")
        return num(str(message["amount"])) / AMOUNT
    # «Payment method: RUB (SBP) #2 · Quantity: 500 (~749.77₽)»; последняя карточка в чате — самая свежая. запасной вариант — старая кнопка «Pay 749.45 RUB»
    pat = rf"Quantity:\s*{AMOUNT}\D{{0,6}}\(~\s*([\d\s.,]+?)\s*₽\)"
    if re.search(pat, t):
        return last_num(pat, t)
    return last_num(r"Pay\s+([\d\s.,]+)\s*RUB", t)
def parse_npm(t):    # цена доступна в карточке заказа до выбора СБП; запасной вариант — страница оплаты
    for pat in (r"Сумма:\s*([\d\s.,]+)\s*₽", r"К оплате\s*:?\s*([\d\s.,]+)\s*₽"):
        if re.search(pat, t, re.I):
            return last_num(pat, t)
    raise ValueError("сумма не найдена: " + re.sub(r"\s+", " ", t)[-160:])
def parse_lame(t):   # с 15.10 СБП у них нет — цена с кнопки «Криптовалюта — 719.25 ₽» на экране выбора оплаты (заказ не создается). раньше: с 09.10 ссылка «Оплатить» после «Создать заказ!» не приходит — цена с карточки «Проверь заказ перед оплатой»: «Стоимость — 732.95 ₽» (= сумма на странице оплаты)
    for pat in (r"Криптовалюта\s*[—–-]\s*([\d\s.,]+)\s*₽", r"Стоимость\s*[—–-]\s*([\d\s.,]+)\s*₽", r"Сумма (?:к оплате|платежа)\s*([\d\s.,]+)\s*₽"):
        if re.search(pat, t):
            return last_num(pat, t)
    raise ValueError("сумма не найдена: " + re.sub(r"\s+", " ", t)[-160:])
def parse_starsov(t):   # с 15.10 «SPB #2» нет, «SPB #1» → pally.info «К оплате: 812,00 ₽»; раньше «SPB #2» → card.valtor.me: «Сумма платежа: 812,00 RUB»; при ошибке страницы — «Заказ # 12239667 812,00 RUB»; старый pally — «К оплате: 812 ₽»
    header = rf"([\d., \u00a0\u202f]+)\s*₽\s*ОПЛАТА ЗАКАЗА\s+{AMOUNT}\s+Telegram Stars\b"
    for pat in (header, r"Сумма платежа\s*[:：]?\s*([\d\s.,]+)\s*(?:RUB|₽)", r"Сумма к оплате\s*[:：]?\s*([\d\s.,]+)\s*(?:RUB|₽)", r"К оплате\s*[:：]?\s*([\d\s.,]+)\s*₽", r"Заказ\s*#\s*\d+\s+(\d[\d\s]*[.,]\d{2})\s*RUB"):
        if re.search(pat, t):
            return last_num(pat, t)
    raise ValueError("сумма не найдена на странице: " + re.sub(r"\s+", " ", t)[:120])

COLT_STEPS = [
    "say:/start", "subcheck", "Купить Stars", "Купить себе",
    rf"re:^\s*(?:⭐️?\s*)?{AMOUNT}\s*(?:зв[её]зд\b|·\s*[\d., \u00a0\u202f]+\s*₽\s*$)",
    r"re:СБП\s+[12]\s*$", "url:Оплатить",
]

BOTS = {
    "@coltmarketbot": ("coltmarketbot", COLT_STEPS, parse_colt),
    "@stars901_bot": ("stars901_bot", COLT_STEPS, parse_colt),
    "@starsovbot": ("starsovbot", ["say:/start", f"say:{AMOUNT}", r"re:^\s*S(?:BP|PB)\s+\(Rubles\)(?:\s+#1)?\s*$", "url:Pay"], parse_starsov),
    "@npmpy_bot": ("npmpy_bot", ["say:/start", "Звезды", f"☆ {AMOUNT}", "Выбрать получателя", "Себе", "Продолжить"], parse_npm),
    "@lamestarsbot": ("lamestarsbot", ["say:/start", "Купить звёзды", f"{AMOUNT} звёзд", "Себе"], parse_lame),
    "@FishStarsBot": ("FishStarsBot", ["say:/start", "split:Buy Stars"], parse_fish),
}

def load():
    try:
        return json.load(open(OUT))
    except Exception:
        return {}

def save(data):
    tmp = OUT + ".tmp"
    json.dump(data, open(tmp, "w"), ensure_ascii=False)
    os.replace(tmp, OUT)

PAUSE = {"lamestarsbot": (9, 12), "starsovbot": (8, 10)}
PAUSED = {"@lamestarsbot"}   # боты, которых не обходим (то же в COMP_PAUSED в bot.py). lame на паузе с 27.10.2026 (владелец)

async def dismiss_popups(page):
    """закрывает модальные окна telegram («бот обрабатывает предыдущее действие…»), иначе они перекрывают кнопки"""
    for _ in range(3):
        try:
            ok = page.locator(".popup-button, .popup-buttons button").filter(has_text=re.compile(r"^\s*(ok|ок)\s*$", re.I))
            if await ok.count() and await ok.first.is_visible():
                await ok.first.click(timeout=2000)
                await asyncio.sleep(1)
                continue
        except Exception:
            pass
        break

async def split_quote(page, href):
    url = urlsplit(href or "")
    params = parse_qs(url.query)
    if (url.scheme != "https" or url.hostname != "split.tg"
            or params.get("item") != ["stars"] or params.get("method") != ["platega_sbp"]):
        raise ValueError("кнопка Split больше не ведёт на покупку звёзд через СБП")
    response = await page.context.request.post(
        "https://api.split.tg/buy/estimate",
        data={"quantity": AMOUNT, "method": "platega_sbp", "product": "stars"},
        timeout=30000,
    )
    body = await response.text()
    if not response.ok:
        detail = re.sub(r"\s+", " ", body)[:180]
        raise ValueError(f"расчёт Split: HTTP {response.status}: {detail}")
    return body

async def latest_state(page):
    try:
        message = re.sub(r"\s+", " ", await page.locator(".bubbles-inner").last.inner_text(timeout=3000))[-240:]
    except Exception:
        message = "последнее сообщение недоступно"
    try:
        buttons = [re.sub(r"\s+", " ", b).strip() for b in await page.locator(".reply-markup-button").all_inner_texts()]
        buttons = " || ".join(b for b in buttons[-8:] if b)[:240]
    except Exception:
        buttons = "кнопки недоступны"
    return message, buttons

async def run_bot(page, user, steps):
    await page.goto("https://web.telegram.org/k/")
    await asyncio.sleep(5)
    await page.locator("input.input-search-input").first.click()
    await page.keyboard.type("@" + user)
    await asyncio.sleep(3)
    await page.locator(".search-group a.chatlist-chat, .search-group-contacts a, .search-super-content-chats a").first.click()
    await asyncio.sleep(4)
    last_say = None
    since_say = 0      # сколько кнопок нажато после последнего сообщения
    prev_btn = None    # кнопка предыдущего шага: если бот «проглотил» ее нажатие, жмем еще раз
    for s in steps:
        if s.startswith("say:"):
            last_say, since_say, prev_btn = s, 0, None
            await page.locator("div.input-message-input").first.click(force=True)
            await page.keyboard.type(s[4:]); await page.keyboard.press("Enter")
        elif s == "subcheck":
            tail, _ = await latest_state(page)
            if re.search(r"подписаться на канал", tail, re.I):
                btn = page.locator(".reply-markup-button").filter(has_text=re.compile(r"^\s*Подписался\s*$", re.I)).last
                if not await btn.count():
                    raise RuntimeError("бот требует подписку на канал, но кнопка подтверждения не найдена")
                await btn.click(timeout=8000)
                await asyncio.sleep(4)
                tail, _ = await latest_state(page)
                if re.search(r"подписаться на канал", tail, re.I):
                    raise RuntimeError("рабочий Telegram-аккаунт не подписан на обязательный канал бота")
        elif s.startswith(("url:", "split:")):
            kind, label = s.split(":", 1)
            link = page.locator("a.reply-markup-button").filter(has_text=label).last
            try:
                await link.wait_for(state="visible", timeout=10000)
                href = await link.get_attribute("href", timeout=3000)
            except Exception as exc:
                tail, buttons = await latest_state(page)
                raise RuntimeError(f"ссылка/кнопка {label!r} не найдена; ответ: {tail}; кнопки: {buttons}") from exc
            if not href:
                tail, buttons = await latest_state(page)
                raise RuntimeError(f"у кнопки {label!r} нет ссылки; ответ: {tail}; кнопки: {buttons}")
            if kind == "split":
                return await split_quote(page, href)
            ext = await page.context.new_page()
            try:
                await ext.goto(href, timeout=30000)
                await asyncio.sleep(6)
                return await ext.inner_text("body")
            finally:
                await ext.close()
        else:
            btn = page.locator(".reply-markup-button").filter(has_text=(re.compile(s[3:]) if s.startswith("re:") else s)).last
            for attempt in range(4):
                await dismiss_popups(page)
                try:
                    await btn.click(timeout=8000)
                    break
                except Exception as exc:
                    if attempt == 3:
                        raise RuntimeError(f"не удалось нажать кнопку {s!r}: {type(exc).__name__}") from exc
                    await dismiss_popups(page)
                    if since_say == 0 and last_say == "say:/start":   # бот иногда не отвечает на первый /start (npm 06.10) — шлем ещё раз
                        await page.locator("div.input-message-input").first.click(force=True)
                        await page.keyboard.type("/start"); await page.keyboard.press("Enter")
                        await asyncio.sleep(5)
                    else:
                        # кнопки следующего шага нет: бот ответил «обрабатывает предыдущее действие, подожди…» и проигнорировал прошлое нажатие (lame).
                        # /start тут слать нельзя — он сбрасывает меню на начало. ждем и жмем предыдущую кнопку еще раз
                        await asyncio.sleep(8)
                        if prev_btn is not None and not await btn.count():
                            try: await prev_btn.click(timeout=5000)
                            except Exception: pass
                            await asyncio.sleep(6)
            since_say += 1
            prev_btn = btn
        await asyncio.sleep(random.uniform(*PAUSE.get(user, (3.5, 5))))
        await dismiss_popups(page)
    btns = await page.locator(".reply-markup-button").all_inner_texts()
    return await page.locator(".bubbles-inner").last.inner_text() + "\nBTN: " + " || ".join(b.strip() for b in btns[-12:])

async def cycle(ctx):
    page = ctx.pages[0] if ctx.pages else await ctx.new_page()
    for handle, (user, steps, parse) in BOTS.items():
        if handle in PAUSED:
            continue
        data = load()
        rec = data.get(handle, {})
        try:
            for attempt in (1, 2):   # разовые сбои веба (таймаут клика) лечатся повтором
                try:
                    text = await run_bot(page, user, steps)
                    price = parse(text)
                    break
                except Exception:
                    if attempt == 2: raise
                    await asyncio.sleep(10)
            if not 0.5 <= price <= 10:
                raise ValueError(f"цена вне диапазона: {price}")
            rec.update(price=round(price, 3), ts=int(time.time()), err=None, err_ts=None)
            print(time.strftime("%H:%M"), handle, rec["price"], flush=True)
        except Exception as e:
            try: await page.screenshot(path=f"/data/err_{user}.png")
            except Exception: pass
            rec.update(err=f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:150]}", err_ts=int(time.time()))
            print(time.strftime("%H:%M"), handle, "ERR", repr(e)[:200], flush=True)
        data[handle] = rec
        save(data)
        await asyncio.sleep(random.uniform(20, 40))

async def main():
    async with async_playwright() as p:
        while True:
            ctx = await p.chromium.launch_persistent_context("/data/profile", headless=True,
                viewport={"width": 1100, "height": 900}, locale="ru-RU", args=["--no-sandbox"])
            try:
                await cycle(ctx)
            except Exception:
                traceback.print_exc()
            finally:
                await ctx.close()
            await asyncio.sleep(INTERVAL + random.randint(0, 600))

if __name__ == "__main__":
    asyncio.run(main())
