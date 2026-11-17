"""прямая покупка звезд и premium на fragment.com без посредника fragment-api.space.
запросы идут с нашей сессией fragment (куки + привязанный кошелек), перевод TON подписывается нашим seed здесь же — seed никуда не отправляется.
в bot.py включается настройкой FRAGMENT_DIRECT; пока выключено — модуль не используется."""
import asyncio, base64, hashlib, json, re, time
from dataclasses import dataclass

import aiohttp
from pytoniq_core import Address, Builder, Cell, begin_cell
from pytoniq_core.crypto.keys import mnemonic_is_valid, mnemonic_to_private_key
from pytoniq_core.crypto.signature import sign_message

TONCENTER = "https://toncenter.com/api/v2"
# адрес, на который fragment принимает оплату: тот же во всех прошлых выдачах. перевод на любой другой адрес не подписываем
FRAGMENT_TON_ADDRESS = "EQCFJEP4WZ_mpdo0_kMEmsTgvrMHG7K_tWY16pQhKHwoOoy2"
# у premium свой адрес приема: на него ушли все три настоящие покупки premium (08.10 ×2 и 13.10, комментарий «Telegram Premium for …»),
# и его же fragment присылает в заявке. 13.10 прямой путь отказался подписывать перевод на него и ушел на резерв — выдача шла 50 с вместо 3
FRAGMENT_PREMIUM_ADDRESS = "EQBAjaOyi2wGWlk-EDkSabqqnF-MrrwMadnwqrurKpkla9nE"
# оплата в USDT (сеть TON, 02.11.2026): fragment присылает перевод jetton — сообщение на НАШ jetton-кошелек USDT с 0,05 TON на газ
# (излишек возвращается на response_destination = наш кошелек), внутри transfer на адрес fragment (тот же, что у оплаты в TON) и комментарий
# «N Telegram Stars …» в forward_payload. цена в USDT — $0,015 за звезду, premium 3 мес. — 11,99 (проверено заявками без оплаты)
USDT_MASTER = "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"
JETTON_TRANSFER = 0x0F8A7EA5
USDT_MAX_GAS = 100_000_000   # больше 0,1 TON на газ перевода USDT не подписываем (fragment просит 0,05)
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36"

class DirectError(Exception):
    """ошибка прямой покупки. sent=True — перевод TON уже отправлен в сеть (исход неопределенный: повторять покупку вслепую нельзя)"""
    def __init__(self, msg: str, sent: bool = False, code: str = ""):
        super().__init__(msg)
        self.sent, self.code = sent, code

# ------------------------------------------------------------------ кошелек v5r1

V5_SIGNED_EXTERNAL = 0x7369676E   # «sign»: подписанный внешний запрос к кошельку v5
ACTION_SEND_MSG = 0x0EC3C86D

@dataclass
class OutMsg:
    dest: str          # адрес получателя
    amount: int        # нанотоны
    payload: Cell | None = None
    bounce: bool = True
    mode: int = 3      # платим комиссию отдельно, ошибки отправки игнорируем — как обычные кошельки

def internal_message(m: OutMsg) -> Cell:
    b = (begin_cell().store_uint(0x18 if m.bounce else 0x10, 6).store_address(Address(m.dest)).store_coins(m.amount)
         .store_uint(0, 1 + 4 + 4 + 64 + 32 + 1))   # без доп. валют, комиссий, времени и state_init
    if m.payload is None:
        return b.store_bit(0).end_cell()
    p = m.payload.begin_parse()
    if p.remaining_bits + b.used_bits + 1 <= 1023 and p.remaining_refs <= 4:   # тело помещается — кладем прямо в сообщение (так же, как в прошлых выдачах)
        return b.store_bit(0).store_slice(p).end_cell()
    return b.store_bit(1).store_ref(m.payload).end_cell()

def out_list(msgs: list[OutMsg]) -> Cell:
    """список действий кошелька: каждое следующее ссылается на предыдущие"""
    cur = begin_cell().end_cell()
    for m in msgs:
        cur = begin_cell().store_ref(cur).store_uint(ACTION_SEND_MSG, 32).store_uint(m.mode, 8).store_ref(internal_message(m)).end_cell()
    return cur

def v5_unsigned_body(wallet_id: int, valid_until: int, seqno: int, actions: Cell | None) -> Builder:
    b = begin_cell().store_uint(V5_SIGNED_EXTERNAL, 32).store_uint(wallet_id, 32).store_uint(valid_until, 32).store_uint(seqno, 32)
    b = b.store_bit(1).store_ref(actions) if actions is not None else b.store_bit(0)
    return b.store_bit(0)   # расширенных действий нет

def v5_signed_body(private_key: bytes, wallet_id: int, valid_until: int, seqno: int, msgs: list[OutMsg]) -> Cell:
    """тело внешнего сообщения v5r1: данные запроса, в конце — подпись хэша ячейки без подписи"""
    unsigned = v5_unsigned_body(wallet_id, valid_until, seqno, out_list(msgs))
    sig = sign_message(unsigned.end_cell().hash, private_key)
    return v5_unsigned_body(wallet_id, valid_until, seqno, out_list(msgs)).store_bytes(sig).end_cell()

def external_message(wallet: str, body: Cell) -> Cell:
    return begin_cell().store_uint(0b10, 2).store_uint(0, 2).store_address(Address(wallet)).store_coins(0).store_bit(0).store_bit(1).store_ref(body).end_cell()

_tc_gate = {"next": 0.0}

async def pace_toncenter(has_key: bool = False) -> None:
    """общая очередь запросов к toncenter для всего процесса (покупки и фоновые проверки бота): публичный узел отвечает 429
    чаще одного запроса в секунду. с ключом TONCENTER_API_KEY лимит выше — пауза не нужна"""
    if has_key:
        return
    now = time.time()
    at = max(now, _tc_gate["next"])
    _tc_gate["next"] = at + 1.1
    if at > now:
        await asyncio.sleep(at - now)

class Wallet:
    """кошелек v5r1: читает состояние через toncenter, подписывает перевод локально"""
    def __init__(self, mnemonic: str, address: str, api_key: str = ""):
        words = mnemonic.split()
        if not mnemonic_is_valid(words):
            raise DirectError("seed кошелька не проходит проверку", code="INVALID_SEED")
        self.public_key, self.private_key = mnemonic_to_private_key(words)
        self.address = address
        self.raw = Address(address).to_str(is_user_friendly=False)
        self.headers = {"X-API-Key": api_key} if api_key else {}

    async def _pace(self) -> None:
        await pace_toncenter(bool(self.headers))

    async def _get(self, method: str, **params):
        last = None
        for attempt in range(4):   # публичный toncenter режет до ~1 запроса в секунду
            await self._pace()
            try:
                async with aiohttp.ClientSession() as s:
                    async with s.get(f"{TONCENTER}/{method}", params=params, headers=self.headers, timeout=aiohttp.ClientTimeout(total=15)) as r:
                        j = await r.json(content_type=None)
                if j.get("ok"):
                    return j["result"]
                last = j.get("error") or j.get("result")
            except Exception as e:
                last = e
            await asyncio.sleep(1.2 * (attempt + 1))
        raise DirectError(f"toncenter {method}: {last}")

    async def state(self) -> dict:
        """seqno, wallet_id и баланс; заодно проверка, что это наш активный кошелек v5r1 с нашим ключом"""
        info = await self._get("getAddressInformation", address=self.address)
        if info.get("state") != "active":
            raise DirectError("кошелек не активен")
        s = Cell.one_from_boc(base64.b64decode(info["data"])).begin_parse()
        s.load_bit()
        seqno, wallet_id, pub = s.load_uint(32), s.load_uint(32), s.load_bytes(32)
        if pub != self.public_key:
            raise DirectError("seed не подходит к кошельку (ключи не совпали)", code="INVALID_SEED")
        return {"seqno": seqno, "wallet_id": wallet_id, "balance": int(info.get("balance", 0))}

    async def usdt_wallet(self) -> tuple[str | None, int]:
        """(адрес нашего jetton-кошелька USDT, баланс в мин. единицах: 1 USDT = 1 000 000). адреса нет — USDT на кошелек не приходили"""
        last = None
        for attempt in range(3):
            await self._pace()
            try:
                async with aiohttp.ClientSession() as s:
                    async with s.get(TONCENTER.replace("/v2", "/v3") + "/jetton/wallets", params={"owner_address": self.address, "jetton_address": USDT_MASTER, "limit": 1},
                                     headers=self.headers, timeout=aiohttp.ClientTimeout(total=15)) as r:
                        status, j = r.status, await r.json(content_type=None)
                if status == 200 and isinstance(j, dict) and "jetton_wallets" in j:
                    w = (j["jetton_wallets"] or [None])[0]
                    if not w:
                        return None, 0
                    return Address(w["address"]).to_str(), int(w.get("balance") or 0)
                last = f"{status} {str(j)[:80]}"
            except Exception as e:
                last = e
            await asyncio.sleep(1.2 * (attempt + 1))
        raise DirectError(f"toncenter jetton/wallets: {last}")

    def build(self, st: dict, msgs: list[OutMsg], ttl: int = 180) -> tuple[Cell, Cell]:
        body = v5_signed_body(self.private_key, st["wallet_id"], int(time.time()) + ttl, st["seqno"], msgs)
        return body, external_message(self.address, body)

    async def emulate(self, body: Cell) -> dict:
        """прогон сообщения в эмуляторе toncenter без отправки в сеть: комиссии или ошибка"""
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{TONCENTER}/estimateFee", json={"address": self.address, "body": base64.b64encode(body.to_boc()).decode(), "ignore_chksig": False},
                              headers=self.headers, timeout=aiohttp.ClientTimeout(total=20)) as r:
                return await r.json(content_type=None)

    async def send(self, ext: Cell) -> None:
        """отправляет подписанное сообщение в сеть через toncenter, а при отказе — через tonapi.
        одно и то же сообщение можно слать сколько угодно раз и через разные узлы: у него один seqno, исполнится оно максимум однажды.
        лимит запросов и сбои узла — повторяем; оба узла явно отказали по существу — DirectError (деньги не ушли);
        если хоть раз связь оборвалась без ответа — выходим молча: ушел перевод или нет, покажет проверка сети"""
        boc = base64.b64encode(ext.to_boc()).decode()
        unknown, last = False, ""
        for attempt in range(5):
            busy = False   # узел занят (лимит, 5xx) — имеет смысл повторить
            for name, url in (("toncenter", f"{TONCENTER}/sendBoc"), ("tonapi", "https://tonapi.io/v2/blockchain/message")):
                try:
                    if name == "toncenter":
                        await self._pace()
                    async with aiohttp.ClientSession() as s:
                        async with s.post(url, json={"boc": boc}, headers=self.headers if name == "toncenter" else {}, timeout=aiohttp.ClientTimeout(total=12)) as r:
                            status, text = r.status, await r.text()
                    if status == 200 and (name == "tonapi" or '"ok": true' in text or '"ok":true' in text):
                        return
                    last = f"{name}: {status} {text[:100]}"
                    busy = busy or status == 429 or status >= 500 or "ratelimit" in text.lower()
                except Exception as e:
                    unknown, last = True, f"{name}: {type(e).__name__}"
            if not busy and not unknown:
                break   # оба узла ответили отказом по существу — повторять бессмысленно
            await asyncio.sleep(1.0 + attempt * 0.7)
        if unknown:
            return
        raise DirectError(f"узлы сети не приняли перевод: {last}")

    async def wait_sent(self, comment: str, valid_until: int, body_hash: bytes | None = None) -> str:
        """ждем наш перевод в сети: исходящая транзакция кошелька с нашим комментарием (у перевода USDT — с тем же телом, body_hash). возвращает ее хэш.
        после valid_until подписанное сообщение уже не может исполниться — если перевода нет, он точно не ушел (sent=False)"""
        want = " ".join(comment.split())

        def match(m: dict) -> bool:
            if body_hash is not None:
                b = (m.get("msg_data") or {}).get("body")
                try:
                    return bool(b) and Cell.one_from_boc(b64any(b)).hash == body_hash
                except Exception:
                    return False
            return bool(want) and " ".join(str(m.get("message") or "").split()) == want
        last_err = None
        # с ключом toncenter опрашиваем часто: fragment выдает звезды, как только перевод попал в сеть, и сообщение бота не должно отставать.
        # без ключа (лимит ~1 запрос/с) — реже, иначе сами себе устроим 429
        first, step = (0.6, 0.5) if self.headers else (2.0, 2.0)
        n = 0
        while True:
            await asyncio.sleep(first if n == 0 else step if n < 30 else 2.0)
            n += 1
            try:
                for t in await self._get("getTransactions", address=self.address, limit=10):
                    for m in t.get("out_msgs") or []:
                        if match(m):
                            return base64.b64decode(t["transaction_id"]["hash"]).hex()
                last_err = None
            except DirectError as e:
                last_err = e
            if time.time() > valid_until + 20:
                if last_err is not None:   # сеть не читается — не знаем, ушел перевод или нет
                    raise DirectError(f"перевод отправлен, но проверить его в сети не удалось: {last_err}", sent=True, code="TIMEOUT")
                raise DirectError("перевод не попал в сеть за время действия подписи — деньги не списаны", sent=False, code="NOT_APPLIED")

# ------------------------------------------------------------------ fragment.com

def b64any(s: str) -> bytes:
    """base64 обычный или url-safe, с паддингом или без (тело перевода USDT fragment присылает в url-safe)"""
    s = (s or "").strip().replace("-", "+").replace("_", "/")
    return base64.b64decode(s + "=" * (-len(s) % 4))

def parse_jetton_transfer(cell: Cell) -> dict | None:
    """тело перевода jetton (op 0x0f8a7ea5): {amount (мин. единицы), dest, resp, fwd_ton, text} или None — это не перевод jetton"""
    try:
        s = cell.begin_parse()
        if s.remaining_bits < 32 or s.preload_uint(32) != JETTON_TRANSFER:
            return None
        s.load_uint(32); s.load_uint(64)
        amount = s.load_coins(); dest = s.load_address(); resp = s.load_address()
        s.load_maybe_ref(); fwd = s.load_coins()
        text = ""
        fp = s.load_ref().begin_parse() if s.load_bit() else s
        if fp.remaining_bits >= 32 and fp.preload_uint(32) == 0:
            fp.load_uint(32)
            text = fp.load_snake_string()
        return {"amount": int(amount), "dest": dest, "resp": resp, "fwd_ton": int(fwd), "text": text}
    except Exception:
        return None

def payload_text(payload_b64: str) -> str:
    """читаемый комментарий из payload перевода (ячейка с текстом; у перевода USDT — комментарий внутри transfer)"""
    raw = b64any(payload_b64)
    try:
        jt = parse_jetton_transfer(Cell.one_from_boc(raw))
        if jt is not None:
            return jt["text"]
        s = Cell.one_from_boc(raw).begin_parse()
        if s.remaining_bits >= 32 and s.preload_uint(32) == 0:
            s.load_uint(32)
            return s.load_snake_string()
    except Exception:
        pass
    return re.sub(rb"[^\x20-\x7e\n]", b" ", raw).decode()

def payload_cell(payload_b64: str) -> Cell:
    return Cell.one_from_boc(b64any(payload_b64))

def ton_proof(private_key: bytes, address: str, payload: str, domain: str = "fragment.com") -> dict:
    """доказательство владения кошельком по стандарту ton connect: подпись строки сайта ключом кошелька (это вход, не перевод)"""
    a, ts = Address(address), int(time.time())
    msg = (b"ton-proof-item-v2/" + a.wc.to_bytes(4, "big", signed=True) + a.hash_part + len(domain).to_bytes(4, "little") + domain.encode()
           + ts.to_bytes(8, "little") + payload.encode())
    sig = sign_message(hashlib.sha256(b"\xff\xff" + b"ton-connect" + hashlib.sha256(msg).digest()).digest(), private_key)
    return {"timestamp": ts, "domain": {"lengthBytes": len(domain), "value": domain}, "payload": payload, "signature": base64.b64encode(sig).decode()}

class FragmentSite:
    """запросы к fragment.com от имени нашей сессии. вход через telegram — из сохраненных кук; кошелек подключаем сами (wallet_login)"""
    def __init__(self, cookies_b64: str, local_storage_b64: str, private_key: bytes | None = None):
        self.private_key = private_key
        self.cookies = {c["name"]: c["value"] for c in json.loads(base64.b64decode(cookies_b64))}
        conn = json.loads(json.loads(base64.b64decode(local_storage_b64))["ton-connect-storage_bridge-connection"])
        pl = conn["connectEvent"]["payload"]
        a = next(i for i in pl["items"] if i.get("name") == "ton_addr")
        self.account = {"address": a["address"], "chain": a["network"], "walletStateInit": a["walletStateInit"], "publicKey": a.get("publicKey")}
        self.device = pl["device"]
        self._hash, self._hash_ts = "", 0.0

    def _headers(self, extra: dict | None = None) -> dict:
        return {"User-Agent": UA, "Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items()), **(extra or {})}

    def _keep_cookies(self, resp) -> None:
        for name, morsel in resp.cookies.items():   # сервер обновил сессию (например, после подключения кошелька) — запоминаем
            if morsel.value and morsel.value != "DELETED":
                self.cookies[name] = morsel.value
            else:
                self.cookies.pop(name, None)

    async def _page(self, page: str = "stars/buy") -> dict:
        """открывает страницу: ключ api и состояние кошелька в сессии {address, logged_in, ton_proof}"""
        # fragment иногда отдает страницу без ключа (сбой/заглушка; 31.10.2026 заказ #655 ушел из-за этого на медленный резерв) — до оплаты, повтор безопасен
        # 02.11.2026 заказ #780: fragment.com ~10 с отдавал 500 (их nginx) — 3 попытки за 3 с не пережили, резерв fragment-api тоже упал.
        # при 5xx/обрыве связи ждём дольше (до ~40 с): заявка ещё не создана, деньги не уходили
        delays = [1, 2, 3, 5, 8, 10, 12]
        for attempt in range(len(delays) + 1):
            status = 0
            try:
                async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as s:
                    async with s.get(f"https://fragment.com/{page}", headers=self._headers(), timeout=aiohttp.ClientTimeout(total=20)) as r:
                        status = r.status
                        self._keep_cookies(r)
                        text = await r.text()
            except (aiohttp.ClientError, asyncio.TimeoutError) as e:
                text = f"{type(e).__name__}: {e}"
            m = re.search(r"api\?hash=([0-9a-f]+)", text)
            if m:
                break
            down = status >= 500 or status == 0
            if attempt >= (len(delays) if down else 2):
                break
            await asyncio.sleep(delays[attempt])
        if not m:
            snip = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", text))[:100]
            raise DirectError(f"fragment: не нашел ключ api на странице (http {status}: {snip})", code="INVALID_COOKIES")
        self._hash, self._hash_ts = m.group(1), time.time()
        if "login-link" in text and "logout-link" not in text:
            raise DirectError("fragment: вход через telegram не действует — нужны новые куки", code="INVALID_COOKIES")
        w = re.search(r"Wallet\.init\((\{.*?\})\)", text)
        return json.loads(w.group(1)) if w else {}

    async def _api(self, page: str, **data) -> dict:
        if time.time() - self._hash_ts > 600:
            await self._page(page)
        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as s:
            async with s.post(f"https://fragment.com/api?hash={self._hash}", data=data, timeout=aiohttp.ClientTimeout(total=25),
                              headers=self._headers({"X-Requested-With": "XMLHttpRequest", "Referer": f"https://fragment.com/{page}", "Origin": "https://fragment.com"})) as r:
                self._keep_cookies(r)
                j = await r.json(content_type=None)
        if not isinstance(j, dict):
            raise DirectError(f"fragment: неожиданный ответ {str(j)[:120]}")
        return j

    async def wallet_login(self) -> bool:
        """подключает наш кошелек к сессии fragment, если он не подключен. True — подключали сейчас"""
        st = await self._page()
        if st.get("logged_in") and st.get("address") and Address(st["address"]) == Address(self.account["address"]):
            return False
        if not self.private_key or not st.get("ton_proof"):
            raise DirectError("fragment: кошелек не подключен к сессии, а подключить нечем", code="INVALID_COOKIES")
        proof = ton_proof(self.private_key, self.account["address"], st["ton_proof"])
        j = await self._api("stars/buy", method="checkTonProofAuth", account=json.dumps(self.account), device=json.dumps(self.device), proof=json.dumps(proof))
        if not j.get("verified"):
            raise DirectError(f"fragment не принял подключение кошелька: {j.get('error') or j}", code="INVALID_COOKIES")
        self._hash_ts = 0   # после входа у страницы новый ключ api
        return True

    async def _call(self, page: str, **data) -> dict:
        j = await self._api(page, **data)
        if j.get("need_ton") or "access denied" in str(j.get("error", "")).lower():   # кошелек не подключен к сессии — подключаем и повторяем один раз
            await self.wallet_login()
            j = await self._api(page, **data)
        if j.get("error"):
            err = str(j["error"])
            code = "USER_NOT_FOUND" if "username" in err.lower() or "not found" in err.lower() else "INVALID_COOKIES" if "access denied" in err.lower() else ""
            if "price was changed" in err.lower():
                code = "CHECKOUT_PRICE_CHANGED"
            raise DirectError(f"fragment: {err}", code=code)
        return j

    async def _find(self, page: str, method: str, username: str, **extra):
        """поиск получателя. fragment иногда отвечает «No Telegram users found» на живой ник
        (07–08.11.2026: тот же ник через минуту находился) — повторяем, прежде чем сдаться.
        это до создания заявки: деньги не уходят"""
        last = None
        for pause in (0, 1.5, 3):
            if pause:
                await asyncio.sleep(pause)
            try:
                j = await self._call(page, method=method, query=username.lstrip("@"), **extra)
            except DirectError as e:
                if e.code != "USER_NOT_FOUND":
                    raise
                last = e
                continue
            rec = (j.get("found") or {}).get("recipient")
            if rec:
                return rec
            last = DirectError("fragment: получатель не найден", code="USER_NOT_FOUND")
        raise last

    async def stars_order(self, username: str, quantity: int, pay: str = "ton") -> dict:
        """заявка на покупку звезд: {address, amount, payload, text, req_id} — перевод, который осталось подписать"""
        rec = await self._find("stars/buy", "searchStarsRecipient", username, quantity=str(quantity))
        if not rec:
            raise DirectError("fragment: получатель не найден", code="USER_NOT_FOUND")
        return await self._checkout("stars/buy", "initBuyStarsRequest", "getBuyStarsLink",
                                    recipient=rec, quantity=str(quantity), payment_method=pay)

    async def premium_order(self, username: str, months: int, pay: str = "ton") -> dict:
        rec = await self._find("premium/gift", "searchPremiumGiftRecipient", username, months=str(months))
        if not rec:
            raise DirectError("fragment: получатель не найден", code="USER_NOT_FOUND")
        return await self._checkout("premium/gift", "initGiftPremiumRequest", "getGiftPremiumLink",
                                    recipient=rec, months=str(months), payment_method=pay)

    async def _checkout(self, page: str, init_method: str, link_method: str, **params) -> dict:
        """после смены цены повторяем оформление для уже выбранного получателя"""
        mode = "new"
        dh = ""
        for delay in (1.2, 2.4, 4.8, None):
            try:
                j = await self._call(page, method=init_method, **params)
                req_id = j.get("req_id")
                if not req_id:
                    raise DirectError(f"fragment: заявка не создана ({str(j)[:120]})")
                j = await self._call(page, method=link_method, id=req_id, show_sender="0", transaction="1")
                return self._tx(j, req_id)
            except DirectError as exc:
                if exc.sent or exc.code != "CHECKOUT_PRICE_CHANGED" or delay is None:
                    raise
            await asyncio.sleep(delay)
            if page == "stars/buy":
                # Браузер обновляет состояние формы между нажатиями.
                state = await self._call(page, method="updateStarsBuyState", mode=mode, dh=dh)
                mode = state.get("mode") or mode
                dh = state.get("dh") or dh

    @staticmethod
    def _tx(j: dict, req_id: str) -> dict:
        if j.get("need_verify"):
            raise DirectError("fragment требует верификацию кошелька (kyc) для этой покупки", code="NEED_KYC")
        if j.get("evm"):
            raise DirectError("fragment предложил оплату в другой сети (не TON)", code="PAYMENT_METHOD")
        msgs = (j.get("transaction") or {}).get("messages") or []
        if len(msgs) != 1:
            raise DirectError(f"fragment: вместо одного перевода пришло {len(msgs)}")
        m = msgs[0]
        jt = None
        if m.get("payload"):
            try:
                jt = parse_jetton_transfer(payload_cell(m["payload"]))
            except Exception:
                jt = None
        return {"address": m["address"], "amount": int(m["amount"]), "payload": m.get("payload") or "", "text": payload_text(m.get("payload") or ""), "req_id": req_id, "jetton": jt,
                "valid_until": (j.get("transaction") or {}).get("validUntil"), "confirm_method": j.get("confirm_method"), "confirm_params": j.get("confirm_params") or {}}

    async def confirm(self, order: dict, ext_boc_b64: str) -> None:
        """как сайт после оплаты: сообщаем fragment отправленный перевод, чтобы он не ждал его появления в сети сам. ошибки не важны — оплата уже в сети"""
        if not order.get("confirm_method"):
            return
        try:
            await self._api("stars/buy", method=order["confirm_method"], account=json.dumps(self.account), device=json.dumps(self.device), boc=ext_boc_b64, **order["confirm_params"])
        except Exception:
            pass

# ------------------------------------------------------------------ покупка

@dataclass
class DirectResult:
    success: bool
    transaction_hash: str | None
    cost_ton: float
    commission_ton: float = 0.0
    error: str | None = None
    currency: str = "ton"      # чем заплатили fragment: ton | usdt
    cost_usdt: float = 0.0     # сколько USDT ушло (у оплаты в USDT)
    gas_ton: float = 0.0       # сколько TON приложено на газ перевода USDT (часть вернется излишком)

def check_order(order: dict, expected_ton: float, what: str, tolerance: float = 0.06, own: str | None = None, jetton_wallet: str | None = None) -> None:
    """не подписываем перевод, который не похож на нашу покупку: чужая сумма или чужой комментарий.
    у оплаты в USDT expected_ton — ожидаемая сумма в USDT, own — наш кошелек, jetton_wallet — наш jetton-кошелек USDT"""
    # адрес строго по виду покупки: звезды — на адрес звезд, premium — на адрес premium (не «любой из известных»)
    known = FRAGMENT_PREMIUM_ADDRESS if "premium" in what.lower() else FRAGMENT_TON_ADDRESS
    jt = order.get("jetton")
    if jt is not None:
        if not jetton_wallet or Address(order["address"]) != Address(jetton_wallet):
            raise DirectError(f"перевод USDT идет не через наш jetton-кошелек ({order['address'][:12]}…) — не подписан", code="ADDRESS_MISMATCH")
        if order["amount"] > USDT_MAX_GAS:
            raise DirectError(f"fragment просит {order['amount'] / 1e9:.3f} TON на газ перевода USDT — не подписан", code="PRICE_MISMATCH")
        if jt["dest"] is None or jt["dest"] != Address(known):
            raise DirectError("получатель USDT — не адрес fragment — перевод не подписан", code="ADDRESS_MISMATCH")
        if own and (jt["resp"] is None or jt["resp"] != Address(own)):
            raise DirectError("излишек газа уходит не на наш кошелек — перевод не подписан", code="ADDRESS_MISMATCH")
        usdt = jt["amount"] / 1e6
        if expected_ton <= 0 or abs(usdt - expected_ton) / expected_ton > tolerance:
            raise DirectError(f"fragment запросил {usdt:.4f} USDT при ожидаемых {expected_ton:.4f} — перевод не подписан", code="PRICE_MISMATCH")
        if what.lower() not in order["text"].lower():
            raise DirectError(f"в комментарии перевода нет «{what}»: {order['text'][:80]!r} — перевод не подписан", code="PAYLOAD_MISMATCH")
        return
    ton = order["amount"] / 1e9
    if Address(order["address"]) != Address(known):
        raise DirectError(f"fragment прислал незнакомый адрес оплаты {order['address'][:12]}… — перевод не подписан", code="ADDRESS_MISMATCH")
    if expected_ton <= 0 or abs(ton - expected_ton) / expected_ton > tolerance:
        raise DirectError(f"fragment запросил {ton:.4f} TON при ожидаемых {expected_ton:.4f} — перевод не подписан", code="PRICE_MISMATCH")
    if what.lower() not in order["text"].lower():
        raise DirectError(f"в комментарии перевода нет «{what}»: {order['text'][:80]!r} — перевод не подписан", code="PAYLOAD_MISMATCH")

_pay_lock = asyncio.Lock()   # у кошелька один счетчик seqno: переводы подписываем и отправляем строго по одному

async def pay_order(wallet: Wallet, order: dict, site: "FragmentSite | None" = None) -> DirectResult:
    """подписывает и отправляет перевод по заявке. DirectError.sent=False — деньги точно не ушли; sent=True — исход неизвестен"""
    if not order.get("payload") or not order.get("text"):
        raise DirectError("в заявке fragment нет комментария — перевод не подписан", code="PAYLOAD_MISMATCH")
    jt = order.get("jetton")
    async with _pay_lock:
        st = await wallet.state()
        if jt is not None:
            if st["balance"] < order["amount"] + 10_000_000:   # газ перевода USDT платится в TON
                raise DirectError("на кошельке не хватает TON на комиссию перевода USDT", code="INSUFFICIENT_BALANCE")
            _, usdt_units = await wallet.usdt_wallet()
            if usdt_units < jt["amount"]:
                raise DirectError(f"на кошельке не хватает USDT ({usdt_units / 1e6:.2f} из {jt['amount'] / 1e6:.2f})", code="INSUFFICIENT_BALANCE")
        elif st["balance"] < order["amount"] + 60_000_000:   # запас 0.06 TON на комиссию сети
            raise DirectError("на кошельке не хватает TON", code="INSUFFICIENT_BALANCE")
        valid_until = int(time.time()) + 60
        body = v5_signed_body(wallet.private_key, st["wallet_id"], valid_until, st["seqno"], [OutMsg(order["address"], order["amount"], payload_cell(order["payload"]))])
        ext = external_message(wallet.address, body)
        try:
            await wallet.send(ext)
        except DirectError:
            raise   # узел явно отказал: перевод не принят, деньги не ушли
        except Exception:
            pass    # обрыв связи при отправке: узел мог принять перевод — ответ даст проверка сети ниже
        try:
            if site is not None:
                await site.confirm(order, base64.b64encode(ext.to_boc()).decode())
            tx_hash = await wallet.wait_sent(order["text"], valid_until, payload_cell(order["payload"]).hash if jt is not None else None)
        except DirectError:
            raise
        except Exception as e:   # что бы ни сломалось после отправки — исход неизвестен, повторять покупку нельзя
            raise DirectError(f"перевод отправлен, дальше ошибка: {type(e).__name__}: {e}", sent=True, code="TIMEOUT")
    if jt is not None:
        # cost_ton (в пересчете на TON) считает бот — он знает курс fragment
        return DirectResult(True, tx_hash, 0.0, currency="usdt", cost_usdt=jt["amount"] / 1e6, gas_ton=order["amount"] / 1e9)
    return DirectResult(True, tx_hash, order["amount"] / 1e9)

async def buy(site: FragmentSite, wallet: Wallet, kind: str, username: str, qty: int, expected: float, pay: str = "ton") -> DirectResult:
    """покупка целиком: заявка на fragment → проверка заявки → оплата. kind: stars | premium; pay: ton | usdt (expected — в TON или USDT)"""
    jw = None
    if pay == "usdt":
        jw, units = await wallet.usdt_wallet()
        if not jw or units <= 0:
            raise DirectError("на кошельке нет USDT", code="INSUFFICIENT_BALANCE")
    method = "usdt_ton" if pay == "usdt" else "ton"
    order_fn = site.premium_order if kind == "premium" else site.stars_order
    order = await order_fn(username, qty, method)
    what = "Telegram Premium" if kind == "premium" else f"{qty} Telegram Stars"
    check_order(order, expected, what, own=wallet.address, jetton_wallet=jw)
    if (order.get("jetton") is not None) != (pay == "usdt"):
        raise DirectError(f"fragment прислал перевод не в той валюте (ждали {pay})", code="PAYMENT_METHOD")
    return await pay_order(wallet, order, site)
