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

    async def _get(self, method: str, **params):
        last = None
        for attempt in range(4):   # публичный toncenter режет до ~1 запроса в секунду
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
        async with aiohttp.ClientSession() as s:
            async with s.post(f"{TONCENTER}/sendBoc", json={"boc": base64.b64encode(ext.to_boc()).decode()}, headers=self.headers, timeout=aiohttp.ClientTimeout(total=20)) as r:
                j = await r.json(content_type=None)
        if not j.get("ok"):
            raise DirectError(f"toncenter не принял перевод: {j.get('error') or j}")

    async def wait_sent(self, seqno: int, timeout: float = 90) -> str | None:
        """ждем, пока сеть выполнит наш запрос (seqno вырос), и возвращаем хэш исходящей транзакции"""
        deadline = time.time() + timeout
        while time.time() < deadline:
            await asyncio.sleep(2.5)
            try:
                if (await self.state())["seqno"] > seqno:
                    txs = await self._get("getTransactions", address=self.address, limit=5)
                    for t in txs:
                        if t.get("out_msgs"):
                            return base64.b64decode(t["transaction_id"]["hash"]).hex()
                    return None
            except DirectError:
                continue
        raise DirectError("перевод отправлен, но сеть не подтвердила его за отведенное время", sent=True, code="TIMEOUT")

# ------------------------------------------------------------------ fragment.com

def payload_text(payload_b64: str) -> str:
    """читаемый комментарий из payload перевода (ячейка с текстом)"""
    raw = base64.b64decode(payload_b64 + "=" * (-len(payload_b64) % 4))
    try:
        s = Cell.one_from_boc(raw).begin_parse()
        if s.remaining_bits >= 32 and s.preload_uint(32) == 0:
            s.load_uint(32)
            return s.load_snake_string()
    except Exception:
        pass
    return re.sub(rb"[^\x20-\x7e\n]", b" ", raw).decode()

def payload_cell(payload_b64: str) -> Cell:
    return Cell.one_from_boc(base64.b64decode(payload_b64 + "=" * (-len(payload_b64) % 4)))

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
        async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as s:
            async with s.get(f"https://fragment.com/{page}", headers=self._headers(), timeout=aiohttp.ClientTimeout(total=20)) as r:
                self._keep_cookies(r)
                text = await r.text()
        m = re.search(r"api\?hash=([0-9a-f]+)", text)
        if not m:
            raise DirectError("fragment: не нашел ключ api на странице", code="INVALID_COOKIES")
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
        if "access denied" in str(j.get("error", "")).lower():   # кошелек отвалился от сессии — подключаем и повторяем один раз
            await self.wallet_login()
            j = await self._api(page, **data)
        if j.get("error"):
            err = str(j["error"])
            code = "USER_NOT_FOUND" if "username" in err.lower() or "not found" in err.lower() else "INVALID_COOKIES" if "access denied" in err.lower() else ""
            raise DirectError(f"fragment: {err}", code=code)
        return j

    async def stars_order(self, username: str, quantity: int) -> dict:
        """заявка на покупку звезд: {address, amount, payload, text, req_id} — перевод, который осталось подписать"""
        j = await self._call("stars/buy", method="searchStarsRecipient", query=username.lstrip("@"), quantity=str(quantity))
        rec = (j.get("found") or {}).get("recipient")
        if not rec:
            raise DirectError("fragment: получатель не найден", code="USER_NOT_FOUND")
        j = await self._call("stars/buy", method="initBuyStarsRequest", recipient=rec, quantity=str(quantity))
        req_id = j.get("req_id")
        if not req_id:
            raise DirectError(f"fragment: заявка не создана ({str(j)[:120]})")
        j = await self._call("stars/buy", method="getBuyStarsLink", account=json.dumps(self.account), device=json.dumps(self.device), transaction="1", id=req_id, show_sender="0")
        return self._tx(j, req_id)

    async def premium_order(self, username: str, months: int) -> dict:
        j = await self._call("premium/gift", method="searchPremiumGiftRecipient", query=username.lstrip("@"), months=str(months))
        rec = (j.get("found") or {}).get("recipient")
        if not rec:
            raise DirectError("fragment: получатель не найден", code="USER_NOT_FOUND")
        j = await self._call("premium/gift", method="initGiftPremiumRequest", recipient=rec, months=str(months))
        req_id = j.get("req_id")
        if not req_id:
            raise DirectError(f"fragment: заявка не создана ({str(j)[:120]})")
        j = await self._call("premium/gift", method="getGiftPremiumLink", account=json.dumps(self.account), device=json.dumps(self.device), transaction="1", id=req_id, show_sender="0")
        return self._tx(j, req_id)

    @staticmethod
    def _tx(j: dict, req_id: str) -> dict:
        msgs = (j.get("transaction") or {}).get("messages") or []
        if len(msgs) != 1:
            raise DirectError(f"fragment: вместо одного перевода пришло {len(msgs)}")
        m = msgs[0]
        return {"address": m["address"], "amount": int(m["amount"]), "payload": m.get("payload") or "", "text": payload_text(m.get("payload") or ""), "req_id": req_id,
                "valid_until": (j.get("transaction") or {}).get("validUntil")}

# ------------------------------------------------------------------ покупка

@dataclass
class DirectResult:
    success: bool
    transaction_hash: str | None
    cost_ton: float
    commission_ton: float = 0.0
    error: str | None = None

def check_order(order: dict, expected_ton: float, what: str, tolerance: float = 0.06) -> None:
    """не подписываем перевод, который не похож на нашу покупку: чужая сумма или чужой комментарий"""
    ton = order["amount"] / 1e9
    if expected_ton <= 0 or abs(ton - expected_ton) / expected_ton > tolerance:
        raise DirectError(f"fragment запросил {ton:.4f} TON при ожидаемых {expected_ton:.4f} — перевод не подписан", code="PRICE_MISMATCH")
    if what.lower() not in order["text"].lower():
        raise DirectError(f"в комментарии перевода нет «{what}»: {order['text'][:80]!r} — перевод не подписан", code="PAYLOAD_MISMATCH")

async def pay_order(wallet: Wallet, order: dict) -> DirectResult:
    st = await wallet.state()
    if st["balance"] < order["amount"] + 60_000_000:   # запас 0.06 TON на комиссию сети
        raise DirectError("на кошельке не хватает TON", code="INSUFFICIENT_BALANCE")
    body, ext = wallet.build(st, [OutMsg(order["address"], order["amount"], payload_cell(order["payload"]) if order["payload"] else None)])
    await wallet.send(ext)
    tx_hash = await wallet.wait_sent(st["seqno"])   # с этого места перевод уже в сети: ошибки ниже = «исход неопределенный»
    return DirectResult(True, tx_hash, order["amount"] / 1e9)
