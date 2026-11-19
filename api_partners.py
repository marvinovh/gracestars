"""API для партнёров (25.10.2026): у партнёра свой бот и своя платёжка, мы только выдаём звёзды и premium через свой fragment.

как устроено:
- партнёра заводит владелец grace в админке (владелец аккаунта, @бот, процент сверху себестоимости, по умолчанию 5%);
- баланс партнёра — депозит в TON (храним в нанотонах, целыми числами). пополнение — счёт CryptoBot в TON, от API_MIN_DEPOSIT;
  депозит невозвратный (решение владельца), деньги идут только на выдачи;
- заказ списывает с депозита себестоимость (цена fragment в TON + комиссия сети) × (1 + процент). курс рубля ни на что не влияет;
- выдача — та же, что у клиентов grace (issue_stars_via_fragment / issue_premium_via_fragment), очередь своя: заказ партнёра
  стартует, только когда не идёт выдача клиенту grace (наши клиенты первые), и у партнёра лимит заказов в минуту;
- отказ fragment — деньги сразу возвращаются на депозит; «не дождались ответа» — заказ ждёт проверки кошелька (как проблемные заказы grace);
- о результате шлём уведомление на сервер партнёра (webhook, подпись HMAC-SHA256), с повторами;
- себестоимость выдачи пишется в star_costs с free = 1 (прогноз запаса кошелька её видит, прибыль grace — нет), а прибыль с API
  (списано − реально ушло) добавляется в прибыль отдельно — api_profit_rub();
- кабинет партнёра — на сайте (/panel-api), в мини-аппе grace — карточка «пополнить» в профиле; документация — /docs-api.
"""
import asyncio
import hashlib
import hmac
import ipaddress
import json
import logging
import math
import re
import secrets
import socket
import sqlite3
import time
from urllib.parse import urlparse

import aiohttp

B = None   # модуль бота, задаётся в setup()

NANO = 10 ** 9
API_MIN_DEPOSIT = 1.0          # TON
API_MAX_DEPOSIT = 5000.0       # TON за один счёт
API_MAX_DEPOSIT_USDT = 20000.0 # USDT за один счёт; минимум — эквивалент API_MIN_DEPOSIT TON
DEPOSIT_ASSETS = ("TON", "USDT")
API_DEFAULT_FEE = 5.0          # % сверху себестоимости
API_DEFAULT_RATE = 10          # заказов в минуту на партнёра
API_MIN_STARS, API_MAX_STARS = 50, 50000
PREMIUM_MONTHS = (3, 6, 12)
CHECK_AFTER = 300              # «не дождались ответа fragment»: через сколько секунд смотрим кошелёк
CHECK_GIVEUP = 2400            # не нашли отправку за 40 минут — звёзды не ушли, возвращаем деньги
HOOK_BACKOFF = (0, 10, 60, 300, 1800, 7200)   # паузы между попытками уведомления, потом — «не доставлено»
LOW_STARS = 200                # баланса хватит меньше чем на столько звёзд — пишем партнёру (один раз до пополнения)
EXT_RX = re.compile(r"^[A-Za-z0-9_\-:.]{1,64}$")
UN_RX = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")
BOT_RX = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")

_wake = asyncio.Event()
_running = {"id": None}


def setup(bot_module):
    """только связывает с ботом; таблицы создаёт init_tables() из main() (при импорте базы может ещё не быть — CI)"""
    global B
    B = bot_module


def q1(sql, args=()):
    return B.db_query(sql, args, fetchone=True)


def qa(sql, args=()):
    return B.db_query(sql, args, fetchall=True) or []


def qc(sql, args=()):
    B.db_query(sql, args, commit=True)


def init_tables():
    for sql in (
        """CREATE TABLE IF NOT EXISTS api_partners (id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id INTEGER NOT NULL UNIQUE, bot_username TEXT,
           fee_pct REAL NOT NULL DEFAULT 5, balance INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'active', rate_min INTEGER NOT NULL DEFAULT 10,
           webhook_url TEXT, webhook_secret TEXT, low_noted INTEGER DEFAULT 0, created_at INTEGER, created_by INTEGER)""",
        """CREATE TABLE IF NOT EXISTS api_keys (id INTEGER PRIMARY KEY AUTOINCREMENT, partner_id INTEGER NOT NULL, key_hash TEXT NOT NULL UNIQUE,
           prefix TEXT, name TEXT, created_at INTEGER, revoked_at INTEGER, last_used_at INTEGER)""",
        """CREATE TABLE IF NOT EXISTS api_orders (id INTEGER PRIMARY KEY AUTOINCREMENT, partner_id INTEGER NOT NULL, ext_id TEXT NOT NULL, kind TEXT NOT NULL,
           qty INTEGER NOT NULL, recipient TEXT NOT NULL, cost INTEGER NOT NULL, fee INTEGER NOT NULL, charge INTEGER NOT NULL, real_cost INTEGER,
           sale_rub REAL, rate_rub REAL, status TEXT NOT NULL, error TEXT, tx_hash TEXT, created_at INTEGER, started_at INTEGER, done_at INTEGER,
           deliver_sec REAL, hook_state TEXT, hook_tries INTEGER DEFAULT 0, hook_next INTEGER, UNIQUE(partner_id, ext_id))""",
        "CREATE INDEX IF NOT EXISTS idx_api_orders_p ON api_orders(partner_id, created_at)",
        "CREATE INDEX IF NOT EXISTS idx_api_orders_st ON api_orders(status)",
        "CREATE INDEX IF NOT EXISTS idx_api_orders_done ON api_orders(done_at)",
        """CREATE TABLE IF NOT EXISTS api_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, partner_id INTEGER NOT NULL, delta INTEGER NOT NULL,
           balance_after INTEGER NOT NULL, kind TEXT NOT NULL, ref TEXT NOT NULL, note TEXT, actor INTEGER, ts INTEGER, UNIQUE(partner_id, kind, ref))""",
        "CREATE INDEX IF NOT EXISTS idx_api_ledger_p ON api_ledger(partner_id, ts)",
        """CREATE TABLE IF NOT EXISTS api_deposits (id INTEGER PRIMARY KEY AUTOINCREMENT, partner_id INTEGER NOT NULL, invoice_id TEXT, amount INTEGER NOT NULL,
           credited INTEGER, fee INTEGER, status TEXT NOT NULL, pay_url TEXT, created_at INTEGER, paid_at INTEGER, by_uid INTEGER)""",
        "CREATE INDEX IF NOT EXISTS idx_api_dep_p ON api_deposits(partner_id, created_at)",
        """CREATE TABLE IF NOT EXISTS api_hooks (id INTEGER PRIMARY KEY AUTOINCREMENT, partner_id INTEGER NOT NULL, order_id INTEGER, event TEXT,
           url TEXT, code INTEGER, error TEXT, ms INTEGER, ts INTEGER)""",
        "CREATE INDEX IF NOT EXISTS idx_api_hooks_p ON api_hooks(partner_id, ts)",
    ):
        qc(sql)
    cols = {r[1] for r in qa("PRAGMA table_info(api_deposits)")}
    ocols = {r[1] for r in qa("PRAGMA table_info(api_orders)")}
    if "cost_rate" not in ocols:   # курс закупки TON на момент выдачи (себестоимость), 26.10.2026; rate_rub — рыночный (списано с партнёра)
        qc("ALTER TABLE api_orders ADD COLUMN cost_rate REAL")
    for c, t in (("asset", "TEXT DEFAULT 'TON'"), ("asset_amount", "REAL"), ("usd_rate", "REAL")):
        if c not in cols:   # пополнение в USDT (25.10.2026): валюта счёта, сумма в ней и курс TON в USD на момент зачисления
            qc(f"ALTER TABLE api_deposits ADD COLUMN {c} {t}")


# ---------------------------------------------------------------- партнёры

P_COLS = ("id", "owner_id", "bot_username", "fee_pct", "balance", "status", "rate_min", "webhook_url", "webhook_secret", "low_noted", "created_at", "created_by")


def _p(row):
    return dict(zip(P_COLS, row)) if row else None


def partner(pid: int):
    return _p(q1(f"SELECT {', '.join(P_COLS)} FROM api_partners WHERE id = ?", (pid,)))


def partner_of(uid: int):
    """API-партнёр, которым владеет человек (один на человека)"""
    return _p(q1(f"SELECT {', '.join(P_COLS)} FROM api_partners WHERE owner_id = ?", (uid,)))


def ton(nano) -> float:
    return round((nano or 0) / NANO, 9)


def resolve_owner(raw: str):
    """«@ник» или id → user_id человека, который запускал grace (иначе None)"""
    s = str(raw or "").strip()
    if re.fullmatch(r"\d{5,15}", s):
        r = q1("SELECT user_id FROM users WHERE user_id = ?", (int(s),))
        return r[0] if r else None
    s = s.lstrip("@")
    if not UN_RX.fullmatch(s):
        return None
    r = q1("SELECT user_id FROM users WHERE LOWER(username) = ?", ("@" + s.lower(),))
    return r[0] if r else None


def create_partner(owner_raw: str, bot_username: str, fee_pct, actor: int):
    """(id, None) или (None, причина)"""
    uid = resolve_owner(owner_raw)
    if not uid:
        return None, "владелец не найден — нужен @ник или id человека, который запускал grace"
    bot_u = str(bot_username or "").strip().lstrip("@").replace("https://t.me/", "").replace("t.me/", "")
    if not BOT_RX.fullmatch(bot_u) or not bot_u.lower().endswith("bot"):
        return None, "юзернейм бота: латиница, цифры и _, заканчивается на bot"
    try:
        fee = float(str(fee_pct).replace(",", "."))
    except (TypeError, ValueError):
        return None, "процент — число"
    if not 0 <= fee <= 100:
        return None, "процент — от 0 до 100"
    if partner_of(uid):
        return None, "у этого человека уже есть API-партнёр"
    pid = B.db_insert("INSERT INTO api_partners (owner_id, bot_username, fee_pct, rate_min, created_at, created_by) VALUES (?, ?, ?, ?, ?, ?)",
                      (uid, bot_u, fee, API_DEFAULT_RATE, int(time.time()), actor))
    return pid, None


def update_partner(pid: int, d: dict, actor: int):
    """правка из админки: fee, rate, status, bot, adjust (± TON на баланс с причиной). (ok, причина)"""
    p = partner(pid)
    if not p:
        return False, "партнёр не найден"
    if "fee" in d and d["fee"] not in (None, ""):
        try:
            fee = float(str(d["fee"]).replace(",", "."))
        except ValueError:
            return False, "процент — число"
        if not 0 <= fee <= 100:
            return False, "процент — от 0 до 100"
        qc("UPDATE api_partners SET fee_pct = ? WHERE id = ?", (fee, pid))
    if "rate" in d and d["rate"] not in (None, ""):
        try:
            rate = int(d["rate"])
        except ValueError:
            return False, "лимит — целое число"
        if not 1 <= rate <= 120:
            return False, "лимит — от 1 до 120 заказов в минуту"
        qc("UPDATE api_partners SET rate_min = ? WHERE id = ?", (rate, pid))
    if d.get("bot"):
        bot_u = str(d["bot"]).strip().lstrip("@")
        if not BOT_RX.fullmatch(bot_u) or not bot_u.lower().endswith("bot"):
            return False, "юзернейм бота: латиница, цифры и _, заканчивается на bot"
        qc("UPDATE api_partners SET bot_username = ? WHERE id = ?", (bot_u, pid))
    if d.get("status") in ("active", "blocked"):
        qc("UPDATE api_partners SET status = ? WHERE id = ?", (d["status"], pid))
    if d.get("adjust") not in (None, "", 0):
        try:
            delta = int(round(float(str(d["adjust"]).replace(",", ".")) * NANO))
        except ValueError:
            return False, "сумма — число в TON"
        if not ledger(pid, delta, "admin", f"a{int(time.time() * 1000)}", str(d.get("note") or "правка админом")[:200], actor):
            return False, "на балансе не хватает для такого списания"
    return True, None


async def delete_partner(pid: int, actor: int):
    """удалить партнёра: ключи перестают работать, сам партнёр пропадает из списка. история (заказы, движения депозита, пополнения)
    остаётся — на ней держится прибыль в отчётах. нельзя, пока есть заказы в работе. неоплаченные счета cryptobot отменяем,
    иначе оплата пришла бы, а зачислить её было бы некуда. (ok, причина, остаток депозита в TON)"""
    p = partner(pid)
    if not p:
        return False, "партнёр не найден", 0
    if q1("SELECT COUNT(*) FROM api_orders WHERE partner_id = ? AND status IN ('queued', 'processing', 'checking')", (pid,))[0]:
        return False, "у партнёра есть заказы в работе — дождитесь, пока они выдадутся", 0
    try:
        await deposits_pass()   # оплаченный в последние секунды счёт — сначала зачислить
    except Exception as e:
        logging.warning(f"api delete: опрос пополнений: {e}")
    for did, iid in qa("SELECT id, invoice_id FROM api_deposits WHERE partner_id = ? AND status = 'pending'", (pid,)):
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
                async with s.post(f"{B.CRYPTOBOT_URL}/deleteInvoice", json={"invoice_id": int(iid)}, headers={"Crypto-Pay-API-Token": B.CRYPTOBOT_TOKEN}) as r:
                    data = await r.json(content_type=None)
            if not data.get("ok"):
                raise RuntimeError(str(data)[:160])
        except Exception as e:
            return False, f"не удалось отменить неоплаченный счёт cryptobot #{did} ({e}) — попробуйте позже", 0
        qc("UPDATE api_deposits SET status = 'cancelled' WHERE id = ?", (did,))
    qc("UPDATE api_deposits SET status = 'cancelled' WHERE partner_id = ? AND status IN ('creating', 'error')", (pid,))
    left = ton(partner(pid)["balance"])
    qc("DELETE FROM api_keys WHERE partner_id = ?", (pid,))
    qc("DELETE FROM api_partners WHERE id = ?", (pid,))
    await B.log_to_group(f"<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> <b>API-партнёр @{p['bot_username']} удалён</b>\n\n"
                         f"владелец: {B.user_tag(p['owner_id'])} · удалил {B.user_tag(actor)}" + (f"\nостаток депозита {left:.4f} TON не возвращается (депозит невозвратный)" if left > 0 else ""), B.TOPIC_API)
    return True, None, left


def ledger(pid: int, delta: int, kind: str, ref: str, note: str = "", actor: int | None = None) -> bool:
    """движение по депозиту. идемпотентно по (kind, ref): повтор — True без изменений. списание больше баланса — False"""
    if q1("SELECT 1 FROM api_ledger WHERE partner_id = ? AND kind = ? AND ref = ?", (pid, kind, str(ref))):
        return True
    bal = (q1("SELECT balance FROM api_partners WHERE id = ?", (pid,)) or [None])[0]
    if bal is None or bal + delta < 0:
        return False
    try:
        qc("INSERT INTO api_ledger (partner_id, delta, balance_after, kind, ref, note, actor, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
           (pid, int(delta), int(bal + delta), kind, str(ref), note, actor, int(time.time())))
    except sqlite3.IntegrityError:
        return True
    qc("UPDATE api_partners SET balance = balance + ?" + (", low_noted = 0" if delta > 0 and kind in ("deposit", "admin") else "") + " WHERE id = ?", (int(delta), pid))
    return True


# ---------------------------------------------------------------- ключи

def new_key(pid: int, name: str = "") -> str:
    """выдаёт новый ключ (показываем один раз), храним только sha256"""
    key = "gsk_" + secrets.token_urlsafe(32)
    qc("INSERT INTO api_keys (partner_id, key_hash, prefix, name, created_at) VALUES (?, ?, ?, ?, ?)",
       (pid, hashlib.sha256(key.encode()).hexdigest(), key[:10], str(name or "")[:40], int(time.time())))
    return key


def revoke_key(pid: int, kid: int) -> bool:
    r = q1("SELECT id FROM api_keys WHERE id = ? AND partner_id = ? AND revoked_at IS NULL", (kid, pid))
    if not r:
        return False
    qc("UPDATE api_keys SET revoked_at = ? WHERE id = ?", (int(time.time()), kid))
    return True


_key_seen: dict = {}


def partner_by_key(key: str):
    if not key or not key.startswith("gsk_") or len(key) > 100:
        return None
    h = hashlib.sha256(key.encode()).hexdigest()
    r = q1("SELECT id, partner_id FROM api_keys WHERE key_hash = ? AND revoked_at IS NULL", (h,))
    if not r:
        return None
    now = time.time()
    if now - _key_seen.get(r[0], 0) > 60:   # отметка «последнее использование» — не чаще раза в минуту
        _key_seen[r[0]] = now
        qc("UPDATE api_keys SET last_used_at = ? WHERE id = ?", (int(now), r[0]))
    return partner(r[1])


# ---------------------------------------------------------------- цена

async def quote(p: dict, kind: str, qty: int) -> dict:
    """себестоимость и что спишем с депозита (нанотоны). исключение ValueError — цена сейчас неизвестна"""
    if kind == "stars":
        base = qty * B.get_star_cost_ton_db()
    else:
        base = B.premium_ton(qty)
        if base <= 0:
            await B.refresh_fragment_price()
            base = B.premium_ton(qty)
    if base <= 0:
        raise ValueError("цена fragment сейчас неизвестна — попробуйте через минуту")
    net = await B.get_network_fee_ton()
    cost = math.ceil((base + net) * NANO)
    fee = math.ceil(cost * float(p["fee_pct"]) / 100)
    return {"cost": cost, "fee": fee, "charge": cost + fee, "network": math.ceil(net * NANO)}


async def stars_per_ton(p: dict) -> float:
    """сколько звёзд примерно выходит за 1 TON при заказах по 500 ⭐ (комиссия сети раскладывается на заказ)"""
    try:
        q = await quote(p, "stars", 500)
        return 500 / (q["charge"] / NANO)
    except ValueError:
        return 0.0


# ---------------------------------------------------------------- заказы

O_COLS = ("id", "partner_id", "ext_id", "kind", "qty", "recipient", "cost", "fee", "charge", "real_cost", "sale_rub", "rate_rub", "status", "error",
          "tx_hash", "created_at", "started_at", "done_at", "deliver_sec", "hook_state", "hook_tries")


def _o(row):
    return dict(zip(O_COLS, row)) if row else None


def order(pid: int, oid=None, ext_id=None):
    if oid is not None:
        return _o(q1(f"SELECT {', '.join(O_COLS)} FROM api_orders WHERE partner_id = ? AND id = ?", (pid, oid)))
    return _o(q1(f"SELECT {', '.join(O_COLS)} FROM api_orders WHERE partner_id = ? AND ext_id = ?", (pid, ext_id)))


PUBLIC_STATUS = {"queued": "queued", "processing": "processing", "checking": "processing", "done": "done", "failed": "failed"}


def order_json(o: dict) -> dict:
    """заказ в ответах API и уведомлениях"""
    return {"id": o["id"], "external_id": o["ext_id"], "type": o["kind"],
            "quantity": o["qty"] if o["kind"] == "stars" else None, "months": o["qty"] if o["kind"] == "premium" else None,
            "username": o["recipient"], "status": PUBLIC_STATUS.get(o["status"], o["status"]),
            "price_ton": f"{ton(o['charge']):.9f}", "cost_ton": f"{ton(o['cost']):.9f}", "fee_ton": f"{ton(o['fee']):.9f}",
            "refunded": o["status"] == "failed", "error": o["error"], "tx_hash": o["tx_hash"],
            "sale_price_rub": o["sale_rub"], "created_at": o["created_at"], "done_at": o["done_at"],
            "delivery_seconds": round(o["deliver_sec"], 1) if o["deliver_sec"] else None}


class ApiError(Exception):
    def __init__(self, code: str, message: str, status: int = 400, **extra):
        super().__init__(message)
        self.code, self.message, self.status, self.extra = code, message, status, extra


async def create_order(p: dict, d: dict):
    """(заказ, создан ли новый). ошибки — ApiError"""
    if p["status"] != "active":
        raise ApiError("partner_blocked", "доступ к API приостановлен — напишите в поддержку grace", 403)
    kind = str(d.get("type") or "stars").lower()
    if kind not in ("stars", "premium"):
        raise ApiError("invalid_request", "type — stars или premium")
    try:
        qty = int(d.get("quantity") if kind == "stars" else d.get("months"))
    except (TypeError, ValueError):
        raise ApiError("invalid_request", "quantity (для stars) или months (для premium) — целое число")
    if kind == "stars" and not API_MIN_STARS <= qty <= API_MAX_STARS:
        raise ApiError("invalid_request", f"quantity — от {API_MIN_STARS} до {API_MAX_STARS}")
    if kind == "premium" and qty not in PREMIUM_MONTHS:
        raise ApiError("invalid_request", "months — 3, 6 или 12")
    un = str(d.get("username") or "").strip().replace("https://t.me/", "").replace("t.me/", "").lstrip("@")
    if not UN_RX.fullmatch(un):
        raise ApiError("invalid_request", "username — юзернейм получателя Telegram (латиница, цифры, _), без пробелов")
    ext = str(d.get("external_id") or "").strip()
    if not EXT_RX.fullmatch(ext):
        raise ApiError("invalid_request", "external_id обязателен: ваш номер заказа, 1–64 символа (латиница, цифры, _ - : .)")
    sale = d.get("sale_price_rub")
    if sale not in (None, ""):
        try:
            sale = round(float(sale), 2)
        except (TypeError, ValueError):
            raise ApiError("invalid_request", "sale_price_rub — число (за сколько вы продали клиенту, ₽)")
        if not 0 <= sale <= 10_000_000:
            raise ApiError("invalid_request", "sale_price_rub — от 0 до 10 000 000")
    else:
        sale = None
    recipient = "@" + un
    old = order(p["id"], ext_id=ext)
    if old:   # повтор того же заказа (сеть оборвалась у партнёра) — отдаём тот же, второй раз не выдаём
        if old["kind"] != kind or old["qty"] != qty or old["recipient"].lower() != recipient.lower():
            raise ApiError("conflict", "заказ с таким external_id уже есть, с другими параметрами", 409, order=order_json(old))
        return old, False
    if B.fragment_paused():
        raise ApiError("service_paused", "выдача временно приостановлена (fragment недоступен) — повторите позже", 503)
    n_min = q1("SELECT COUNT(*) FROM api_orders WHERE partner_id = ? AND created_at > ?", (p["id"], int(time.time()) - 60))[0]
    if n_min >= int(p["rate_min"]):
        raise ApiError("rate_limited", f"не больше {p['rate_min']} заказов в минуту", 429)
    try:
        qt = await quote(p, kind, qty)
    except ValueError as e:
        raise ApiError("price_unavailable", str(e), 503)
    mx = d.get("max_price_ton")
    if mx not in (None, ""):
        try:
            mx_n = int(round(float(mx) * NANO))
        except (TypeError, ValueError):
            raise ApiError("invalid_request", "max_price_ton — число")
        if qt["charge"] > mx_n:
            raise ApiError("price_changed", f"цена выросла: {ton(qt['charge']):.4f} TON больше max_price_ton", 409, price_ton=f"{ton(qt['charge']):.9f}")
    p = partner(p["id"])
    if p["balance"] < qt["charge"]:
        raise ApiError("insufficient_balance", f"на депозите {ton(p['balance']):.4f} TON, нужно {ton(qt['charge']):.4f} TON — пополните баланс", 402,
                       balance_ton=f"{ton(p['balance']):.9f}", price_ton=f"{ton(qt['charge']):.9f}")
    now = int(time.time())
    try:
        oid = B.db_insert("INSERT INTO api_orders (partner_id, ext_id, kind, qty, recipient, cost, fee, charge, sale_rub, status, created_at) "
                          "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'queued', ?)", (p["id"], ext, kind, qty, recipient, qt["cost"], qt["fee"], qt["charge"], sale, now))
    except sqlite3.IntegrityError:   # параллельный повтор с тем же external_id
        return order(p["id"], ext_id=ext), False
    if not ledger(p["id"], -qt["charge"], "charge", str(oid), f"{qty} {'⭐' if kind == 'stars' else 'мес. premium'} → {recipient}"):
        qc("DELETE FROM api_orders WHERE id = ?", (oid,))
        raise ApiError("insufficient_balance", "на депозите не хватает — пополните баланс", 402)
    _wake.set()
    asyncio.create_task(_low_balance_check(p["id"]))
    return order(p["id"], oid), True


async def _low_balance_check(pid: int):
    try:
        p = partner(pid)
        if not p or p["low_noted"]:
            return
        spt = await stars_per_ton(p)
        if spt and ton(p["balance"]) * spt < LOW_STARS:
            qc("UPDATE api_partners SET low_noted = 1 WHERE id = ?", (pid,))
            await _tell(p["owner_id"], f"⚠️ на депозите API grace осталось {ton(p['balance']):.4f} TON — это примерно {int(ton(p['balance']) * spt)} ⭐.\n"
                                       f"пополните баланс в кабинете: {site_url()}panel-api, иначе заказы бота @{p['bot_username']} начнут получать отказ «insufficient_balance».")
    except Exception as e:
        logging.error(f"api low balance: {e}")


def site_url() -> str:
    return (getattr(B, "SITE_URL", "") or "https://grace.eande.dev").rstrip("/") + "/"


async def _tell(uid: int, text: str):
    try:
        await B._main_bot.send_message(uid, text, parse_mode=None)
    except Exception as e:
        logging.info(f"api: не удалось написать {uid}: {e}")


# ---------------------------------------------------------------- выдача

def _set_done(o: dict, ctx: dict, sec: float, rate: float, done_at: int, cost: dict | None = None):
    if cost and cost["rate"] > 0:
        # Для USDT храним эквивалент полной себестоимости в TON по курсу закупки TON.
        cost_rate = cost["rate"]
        real_n = round(cost["cost"] / cost_rate * NANO)
    else:
        real = ctx.get("cost_ton")
        real_n = math.ceil(float(real) * NANO) + _net_nano() if real else o["cost"]
        cost_rate = B.hist_rate("TON") or rate
    qc("UPDATE api_orders SET status = 'done', tx_hash = ?, real_cost = ?, rate_rub = ?, cost_rate = ?, done_at = ?, deliver_sec = ?, error = NULL, hook_state = 'pending', hook_tries = 0, hook_next = ? WHERE id = ?",
       (ctx.get("tx_hash"), real_n, rate, cost_rate, done_at, sec, int(time.time()), o["id"]))


_net = {"v": 0}


def _net_nano() -> int:
    return _net["v"]


async def _refresh_net():
    try:
        _net["v"] = math.ceil(await B.get_network_fee_ton() * NANO)
    except Exception:
        pass


def _set_failed(o: dict, reason: str):
    """отказ: деньги на депозит, уведомление партнёру"""
    ledger(o["partner_id"], o["charge"], "refund", str(o["id"]), f"заказ #{o['id']}: {reason[:120]}")
    qc("UPDATE api_orders SET status = 'failed', error = ?, done_at = ?, hook_state = 'pending', hook_tries = 0, hook_next = ? WHERE id = ?",
       (reason[:300], int(time.time()), int(time.time()), o["id"]))


PARTNER_FAULT = re.compile(r"not found|no telegram|username|recipient|already|subscribed|premium.*(has|active)|invalid user|не найден", re.I)


def _reason(text: str) -> str:
    t = str(text or "")
    if re.search(r"not found|не найден|no telegram user|invalid user|username", t, re.I):
        return "получатель не найден в Telegram"
    if re.search(r"already|subscribed", t, re.I):
        return "у получателя уже есть Telegram Premium"
    return "fragment отказал: " + t[:200] if t else "fragment отказал"


async def _deliver(o: dict):
    qc("UPDATE api_orders SET status = 'processing', started_at = ? WHERE id = ?", (int(time.time()), o["id"]))
    _running["id"] = o["id"]
    t0 = time.time()
    ctx: dict = {}
    try:
        if o["kind"] == "stars":
            okk = await B.issue_stars_via_fragment(o["recipient"], o["qty"], ctx, free=True)
        else:
            okk = await B.issue_premium_via_fragment(o["recipient"], o["qty"], ctx, free=True)
    except Exception as e:
        logging.exception("api deliver")
        okk, ctx["ambiguous"], ctx["err_text"] = False, True, str(e)
    finally:
        _running["id"] = None
    p = partner(o["partner_id"])
    what = f"{o['qty']} ⭐" if o["kind"] == "stars" else f"premium {o['qty']} мес."
    if okk:
        done_at, sec = int(time.time()), time.time() - t0
        rate = float(await B.get_ton_rub() or 0)
        cost_task = ctx.get("cost_task")
        cost = await cost_task if cost_task is not None else None
        if not cost:
            await _refresh_net()
        _set_done(o, ctx, sec, rate, done_at, cost)
    elif ctx.get("wallet_empty"):   # у нас на кошельке не хватило TON: заказ ждёт в очереди (продажи на паузе до пополнения), деньги партнёра не трогаем
        qc("UPDATE api_orders SET status = 'queued', started_at = NULL WHERE id = ?", (o["id"],))
    elif ctx.get("ambiguous"):
        qc("UPDATE api_orders SET status = 'checking', error = ? WHERE id = ?", ("fragment не ответил вовремя — проверяем кошелёк", o["id"]))
        await B.log_to_group(f"<tg-emoji emoji-id='5321324858947184957'>❤️</tg-emoji> <b>API @{p['bot_username']}: заказ #{o['id']} — fragment не ответил вовремя</b>\n\n"
                             f"{what} для {o['recipient']}. звёзды могли уйти: бот проверит кошелёк через {CHECK_AFTER // 60} мин, деньги партнёра пока удержаны.", B.TOPIC_API)
    else:
        why = _reason(ctx.get("err_text"))
        _set_failed(o, why)
        if not PARTNER_FAULT.search(str(ctx.get("err_text") or "")):   # «не найден получатель» — ошибка партнёра, в инфо не шумим
            await B.log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>API @{p['bot_username']}: заказ #{o['id']} не выдан</b>\n\n"
                                 f"{what} для {o['recipient']} · {B.html.escape(why)}\nденьги ({ton(o['charge']):.4f} TON) вернулись на депозит партнёра.", B.TOPIC_API)


async def _check_pass():
    """заказы «не дождались ответа fragment» и прерванные перезапуском: ищем отправку в кошельке"""
    now = time.time()
    for row in qa(f"SELECT {', '.join(O_COLS)} FROM api_orders WHERE status = 'checking' ORDER BY id LIMIT 10"):
        o = _o(row)
        t0 = float(o["started_at"] or o["created_at"])
        if now - t0 < CHECK_AFTER:
            continue
        try:
            find = B.find_stars_payment if o["kind"] == "stars" else B.find_premium_payment
            paid = await find(o["qty"], t0 - 30, t_to=t0 + CHECK_GIVEUP, min_age=0, limit=100)
        except Exception as e:
            logging.warning(f"api check #{o['id']}: {e}")
            continue
        p = partner(o["partner_id"])
        if paid:
            done_at = int(time.time())
            rate = float(await B.get_ton_rub() or 0)
            spend = await B.fragment_wallet_spend(paid[2], premium=o["kind"] == "premium")
            if spend is None:
                await _refresh_net()
                cost = None
            else:
                cost = await B.cost_parts(ton=spend[0], usdt=spend[1])
            _set_done(o, {"tx_hash": paid[2], "cost_ton": paid[1]}, paid[0] - t0, rate, done_at, cost)
            await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> API @{p['bot_username']}: заказ #{o['id']} на самом деле выдан — отправка найдена в кошельке.", B.TOPIC_API)
        elif now - t0 > CHECK_GIVEUP:
            _set_failed(o, "fragment не выдал — отправки в кошельке нет")
            await B.log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> API @{p['bot_username']}: заказ #{o['id']} не выдан — "
                                 f"за {CHECK_GIVEUP // 60} мин отправки в кошельке нет, деньги вернулись на депозит партнёра.", B.TOPIC_API)


def _grace_busy() -> bool:
    """идёт выдача клиенту grace — заказ партнёра ждёт (наши клиенты первые)"""
    return B._inflight["n"] > 0


async def worker():
    """очередь выдачи API: по одному заказу, только когда не выдаётся заказ клиенту grace"""
    await asyncio.sleep(15)
    qc("UPDATE api_orders SET status = 'checking', error = 'бот перезапускался во время выдачи — проверяем кошелёк' WHERE status = 'processing'")
    await _refresh_net()
    last_check = 0.0
    while True:
        try:
            if time.time() - last_check > 30:
                last_check = time.time()
                await _check_pass()
            while not (B.fragment_paused() or B._stopping["on"] or _grace_busy()):
                row = q1(f"SELECT {', '.join(O_COLS)} FROM api_orders WHERE status = 'queued' ORDER BY id LIMIT 1")
                if not row:
                    break
                await B._deliver_guard(_deliver)(_o(row))
        except Exception as e:
            logging.error(f"api worker: {e}")
            await asyncio.sleep(3)
        try:
            await asyncio.wait_for(_wake.wait(), 1.5)
        except asyncio.TimeoutError:
            pass
        _wake.clear()


# ---------------------------------------------------------------- уведомления на сервер партнёра

def _public_host(host: str) -> bool:
    """адрес уведомлений не должен вести внутрь нашей сети (иначе через него можно стучаться в наши сервисы)"""
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except Exception:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast or ip.is_unspecified:
            return False
    return bool(infos)


def check_webhook_url(url: str):
    """None — ок, иначе причина. только https, обычный порт, не ip-адрес"""
    u = urlparse(str(url or "").strip())
    if u.scheme != "https" or not u.hostname:
        return "адрес должен начинаться с https://"
    if len(url) > 300:
        return "слишком длинный адрес"
    if u.port not in (None, 443, 8443):
        return "порт — 443 или 8443"
    try:
        ipaddress.ip_address(u.hostname)
        return "укажите домен, а не ip-адрес"
    except ValueError:
        pass
    if u.hostname in ("localhost",) or u.hostname.endswith((".local", ".internal")):
        return "адрес должен быть доступен из интернета"
    return None


def sign(secret: str, ts: int, body: str) -> str:
    return hmac.new(secret.encode(), f"{ts}.{body}".encode(), hashlib.sha256).hexdigest()


async def send_hook(p: dict, event: str, payload: dict, order_id=None) -> tuple:
    """(http-код или 0, ошибка). пишет журнал api_hooks"""
    url = p.get("webhook_url")
    if not url:
        return 0, "адрес не задан"
    t0 = time.time()
    code, errtxt = 0, None
    try:
        host = urlparse(url).hostname
        if not await asyncio.to_thread(_public_host, host):
            raise RuntimeError("адрес ведёт во внутреннюю сеть или не находится")
        ts = int(time.time())
        body = json.dumps({"event": event, "ts": ts, **payload}, ensure_ascii=False, separators=(",", ":"))
        headers = {"Content-Type": "application/json", "User-Agent": "grace-api/1", "X-Grace-Event": event, "X-Grace-Timestamp": str(ts),
                   "X-Grace-Signature": "sha256=" + sign(p["webhook_secret"] or "", ts, body)}
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.post(url, data=body.encode(), headers=headers, allow_redirects=False) as r:
                code = r.status
                if not 200 <= code < 300:
                    errtxt = f"ответ {code}"
    except Exception as e:
        errtxt = str(e)[:200] or type(e).__name__
    qc("INSERT INTO api_hooks (partner_id, order_id, event, url, code, error, ms, ts) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
       (p["id"], order_id, event, url[:300], code, errtxt, int((time.time() - t0) * 1000), int(time.time())))
    return code, errtxt


async def hooks_pass():
    now = int(time.time())
    for row in qa(f"SELECT {', '.join(O_COLS)}, hook_next FROM api_orders WHERE hook_state = 'pending' AND COALESCE(hook_next, 0) <= ? ORDER BY id LIMIT 20", (now,)):
        o = _o(row[:-1])
        p = partner(o["partner_id"])
        if not p or not p["webhook_url"]:
            qc("UPDATE api_orders SET hook_state = 'none' WHERE id = ?", (o["id"],))
            continue
        ev = "order.done" if o["status"] == "done" else "order.failed"
        code, e = await send_hook(p, ev, {"order": order_json(o)}, o["id"])
        tries = (o["hook_tries"] or 0) + 1
        if e is None:
            qc("UPDATE api_orders SET hook_state = 'sent', hook_tries = ? WHERE id = ?", (tries, o["id"]))
        elif tries >= len(HOOK_BACKOFF):
            qc("UPDATE api_orders SET hook_state = 'failed', hook_tries = ? WHERE id = ?", (tries, o["id"]))
        else:
            qc("UPDATE api_orders SET hook_tries = ?, hook_next = ? WHERE id = ?", (tries, now + HOOK_BACKOFF[tries], o["id"]))
    qc("DELETE FROM api_hooks WHERE ts < ?", (now - 30 * 86400,))


async def hooks_scheduler():
    await asyncio.sleep(20)
    while True:
        try:
            await hooks_pass()
        except Exception as e:
            logging.error(f"api hooks: {e}")
        await asyncio.sleep(3)


def set_webhook(pid: int, url: str) -> tuple:
    """(секрет, None) или (None, причина). пустой url — выключить"""
    url = str(url or "").strip()
    if not url:
        qc("UPDATE api_partners SET webhook_url = NULL WHERE id = ?", (pid,))
        return None, None
    why = check_webhook_url(url)
    if why:
        return None, why
    p = partner(pid)
    sec = p["webhook_secret"] or ("whsec_" + secrets.token_urlsafe(24))
    qc("UPDATE api_partners SET webhook_url = ?, webhook_secret = ? WHERE id = ?", (url, sec, pid))
    return sec, None


def rotate_secret(pid: int) -> str:
    sec = "whsec_" + secrets.token_urlsafe(24)
    qc("UPDATE api_partners SET webhook_secret = ? WHERE id = ?", (sec, pid))
    return sec


# ---------------------------------------------------------------- пополнение через cryptobot

_usd = {"ts": 0.0, "v": 0.0}


async def ton_usd() -> float:
    """курс 1 TON в долларах (USDT считаем равным доллару): у cryptobot — им же платят, иначе курс бота (tonapi). кэш 60 с"""
    if _usd["v"] > 0 and time.time() - _usd["ts"] < 60:
        return _usd["v"]
    v = 0.0
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=10)) as s:
            async with s.get(f"{B.CRYPTOBOT_URL}/getExchangeRates", headers={"Crypto-Pay-API-Token": B.CRYPTOBOT_TOKEN}) as r:
                data = await r.json(content_type=None)
        for x in data.get("result") or []:
            if x.get("is_valid") and x.get("source") == "TON" and x.get("target") == "USD":
                v = float(x.get("rate") or 0)
                break
    except Exception as e:
        logging.warning(f"api: курс TON/USD у cryptobot: {e}")
    if v <= 0:
        try:
            v = float((await B.get_rates())[1] or 0)
        except Exception:
            v = 0.0
    if v > 0:
        _usd.update(ts=time.time(), v=v)
    return v or _usd["v"]


def usdt_min(rate: float) -> float:
    """минимальное пополнение в USDT — эквивалент API_MIN_DEPOSIT TON, вверх до цента"""
    return math.ceil(API_MIN_DEPOSIT * rate * 100) / 100 if rate > 0 else 0.0


async def create_deposit(p: dict, amount, by_uid: int | None = None, asset: str = "TON") -> dict:
    """счёт cryptobot в TON или USDT. USDT зачисляется в TON по курсу на момент оплаты, без комиссии (решение владельца 25.10.2026)"""
    if not getattr(B, "CRYPTOBOT_ENABLED", False):
        raise ApiError("deposit_unavailable", "пополнение временно недоступно", 503)
    asset = str(asset or "TON").upper()
    if asset not in DEPOSIT_ASSETS:
        raise ApiError("invalid_request", "валюта — TON или USDT")
    try:
        amt = round(float(str(amount).replace(",", ".")), 4 if asset == "TON" else 2)
    except (TypeError, ValueError):
        raise ApiError("invalid_request", f"сумма в {asset} — число")
    if asset == "TON":
        if not API_MIN_DEPOSIT <= amt <= API_MAX_DEPOSIT:
            raise ApiError("invalid_request", f"от {API_MIN_DEPOSIT:g} до {API_MAX_DEPOSIT:g} TON")
        est = int(round(amt * NANO))
    else:
        rate = await ton_usd()
        if rate <= 0:
            raise ApiError("deposit_unavailable", "курс TON сейчас неизвестен — попробуйте через минуту", 503)
        mn = usdt_min(rate)
        if not mn <= amt <= API_MAX_DEPOSIT_USDT:
            raise ApiError("invalid_request", f"от {mn:g} до {API_MAX_DEPOSIT_USDT:g} USDT (минимум — как {API_MIN_DEPOSIT:g} TON)")
        est = int(amt / rate * NANO)   # оценка; точная сумма в TON — по курсу на момент оплаты
    old = q1("SELECT id, pay_url, amount FROM api_deposits WHERE partner_id = ? AND status = 'pending' AND COALESCE(asset, 'TON') = ? AND "
             + ("amount = ?" if asset == "TON" else "asset_amount = ?") + " AND created_at > ?",
             (p["id"], asset, est if asset == "TON" else amt, int(time.time()) - 1800))
    if old:   # тот же счёт ещё действует — не плодим новые
        return {"id": old[0], "pay_url": old[1], "asset": asset, "amount": f"{amt:.4f}" if asset == "TON" else f"{amt:.2f}",
                "amount_ton": f"{ton(old[2]):.4f}"}
    did = B.db_insert("INSERT INTO api_deposits (partner_id, amount, status, created_at, by_uid, asset, asset_amount) VALUES (?, ?, 'creating', ?, ?, ?, ?)",
                      (p["id"], est, int(time.time()), by_uid, asset, amt))
    params = {"currency_type": "crypto", "asset": asset, "amount": f"{amt:.4f}" if asset == "TON" else f"{amt:.2f}",
              "description": f"Пополнение API-депозита grace (@{p['bot_username']})"[:200],
              "payload": f"apidep:{did}", "expires_in": 3600, "allow_comments": False, "allow_anonymous": True}
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as s:
            async with s.post(f"{B.CRYPTOBOT_URL}/createInvoice", json=params, headers={"Crypto-Pay-API-Token": B.CRYPTOBOT_TOKEN}) as r:
                data = await r.json(content_type=None)
        if not data.get("ok"):
            raise RuntimeError(str(data)[:200])
        inv = data["result"]
        url = inv.get("bot_invoice_url") or inv.get("pay_url")
        qc("UPDATE api_deposits SET invoice_id = ?, pay_url = ?, status = 'pending' WHERE id = ?", (str(inv["invoice_id"]), url, did))
    except Exception as e:
        qc("UPDATE api_deposits SET status = 'error' WHERE id = ?", (did,))
        logging.error(f"api deposit: {e}")
        raise ApiError("deposit_unavailable", "cryptobot не создал счёт — попробуйте ещё раз через минуту", 502)
    return {"id": did, "pay_url": url, "asset": asset, "amount": f"{amt:.4f}" if asset == "TON" else f"{amt:.2f}",
            "amount_ton": f"{ton(est):.4f}" + ("" if asset == "TON" else " (оценка, точно — по курсу при оплате)")}


async def deposits_pass():
    rows = qa("SELECT id, partner_id, invoice_id, amount FROM api_deposits WHERE status = 'pending' AND invoice_id IS NOT NULL AND created_at > ?", (int(time.time()) - 7200,))
    if not rows:
        qc("UPDATE api_deposits SET status = 'expired' WHERE status = 'pending' AND created_at <= ?", (int(time.time()) - 7200,))
        return
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as s:
        async with s.get(f"{B.CRYPTOBOT_URL}/getInvoices", params={"invoice_ids": ",".join(r[2] for r in rows)},
                         headers={"Crypto-Pay-API-Token": B.CRYPTOBOT_TOKEN}) as r:
            data = await r.json(content_type=None)
    if not data.get("ok"):
        raise RuntimeError(str(data)[:200])
    inv = {str(i.get("invoice_id")): i for i in (data.get("result") or {}).get("items") or []}
    for did, pid, iid, amount in rows:
        i = inv.get(iid)
        if not i:
            continue
        st = str(i.get("status"))
        if st == "paid":
            await _deposit_paid(did, pid, amount, i)
        elif st == "expired":
            qc("UPDATE api_deposits SET status = 'expired' WHERE id = ?", (did,))


async def _deposit_paid(did: int, pid: int, amount: int, inv: dict):
    """зачисляем сумму счёта. комиссию cryptobot (если она есть в ответе) вычитаем — на депозит приходит то, что реально получили.
    USDT — в TON по курсу cryptobot на момент зачисления (опрос раз в 5 с после оплаты), без нашей комиссии"""
    asset = str(inv.get("asset") or "TON").upper()
    try:
        fee_raw = float(inv.get("fee_amount") or 0) if str(inv.get("fee_asset") or asset).upper() == asset else 0.0
    except (TypeError, ValueError):
        fee_raw = 0.0
    usd_rate = None
    if asset == "USDT":
        usd_rate = await ton_usd()
        if usd_rate <= 0:
            return   # курс неизвестен — зачислим на следующем проходе
        paid = float(inv.get("amount") or 0)
        credit = max(0, int((paid - fee_raw) / usd_rate * NANO))
        fee = int(fee_raw / usd_rate * NANO)
        what = f"{paid:g} USDT → {ton(credit):.4f} TON по курсу {usd_rate:.4f} $" + (f", комиссия cryptobot {fee_raw:g} USDT" if fee_raw else "")
    else:
        fee = int(round(fee_raw * NANO))
        credit = max(0, amount - fee)
        what = f"{ton(credit):.4f} TON" + (f", комиссия cryptobot {ton(fee):.4f} TON" if fee else "")
    if not ledger(pid, credit, "deposit", f"d{did}", f"cryptobot, счёт {inv.get('invoice_id')}: {what}"):
        return
    qc("UPDATE api_deposits SET status = 'paid', credited = ?, fee = ?, paid_at = ?, usd_rate = ? WHERE id = ? AND status = 'pending'",
       (credit, fee, int(time.time()), usd_rate, did))
    p = partner(pid)
    rate = float(await B.get_ton_rub() or 0)
    spt = await stars_per_ton(p)
    await B.log_to_group(f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> <b>API-партнёр @{p['bot_username']} пополнил депозит</b>\n\n"
                         f"+{ton(credit):.4f} TON (≈ {ton(credit) * rate:,.0f} ₽) через cryptobot" + (f": {what}" if asset == "USDT" else (f", комиссия cryptobot {ton(fee):.4f} TON" if fee else "")) +
                         f"\nна депозите {ton(p['balance']):.4f} TON ≈ {int(ton(p['balance']) * spt):,} ⭐\nвладелец: {B.user_tag(p['owner_id'])}".replace(",", " "), B.TOPIC_API)
    await _tell(p["owner_id"], f"✅ депозит API grace пополнен на {ton(credit):.4f} TON" + (f" ({what})" if asset == "USDT" else "") + f".\nна балансе {ton(p['balance']):.4f} TON — хватит примерно на {int(ton(p['balance']) * spt)} ⭐.")


async def deposits_scheduler():
    await asyncio.sleep(25)
    while True:
        try:
            await deposits_pass()
        except Exception as e:
            logging.warning(f"api deposits: {e}")
        await asyncio.sleep(5)


# ---------------------------------------------------------------- деньги для отчётов grace

def api_profit_rub(since: int = 0, until: int | None = None) -> tuple:
    """(выручка ₽, себестоимость ₽, выдач) по выданным заказам API за период (по времени выдачи, по курсу на момент выдачи)"""
    until = until if until is not None else 1 << 40
    try:
        r = q1("SELECT COALESCE(SUM(charge * rate_rub), 0), COALESCE(SUM(COALESCE(real_cost, cost) * COALESCE(cost_rate, rate_rub)), 0), COUNT(*) FROM api_orders "
               "WHERE status = 'done' AND done_at >= ? AND done_at < ?", (since, until))
    except sqlite3.OperationalError:
        return 0.0, 0.0, 0
    return (r[0] or 0) / NANO, (r[1] or 0) / NANO, r[2] or 0


async def daily_summary():
    """итоги вчерашнего дня (мск) по каждому API-партнёру — в TOPIC_API. партнёров нет — молчим"""
    rows = qa(f"SELECT {', '.join(P_COLS)} FROM api_partners ORDER BY id")
    if not rows:
        return
    d0 = int(B.datetime.datetime.now(B.MSK).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    a, b = d0 - 86400, d0
    rate = float(await B.get_ton_rub() or 0)
    day = B.datetime.datetime.fromtimestamp(a, B.MSK).strftime("%d.%m.%Y")
    L = [f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> <b>API-партнёры за {day}</b>"]
    tot_n = tot_prof = 0
    for row in rows:
        p = _p(row)
        st = _stats(p["id"], a, b)
        prof = q1("SELECT COALESCE(SUM(charge * rate_rub - COALESCE(real_cost, cost) * COALESCE(cost_rate, rate_rub)), 0) FROM api_orders WHERE partner_id = ? AND status = 'done' AND done_at >= ? AND done_at < ?",
                  (p["id"], a, b))[0] / NANO
        chk = q1("SELECT COUNT(*) FROM api_orders WHERE partner_id = ? AND status IN ('queued', 'processing', 'checking')", (p["id"],))[0]
        tot_n += st["orders"]; tot_prof += prof
        spt = await stars_per_ton(p)
        L.append(f"\n<b>@{p['bot_username']}</b>" + (" · <i>заблокирован</i>" if p["status"] != "active" else "") +
                 f"\nвыдач: <b>{st['orders']}</b> · {st['stars']:,} ⭐".replace(",", " ") + (f" · premium {st['premium']}" if st["premium"] else "") +
                 (f" · отказов {st['failed']}" if st["failed"] else "") +
                 f"\nсписано: {st['spent_ton']:.3f} TON ≈ {st['spent_rub']:,.0f} ₽ · наш доход {prof:,.2f} ₽".replace(",", " ") +
                 (f"\nпополнено: {st['deposits_ton']:.3f} TON ({st['deposits_n']})" if st["deposits_n"] else "") +
                 f"\nна депозите: {ton(p['balance']):.4f} TON ≈ {ton(p['balance']) * rate:,.0f} ₽ ≈ {int(ton(p['balance']) * spt):,} ⭐".replace(",", " ") +
                 (f"\nв работе сейчас: {chk}" if chk else ""))
    L.append(f"\nвсего выдач: <b>{tot_n}</b> · наш доход: <b>{tot_prof:,.2f} ₽</b>".replace(",", " "))
    await B.log_to_group("\n".join(L), B.TOPIC_API)


# ---------------------------------------------------------------- кабинет партнёра (сайт) и админка

PERIODS = {"t": "сегодня", "7": "7 дней", "30": "30 дней", "a": "всё время"}


def _since(p: str) -> int:
    d0 = int(B.datetime.datetime.now(B.MSK).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    return {"t": d0, "7": d0 - 6 * 86400, "30": d0 - 29 * 86400}.get(p, 0)


def _stats(pid: int, since: int, until: int | None = None) -> dict:
    until = until if until is not None else 1 << 40
    r = q1("SELECT COUNT(*), COALESCE(SUM(CASE WHEN kind = 'stars' THEN qty END), 0), COALESCE(SUM(kind = 'premium'), 0), COALESCE(SUM(charge), 0), "
           "COALESCE(SUM(charge * rate_rub), 0), COALESCE(SUM(sale_rub), 0), COALESCE(SUM(sale_rub IS NOT NULL), 0), "
           "COALESCE(SUM(CASE WHEN sale_rub IS NOT NULL THEN charge * rate_rub END), 0), AVG(deliver_sec) "
           "FROM api_orders WHERE partner_id = ? AND status = 'done' AND done_at >= ? AND done_at < ?", (pid, since, until))
    f = q1("SELECT COUNT(*) FROM api_orders WHERE partner_id = ? AND status = 'failed' AND created_at >= ? AND created_at < ?", (pid, since, until))[0]
    dep = q1("SELECT COALESCE(SUM(credited), 0), COUNT(*) FROM api_deposits WHERE partner_id = ? AND status = 'paid' AND paid_at >= ? AND paid_at < ?", (pid, since, until))
    spent_rub = (r[4] or 0) / NANO
    sale = r[5] or 0
    sale_cost = (r[7] or 0) / NANO
    return {"orders": r[0], "stars": r[1], "premium": r[2], "spent_ton": ton(r[3]), "spent_rub": round(spent_rub, 2),
            "revenue_rub": round(sale, 2) if r[6] else None, "profit_rub": round(sale - sale_cost, 2) if r[6] else None,
            "margin_pct": round((sale - sale_cost) / sale * 100, 1) if r[6] and sale > 0 else None, "with_price": r[6],
            "failed": f, "avg_sec": round(r[8], 1) if r[8] else None, "deposits_ton": ton(dep[0]), "deposits_n": dep[1]}


async def dash(p: dict, period: str = "30") -> dict:
    rate = float(await B.get_ton_rub() or 0)
    spt = await stars_per_ton(p)
    pq = {}
    for n in (100, 500, 1000):
        try:
            pq[n] = ton((await quote(p, "stars", n))["charge"])
        except ValueError:
            pq[n] = None
    prem = {}
    for m in PREMIUM_MONTHS:
        try:
            prem[m] = ton((await quote(p, "premium", m))["charge"])
        except ValueError:
            prem[m] = None
    d0 = int(B.datetime.datetime.now(B.MSK).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    days = []
    for i in range(29, -1, -1):
        a = d0 - i * 86400
        st = _stats(p["id"], a, a + 86400)
        days.append({"d": B.datetime.datetime.fromtimestamp(a, B.MSK).strftime("%d.%m"), "orders": st["orders"], "stars": st["stars"],
                     "spent": st["spent_rub"], "revenue": st["revenue_rub"] or 0, "profit": st["profit_rub"] or 0})
    keys = [{"id": k[0], "prefix": k[1], "name": k[2], "created": k[3], "last": k[4], "revoked": k[5]}
            for k in qa("SELECT id, prefix, name, created_at, last_used_at, revoked_at FROM api_keys WHERE partner_id = ? ORDER BY id DESC", (p["id"],))]
    hooks = [{"event": h[0], "order": h[1], "code": h[2], "error": h[3], "ms": h[4], "ts": h[5]}
             for h in qa("SELECT event, order_id, code, error, ms, ts FROM api_hooks WHERE partner_id = ? ORDER BY id DESC LIMIT 15", (p["id"],))]
    deps = [{"id": x[0], "amount": ton(x[1]), "credited": ton(x[2]) if x[2] is not None else None, "fee": ton(x[3]) if x[3] else 0, "status": x[4], "created": x[5], "paid": x[6], "url": x[7],
             "asset": x[8] or "TON", "asset_amount": x[9], "usd_rate": x[10]}
            for x in qa("SELECT id, amount, credited, fee, status, created_at, paid_at, pay_url, asset, asset_amount, usd_rate FROM api_deposits WHERE partner_id = ? AND status NOT IN ('creating', 'error') ORDER BY id DESC LIMIT 20", (p["id"],))]
    usd = await ton_usd()
    pend = q1("SELECT COUNT(*), COALESCE(SUM(charge), 0) FROM api_orders WHERE partner_id = ? AND status IN ('queued', 'processing', 'checking')", (p["id"],))
    return {"bot": p["bot_username"], "fee_pct": p["fee_pct"], "rate_min": p["rate_min"], "status": p["status"],
            "balance_ton": ton(p["balance"]), "balance_rub": round(ton(p["balance"]) * rate, 2), "stars_est": int(ton(p["balance"]) * spt), "stars_per_ton": round(spt, 1),
            "ton_rub": rate, "min_deposit": API_MIN_DEPOSIT, "ton_usd": usd, "min_usdt": usdt_min(usd), "price": {"stars": pq, "premium": prem}, "period": period, "periods": [[k, n] for k, n in PERIODS.items()],
            "stats": _stats(p["id"], _since(period)), "all": _stats(p["id"], 0), "days": days, "keys": keys,
            "webhook": {"url": p["webhook_url"], "secret": p["webhook_secret"]}, "hooks": hooks, "deposits": deps,
            "in_work": {"n": pend[0], "ton": ton(pend[1])}, "docs": site_url() + "docs-api"}


def orders_page(pid: int, status: str = "", q: str = "", page: int = 0, per: int = 20) -> dict:
    where, args = ["partner_id = ?"], [pid]
    if status in ("done", "failed"):
        where.append("status = ?"); args.append(status)
    elif status == "work":
        where.append("status IN ('queued', 'processing', 'checking')")
    if q:
        where.append("(ext_id LIKE ? OR recipient LIKE ? OR CAST(id AS TEXT) = ?)"); args += [f"%{q}%", f"%{q}%", q.lstrip("#")]
    w = " AND ".join(where)
    found = q1(f"SELECT COUNT(*) FROM api_orders WHERE {w}", tuple(args))[0]
    pages = max(1, -(-found // per))
    page = max(0, min(page, pages - 1))
    rows = qa(f"SELECT {', '.join(O_COLS)} FROM api_orders WHERE {w} ORDER BY id DESC LIMIT ? OFFSET ?", (*args, per, page * per))
    out = []
    for r in rows:
        o = _o(r)
        j = order_json(o)
        j["spent_rub"] = round(o["charge"] / NANO * o["rate_rub"], 2) if o["rate_rub"] else None
        j["profit_rub"] = round(o["sale_rub"] - j["spent_rub"], 2) if o["sale_rub"] is not None and j["spent_rub"] is not None else None
        j["internal"] = o["status"]
        out.append(j)
    return {"rows": out, "found": found, "page": page, "pages": pages, "per": per}


def admin_list() -> list:
    rate = float(B._setting("last_ton_rub", 0) or 0)
    out = []
    for row in qa(f"SELECT {', '.join(P_COLS)} FROM api_partners ORDER BY id DESC"):
        p = _p(row)
        a, m = _stats(p["id"], 0), _stats(p["id"], int(time.time()) - 30 * 86400)
        prof = q1("SELECT COALESCE(SUM(charge * rate_rub - COALESCE(real_cost, cost) * COALESCE(cost_rate, rate_rub)), 0) FROM api_orders WHERE partner_id = ? AND status = 'done'", (p["id"],))[0] / NANO
        keys = q1("SELECT COUNT(*) FROM api_keys WHERE partner_id = ? AND revoked_at IS NULL", (p["id"],))[0]
        last = q1("SELECT MAX(created_at) FROM api_orders WHERE partner_id = ?", (p["id"],))[0]
        out.append({"id": p["id"], "owner": B.user_tag(p["owner_id"]), "owner_id": p["owner_id"], "bot": p["bot_username"], "fee": p["fee_pct"], "rate": p["rate_min"],
                    "status": p["status"], "balance": ton(p["balance"]), "balance_rub": round(ton(p["balance"]) * rate), "created": p["created_at"],
                    "orders": a["orders"], "stars": a["stars"], "turnover_ton": a["spent_ton"], "turnover_rub": a["spent_rub"], "deposits": a["deposits_ton"],
                    "orders30": m["orders"], "turnover30_rub": m["spent_rub"], "our_profit": round(prof, 2), "failed": a["failed"],
                    "keys": keys, "webhook": bool(p["webhook_url"]), "last": last})
    return out


def brief(uid: int):
    """для профиля мини-аппа и сайта: есть ли у человека API-партнёр, баланс и сколько звёзд хватит"""
    p = partner_of(uid)
    if not p:
        return None
    return {"bot": p["bot_username"], "balance_ton": ton(p["balance"]), "status": p["status"], "min_deposit": API_MIN_DEPOSIT, "_p": p}
