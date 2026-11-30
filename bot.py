import asyncio
import math
import sys
import webapp_api
import partners
import api_partners
import gzip
import shutil
import logging
import uuid
import os
import base64
import sqlite3
import time
import datetime
import random
import re
import html
import aiohttp
from types import SimpleNamespace
from aiogram import Bot, Dispatcher, F, types
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.storage.base import BaseStorage, StorageKey, StateType
import json
import contextvars
from collections import deque, defaultdict
import hashlib, hmac
from aiogram.fsm.state import StatesGroup, State
from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, BufferedInputFile, FSInputFile, LabeledPrice, PreCheckoutQuery, WebAppInfo
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramNetworkError, TelegramRetryAfter, TelegramServerError
from aiogram.client.session.aiohttp import AiohttpSession
from yookassa import Configuration, Payment
from yookassa.domain.exceptions import NotFoundError
import yookassa.client
import functools
from concurrent.futures import ThreadPoolExecutor
import requests
from fragment_api.exceptions import RateLimitError, FragmentAPIError, FragmentServiceError, InvalidResponseError, QueueTimeoutError, AuthenticationError, InsufficientBalanceError, UserNotFoundError, ValidationError
from dotenv import load_dotenv

# неофициальный клиент для fragment
from fragment_api import FragmentAPIClient 

load_dotenv()

BOT_TOKEN = os.getenv("BOT_TOKEN")
BOT_USERNAME = os.getenv("BOT_USERNAME")
YOO_SHOP_ID = os.getenv("YOO_SHOP_ID")
YOO_SECRET = os.getenv("YOO_SECRET_KEY")
FRAGMENT_SEED = os.getenv("FRAGMENT_SEED")
WALLET_ADDRESS = os.getenv("WALLET_ADDRESS", "")
# KYC-режим fragment (комиссия api 0% вместо 0.25%): куки и localStorage верифицированного аккаунта fragment.com в base64-json
FRAGMENT_COOKIES = (os.getenv("FRAGMENT_COOKIES") or "").strip() or None
FRAGMENT_LOCAL_STORAGE = (os.getenv("FRAGMENT_LOCAL_STORAGE") or "").strip() or None
KYC_ACTIVE = bool(FRAGMENT_COOKIES)
# Platega (крипта и иностранные карты): включается автоматически, когда в .env заполнены оба поля
PLATEGA_MERCHANT_ID = (os.getenv("PLATEGA_MERCHANT_ID") or "").strip()
PLATEGA_SECRET = (os.getenv("PLATEGA_SECRET") or "").strip()
PLATEGA_ENABLED = bool(PLATEGA_MERCHANT_ID and PLATEGA_SECRET)
# иностранная карта (метод 12) требует EUR-баланс мерчанта в platega — включать PLATEGA_CARD=1 в .env, когда он настроен
PLATEGA_CARD_ENABLED = PLATEGA_ENABLED and os.getenv("PLATEGA_CARD", "0") == "1"
PLATEGA_URL = "https://app.platega.io"
CRYPTOBOT_TOKEN = (os.getenv("CRYPTOBOT_TOKEN") or "").strip()          # Crypto Pay API token из @CryptoBot → Crypto Pay → My Apps
CRYPTOBOT_ENABLED = bool(CRYPTOBOT_TOKEN)
CRYPTOBOT_URL = "https://testnet-pay.crypt.bot/api" if os.getenv("CRYPTOBOT_TESTNET") == "1" else "https://pay.crypt.bot/api"

OFFER_URL = os.getenv("OFFER_URL", "https://google.com")
POLICY_URL = os.getenv("POLICY_URL", "https://google.com")

# Канал для обязательной подписки
CHANNEL_USERNAME = "@grace_stars"
CHANNEL_URL = "https://t.me/grace_stars"

# ID админов, группы для логов и топиков
ADMIN_IDS = [int(id.strip()) for id in os.getenv("ADMIN_IDS", "").split(",") if id.strip().isdigit()]
LOG_GROUP_ID = os.getenv("LOG_GROUP_ID")

# топики группы логов (владелец, 22.10.2026): отчеты — отдельно, события — отдельно, вся остальная админ-информация — в «инфо».
# переменная TOPIC_MAIN в .env (4) теперь — топик только для отчетов; в коде TOPIC_MAIN = админ-инфо
TOPIC_REPORTS = int(os.getenv("TOPIC_MAIN", 0)) or None          # 4 — только дневной/месячный отчет и бэкап базы
TOPIC_MAIN = int(os.getenv("TOPIC_INFO", 1706)) or None           # 1706 — вся остальная админ-информация
TOPIC_EVENTS = int(os.getenv("TOPIC_EVENTS", 1704)) or None       # 1704 — логи событий: золотой час, головоломка, турнир, цель недели
TOPIC_API = int(os.getenv("TOPIC_API", 2035)) or None            # 2035 — всё про API-партнёров: создание, пополнения, сбои выдачи, удаление (25.10.2026)
TOPIC_BUY = int(os.getenv("TOPIC_BUY", 0)) or None
TOPIC_ROULETTE = int(os.getenv("TOPIC_ROULETTE", 0)) or None
TOPIC_UNPAID = int(os.getenv("TOPIC_UNPAID", 0)) or None
TOPIC_PROMO = int(os.getenv("TOPIC_PROMO", 0)) or None
TOPIC_REF = int(os.getenv("TOPIC_REF", 0)) or None
TOPIC_GIFT = int(os.getenv("TOPIC_GIFT", 0)) or None
TOPIC_ACH = int(os.getenv("TOPIC_ACH", 446)) or None   # логи достижений

# ID подарка (Telegram Gifts)
GIFT_BEAR_ID = os.getenv("GIFT_BEAR_ID", "5170233102089322756")

Configuration.account_id = YOO_SHOP_ID
Configuration.secret_key = YOO_SECRET
# у sdk юkassa таймаут запроса по умолчанию 1800 с (30 минут) и 3 повтора: один зависший запрос (сбой dns/сети) держал поток полчаса.
# 13.10.2026 из-за этого опрос оплат встал, и оплаченный заказ #223 выдали через 256 с — когда клиент сам нажал «проверить»
Configuration.timeout = 8
Configuration.max_attempts = 2
# 12.11.2026: но Configuration.timeout в сам запрос не попадает — sdk зовет session.request без timeout (число идет только в паузу между
# повторами). связь отсюда с юkassa временами «глотает» tls-рукопожатие, и такой запрос висел ~15 мин, пока не сдастся ядро. опрос оплат
# бросал его через 12 с и спрашивал снова — каждый раз новым потоком общего пула asyncio (12 потоков). за 15–20 минут пул занимался целиком,
# и вставало всё, что идет через потоки, вместе с dns для telegram: бот переставал отвечать, мини-апп не грузил цены — помогал только перезапуск
YOO_HTTP_TIMEOUT = (5, 15)   # с: соединение вместе с tls-рукопожатием / ожидание ответа
_yk_get_session = yookassa.client.ApiClient.get_session

def _yk_session_with_timeout(self):
    s = _yk_get_session(self)
    s.request = functools.partial(s.request, timeout=YOO_HTTP_TIMEOUT)
    return s

yookassa.client.ApiClient.get_session = _yk_session_with_timeout
# у запросов к юkassa свой пул потоков: даже если она снова зависнет, общий пул (dns для telegram, fragment, бэкапы) останется свободен
YK_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="yookassa")

async def yk_thread(fn, *args):
    try:
        return await asyncio.get_running_loop().run_in_executor(YK_POOL, functools.partial(fn, *args))
    except AttributeError as e:
        # sdk читает response.status_code даже при сетевом сбое, когда http-ответа нет.
        original = e.__context__
        if isinstance(original, requests.RequestException) and original.response is None:
            raise original from None
        raise

def _net_retry_safe(api_method: str, err_text: str) -> bool:
    """можно ли повторить запрос после сетевой ошибки, не рискуя дублем. «не удалось соединиться» — запрос до telegram не доходил, повтор безопасен
    для любого метода; таймаут и обрыв посреди запроса неоднозначны (сообщение могло уйти), поэтому повторяем только методы без побочных эффектов
    (правка, чтение, ответ на кнопку, удаление)"""
    t = err_text.lower()
    if "cannot connect" in t or "connectorerror" in t or "name or service" in t or "temporary failure" in t:
        return True
    return api_method.lower().startswith(("edit", "get", "answer", "delete", "setchat", "setmy"))

class RetrySession(AiohttpSession):
    """лимит telegram (429 «retry after N») — это отказ без выполнения запроса, поэтому его безопасно повторить после паузы.
    без этого при наплыве клиентов ответы бота молча терялись бы: aiogram сам 429 не повторяет.
    так же повторяем короткие сбои сети до telegram (сброс соединения, таймаут) — до 3 попыток, если повтор безопасен (_net_retry_safe)"""
    _poll_since = 0.0
    _poll_failures = 0

    async def _get_updates(self, bot, method):
        started = time.time()
        try:
            # aiogram сам повторяет polling с backoff; даем запас сверх времени long polling.
            updates = await super().make_request(bot, method, timeout=(method.timeout or 0) + 10)
        except (TelegramNetworkError, TelegramServerError):
            if not self._poll_failures:
                self._poll_since = started
            self._poll_failures += 1
            raise
        except TelegramRetryAfter as e:
            await asyncio.sleep(e.retry_after)
            raise
        if self._poll_failures:
            since, failures = self._poll_since, self._poll_failures
            self._poll_since, self._poll_failures = 0.0, 0
            now = time.time()
            if now - since >= POLL_DOWN_REPORT:
                asyncio.create_task(_poll_down_note(since, now, failures))
        return updates

    async def make_request(self, bot, method, timeout=None):
        name = getattr(method, "__api_method__", type(method).__name__)
        if name == "getUpdates":
            return await self._get_updates(bot, method)
        for attempt in range(3):
            try:
                return await super().make_request(bot, method, timeout)
            except TelegramRetryAfter as e:
                if attempt == 2 or e.retry_after > 20:
                    raise
                logging.warning(f"telegram 429 на {type(method).__name__}: ждем {e.retry_after} с и повторяем")
                await asyncio.sleep(e.retry_after + 0.3)
            except TelegramNetworkError as e:
                if attempt == 2 or not _net_retry_safe(name, str(e)):
                    raise
                logging.info(f"сеть до telegram на {name}: {e} — повтор {attempt + 1}")
                await asyncio.sleep(0.7 * (attempt + 1))

_main_bot = Bot(token=BOT_TOKEN, session=RetrySession(), default=DefaultBotProperties(parse_mode=ParseMode.HTML))

# --- партнерские боты (24.10.2026, partners.py): тот же grace под брендом партнера. CUR_PB — id партнерского бота, в контексте которого
# идет работа (запрос мини-аппа с X-Pb, выдача заказа из такого бота, обработчик партнерского бота). Сообщения ЛЮДЯМ (chat_id > 0),
# отправленные через общий `bot`, в этом контексте уходят от партнерского бота: человек мог не запускать grace, и написать ему может только тот бот.
# группы логов (chat_id < 0) и каналы (@…) всегда идут от основного бота
CUR_PB: contextvars.ContextVar = contextvars.ContextVar("CUR_PB", default=None)
_pb_bots: dict = {}   # id бота -> aiogram.Bot (заполняет partners.py)

_TG_EMOJI_RX = re.compile(r"<tg-emoji[^>]*>(.*?)</tg-emoji>", re.S)
_BRAND_RX = re.compile(r"\bgrace(?!\s*plus)(?:\s+stars)?\b", re.I)

def plain_emoji(text):
    """кастомные эмодзи — только у основного бота (у партнерских ботов их нет): оставляем обычный символ-заглушку"""
    return _TG_EMOJI_RX.sub(r"\1", text) if isinstance(text, str) else text

def _pb_markup(kb, pb: int):
    """кнопки для партнерского бота: без кастомных иконок, ссылки мини-аппа — с меткой партнера (иначе вход не пройдет)"""
    if not isinstance(kb, InlineKeyboardMarkup):
        return kb
    rows = []
    for row in kb.inline_keyboard:
        r2 = []
        for b in row:
            upd = {"icon_custom_emoji_id": None, "style": None}
            if b.url and f"t.me/{BOT_USERNAME}" in b.url:
                upd["url"] = b.url.replace(f"t.me/{BOT_USERNAME}", f"t.me/{(pb_row(pb) or {}).get('username') or BOT_USERNAME}")
            if b.web_app and b.web_app.url:
                u = b.web_app.url
                upd["web_app"] = WebAppInfo(url=u + ("&" if "?" in u else "?") + f"pb={pb}")
            r2.append(b.model_copy(update=upd))
        rows.append(r2)
    return InlineKeyboardMarkup(inline_keyboard=rows)

async def _pb_send(pbot, pb: int, name: str, a: tuple, kw: dict):
    kw = dict(kw)
    a = list(a)
    if name in ("send_photo", "send_animation", "send_video"):   # картинки grace партнеру не шлем — только текст
        name = "send_message"
        kw.pop("photo", None); kw.pop("animation", None); kw.pop("video", None)
        if len(a) > 1:
            a = a[:1]
        kw["text"] = kw.pop("caption", "") or "…"
    elif name == "edit_message_caption":
        name = "edit_message_text"
        kw["text"] = kw.pop("caption", "") or "…"
    r = pb_row(pb) or {}
    brand = r.get("name") or r.get("username") or "магазин"
    fix = lambda t: _BRAND_RX.sub(brand, plain_emoji(t)) if isinstance(t, str) else t   # «grace» в текстах — название партнера
    for k in ("text", "caption"):
        if k in kw:
            kw[k] = fix(kw[k])
    if name == "send_message" and len(a) > 1:
        a[1] = fix(a[1])
    if "reply_markup" in kw:
        kw["reply_markup"] = _pb_markup(kw["reply_markup"], pb)
    return await getattr(pbot, name)(*a, **kw)

class _RoutedBot:
    """общий `bot`: в контексте партнерского бота сообщения людям уходят от него, остальное — от основного"""
    def __getattr__(self, name):
        attr = getattr(_main_bot, name)
        if not asyncio.iscoroutinefunction(attr) or not CUR_PB.get():
            return attr
        async def call(*a, **kw):
            cid = kw.get("chat_id", a[0] if a else None)
            if isinstance(cid, int) and cid > 0:
                pb = CUR_PB.get()   # партнерским людям сообщения уходят только из контекста их бота (свои проходы планировщиков, заказы)
                pbot = _pb_bots.get(pb) if pb else None
                if pbot is not None:
                    tok = CUR_PB.set(pb)
                    try:
                        return await _pb_send(pbot, pb, name, a, kw)
                    finally:
                        CUR_PB.reset(tok)
            return await attr(*a, **kw)
        return call
    def __setattr__(self, k, v):
        setattr(_main_bot, k, v)
    async def __call__(self, method, request_timeout=None):
        return await _main_bot(method, request_timeout)

bot = _RoutedBot()

def pb_row(pb: int | None = None):
    """настройки партнерского бота (по умолчанию — текущего контекста)"""
    pb = pb if pb is not None else CUR_PB.get()
    if not pb:
        return None
    r = db_query("SELECT id, owner_id, username, name, markup, channel, welcome, status, COALESCE(theme, 'classic'), COALESCE(roulette_on, 1), "
                 "COALESCE(team_on, 0), COALESCE(team_goal, 1000) FROM partner_bots WHERE id = ?", (pb,), fetchone=True)
    return dict(zip(("id", "owner_id", "username", "name", "markup", "channel", "welcome", "status", "theme", "roulette_on", "team_on", "team_goal"), r)) if r else None

# «домашний» бот человека: через какой бот он сейчас ходит. уведомления без контекста (планировщики: рулетка доступна, напоминания,
# события, «скидка сгорит») уходят через него — человек из партнерского бота мог не запускать grace. ставится при действиях в
# партнерском боте/его мини-аппе, сбрасывается при действиях в grace
_pb_home: dict = {}

def pb_home_of(uid: int):
    if uid not in _pb_home:
        r = db_query("SELECT pb_home FROM users WHERE user_id = ?", (uid,), fetchone=True)
        _pb_home[uid] = (r[0] if r else None) or 0
        if len(_pb_home) > 50000:
            _pb_home.clear()
    return _pb_home.get(uid) or None

def set_pb_home(uid: int, pb):
    pb = pb or 0
    if pb_home_of(uid) == (pb or None):
        return
    db_query("UPDATE users SET pb_home = ? WHERE user_id = ?", (pb or None, uid), commit=True)
    _pb_home[uid] = pb

async def in_pbs(fn, *a):
    """выполнить проход (планировщика) в контексте каждого работающего партнерского бота: свои таблицы, сообщения — от его бота"""
    for pb in list(_pb_bots):
        tok = CUR_PB.set(pb)
        try:
            await fn(*a)
        except Exception as e:
            logging.error(f"{getattr(fn, '__name__', fn)} в партнерском боте {pb}: {e}")
        finally:
            CUR_PB.reset(tok)

def pb_mult(pb: int | None = None) -> float:
    """множитель цены партнерского бота: его наценка сверху нашей цены (наша маржа не меняется)"""
    r = pb_row(pb)
    return 1 + max(0.0, float(r["markup"] or 0)) / 100.0 if r else 1.0

_bg_tasks: set = set()
_orig_create_task = asyncio.create_task

def _create_task_keep_ref(coro, **kw):
    t = _orig_create_task(coro, **kw)
    _bg_tasks.add(t)
    t.add_done_callback(_bg_tasks.discard)
    return t

asyncio.create_task = _create_task_keep_ref


class SQLiteStorage(BaseStorage):
    """FSM-хранилище в sqlite: состояния диалогов переживают перезагрузку бота"""
    def __init__(self, path: str = "data/database.db"):
        self.path = path
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with sqlite3.connect(self.path) as c:
            c.execute("CREATE TABLE IF NOT EXISTS fsm (k TEXT PRIMARY KEY, state TEXT, data TEXT)")

    @staticmethod
    def _k(key: StorageKey) -> str:
        return f"{key.bot_id}:{key.chat_id}:{key.user_id}:{key.thread_id}:{key.destiny}"

    def _exec(self, q, args=(), fetch=False):
        with sqlite3.connect(self.path) as c:
            cur = c.execute(q, args)
            return cur.fetchone() if fetch else None

    async def set_state(self, key: StorageKey, state: StateType = None) -> None:
        st = state.state if hasattr(state, "state") else state
        k = self._k(key)
        self._exec("INSERT OR IGNORE INTO fsm (k, state, data) VALUES (?, NULL, '{}')", (k,))
        self._exec("UPDATE fsm SET state = ? WHERE k = ?", (st, k))

    async def get_state(self, key: StorageKey):
        row = self._exec("SELECT state FROM fsm WHERE k = ?", (self._k(key),), fetch=True)
        return row[0] if row else None

    async def set_data(self, key: StorageKey, data) -> None:
        k = self._k(key)
        self._exec("INSERT OR IGNORE INTO fsm (k, state, data) VALUES (?, NULL, '{}')", (k,))
        self._exec("UPDATE fsm SET data = ? WHERE k = ?", (json.dumps(dict(data), ensure_ascii=False, default=str), k))

    async def get_data(self, key: StorageKey):
        row = self._exec("SELECT data FROM fsm WHERE k = ?", (self._k(key),), fetch=True)
        return json.loads(row[0]) if row and row[0] else {}

    async def close(self) -> None:
        pass

dp = Dispatcher(storage=SQLiteStorage())

MIN_STARS, MAX_STARS = 50, 50000
MIN_TOPUP, MAX_TOPUP = 50, 50000
USERNAME_RE = re.compile(r"^@[A-Za-z][A-Za-z0-9_]{4,31}$")

def block_reason(user_id: int):
    """причина блокировки или None, если юзер не заблокирован. блокировка grace действует и в партнерских ботах — читаем всегда таблицу grace"""
    tok = CUR_PB.set(None)
    try:
        row = db_query("SELECT blocked, block_reason FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    finally:
        CUR_PB.reset(tok)
    return (row[1] or "не указана") if row and row[0] else None

_block_notice: dict[int, float] = {}

def parse_int(text: str | None, lo: int, hi: int):
    """только обычные цифры 0-9 (str.isdigit пропускает «²» и т.п.), в пределах [lo, hi]"""
    t = (text or "").strip()
    if not (t.isascii() and t.isdigit()) or len(t) > 9:
        return None
    v = int(t)
    return v if lo <= v <= hi else None

from aiogram import BaseMiddleware
ADMIN_CB_PREFIXES = ("pzt_", "admin_", "rk_", "rh_", "promo_", "comp_", "fund_target_", "ucard_", "pb_", "cfg_", "fl_", "bc_filter_", "bc_btn_", "bc_style_", "bc_confirm")

_anim_ctx = contextvars.ContextVar("anim_ctx", default=True)  # False — экран админки: без анимации

class SecurityMiddleware(BaseMiddleware):
    """1) админские колбэки/состояния: владельцам (ADMIN_IDS) всё, сотрудникам — по праву их роли (CB_PERMS/STATE_PERMS), остальным нет;
    2) действия сотрудников, меняющие данные, пишутся в журнал; 3) простой антифлуд на пользователя"""
    def __init__(self):
        self.hits: dict[int, list[float]] = {}

    async def __call__(self, handler, event, data):
        user = getattr(event, "from_user", None)
        if user and not user.is_bot:
            sync_username(user.id, user.username, user.first_name)
        raw_state_ctx = data.get("raw_state") or ""
        cb_data = (event.data or "") if isinstance(event, types.CallbackQuery) else ""
        state_name = raw_state_ctx.split(":", 1)[1] if raw_state_ctx.startswith(("AdminStates:", "PromoCreate:")) else ""
        is_admin_ctx = cb_data.startswith(ADMIN_CB_PREFIXES) or bool(state_name)
        _anim_ctx.set(not is_admin_ctx)
        if user and user.id not in ADMIN_IDS:
            role = role_of(user.id)
            if role is None:
                reason = block_reason(user.id)
                if reason is not None:
                    msg = f"ваш аккаунт заблокирован. причина: {reason}"
                    if isinstance(event, types.CallbackQuery):
                        await event.answer(msg[:190], show_alert=True)
                    elif isinstance(event, types.Message) and time.time() - _block_notice.get(user.id, 0) > 60:
                        _block_notice[user.id] = time.time()
                        try: await event.answer(msg)
                        except Exception: pass
                    return
            now = time.time()
            h = [t for t in self.hits.get(user.id, []) if now - t < 10]
            h.append(now)
            self.hits[user.id] = h
            if len(self.hits) > 5000:
                self.hits = {k: v for k, v in self.hits.items() if v and now - v[-1] < 10}
            if len(h) > 25:
                return  # флуд — молча игнорируем
            if is_admin_ctx:
                if role is not None:
                    need = cb_perm(cb_data) if cb_data else STATE_PERMS.get(state_name, "danger")
                    if need == "*" or need in ROLES[role][2]:
                        pass   # у роли есть право — идем дальше (журнал ниже)
                    else:
                        logging.warning(f"сотрудник {user.id} ({role}) без права «{need}»: {cb_data or raw_state_ctx}")
                        audit(user.id, "отказано: нет права «" + need + "»", cb_data or raw_state_ctx, "", "бот", "отказ")
                        if isinstance(event, types.CallbackQuery):
                            await event.answer(f"у вашей роли нет доступа ({PERMS.get(need, need)})", show_alert=True)
                        elif isinstance(event, types.Message):
                            try: await event.answer("у вашей роли нет доступа к этому действию")
                            except Exception: pass
                        return
                else:
                    logging.warning(f"попытка доступа к админке: {user.id} ({getattr(event, 'data', None)})")
                    if isinstance(event, types.CallbackQuery):
                        await event.answer("нет доступа", show_alert=True)
                    return
        # журнал: кнопки, меняющие данные, и завершающие шаги ввода (владельцы тоже — журнал общий)
        if user and is_staff(user.id):
            try:
                if cb_data:
                    label = cb_audit_label(cb_data)
                    if label: audit(user.id, label, cb_data, "", "бот")
                elif state_name in STATE_AUDIT and isinstance(event, types.Message):
                    extra = ""
                    st = data.get("state")
                    if st is not None:
                        d = await st.get_data()
                        extra = ", ".join(f"{k}={v}" for k, v in d.items() if isinstance(v, (int, float, str)) and len(str(v)) <= 40)
                    audit(user.id, STATE_AUDIT[state_name], extra[:80], (event.text or event.caption or "")[:300], "бот")
            except Exception as e:
                logging.error(f"audit middleware: {e}")
        return await handler(event, data)

dp.message.middleware(SecurityMiddleware())
dp.callback_query.middleware(SecurityMiddleware())
STARTUP_TS = int(time.time())
caught_up_start = set()
LOW_STARS_LIMIT = 50
LOW_WALLET_STARS = 700   # кошелька хватает меньше чем на столько ⭐ — режим низкого баланса: наценка 30% (было 200, владелец 25.10.2026)
GIFT_AUTOTOPUP = 0      # 1 — когда звезд у бота мало, сам купить их на аккаунт админа и прислать счет на пополнение (выключено: тратит TON без подтверждения)
GIFT_TOPUP_STARS = 100  # сколько звезд покупать за раз
GIFT_TOPUP_GAP = 6 * 3600   # не чаще раза в 6 часов
WATCH_WIDE = True  # True — следующий проход вотчера проверяет счета за 3 дня (после старта и после паузы)
fragment_client = FragmentAPIClient()
# покупка premium в fragment-api — один синхронный запрос, ответ приходит только после самой покупки (40–90+ с);
# стандартные 30 с обрывали ожидание, а покупка у них продолжалась и списывала TON
PREMIUM_HTTP_TIMEOUT = 240.0
fragment_client_premium = FragmentAPIClient(timeout=PREMIUM_HTTP_TIMEOUT)

# общий ограничитель частоты запросов к fragment-api (все клиенты и потоки): не чаще одного запроса в FRAG_MIN_GAP секунд.
# несколько одновременных выдач опрашивают очередь параллельно — без ограничителя их запросы складываются и сервис отвечает RATE_LIMIT_EXCEEDED
FRAG_MIN_GAP = 0.6
_frag_gate = {"lock": __import__("threading").Lock(), "next": 0.0, "ok_ts": 0.0}

def _throttle_fragment(client):
    orig = client._request
    def _request(*a, **k):
        with _frag_gate["lock"]:
            now = time.time()
            at = max(now, _frag_gate["next"])
            _frag_gate["next"] = at + FRAG_MIN_GAP
        if at > now:
            time.sleep(at - now)
        res = orig(*a, **k)
        _frag_gate["ok_ts"] = time.time()   # сервис ответил без ошибки — отдельная проверка здоровья пока не нужна
        return res
    client._request = _request

_throttle_fragment(fragment_client)
_throttle_fragment(fragment_client_premium)

# Глобальная блокировка для защиты от двойного начисления при одновременной авто- и ручной проверке
payment_locks = set()

class Order(StatesGroup):
    amount = State()
    recipient = State()
    final_price = State()
    prem_recipient = State()
    
class TopUp(StatesGroup):
    amount = State()

class AdminStates(StatesGroup):
    new_price = State()
    new_markup = State()
    broadcast_msg = State()
    bc_filter = State()
    bc_btn_choice = State()
    bc_custom_text = State()
    bc_custom_url = State()
    bc_btn_style = State()
    bc_confirm = State()
    reset_roulette_user = State()
    fund_bot_amount = State()
    fund_bot_target = State()
    gift_user_id = State()
    gift_text = State()
    add_balance_user = State()
    add_balance_amount = State()
    comp_price = State()
    flash_title = State()
    flash_pct = State()
    flash_hours = State()
    cfg_value = State()
    cfg_hours = State()
    cfg_roul_chance = State()
    cfg_roul_add = State()
    user_search = State()
    user_msg = State()
    user_block_reason = State()
    user_warn_reason = State()

class PriceAlert(StatesGroup):
    threshold = State()

class PromoCreate(StatesGroup):
    ptype = State()
    pval = State()
    puses = State()
    deadline = State()
    code = State()
    add_uses_amount = State()

# --- база данных (sqlite) ---

def init_db():
    os.makedirs("data", exist_ok=True)
    api_partners.init_tables()   # таблицы API для партнёров (api_partners.py)
    conn = sqlite3.connect("data/database.db")
    cursor = conn.cursor()
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS users (
            user_id INTEGER PRIMARY KEY,
            username TEXT,
            balance REAL DEFAULT 0,
            orders_count INTEGER DEFAULT 0,
            stars_bought INTEGER DEFAULT 0,
            referrer_id INTEGER,
            referrals_count INTEGER DEFAULT 0
        )
    """)
    try: cursor.execute("ALTER TABLE users ADD COLUMN total_spent REAL DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN discount REAL DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: 
        cursor.execute("ALTER TABLE users ADD COLUMN created_at INTEGER DEFAULT 0")
        cursor.execute("UPDATE users SET created_at = ? WHERE created_at = 0", (int(time.time()),))
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN last_pay_method TEXT")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN roulette_notified INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN roulette_day INTEGER DEFAULT 0")     # день (гггг-мм-дд по мск числом) последнего бесплатного спина
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN roulette_slots TEXT")   # grace plus: время бесплатных спинов за последние 24 ч (json-список)
    except Exception: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN roulette_day_n INTEGER DEFAULT 0")   # сколько бесплатных спинов сделано в этот день (у grace plus до двух)
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN discount_notified INTEGER DEFAULT 0")   # discount_expires, о котором уже напомнили
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN last_roulette_spin INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN fast_buy INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT
        )
    """)
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS promocodes (
            code TEXT PRIMARY KEY,
            type TEXT,
            value REAL,
            uses_left INTEGER,
            used_count INTEGER DEFAULT 0
        )
    """)
    try: cursor.execute("ALTER TABLE promocodes ADD COLUMN used_count INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE promocodes ADD COLUMN deleted_at INTEGER")
    except sqlite3.OperationalError: pass
    for col in ("pb_id INTEGER", "expires_at INTEGER", "disc_hours INTEGER", "created_at INTEGER", "deactivated_at INTEGER"):
        try: cursor.execute(f"ALTER TABLE promocodes ADD COLUMN {col}")
        except sqlite3.OperationalError: pass
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            amount_rub REAL,
            stars INTEGER,
            created_at INTEGER
        )
    """)
    
    try: cursor.execute("ALTER TABLE transactions ADD COLUMN recipient TEXT")
    except sqlite3.OperationalError: pass
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS star_costs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            stars INTEGER,
            cost_rub REAL,
            created_at INTEGER
        )
    """)
    try: cursor.execute("ALTER TABLE star_costs ADD COLUMN free INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE star_costs ADD COLUMN usdt REAL")   # 02.11.2026: выдача оплачена fragment в USDT — сколько USDT ушло (NULL — в TON)
    except sqlite3.OperationalError: pass
    # 11.11.2026: cost_rub — по курсу, по которому TON/USDT реально куплен (в прибыль); cost_mkt_rub — по курсу «как в цене» (рынок + переплата обменнику),
    # разница — курсовая. ton/usdt — сколько ушло на выдачу (у оплаты в USDT ton — газ), rate/usdt_rate — каким курсом закупки посчитан cost_rub
    for _ddl in ("ton REAL", "rate REAL", "usdt_rate REAL", "cost_mkt_rub REAL"):
        try: cursor.execute("ALTER TABLE star_costs ADD COLUMN " + _ddl)
        except sqlite3.OperationalError: pass
    
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            payment_id TEXT,
            user_id INTEGER,
            amount_rub REAL,
            stars INTEGER,
            recipient TEXT,
            pay_type TEXT,
            status TEXT DEFAULT 'pending',
            created_at INTEGER,
            unpaid_logged INTEGER DEFAULT 0,
            chat_id INTEGER DEFAULT 0,
            msg_id INTEGER DEFAULT 0
        )
    """)
    try:
        cursor.execute("ALTER TABLE orders ADD COLUMN unpaid_logged INTEGER DEFAULT 0")
        cursor.execute("UPDATE orders SET unpaid_logged = 1 WHERE created_at < ?", (int(time.time()) - 900,))
    except sqlite3.OperationalError:
        pass
    try: cursor.execute("ALTER TABLE orders ADD COLUMN chat_id INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE orders ADD COLUMN msg_id INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE orders ADD COLUMN balance_part REAL DEFAULT 0")  # оплата «баланс + доплата»: столько списать с баланса при оплате счета (счет — на остаток)
    except sqlite3.OperationalError: pass
    for _ddl in ("users ADD COLUMN bonus_stars INTEGER DEFAULT 0",          # приз рулетки «+N ⭐ к следующей покупке»: ждут покупки
                 "orders ADD COLUMN bonus_stars INTEGER DEFAULT 0",         # сколько бонусных звезд ушло с этим заказом (в кошельке сумма больше)
                 "transactions ADD COLUMN bonus_stars INTEGER DEFAULT 0",
                 "promocodes ADD COLUMN owner_id INTEGER",                  # промокод «для друга» из рулетки: чей он
                 "promocodes ADD COLUMN new_only INTEGER DEFAULT 0"):       # только тем, кто еще не покупал
        try: cursor.execute("ALTER TABLE " + _ddl)
        except Exception: pass
    for _t in ("orders", "transactions"):   # из чего сложилась цена заказа на момент покупки (json): для карточки «почему такая цена»
        try: cursor.execute(f"ALTER TABLE {_t} ADD COLUMN price_info TEXT")
        except Exception: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN gift_alerts INTEGER DEFAULT 0")  # устарело: радар теперь шлет всем
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN home_mode TEXT")  # 'lite' — без rich-сообщений, черновиков и live-правок (на части клиентов android/windows они роняют telegram)
    except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE orders ADD COLUMN via TEXT")  # 'miniapp' — заказ из мини-аппа, иначе бот
    except sqlite3.OperationalError: pass

    for col in ("streak_count INTEGER DEFAULT 0", "streak_last TEXT", "bonus_spins INTEGER DEFAULT 0", "discount_expires INTEGER"):
        try: cursor.execute(f"ALTER TABLE users ADD COLUMN {col}")
        except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE transactions ADD COLUMN tx_hash TEXT")
    except sqlite3.OperationalError: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS price_alerts (user_id INTEGER PRIMARY KEY, threshold REAL, armed INTEGER DEFAULT 1, last_sent INTEGER DEFAULT 0)")
    try: cursor.execute("ALTER TABLE users ADD COLUMN discount_src TEXT")
    except sqlite3.OperationalError: pass
    for col in ("discount_pct REAL", "discount_src TEXT"):
        try: cursor.execute(f"ALTER TABLE orders ADD COLUMN {col}")
        except sqlite3.OperationalError: pass
    for col in ("blocked INTEGER DEFAULT 0", "block_reason TEXT", "blocked_at INTEGER"):
        try: cursor.execute(f"ALTER TABLE users ADD COLUMN {col}")
        except sqlite3.OperationalError: pass
    for col in ("paid_at INTEGER", "delivery_status TEXT", "resolved INTEGER DEFAULT 0", "resolution TEXT", "fail_reason TEXT", "pause_notified INTEGER DEFAULT 0", "pay_method TEXT"):
        try: cursor.execute(f"ALTER TABLE orders ADD COLUMN {col}")
        except sqlite3.OperationalError: pass
    for col in ("paid_at INTEGER", "deliver_sec REAL", "discount_pct REAL", "discount_src TEXT", "premium_months INTEGER", "log_msg_id INTEGER", "log_text TEXT", "balance_rub REAL DEFAULT 0"):
        try: cursor.execute(f"ALTER TABLE transactions ADD COLUMN {col}")
        except sqlite3.OperationalError: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS fragment_attempts (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, ok INTEGER, kind TEXT, sec REAL, err TEXT)")
    cursor.execute("CREATE TABLE IF NOT EXISTS flash_sales (id INTEGER PRIMARY KEY AUTOINCREMENT, title TEXT, pct REAL, segment TEXT, starts_at INTEGER, ends_at INTEGER, active INTEGER DEFAULT 1, notified INTEGER DEFAULT 0, created_by INTEGER, closed_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, step TEXT, ts INTEGER, meta TEXT)")
    try: cursor.execute("ALTER TABLE events ADD COLUMN via TEXT")  # 'miniapp' — событие из мини-аппа, NULL — бот
    except sqlite3.OperationalError: pass
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_step_ts ON events (step, ts)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_events_user ON events (user_id, ts)")
    cursor.execute("CREATE TABLE IF NOT EXISTS staff (user_id INTEGER PRIMARY KEY, role TEXT NOT NULL, granted_by INTEGER, granted_at INTEGER)")
    # предупреждения: WARN_LIMIT действующих — бан. снятое (revoked_at) не считается
    cursor.execute("CREATE TABLE IF NOT EXISTS user_warns (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, reason TEXT NOT NULL, admin_id INTEGER, created_at INTEGER, revoked_at INTEGER, revoked_by INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_warns_user ON user_warns (user_id)")
    cursor.execute("CREATE TABLE IF NOT EXISTS audit_log (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, actor_id INTEGER, actor_name TEXT, role TEXT, "
                   "action TEXT NOT NULL, target TEXT, details TEXT, src TEXT, result TEXT)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_ts ON audit_log (ts)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_log (actor_id, ts)")
    cursor.execute("CREATE TABLE IF NOT EXISTS funnel_nudges (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, kind TEXT, ts INTEGER)")
    # grace plus: подписка (до какого момента действует, привязанная карта, автопродление) и платежи за нее (отдельно от orders — это не заказ звезд)
    cursor.execute("CREATE TABLE IF NOT EXISTS plus_subs (user_id INTEGER PRIMARY KEY, until INTEGER NOT NULL DEFAULT 0, pm_id TEXT, card TEXT, auto INTEGER NOT NULL DEFAULT 0, "
                   "price REAL, started_at INTEGER, fails INTEGER NOT NULL DEFAULT 0, next_try INTEGER NOT NULL DEFAULT 0, cancelled_at INTEGER, renewals INTEGER NOT NULL DEFAULT 0, "
                   "warned_until INTEGER NOT NULL DEFAULT 0)")
    cursor.execute("CREATE TABLE IF NOT EXISTS plus_payments (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, payment_id TEXT UNIQUE, amount REAL, days INTEGER, "
                   "kind TEXT, status TEXT NOT NULL DEFAULT 'pending', created_at INTEGER, paid_at INTEGER)")
    try: cursor.execute("ALTER TABLE plus_payments ADD COLUMN auto INTEGER NOT NULL DEFAULT 1")   # 0 — клиент снял галочку «автоматически списывать»: карта не привязывается
    except sqlite3.OperationalError: pass
    # отложенные рассылки: что и когда отправить, статус и итог; scheduled_sent — кому уже отправлено (защита от повторов при перезапуске бота)
    cursor.execute("CREATE TABLE IF NOT EXISTS scheduled_posts (id INTEGER PRIMARY KEY AUTOINCREMENT, key TEXT UNIQUE, run_at INTEGER NOT NULL, status TEXT NOT NULL DEFAULT 'pending', "
                   "total INTEGER DEFAULT 0, sent INTEGER DEFAULT 0, blocked INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, skipped INTEGER DEFAULT 0, created_at INTEGER, finished_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS scheduled_sent (post_id INTEGER, user_id INTEGER, PRIMARY KEY (post_id, user_id))")
    # подарки от бота (мишка за первую покупку, призы рулетки, ручные): справочный учет стоимости (звезды с баланса бота); в чистую прибыль не входят
    cursor.execute("CREATE TABLE IF NOT EXISTS gift_costs (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, stars INTEGER, cost_rub REAL, created_at INTEGER, reason TEXT)")
    try: cursor.execute("ALTER TABLE gift_costs ADD COLUMN cost_mkt_rub REAL")   # 11.11.2026: подарок по курсу «как в цене» — для курсовой разницы
    except sqlite3.OperationalError: pass
    # пополнения звёзд бота (на подарки) владельцами из своего кармана: eande.dev пишет их в ДДС расходом (sync_grace_gifts),
    # бот задач E&E ставит @whokoncept задачу «перевести сумму» тому, кто платил (02.11.2026). rub_src: purchase — по его покупке в grace, estimate — оценка
    cursor.execute("CREATE TABLE IF NOT EXISTS bot_fundings (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, payer_id INTEGER, payer TEXT, stars INTEGER, "
                   "rub REAL, rub_src TEXT, purchase_stars INTEGER, charge_id TEXT UNIQUE)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_gift_costs_ts ON gift_costs (created_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_plus_pay_status ON plus_payments (status, created_at)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_plus_pay_user ON plus_payments (user_id, created_at)")
    try: cursor.execute("ALTER TABLE users ADD COLUMN source TEXT")
    except sqlite3.OperationalError: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS pay_urls (payment_id TEXT PRIMARY KEY, url TEXT)")
    cursor.execute("CREATE TABLE IF NOT EXISTS competitors (handle TEXT PRIMARY KEY, price REAL, updated_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS reminders (user_id INTEGER PRIMARY KEY, for_purchase_ts INTEGER, sent_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS suspicious_seen (user_id INTEGER PRIMARY KEY, flagged_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS balance_log (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, delta REAL, balance_after REAL, reason TEXT, meta TEXT, actor INTEGER, ts INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS balance_log_user ON balance_log (user_id, id)")
    cursor.execute("CREATE TABLE IF NOT EXISTS user_ips (user_id INTEGER, iph TEXT, first_ts INTEGER, last_ts INTEGER, hits INTEGER DEFAULT 1, PRIMARY KEY (user_id, iph))")
    cursor.execute("CREATE TABLE IF NOT EXISTS ref_holds (id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER, referee_id INTEGER, amount REAL, reason TEXT, created_at INTEGER, status TEXT DEFAULT 'pending', decided_by INTEGER, decided_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS risk_marks (user_id INTEGER PRIMARY KEY, keys TEXT, by INTEGER, ts INTEGER)")
    try: cursor.execute("ALTER TABLE ref_holds ADD COLUMN pb_id INTEGER")   # придержан в партнерском боте: начислять в его кошелек и делить с партнером
    except sqlite3.OperationalError: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS risk_seen (user_id INTEGER, key TEXT, ts INTEGER, PRIMARY KEY (user_id, key))")
    try: cursor.execute("ALTER TABLE users ADD COLUMN ref_frozen INTEGER DEFAULT 0")  # реферальные бонусы этому рефоводу придерживаются до решения админа
    except sqlite3.OperationalError: pass
    for column in ("ref_first_pct", "ref_next_pct"):
        try: cursor.execute(f"ALTER TABLE users ADD COLUMN {column} REAL")
        except sqlite3.OperationalError: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS live_home (chat_id INTEGER PRIMARY KEY, msg_id INTEGER, user_id INTEGER, is_admin INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS tickets (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, thread_id INTEGER, status TEXT DEFAULT 'open', created_at INTEGER, last_at INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_tickets_thread ON tickets (thread_id)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_tickets_user ON tickets (user_id, id)")
    cursor.execute("CREATE TABLE IF NOT EXISTS ticket_msgs (id INTEGER PRIMARY KEY AUTOINCREMENT, ticket_id INTEGER, side TEXT, text TEXT, ts INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ticket_msgs_t ON ticket_msgs (ticket_id, id)")
    cursor.execute("CREATE TABLE IF NOT EXISTS price_points (handle TEXT, ts INTEGER, price REAL, PRIMARY KEY (handle, ts))")
    cursor.execute("CREATE TABLE IF NOT EXISTS our_price_points (ts INTEGER PRIMARY KEY, price REAL, markup REAL)")
    cursor.execute("CREATE TABLE IF NOT EXISTS anomaly_log (kind TEXT, ts INTEGER, text TEXT)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_anomaly_kind ON anomaly_log (kind, ts)")
    try: cursor.execute("ALTER TABLE live_home ADD COLUMN expires INTEGER")
    except sqlite3.OperationalError: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS promo_uses (code TEXT, user_id INTEGER, PRIMARY KEY (code, user_id))")
    for col in ("used_at INTEGER", "is_new INTEGER DEFAULT 0"):
        try: cursor.execute(f"ALTER TABLE promo_uses ADD COLUMN {col}")
        except sqlite3.OperationalError: pass
    try: cursor.execute("ALTER TABLE orders ADD COLUMN reminded INTEGER DEFAULT 0")
    except sqlite3.OperationalError: pass
    cursor.execute("""
        CREATE TABLE IF NOT EXISTS sub_checks (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            stars INTEGER,
            amount_rub REAL,
            recipient TEXT,
            pay_type TEXT,
            status TEXT DEFAULT 'pending',
            created_at INTEGER,
            logged INTEGER DEFAULT 0
        )
    """)

    cursor.execute("""
        CREATE TABLE IF NOT EXISTS roulette_history (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER,
            prize_type TEXT,
            prize_val INTEGER,
            created_at INTEGER
        )
    """)
    
    cursor.execute("CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, tx_id INTEGER UNIQUE, rating INTEGER, text TEXT, created_at INTEGER, rated_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS vpn_coupons (code TEXT PRIMARY KEY, tier TEXT, user_id INTEGER, used_at INTEGER)")
    # промокоды trust market (одноразовые −5%, заведены в базе trust), приз рулетки 'trust'
    cursor.execute("CREATE TABLE IF NOT EXISTS puzzle_events (id INTEGER PRIMARY KEY AUTOINCREMENT, starts_at INTEGER, ends_at INTEGER, pct REAL, notified INTEGER DEFAULT 0, created_by INTEGER)")
    for col in ("kind TEXT", "img TEXT", "test_uid INTEGER"):
        try: cursor.execute(f"ALTER TABLE puzzle_events ADD COLUMN {col}")
        except Exception: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS puzzle_runs (event_id INTEGER, user_id INTEGER, start TEXT, started_at INTEGER, solved_at INTEGER, moves INTEGER, prize INTEGER, PRIMARY KEY (event_id, user_id))")
    try: cursor.execute("ALTER TABLE puzzle_runs ADD COLUMN hint INTEGER")   # подсказка: одна на головоломку
    except Exception: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS partner_bots (id INTEGER PRIMARY KEY, owner_id INTEGER NOT NULL, username TEXT, name TEXT, token_enc TEXT NOT NULL, "
                   "secret TEXT NOT NULL, markup REAL DEFAULT 5, channel TEXT, welcome TEXT, status TEXT DEFAULT 'active', created_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS user_bots (user_id INTEGER NOT NULL, bot_id INTEGER NOT NULL, first_at INTEGER, last_at INTEGER, PRIMARY KEY (user_id, bot_id))")
    cursor.execute("CREATE TABLE IF NOT EXISTS partner_ledger (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER NOT NULL, kind TEXT NOT NULL, amount REAL NOT NULL, "
                   "ref TEXT UNIQUE, user_id INTEGER, ts INTEGER, meta TEXT)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pledger_bot ON partner_ledger (bot_id, ts)")
    cursor.execute("CREATE TABLE IF NOT EXISTS partner_payouts (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER NOT NULL, owner_id INTEGER, amount REAL, details TEXT, "
                   "status TEXT DEFAULT 'pending', created_at INTEGER, decided_at INTEGER, decided_by INTEGER)")
    # рассылки владельцев партнерских ботов по своим людям (01.11.2026); кому отправлено — до отправки, чтобы после рестарта продолжить без повторов
    cursor.execute("CREATE TABLE IF NOT EXISTS pb_broadcasts (id INTEGER PRIMARY KEY AUTOINCREMENT, bot_id INTEGER NOT NULL, owner_id INTEGER, msg_id INTEGER, kind TEXT, "
                   "preview TEXT, total INTEGER DEFAULT 0, sent INTEGER DEFAULT 0, blocked INTEGER DEFAULT 0, failed INTEGER DEFAULT 0, "
                   "status TEXT DEFAULT 'running', created_at INTEGER, done_at INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_pbbc_bot ON pb_broadcasts (bot_id, created_at)")
    cursor.execute("CREATE TABLE IF NOT EXISTS pb_bcast_sent (bc_id INTEGER NOT NULL, user_id INTEGER NOT NULL, PRIMARY KEY (bc_id, user_id))")
    for col in ("pb_id INTEGER", "pb_cut REAL", "pb_credited INTEGER DEFAULT 0"):
        try: cursor.execute(f"ALTER TABLE orders ADD COLUMN {col}")
        except Exception: pass
    for tbl, col in (("transactions", "pb_id INTEGER"), ("users", "pb_home INTEGER"), ("users", "reg_pb INTEGER"),
                     ("partner_bots", "theme TEXT DEFAULT 'classic'"), ("partner_bots", "roulette_on INTEGER DEFAULT 1"),
                     ("partner_bots", "team_on INTEGER DEFAULT 0"), ("partner_bots", "team_goal INTEGER DEFAULT 1000"), ("partner_bots", "photo TEXT"),
                     ("partner_bots", "block_reason TEXT"), ("partner_bots", "deleted_at INTEGER"), ("partner_bots", "deleted_by INTEGER")):
        try: cursor.execute(f"ALTER TABLE {tbl} ADD COLUMN {col}")
        except Exception: pass
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_tx_pb ON transactions (pb_id, created_at)")
    cursor.execute("CREATE TABLE IF NOT EXISTS pb_balances (user_id INTEGER NOT NULL, bot_id INTEGER NOT NULL, balance REAL DEFAULT 0, PRIMARY KEY (user_id, bot_id))")
    try: cursor.execute("ALTER TABLE balance_log ADD COLUMN pb_id INTEGER")
    except Exception: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS notify_day (user_id INTEGER NOT NULL, day INTEGER NOT NULL, n INTEGER DEFAULT 0, PRIMARY KEY (user_id, day))")
    cursor.execute("CREATE TABLE IF NOT EXISTS catch_rounds (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, pb_id INTEGER, seed INTEGER, started_at INTEGER, finished_at INTEGER, score INTEGER, ticks INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_catch_user ON catch_rounds (user_id, started_at)")
    # «5 букв» (02.11.2026): словарь (answer = 1 — может быть загадано; все слова — допустимые попытки) и игры
    cursor.execute("CREATE TABLE IF NOT EXISTS wordle_words (word TEXT PRIMARY KEY, answer INTEGER DEFAULT 0, added_at INTEGER, added_by INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS wordle_games (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, pb_id INTEGER, word TEXT, "
                   "started_at INTEGER, finished_at INTEGER, guesses TEXT DEFAULT '[]', solved INTEGER DEFAULT 0, prize TEXT, test INTEGER DEFAULT 0)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_wordle_user ON wordle_games (user_id, started_at)")
    cursor.execute("CREATE TABLE IF NOT EXISTS catch_prizes (user_id INTEGER NOT NULL, pb_id INTEGER, tier INTEGER, at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS ref_slugs (slug TEXT PRIMARY KEY, user_id INTEGER NOT NULL, created_at INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ref_slugs_user ON ref_slugs (user_id, created_at)")
    cursor.execute("CREATE TABLE IF NOT EXISTS ttt_events (id INTEGER PRIMARY KEY AUTOINCREMENT, starts_at INTEGER, ends_at INTEGER, pct REAL, test_uid INTEGER, notified INTEGER DEFAULT 0, created_by INTEGER, closed INTEGER DEFAULT 0)")
    cursor.execute("CREATE TABLE IF NOT EXISTS ttt_games (id INTEGER PRIMARY KEY AUTOINCREMENT, event_id INTEGER, x_uid INTEGER, o_uid INTEGER, board TEXT, turn TEXT, status TEXT, "
                   "deadline INTEGER, draws INTEGER DEFAULT 0, created_at INTEGER, ended_at INTEGER)")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_ttt_games_ev ON ttt_games (event_id, status)")
    cursor.execute("CREATE TABLE IF NOT EXISTS ton_lots (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, ton REAL, bal_before REAL, market REAL, rate REAL, avg_after REAL, "
                   "status TEXT, kind TEXT, chat_id INTEGER, msg_id INTEGER, answered_at INTEGER)")   # пополнения кошелька и курс закупки (26.10.2026)
    try: cursor.execute("ALTER TABLE transactions ADD COLUMN own_fund INTEGER DEFAULT 0")   # 30.10.2026: покупка владельца на пополнение звезд бота — не выручка
    except Exception: pass
    # «сообщить, когда цена вернётся» (02.11.2026): подписка с баннера «цена сейчас завышена», одно сообщение при выходе из режима 30%
    cursor.execute("CREATE TABLE IF NOT EXISTS price_back (user_id INTEGER, pb_id INTEGER DEFAULT 0, created_at INTEGER, PRIMARY KEY (user_id, pb_id))")
    try: cursor.execute("ALTER TABLE ton_lots ADD COLUMN answered_by INTEGER")   # 02.11.2026: кто указал сумму (он и платил) — бот E&E tasks ставит концепту задачу «перевести»
    except Exception: pass
    try: cursor.execute("ALTER TABLE ton_lots ADD COLUMN asset TEXT DEFAULT 'TON'")   # 02.11.2026: пополнения кошелька в USDT тоже спрашиваем (TON | USDT)
    except Exception: pass
    try: cursor.execute("ALTER TABLE ton_lots ADD COLUMN rub REAL")   # сколько рублей потрачено на пополнение (29.10.2026: спрашиваем сумму, курс = rub / ton)
    except Exception: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS ttt_prizes (event_id INTEGER, user_id INTEGER, at INTEGER, granted INTEGER, PRIMARY KEY (event_id, user_id))")
    try: cursor.execute("ALTER TABLE users ADD COLUMN events_muted INTEGER DEFAULT 0")   # «не уведомлять» о событиях (золотой час, головоломка, турнир)
    except Exception: pass
    try: cursor.execute("ALTER TABLE users ADD COLUMN theme TEXT")   # тема мини-аппа (grace plus): classic / gold / neon / ice
    except Exception: pass
    cursor.execute("CREATE TABLE IF NOT EXISTS plus_codes (user_id INTEGER NOT NULL, month TEXT NOT NULL, code TEXT NOT NULL, created_at INTEGER, PRIMARY KEY (user_id, code))")
    cursor.execute("CREATE INDEX IF NOT EXISTS idx_plus_codes_um ON plus_codes (user_id, month)")
    cursor.execute("CREATE TABLE IF NOT EXISTS team_rewards (week TEXT, user_id INTEGER, at INTEGER, PRIMARY KEY (week, user_id))")
    cursor.execute("CREATE TABLE IF NOT EXISTS trust_coupons (code TEXT PRIMARY KEY, user_id INTEGER, used_at INTEGER, created_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS referral_bonuses (id INTEGER PRIMARY KEY AUTOINCREMENT, referrer_id INTEGER, referee_id INTEGER, amount REAL, created_at INTEGER)")
    cursor.execute("CREATE TABLE IF NOT EXISTS pending_gifts (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER, gift_id TEXT, price INTEGER, text TEXT, created_at INTEGER, status TEXT DEFAULT 'pending', attempts INTEGER DEFAULT 0, last_err TEXT, sent_at INTEGER)")

    # индексы под выборки по пользователю/времени/статусу: без них при росте базы каждый запрос — полный перебор таблицы,
    # а sqlite у бота синхронный и блокирует весь поток (замер: сводка админки на базе ×50 — 21 с)
    for ddl in ("orders_user ON orders (user_id, created_at)", "orders_status ON orders (status, pay_type, created_at)", "orders_payment ON orders (payment_id)",
                "orders_paid ON orders (paid_at)", "tx_user ON transactions (user_id, created_at)", "tx_created ON transactions (created_at)",
                "users_referrer ON users (referrer_id)", "users_created ON users (created_at)", "star_costs_created ON star_costs (created_at)",
                "refb_referrer ON referral_bonuses (referrer_id, created_at)", "refb_created ON referral_bonuses (created_at)", "roulette_user ON roulette_history (user_id, created_at)",
                "reviews_user ON reviews (user_id)", "nudges_user ON funnel_nudges (user_id, ts)", "fa_ts ON fragment_attempts (ts)", "subchecks_user ON sub_checks (user_id)",
                "pgifts_status ON pending_gifts (status)", "holds_status ON ref_holds (status, referrer_id)"):
        try: cursor.execute("CREATE INDEX IF NOT EXISTS idx_" + ddl)
        except Exception as e: logging.error(f"индекс {ddl}: {e}")

    default_markup = os.getenv("MARKUP_PERCENT", "20.0")
    
    cursor.execute("SELECT value FROM settings WHERE key = 'star_price'")
    if not cursor.fetchone():
        cursor.execute("INSERT INTO settings (key, value) VALUES ('star_price', ?)", (os.getenv("STAR_PRICE_RUB", "2.0"),))
        
    cursor.execute("SELECT value FROM settings WHERE key = 'markup_percent'")
    if not cursor.fetchone():
        cursor.execute("INSERT INTO settings (key, value) VALUES ('markup_percent', ?)", (default_markup,))
        
    cursor.execute("SELECT value FROM settings WHERE key = 'saved_markup_percent'")
    if not cursor.fetchone():
        cursor.execute("INSERT INTO settings (key, value) VALUES ('saved_markup_percent', ?)", (default_markup,))
        
    cursor.execute("SELECT value FROM settings WHERE key = 'low_balance_mode'")
    if not cursor.fetchone():
        cursor.execute("INSERT INTO settings (key, value) VALUES ('low_balance_mode', '0')")
        
    cursor.execute("SELECT value FROM settings WHERE key = 'star_cost_ton'")
    if not cursor.fetchone():
        cursor.execute("INSERT INTO settings (key, value) VALUES ('star_cost_ton', '0.009718')")
    
    conn.commit()
    conn.close()

# настройки читаются очень часто (один запрос клиента — десятки обращений к settings: наценка, режим кошелька, пауза и т.д.).
# каждый запрос открывает соединение с sqlite и блокирует поток, поэтому чтение «SELECT value FROM settings WHERE key = …» отдаем из снимка таблицы,
# который живет 2 с и сбрасывается при любой записи в settings через db_query. запись мимо db_query (другой процесс) увидим не позже чем через 2 с
_SETTING_RX = re.compile(r"^\s*SELECT value FROM settings WHERE key = (?:'([^']+)'|\?)\s*$", re.I)
_settings_cache = {"ts": 0.0, "data": {}}

def _settings_snapshot() -> dict:
    if time.time() - _settings_cache["ts"] > 2.0:
        conn = sqlite3.connect("data/database.db")
        try: _settings_cache["data"] = dict(conn.execute("SELECT key, value FROM settings").fetchall())
        finally: conn.close()
        _settings_cache["ts"] = time.time()
    return _settings_cache["data"]

# у каждого партнерского бота своя копия таблиц с данными человека (владелец, 24.10.2026: призы, скидки, рулетка, серия, баланс —
# раздельно с grace). в контексте CUR_PB запросы к этим таблицам автоматически идут в <таблица>_pb<id> (ensure_pb_tables создает копии по схеме)
PB_SHADOW = ("users", "price_alerts", "reminders")
_PB_SHADOW_RX = re.compile(r"\b(" + "|".join(PB_SHADOW) + r")\b")

def _pb_sql(query: str) -> str:
    pb = CUR_PB.get()
    if not pb or not _PB_SHADOW_RX.search(query):
        return query
    return _PB_SHADOW_RX.sub(lambda m: f"{m.group(1)}_pb{int(pb)}", query)

def ensure_pb_tables(pb: int):
    """копии таблиц для партнерского бота по схеме grace (и недостающие колонки, если схема grace выросла)"""
    conn = sqlite3.connect("data/database.db")
    try:
        for t in PB_SHADOW:
            row = conn.execute("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = ?", (t,)).fetchone()
            if not row:
                continue
            name = f"{t}_pb{int(pb)}"
            conn.execute(re.sub(r"^CREATE TABLE\s+(IF NOT EXISTS\s+)?[\"`]?\w+[\"`]?", f"CREATE TABLE IF NOT EXISTS {name}", row[0], count=1))
            have = {c[1] for c in conn.execute(f"PRAGMA table_info({name})")}
            for c in conn.execute(f"PRAGMA table_info({t})").fetchall():
                if c[1] not in have:
                    conn.execute(f"ALTER TABLE {name} ADD COLUMN {c[1]} {c[2]}" + (f" DEFAULT {c[4]}" if c[4] is not None else ""))
        conn.commit()
    finally:
        conn.close()

def db_query(query: str, args=(), fetchone=False, fetchall=False, commit=False):
    query = _pb_sql(query)
    if fetchone and not commit:
        m = _SETTING_RX.match(query)
        if m:
            key = m.group(1) if m.group(1) is not None else (args[0] if args else None)
            try:
                data = _settings_snapshot()
                return (data[key],) if key in data else None
            except Exception:
                pass   # снимок не получился — читаем обычным запросом
    if commit and "settings" in query:
        _settings_cache["ts"] = 0.0   # запись в settings (или похожее имя таблицы) — следующий разбор настроек читает заново
    conn = sqlite3.connect("data/database.db")
    cursor = conn.cursor()
    cursor.execute(query, args)
    if commit and query.lstrip().startswith("INSERT INTO transactions") and CUR_PB.get():   # продажа в партнерском боте — помечаем бот
        cursor.execute("UPDATE transactions SET pb_id = ? WHERE id = ?", (CUR_PB.get(), cursor.lastrowid))
    result = None
    if fetchone: result = cursor.fetchone()
    elif fetchall: result = cursor.fetchall()
    if commit: conn.commit()
    conn.close()
    if commit and "settings" in query:
        _settings_cache["ts"] = 0.0   # и после записи: чтение из другого потока между сбросом и коммитом не должно закрепить старое значение
    return result

def db_insert(query: str, args=()) -> int:
    query = _pb_sql(query)
    conn = sqlite3.connect("data/database.db")
    try:
        cur = conn.execute(query, args)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()

DISCOUNT_TTL_DAYS = 3  # скидки из рулетки и за серию покупок сгорают через 3 дня
REF_FIRST_PCT = 15.0   # реферал: % с первой покупки приглашенного
REF_NEXT_PCT = 5.0     # реферал: % с остальных покупок

def get_user(user_id: int):
    row = db_query("SELECT * FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    if row and len(row) > 8 and row[8]:
        exp = db_query("SELECT discount_expires FROM users WHERE user_id = ?", (user_id,), fetchone=True)[0]
        if exp and exp < time.time():  # скидка не использована вовремя — сгорает
            db_query("UPDATE users SET discount = 0, discount_expires = NULL WHERE user_id = ?", (user_id,), commit=True)
            row = db_query("SELECT * FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    if row and CUR_PB.get():   # в партнерском боте баланс — его отдельный кошелек
        row = tuple(row[:2]) + (pb_balance(user_id, CUR_PB.get()),) + tuple(row[3:])
    return row

def discount_expires_at(user_id: int):
    row = db_query("SELECT discount_expires FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    return row[0] if row and row[0] else None

def personal_discount_info(user_id: int):
    """(процент, источник) личной скидки юзера"""
    u = get_user(user_id)
    pct = u[8] if u and len(u) > 8 and u[8] else 0
    row = db_query("SELECT discount_src FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    return pct, (row[0] if row and row[0] else None)

# --- акции (flash sale) ---

FLASH_SEGMENTS = {"all": "все пользователи", "new": "новички (0 заказов)", "buyers": "покупавшие (1+ заказ)", "lapsed": "давно не покупали (30+ дней)"}

def user_in_segment(uid: int, seg: str) -> bool:
    row = db_query("SELECT orders_count FROM users WHERE user_id = ?", (uid,), fetchone=True)
    if not row:
        return False
    n = row[0] or 0
    if seg == "all": return True
    if seg == "new": return n == 0
    if seg == "buyers": return n > 0
    if seg == "lapsed":
        last = db_query("SELECT MAX(created_at) FROM transactions WHERE user_id = ?", (uid,), fetchone=True)[0]
        return n > 0 and (last or 0) < time.time() - 30 * 86400
    return False

def flash_plus_head(starts: int, ends: int) -> int:
    """на сколько секунд раньше остальных grace plus получает акцию: PLUS_FLASH_HEAD, но не больше четверти ее длительности"""
    return int(min(PLUS_FLASH_HEAD, max(0, (ends - starts) // 4)))

def flash_best(uid: int):
    """(процент, название, конец, id) лучшей действующей акции для пользователя или None"""
    if CUR_PB.get():   # акции и золотой час grace в партнерских ботах не действуют
        return None
    now = int(time.time())
    best = None
    plus = is_plus(uid)
    for sid, title, pct, seg, ends, starts in db_query("SELECT id, title, pct, segment, ends_at, starts_at FROM flash_sales WHERE active = 1 AND starts_at <= ? AND ends_at > ?", (now, now), fetchall=True):
        if not plus and now < starts + flash_plus_head(starts, ends):
            continue   # ранний доступ: grace plus видит акцию раньше остальных
        if (best is None or pct > best[0]) and user_in_segment(uid, seg):
            best = (pct, title, ends, sid)
    return best

DISC_MIN_STARS = 300        # приз рулетки «скидка на заказ от N ⭐»
DISC_FAST_HOURS = 2         # приз рулетки «скидка на N часов»

def discount_min_of(src) -> int:
    """условная скидка помечена в источнике: «рулетка · от 300 ⭐» → 300; у обычных скидок 0"""
    m = re.search(r"от (\d+) ⭐$", str(src or ""))
    return int(m.group(1)) if m else 0

def current_discount_info(user_id: int, amount: int | None = None):
    """(процент, источник) итоговой скидки: большая из личной и акции.
    личная скидка с условием на объем действует только когда объем известен и он не меньше условия (в таблицах цен без объема ее не показываем).
    владельцу скидки не действуют — он и так покупает по себестоимости (иначе ниже нее)"""
    if at_cost(user_id):
        return 0, None
    ppct, psrc = personal_discount_info(user_id)
    mn = discount_min_of(psrc) if ppct else 0
    if mn and (amount is None or int(amount) < mn):
        ppct, psrc = 0, None
    pbk = pb_promo_key_of(user_id, psrc) if ppct and CUR_PB.get() else None
    if pbk:
        ppct = min(float(ppct), pb_promo_cap())   # код партнера не глубже его наценки (если он ее потом снизил)
        fo = db_query("SELECT COALESCE(new_only, 0) FROM promocodes WHERE code = ?", (pbk,), fetchone=True)
        u = get_user(user_id) if fo and fo[0] else None
        if u and (u[3] or 0) > 0:
            ppct, psrc = 0, None   # код «только на первую покупку», а человек уже покупал в этом боте — скидка не действует
    fl = flash_best(user_id)
    if fl and fl[0] > (ppct or 0):
        return fl[0], f"акция «{fl[1]}»"
    return ppct, psrc

def discount_log_line(paid_rub: float, pct, src) -> str:
    """строка про примененную скидку для лога покупки; пустая, если скидки не было"""
    if not pct:
        return ""
    return f"\n\n<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> применена скидка: <b>{pct:g}%</b> ({html.escape(str(src or 'старая скидка без отметки источника'))})"

def grant_discount(user_id: int, pct: float, src: str = "рулетка", ttl: int | None = None):
    """выдает скидку на DISCOUNT_TTL_DAYS дней, но не затирает уже действующую большую; возвращает (итоговая скидка, выдана ли новая)"""
    user = get_user(user_id)  # заодно сжигает просроченную
    cur = user[8] if user and len(user) > 8 and user[8] else 0
    new_exp = int(time.time()) + (ttl or DISCOUNT_TTL_DAYS * 86400)
    if cur >= pct:
        exp = discount_expires_at(user_id)
        # 25.10.2026 (@Fluxxwave777): выиграл турнир за 18 с до того, как сгорела вчерашняя такая же скидка — новую не дали, старая сгорела, остался 0%.
        # теперь: такая же скидка продлевается до нового срока; бо́льшая, которая сгорает меньше чем через час, заменяется новой
        if exp and exp < new_exp and (cur == pct or exp - time.time() < 3600):
            db_query("UPDATE users SET discount = ?, discount_expires = ?, discount_src = ? WHERE user_id = ?", (pct, new_exp, src, user_id), commit=True)
            return pct, True
        return cur, False
    db_query("UPDATE users SET discount = ?, discount_expires = ?, discount_src = ? WHERE user_id = ?",
             (pct, new_exp, src, user_id), commit=True)
    return pct, True

# --- бонусные звезды из рулетки: доезжают вместе со следующей покупкой звезд, одним переводом ---
def bonus_stars_of(user_id: int) -> int:
    r = db_query("SELECT COALESCE(bonus_stars, 0) FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    return int(r[0]) if r else 0

def take_bonus_stars(user_id: int) -> int:
    n = bonus_stars_of(user_id)
    if n:
        db_query("UPDATE users SET bonus_stars = 0 WHERE user_id = ?", (user_id,), commit=True)
    return n

def give_bonus_stars(user_id: int, n: int):
    if n:
        db_query("UPDATE users SET bonus_stars = COALESCE(bonus_stars, 0) + ? WHERE user_id = ?", (int(n), user_id), commit=True)

def tx_set_bonus(user_id: int, n: int):
    if n:
        db_query("UPDATE transactions SET bonus_stars = ? WHERE id = (SELECT MAX(id) FROM transactions WHERE user_id = ?)", (int(n), user_id), commit=True)

def bonus_stars_line(n: int) -> str:
    return f"\n<tg-emoji emoji-id='5323406973192940601'>🏆</tg-emoji> +{n} бонусных звезд из рулетки" if n else ""

def make_friend_promo(owner_id: int, pct: float) -> tuple[str, str]:
    """личный промокод «скидка другу на первую покупку»: один раз, только тому, кто еще не покупал, не самому владельцу"""
    for _ in range(20):
        code = "fr" + "".join(random.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(6))
        if not db_query("SELECT 1 FROM promocodes WHERE code = ?", (code,), fetchone=True):
            break
    db_query("INSERT INTO promocodes (code, type, value, uses_left, used_count, owner_id, new_only) VALUES (?, 'discount', ?, 1, 0, ?, 1)", (code, pct, owner_id), commit=True)
    return code, f"https://t.me/{BOT_USERNAME}?start=promo_{code}"

def discount_until_text(user_id: int) -> str:
    exp = discount_expires_at(user_id)
    return f" (ещё {left_text(exp)})" if exp else ""

_uname_seen: dict = {}   # user_id -> последнее имя, которое мы уже сверили с базой (чтобы не читать базу на каждое событие)

def sync_username(user_id: int, username, first_name=None):
    """Обновляет users.username, если человек сменил (или убрал) юзернейм в Telegram.
    Формат как при регистрации: «@name», а без юзернейма — имя (экранированное). Незарегистрированных не трогает."""
    try:
        new = f"@{username}" if username else (html.escape(first_name) if first_name else None)
        if not new or _uname_seen.get(user_id) == new:
            return
        row = db_query("SELECT username FROM users WHERE user_id = ?", (user_id,), fetchone=True)
        if row is None:
            return
        if row[0] != new:
            db_query("UPDATE users SET username = ? WHERE user_id = ?", (new, user_id), commit=True)
            logging.info(f"username {user_id}: {row[0]} -> {new}")
        if len(_uname_seen) > 20000:
            _uname_seen.clear()
        _uname_seen[user_id] = new
    except Exception as e:
        logging.warning(f"sync_username {user_id}: {e}")

def register_user(user_id: int, username: str, referrer_id: int = None):
    user = get_user(user_id)
    if not user:
        db_query("INSERT INTO users (user_id, username, referrer_id, created_at) VALUES (?, ?, ?, ?)", 
                 (user_id, username, referrer_id, int(time.time())), commit=True)
        if referrer_id:
            db_query("UPDATE users SET referrals_count = referrals_count + 1 WHERE user_id = ?", 
                     (referrer_id,), commit=True)
        return True, referrer_id
    else:
        if username and user[1] != username:
            db_query("UPDATE users SET username = ? WHERE user_id = ?", (username, user_id), commit=True)
    return False, None

PB_REF_SHARE = 0.5   # доля рефбонуса, которую в партнерском боте оплачивает партнер (из своего заработка); владелец 08.11.2026 — пополам

def pb_ref_split(rbid: int, referrer_id: int, referee_id: int, bonus: float, pb: int | None = None):
    """рефбонус за покупку в партнерском боте: рефовод получает его целиком, а половину оплачивает партнер —
    строка kind 'ref' с минусом в partner_ledger (как его промокоды «+₽»): его заработок меньше, расход grace на партнеров меньше.
    заработка может не хватить (наценка 0%) — тогда «доступно к выводу» просто 0, долг гасится будущими начислениями"""
    pb = pb if pb is not None else CUR_PB.get()
    part = round(float(bonus or 0) * PB_REF_SHARE, 2)
    if not pb or not rbid or part <= 0:
        return
    db_query("INSERT OR IGNORE INTO partner_ledger (bot_id, kind, amount, ref, user_id, ts, meta) VALUES (?, 'ref', ?, ?, ?, ?, ?)",
             (pb, -part, f"rb{rbid}", referee_id, int(time.time()), f"половина рефбонуса {bonus:.2f} ₽ рефоводу {referrer_id}"), commit=True)

def update_user_stats(user_id: int, amount_rub: float, stars: int):
    user_before = get_user(user_id)
    orders_count = user_before[3] if user_before else 0
    is_first = (orders_count == 0)
    
    db_query("UPDATE users SET orders_count = orders_count + 1, stars_bought = stars_bought + ?, total_spent = total_spent + ? WHERE user_id = ?", 
             (stars, amount_rub, user_id), commit=True)
    plus_cashback(user_id, amount_rub)   # grace plus: кэшбэк с покупки звезд на баланс (это единственное место, через которое проходят все выдачи звезд)
    
    if user_before and user_before[5]:
        r_first, r_next = ref_pcts(user_before[5])   # ставка зависит от приглашающего: у grace plus повышенная
        bonus_pct = (r_first if is_first else r_next) / 100.0
        bonus = amount_rub * bonus_pct
        why = ref_hold_reason(user_before[5], user_id)
        if why:   # спорный бонус не начисляем: ждет решения админа в «подозрительных» (вызывающим возвращаем 0 — рефоводу ничего не пишем)
            db_query("INSERT INTO ref_holds (referrer_id, referee_id, amount, reason, created_at, pb_id) VALUES (?, ?, ?, ?, ?, ?)", (user_before[5], user_id, bonus, why, int(time.time()), CUR_PB.get()), commit=True)
            hid = db_query("SELECT MAX(id) FROM ref_holds", fetchone=True)[0]
            _risk_cache["ts"] = 0
            try: asyncio.get_running_loop().create_task(alert_ref_hold(hid))
            except RuntimeError: pass
            return user_before[5], 0
        balance_change(user_before[5], bonus, "ref", f"покупка реферала {user_id}")
        rbid = db_insert("INSERT INTO referral_bonuses (referrer_id, referee_id, amount, created_at) VALUES (?, ?, ?, ?)",
                         (user_before[5], user_id, bonus, int(time.time())))
        pb_ref_split(rbid, user_before[5], user_id, bonus)
        return user_before[5], bonus
    return None, 0

MSK = datetime.timezone(datetime.timedelta(hours=3))
# поправка к базовой наценке (в п.п.) по часам по москве: вечером в пик повышаем, ночью снижаем
HOUR_MARKUP_ADJ = {0: -2, 1: -2, 2: -2, 3: -2, 4: -2, 5: -2, 6: -1,
                   18: 1, 19: 2, 20: 2, 21: 2, 22: 2, 23: 1}

HOUR_MARKUP_ADJ_DEFAULT = dict(HOUR_MARKUP_ADJ)

def get_base_markup() -> float:
    """наценка, которую задает админ"""
    res = db_query("SELECT value FROM settings WHERE key = 'markup_percent'", fetchone=True)
    return float(res[0]) if res and res[0] else 20.0

WEEKEND_ADD = 7.0   # +п.п. к базовой наценке в субботу и воскресенье по мск (0 — выкл); владелец 31.10.2026

def is_weekend_now() -> bool:
    return datetime.datetime.now(MSK).weekday() >= 5

def base_markup_now() -> float:
    """базовая наценка, по которой считается цена прямо сейчас: в выходные — заданная админом + WEEKEND_ADD.
    при низком балансе кошелька действует только защитная (без надбавки). get_base_markup() — значение из настроек, его не трогаем
    (на нем держится сохранение/возврат наценки в режиме низкого баланса)"""
    raw = get_base_markup()
    if WEEKEND_ADD and is_weekend_now() and not get_low_balance_mode():
        return raw + float(WEEKEND_ADD)
    return raw

def markup_adjust_now(user_id=None) -> int:
    if get_low_balance_mode():
        return 0  # при низком балансе кошелька действует фиксированная наценка
    adj = HOUR_MARKUP_ADJ.get(datetime.datetime.now(MSK).hour, 0)
    return min(0, adj) if is_plus(user_id) else adj   # grace plus: вечерняя надбавка не действует, ночная скидка — да

SURGE_WINDOW = 30 * 60   # окно, за которое считаем заказы
SURGE_MIN_ORDERS = 5     # столько продаж за окно = всплеск спроса
SURGE_HOLD = 3600        # надбавка держится ровно час с момента срабатывания
SURGE_PCT = 1            # п.п. к наценке

def evening_peak_now() -> bool:
    """вечерние часы, когда уже действует повышение наценки по времени суток (по москве)"""
    return HOUR_MARKUP_ADJ.get(datetime.datetime.now(MSK).hour, 0) > 0

def surge_adjust_now(user_id=None) -> int:
    if get_low_balance_mode() or evening_peak_now() or is_plus(user_id):
        return 0  # вечером надбавка за спрос не применяется; у grace plus — никогда ("всегда базовая цена")
    try:
        until = float(_setting("surge_until", 0))
    except (TypeError, ValueError):
        return 0
    return SURGE_PCT if time.time() < until else 0

NEWBIE_MARKUP = 11.0  # фиксированная наценка для тех, у кого 0 заказов

def newbie_markup() -> float:
    """фиксированная NEWBIE_MARKUP для новичков; в режиме низкого баланса кошелька действует общая защитная наценка"""
    return max(1.0, get_base_markup()) if get_low_balance_mode() else NEWBIE_MARKUP

AB_NEWBIE_ON = 0       # 1 — тест: в «тестовые» сутки новичкам добавляется AB_NEWBIE_EXTRA
AB_NEWBIE_EXTRA = 0.5  # п.п.

def newbie_test_arm(ts: float) -> bool:
    """тестовые сутки (по москве) — чередуются по дням, а не по человеку: один и тот же клиент не видит две цены в один день"""
    return (int(ts) + 3 * 3600) // 86400 % 2 == 1

def newbie_test_extra() -> float:
    if not AB_NEWBIE_ON or get_low_balance_mode() or not newbie_test_arm(time.time()):
        return 0.0
    return AB_NEWBIE_EXTRA

OWNER_AT_COST = 1   # 1 — владельцы (ADMIN_IDS) покупают по себестоимости: без наценки, надбавок и скидок (владелец 31.10.2026)

PB_OUR_MARKUP = 7.0   # наша наценка в партнерских ботах: фиксированная, к себестоимости, без надбавок (часы, выходные, спрос, объем, конкуренты); наценка партнера — сверху (pb_mult)

def in_pb() -> bool:
    return bool(CUR_PB.get())

# --- промокоды партнерского бота (07.11.2026): создает владелец бота, действуют только в его боте, оплачиваются из его доли ---
def pb_promo_key(pb: int, code: str) -> str:
    """код партнера хранится в общей таблице promocodes под ключом pb<id>_<код>: у разных ботов и у grace свои пространства имен"""
    return f"pb{int(pb)}_{str(code).strip().lower()}"

def pb_promo_cap(pb: int | None = None) -> float:
    """самая большая скидка, которую партнер может дать своим кодом: вся его наценка, но не дальше (наша часть цены не уменьшается)"""
    m = pb_mult(pb)
    return math.floor((1 - 1 / m) * 1000 + 1e-9) / 10 if m > 1 else 0.0

def pb_promo_key_of(uid: int, src, pb: int | None = None):
    """скидка человека — от кода этого партнерского бота? → ключ кода или None"""
    pb = pb or CUR_PB.get()
    if not pb or not src or not str(src).startswith("промокод "):
        return None
    key = pb_promo_key(pb, str(src)[9:])
    if db_query("SELECT 1 FROM promo_uses WHERE code = ? AND user_id = ?", (key, uid), fetchone=True) and \
       db_query("SELECT 1 FROM promocodes WHERE code = ? AND pb_id = ?", (key, int(pb)), fetchone=True):
        return key
    return None

def pb_promo_pct(uid: int, amount: int | None = None) -> float:
    """процент скидки, который сейчас оплачивает партнер своим кодом (0 — скидка не от его кода)"""
    if not CUR_PB.get():
        return 0.0
    pct, src = current_discount_info(uid, amount)
    return float(pct) if pct and pb_promo_key_of(uid, src) else 0.0

def pb_our_markup() -> float:
    """наша наценка в партнерском боте; при низком балансе кошелька — общая защитная (она выше), иначе фиксированная PB_OUR_MARKUP"""
    return max(1.0, get_base_markup()) if get_low_balance_mode() else float(PB_OUR_MARKUP)

async def pb_unit_cost_price() -> float:
    """цена 1 ⭐ партнерского бота без наценки партнера: себестоимость × (1 + PB_OUR_MARKUP)"""
    ton_rub = await price_rate_rub()
    return get_star_cost_ton_db() * ton_rub * (1 + pb_our_markup() / 100.0) if ton_rub > 0 else await get_dynamic_star_price()

def at_cost(user_id) -> bool:
    """владелец покупает по себестоимости (звезды и premium)"""
    if in_pb():   # в партнерском боте владелец grace — обычный покупатель магазина партнера
        return False
    try: return bool(OWNER_AT_COST) and bool(user_id) and int(user_id) in ADMIN_IDS
    except (TypeError, ValueError): return False

def has_fixed_markup(user_id) -> bool:
    """у тех, кто еще ни разу не покупал (0 заказов), наценка всегда фиксированная — без поправок по времени и надбавок за спрос"""
    if not user_id:
        return False
    row = db_query("SELECT orders_count FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    return bool(row) and not (row[0] or 0)

# --- подстройка наценки под цены конкурентов: держим цену в копейках от самого дешевого, в узких рамках ---
COMP_ADJ_ON = 1        # 1 — включена, 0 — выключена
COMP_UNDERCUT = 0.01   # ₽: стараемся быть на столько дешевле самого дешевого конкурента
COMP_MAX_DOWN = 1.0    # п.п.: максимум, на сколько можно снизить наценку
COMP_MIN_MARKUP = 8.0  # %: ниже этой наценки подстройка не опускает
_comp_cache = {"ts": 0.0, "min": None}

def competitor_min_price():
    """цена 1 ⭐ у самого дешевого конкурента по свежим автоцентам (парсер); None — данных нет"""
    if time.time() - _comp_cache["ts"] < 60:
        return _comp_cache["min"]
    now = time.time()
    prices = [a["price"] for h, a in load_auto_prices().items()
              if h in COMPETITORS and h not in COMP_PAUSED and a.get("price") and now - a.get("ts", 0) < COMP_AUTO_FRESH_SEC]
    _comp_cache.update(ts=now, min=min(prices) if prices else None)
    return _comp_cache["min"]

def comp_adjust_now(normal_markup: float) -> float:
    """поправка к наценке (п.п., только вниз, шагом 0.1): если конкурент дешевле нас — снижаем цену до COMP_UNDERCUT ниже него, но не больше чем на COMP_MAX_DOWN и не ниже COMP_MIN_MARKUP; если мы уже дешевле — 0"""
    try:
        if not COMP_ADJ_ON or get_low_balance_mode():
            return 0.0
        cm = competitor_min_price()
        cost = get_star_cost_ton_db() * price_rate_sync()   # база цены — тот же курс, что в цене клиенту
        if not cm or cost <= 0:
            return 0.0
        v500 = VOL_BIG_ADJ if 500 >= VOL_BIG_MIN else (VOL_SMALL_ADJ if 500 <= VOL_SMALL_MAX else 0.0)   # конкурент — цена за 500 ⭐
        adj = ((cm - COMP_UNDERCUT) / cost - 1) * 100 - (normal_markup + v500)
        adj = min(0.0, adj)   # только вниз: если мы и так дешевле конкурента — наценку не трогаем
        # наценка меняется шагом 0.1 п.п.: округляем в сторону «дешевле» (иначе цель по конкуренту не выполнится), пределы — тоже по десятым
        adj = math.floor(round(adj * 10, 6)) / 10
        adj = max(-math.floor(round(COMP_MAX_DOWN * 10, 6)) / 10, adj)
        floor = min(normal_markup, COMP_MIN_MARKUP)
        if normal_markup + adj < floor:
            adj = min(0.0, math.ceil(round((floor - normal_markup) * 10, 6)) / 10)
        return round(adj, 1) + 0.0   # + 0.0 убирает «-0.0»
    except Exception as e:
        logging.warning(f"comp_adjust_now: {e}")
        return 0.0

# --- наценка от объема заказа: мелкие заказы чуть дороже, крупные чуть дешевле (новичкам не применяется) ---
VOL_SMALL_MAX = 99     # ⭐: заказы до этого количества — «мелкие»
VOL_SMALL_ADJ = 1.5    # п.п. к наценке мелких заказов
VOL_BIG_MIN = 500      # ⭐: от этого количества — «крупные»
VOL_BIG_ADJ = -1.0     # п.п. к наценке крупных заказов

def volume_adj(amount: int, user_id=None) -> float:
    if has_fixed_markup(user_id) or get_low_balance_mode():
        return 0.0
    if amount <= VOL_SMALL_MAX:
        return min(0.0, VOL_SMALL_ADJ) if is_plus(user_id) else VOL_SMALL_ADJ   # grace plus: надбавки за мелкий заказ нет
    if amount >= VOL_BIG_MIN:
        return VOL_BIG_ADJ
    return 0.0

def volume_factor(amount: int, user_id=None) -> float:
    """во сколько раз цена N звезд отличается от N × базовая цена 1 ⭐ (из таблицы/get_unit_price)"""
    if at_cost(user_id) or in_pb():   # владельцу и в партнерских ботах поправок за объем нет
        return 1.0
    m = get_markup_percent(user_id)
    return (1 + max(1.0, m + volume_adj(amount, user_id)) / 100.0) / (1 + m / 100.0)

def get_markup_percent(user_id=None) -> float:
    """фактическая наценка = базовая + поправка по времени суток + надбавка за всплеск спроса + подстройка под конкурентов.
    для пользователей с 0 заказов — всегда фиксированная; владельцам — 0 (по себестоимости)"""
    if in_pb():   # партнерский бот: фиксированная наша наценка, без надбавок и скидок новичкам
        return pb_our_markup()
    if at_cost(user_id):
        return 0.0
    if has_fixed_markup(user_id):
        return newbie_markup() + newbie_test_extra()
    normal = max(1.0, base_markup_now() + markup_adjust_now(user_id) + surge_adjust_now(user_id))
    return max(1.0, normal + comp_adjust_now(normal))

def price_breakdown(user_id, stars: int, premium: bool = False) -> dict:
    """из чего складывается цена прямо сейчас (снимок на момент покупки — потом эти значения меняются и не восстановить):
    базовая наценка и поправки в п.п., итоговая наценка, себестоимость 1 ⭐ в рублях"""
    try:
        if premium:
            return {"premium": True, "markup": float(PREMIUM_MARKUP), "ts": int(time.time())}
        cost = get_star_cost_ton_db() * price_rate_sync()
        if in_pb():
            return {"ts": int(time.time()), "cost": round(cost, 5), "pb_fixed": True, "pb": CUR_PB.get(), "pb_mult": round(pb_mult(), 4), "low": get_low_balance_mode(), "markup": pb_our_markup()}
        if at_cost(user_id):
            return {"ts": int(time.time()), "cost": round(cost, 5), "at_cost": True, "markup": 0}
        info = {"ts": int(time.time()), "hour_msk": datetime.datetime.now(MSK).hour, "cost": round(cost, 5), "base": get_base_markup(), "weekend": round(base_markup_now() - get_base_markup(), 2), "low": get_low_balance_mode()}
        if has_fixed_markup(user_id):
            info.update(newbie=True, newbie_markup=newbie_markup(), ab=newbie_test_extra(), markup=get_markup_percent(user_id))
            return info
        normal = max(1.0, base_markup_now() + markup_adjust_now(user_id) + surge_adjust_now(user_id))
        m = get_markup_percent(user_id)
        info.update(newbie=False, plus=is_plus(user_id), hour=markup_adjust_now(user_id), surge=surge_adjust_now(user_id), comp=comp_adjust_now(normal), vol=volume_adj(stars, user_id),
                    markup=round(max(1.0, m + volume_adj(stars, user_id)), 2))
        return info
    except Exception as e:
        logging.error(f"price_breakdown: {e}")
        return {}

def order_stamp_price(payment_id, user_id, stars: int, premium: bool = False):
    """запоминает у только что созданного заказа, из чего сложилась цена"""
    try: db_query("UPDATE orders SET price_info = ? WHERE payment_id = ?", (json.dumps(price_breakdown(user_id, stars, premium), ensure_ascii=False), payment_id), commit=True)
    except Exception as e: logging.error(f"order_stamp_price: {e}")

def tx_stamp_price(user_id: int):
    """то же для последней продажи покупателя: берем снимок из его заказа (оплата картой), а при оплате с баланса заказа нет — снимаем сейчас"""
    try:
        t = db_query("SELECT id, stars, COALESCE(premium_months, 0), created_at, price_info FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (user_id,), fetchone=True)
        if not t or t[4]:
            return
        tid, stars, pm, ts, _ = t
        o = db_query("SELECT price_info FROM orders WHERE user_id = ? AND pay_type = ? AND stars = ? AND status = 'paid' AND price_info IS NOT NULL AND COALESCE(paid_at, created_at) >= ? ORDER BY id DESC LIMIT 1",
                     (user_id, "premium" if pm else "stars", pm or stars, ts - 6 * 3600), fetchone=True)
        info = o[0] if o else json.dumps(price_breakdown(user_id, stars, bool(pm)), ensure_ascii=False)
        db_query("UPDATE transactions SET price_info = ? WHERE id = ?", (info, tid), commit=True)
    except Exception as e:
        logging.error(f"tx_stamp_price: {e}")

def price_why(info_json, stars: int, price: float, disc_pct=None, disc_src=None, premium: bool = False) -> dict:
    """человеческое объяснение цены заказа для карточки: строки «что повлияло» и сравнение с ценой по базовой наценке"""
    try: info = json.loads(info_json) if info_json else {}
    except Exception: info = {}
    sg = lambda v: ("+" if v > 0 else "−") + f"{abs(v):g}".replace(".", ",")
    pc = lambda v: f"{v:g}".replace(".", ",")
    lines, usual = [], None
    if premium or info.get("premium"):
        lines.append(f"telegram premium: наценка {pc(info.get('markup', PREMIUM_MARKUP))}% к цене fragment, скидки и поправки не действуют")
    elif not info:
        lines.append("состав наценки для этого заказа не сохранялся (записывается с 13.10.2026)")
    elif info.get("pb_fixed"):
        lines.append(f"партнерский бот: наша наценка {pc(info.get('markup', 0))}% к себестоимости, без надбавок" + (" (кошелек почти пуст — защитная)" if info.get("low") else ""))
        if info.get("pb_mult", 1) > 1: lines.append(f"наценка партнера сверху: +{pc(round((info['pb_mult'] - 1) * 100, 2))}%")
    elif info.get("at_cost"):
        lines.append("покупка владельца: по себестоимости, без наценки и скидок")
    else:
        if info.get("low"):
            lines.append("кошелек почти пуст: действовала защитная наценка")
        if info.get("newbie"):
            lines.append(f"первая покупка клиента: фиксированная наценка {pc(info.get('newbie_markup', 0))}% без поправок по времени и объему")
            if info.get("ab"): lines.append(f"тест наценки новичков: {sg(info['ab'])} п.п.")
        else:
            lines.append(f"базовая наценка {pc(info.get('base', 0))}%")
            if info.get("weekend"): lines.append(f"выходные: {sg(info['weekend'])} п.п.")
            if info.get("hour"): lines.append(f"время суток ({int(info.get('hour_msk', 0)):02d}:00 мск): {sg(info['hour'])} п.п.")
            if info.get("surge"): lines.append(f"всплеск спроса: {sg(info['surge'])} п.п.")
            if info.get("comp"): lines.append(f"подстройка под конкурентов: {sg(info['comp'])} п.п.")
            if info.get("vol"): lines.append((f"мелкий заказ (до {VOL_SMALL_MAX} ⭐)" if info["vol"] > 0 else f"крупный заказ (от {VOL_BIG_MIN} ⭐)") + f": {sg(info['vol'])} п.п.")
        lines.append(f"итоговая наценка {pc(info.get('markup', 0))}%")
        if info.get("cost") and stars:
            usual = round(stars * info["cost"] * (1 + float(info.get("base", 0)) / 100), 2)
    if disc_pct:
        lines.append(f"скидка клиента {pc(float(disc_pct))}% ({disc_src or 'источник неизвестен'})")
    head = ""
    if usual and price:
        diff = (price / usual - 1) * 100
        head = (f"по базовой наценке было бы {usual:.2f} ₽ — клиент заплатил на {abs(diff):.1f}% {'больше' if diff > 0 else 'меньше'}".replace(".", ",") if abs(diff) >= 0.05
                else "цена совпадает с ценой по базовой наценке")
    return {"head": head, "lines": lines, "usual": usual}

def set_markup_percent(new_markup: float):
    db_query("UPDATE settings SET value = ? WHERE key = 'markup_percent'", (str(new_markup),), commit=True)

def get_saved_markup_percent() -> float:
    res = db_query("SELECT value FROM settings WHERE key = 'saved_markup_percent'", fetchone=True)
    return float(res[0]) if res and res[0] else 20.0

def set_saved_markup_percent(val: float):
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('saved_markup_percent', ?)", (str(val),), commit=True)

def get_low_balance_mode() -> bool:
    res = db_query("SELECT value FROM settings WHERE key = 'low_balance_mode'", fetchone=True)
    return res[0] == '1' if res and res[0] else False

def set_low_balance_mode(mode: bool):
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('low_balance_mode', ?)", ('1' if mode else '0',), commit=True)

async def get_dynamic_star_price() -> float:
    res = db_query("SELECT value FROM settings WHERE key = 'star_price'", fetchone=True)
    return float(res[0]) if res and res[0] else 2.0

def set_star_price(new_price: float):
    db_query("UPDATE settings SET value = ? WHERE key = 'star_price'", (str(new_price),), commit=True)

def get_star_cost_ton_db() -> float:
    res = db_query("SELECT value FROM settings WHERE key = 'star_cost_ton'", fetchone=True)
    return float(res[0]) if res and res[0] else 0.009718

def set_star_cost_ton_db(val: float):
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('star_cost_ton', ?)", (str(val),), commit=True)

def _setting(key: str, default=None):
    res = db_query("SELECT value FROM settings WHERE key = ?", (key,), fetchone=True)
    return res[0] if res and res[0] is not None else default

def _set_setting(key: str, value):
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES (?, ?)", (key, str(value)), commit=True)

# ---------------------------------------------------------------- роли сотрудников и журнал действий
# владельцы — ADMIN_IDS из .env (всегда полный доступ, роль не отнять и не выдать); остальные сотрудники — таблица staff
PERMS = {
    "stats": "сводка, воронка, скорость выдачи, цены конкурентов (чтение)",
    "orders_view": "просмотр заказов",
    "orders_manage": "операции с деньгами по заказам: повторная выдача, возврат, «засчитать»",
    "clients_view": "просмотр клиентов и их карточек",
    "clients_manage": "выдать баланс или подарок, написать клиенту, заблокировать",
    "risk": "подозрительные аккаунты и придержанные бонусы",
    "support": "обращения клиентов: ответить и закрыть",
    "marketing": "промокоды, акции, рассылки, история рулетки",
    "settings": "наценка, пороги, шансы рулетки, цены конкурентов",
    "audit": "журнал действий",
    "danger": "удаление аккаунтов, сброс рулетки, пополнение звёзд бота",
    "roles": "выдача ролей сотрудникам",
}
ROLES = {
    "owner": ("владелец", "полный доступ, включая роли, настройки цен и опасные операции", tuple(PERMS)),
    "admin": ("администратор", "заказы, клиенты, деньги по заказам, подозрительные, маркетинг, поддержка, журнал. без настроек цен, ролей и удаления аккаунтов",
              ("stats", "orders_view", "orders_manage", "clients_view", "clients_manage", "risk", "support", "marketing", "audit")),
    "support": ("поддержка", "отвечает клиентам, смотрит заказы и клиентов. без денег и настроек", ("support", "orders_view", "clients_view")),
    "marketer": ("маркетолог", "промокоды, акции, рассылки, воронка. без денег клиентов и заказов", ("stats", "marketing", "clients_view")),
    "viewer": ("наблюдатель", "только просмотр: сводка, заказы, клиенты", ("stats", "orders_view", "clients_view")),
}
ASSIGNABLE_ROLES = ("admin", "support", "marketer", "viewer")   # владельцем делает только .env
_staff_cache = {"ts": 0.0, "data": {}}

def _staff_map() -> dict:
    if time.time() - _staff_cache["ts"] > 5:
        try:
            _staff_cache["data"] = {u: r for u, r in db_query("SELECT user_id, role FROM staff", fetchall=True) or []}
        except Exception:
            pass
        _staff_cache["ts"] = time.time()
    return _staff_cache["data"]

def role_of(user_id) -> str | None:
    """owner / admin / support / marketer / viewer или None, если это обычный клиент"""
    try: uid = int(user_id)
    except (TypeError, ValueError): return None
    if uid in ADMIN_IDS: return "owner"
    r = _staff_map().get(uid)
    return r if r in ROLES else None

def is_staff(user_id) -> bool:
    return role_of(user_id) is not None

def perms_of(user_id) -> tuple:
    r = role_of(user_id)
    return ROLES[r][2] if r else ()

def can(user_id, perm: str) -> bool:
    return perm in perms_of(user_id)

def set_role(user_id: int, role: str | None, by: int):
    """выдать или снять роль (role=None). владельцам из .env и самому себе роль менять нельзя — проверяет вызывающий"""
    if role is None:
        db_query("DELETE FROM staff WHERE user_id = ?", (user_id,), commit=True)
    else:
        db_query("INSERT OR REPLACE INTO staff (user_id, role, granted_by, granted_at) VALUES (?, ?, ?, ?)", (user_id, role, by, int(time.time())), commit=True)
    _staff_cache["ts"] = 0.0

def audit(actor_id, action: str, target: str = "", details: str = "", src: str = "бот", result: str = "ok"):
    """запись в журнал действий сотрудников: кто, что, над кем/чем, откуда (бот / мини-апп / браузер)"""
    try:
        u = get_user(actor_id) if actor_id else None
        db_query("INSERT INTO audit_log (ts, actor_id, actor_name, role, action, target, details, src, result) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (int(time.time()), actor_id, (u[1] if u else None), role_of(actor_id), action[:200], str(target)[:80], str(details)[:400], src, result), commit=True)
    except Exception as e:
        logging.error(f"audit: {e}")

def audit_rows(limit: int = 15, offset: int = 0, actor: int | None = None, q: str = ""):
    where, args = [], []
    if actor: where.append("actor_id = ?"); args.append(actor)
    if q:
        where.append("(action LIKE ? OR target LIKE ? OR details LIKE ? OR actor_name LIKE ?)"); args += [f"%{q}%"] * 4
    w = ("WHERE " + " AND ".join(where)) if where else ""
    total = db_query(f"SELECT COUNT(*) FROM audit_log {w}", tuple(args), fetchone=True)[0]
    rows = db_query(f"SELECT id, ts, actor_id, actor_name, role, action, target, details, src, result FROM audit_log {w} ORDER BY id DESC LIMIT ? OFFSET ?", tuple(args) + (limit, offset), fetchall=True)
    return total, rows

# какое право нужно для кнопки админки в боте (по началу callback_data); первое совпадение. неизвестная админская кнопка — только владельцу
CB_PERMS = [
    (r"^admin_panel$", "*"), (r"^admin_wl_(ok|no):", "*"), (r"^admin_tonr_", "danger"), (r"^pzt_", "danger"),
    (r"^admin_funnel_nudge_", "marketing"), (r"^admin_funnel", "stats"), (r"^admin_delivery_", "stats"), (r"^admin_competitors$", "stats"),
    (r"^comp_", "settings"), (r"^admin_cfg", "settings"), (r"^cfg_", "settings"), (r"^admin_change_markup$", "settings"),
    (r"^pb_(\d+|re_\d+)$", "orders_view"), (r"^pb_", "orders_manage"), (r"^admin_problems_", "orders_view"), (r"^admin_orders_", "orders_view"),
    (r"^admin_(suspicious|freebies)$", "risk"), (r"^(rk|rh)_", "risk"),
    (r"^ucard_(del|delyes)_", "danger"), (r"^admin_reset_roulette$", "danger"), (r"^admin_fund_bot$|^fund_target_", "danger"),
    (r"^ucard_(setrole|role)_", "roles"), (r"^admin_team$", "roles"), (r"^admin_audit_", "audit"),
    (r"^ucard_(bal|gift|msg|block|unblock|warn|warns|unwarn)_", "clients_manage"), (r"^admin_(add_balance|send_gift)$", "clients_manage"),
    (r"^ucard_", "clients_view"), (r"^admin_(users_|user_search|top_users)", "clients_view"),
    (r"^(admin_promos|admin_promo_stats|admin_broadcast|admin_flash|admin_roulette_history_|promo_|fl_|bc_)", "marketing"),
]
STATE_PERMS = {
    "add_balance_user": "clients_manage", "add_balance_amount": "clients_manage", "gift_user_id": "clients_manage", "gift_text": "clients_manage",
    "user_msg": "clients_manage", "user_block_reason": "clients_manage", "user_warn_reason": "clients_manage", "user_search": "clients_view",
    "fund_bot_amount": "danger", "fund_bot_target": "danger", "reset_roulette_user": "danger",
    "new_price": "settings", "new_markup": "settings", "comp_price": "settings", "cfg_value": "settings", "cfg_hours": "settings", "cfg_roul_chance": "settings", "cfg_roul_add": "settings",
    "broadcast_msg": "marketing", "bc_filter": "marketing", "bc_btn_choice": "marketing", "bc_custom_text": "marketing", "bc_custom_url": "marketing", "bc_btn_style": "marketing", "bc_confirm": "marketing",
    "flash_title": "marketing", "flash_pct": "marketing", "flash_hours": "marketing",
    "ptype": "marketing", "pval": "marketing", "puses": "marketing", "deadline": "marketing", "code": "marketing", "add_uses_amount": "marketing",
}
# кнопки, меняющие данные: попадают в журнал (навигация по экранам — нет)
CB_AUDIT = [
    (r"^pb_reyes_(\d+)$", "повторная выдача заказа #{1}"), (r"^pb_pfix_(\d+)$", "фиксация выдачи premium по заказу #{1}"),
    (r"^pb_rfyes_(\d+)$", "возврат на баланс по заказу #{1}"), (r"^pb_okyes_(\d+)$", "заказ #{1} засчитан выполненным"),
    (r"^rk_ok_(\d+)$", "подозрительные: «всё чисто» для {1}"), (r"^rk_fz_(\d+)$", "подозрительные: заморозка или разморозка бонусов {1}"), (r"^rk_bl_(\d+)$", "подозрительные: блокировка {1}"),
    (r"^rh_ok_(\d+)$", "начислен придержанный бонус #{1}"), (r"^rh_no_(\d+)$", "отклонён придержанный бонус #{1}"),
    (r"^ucard_block_(\d+)$", "блокировка клиента {1}"), (r"^ucard_unwarn_(\d+)$", "снятие предупреждения #{1}"), (r"^ucard_unblock_(\d+)$", "разблокировка клиента {1}"), (r"^ucard_delyes_(\d+)$", "удаление аккаунта {1}"),
    (r"^ucard_setrole_(\d+)_(\w+)$", "роль клиента {1}: {2}"),
    (r"^promo_del_(.+)$", "удаление промокода {1}"),
    (r"^promo_off_(.+)$", "деактивация промокода {1}"), (r"^promo_on_(.+)$", "включение промокода {1}"),
    (r"^promo_adduse_(.+)$", "добавление активаций промокода {1}"),
    (r"^fl_end_(\d+)$", "завершение акции #{1}"), (r"^fl_go_(\d)$", "запуск акции"), (r"^bc_confirm_send$", "запуск рассылки"),
    (r"^cfg_hours_reset$", "сброс расписания наценки по часам"), (r"^cfg_rl_reset$", "сброс шансов рулетки"), (r"^admin_funnel_nudge_", "переключение авто-напоминаний"),
]
# шаги ввода, которые завершают действие: текст сообщения пишем в журнал вместе с данными шага (кому, сколько)
STATE_AUDIT = {"add_balance_amount": "выдача баланса", "gift_text": "отправка подарка", "user_msg": "сообщение клиенту", "user_block_reason": "блокировка клиента (причина)", "user_warn_reason": "предупреждение клиенту",
               "fund_bot_amount": "пополнение звёзд бота", "reset_roulette_user": "сброс рулетки", "new_markup": "изменение базовой наценки", "comp_price": "ручная цена конкурента",
               "cfg_value": "изменение настройки", "cfg_hours": "изменение расписания наценки", "cfg_roul_chance": "изменение шанса рулетки", "cfg_roul_add": "добавление приза рулетки", "flash_hours": "создание акции"}

def cb_perm(data: str) -> str:
    for rx, perm in CB_PERMS:
        if re.search(rx, data): return perm
    return "danger"   # админская кнопка, которой нет в таблице: не знаем, что делает, — только владельцу

def cb_audit_label(data: str):
    for rx, label in CB_AUDIT:
        m = re.search(rx, data)
        if m:
            out = label
            for i, g in enumerate(m.groups(), 1): out = out.replace("{%d}" % i, str(g))
            return out
    return None

def fragment_price_text(base_ton: float, total_ton: float, comm_pct: float) -> str:
    """цена 1 ⭐ на fragment; блок про комиссию показываем только если она не нулевая"""
    if comm_pct > 0:
        return f"{base_ton:.9f} TON + комиссия {comm_pct:g}% = {total_ton:.9f} TON"
    return f"{total_ton:.9f} TON"

async def refresh_fragment_price() -> bool:
    """реальная цена 1 звезды на fragment из их api: с комиссией (покупаем без KYC) и без"""
    try:
        d = await asyncio.to_thread(fragment_client.get_prices)
        st = d["stars"]
        base = float(st["price_per_star_ton"])
        total = float(st["price_with_commission_kyc" if KYC_ACTIVE else "price_with_commission_no_kyc"])
        if base <= 0 or total <= 0:
            raise ValueError(f"некорректные цены: {st}")
        set_star_cost_ton_db(total)
        _set_setting("star_base_ton", base)
        _set_setting("star_commission_pct", d.get("commission_rate_with_kyc" if KYC_ACTIVE else "commission_rate_no_kyc", 0))
        try:
            for m in (3, 6, 12):
                p = (d.get("premium") or {}).get(f"{m}_months")
                if p:
                    v = float(p["price_with_commission_kyc" if KYC_ACTIVE else "price_with_commission_no_kyc"])
                    if v > 0:
                        _set_setting(f"premium_ton_{m}", v)
        except Exception as e:
            logging.error(f"refresh_fragment_price: цены premium не разобраны: {e}")
        return True
    except Exception as e:
        logging.error(f"refresh_fragment_price error: {e}")
        return False

NETWORK_FEE_FALLBACK_TON = 0.000737
_fee_cache = {"ts": 0.0}

async def get_network_fee_ton() -> float:
    """комиссия сети TON за одну покупку: среднее по реальным исходящим транзакциям кошелька (газ + пересылка)"""
    if time.time() - _fee_cache["ts"] < 3600:
        return float(_setting("network_fee_ton", NETWORK_FEE_FALLBACK_TON))
    fees = []
    if WALLET_ADDRESS:
        try:
            await tc_pace()
            async with aiohttp.ClientSession() as session:
                async with session.get("https://toncenter.com/api/v2/getTransactions", params={"address": WALLET_ADDRESS, "limit": 30}, timeout=aiohttp.ClientTimeout(total=15)) as resp:
                    data = await resp.json()
            for t in data.get("result", []) if data.get("ok") else []:
                outs = t.get("out_msgs") or []
                if outs:
                    fees.append((int(t.get("fee", 0)) + sum(int(m.get("fwd_fee", 0)) + int(m.get("ihr_fee", 0)) for m in outs)) / 1e9)
        except Exception as e:
            logging.error(f"get_network_fee_ton error: {e}")
    if fees:
        _set_setting("network_fee_ton", sum(fees) / len(fees))
        _fee_cache["ts"] = time.time()
    return float(_setting("network_fee_ton", NETWORK_FEE_FALLBACK_TON))

# действия админов (тесты) в воронку не попадают: не пишутся и исключаются при чтении
NOT_ADMIN = "(" + (",".join(str(a) for a in ADMIN_IDS) or "0") + ")"

def track(user_id: int, step: str, meta: str | None = None, via: str | None = None):
    """журнал событий воронки; via='miniapp' — действие в мини-аппе (иначе бот)"""
    if user_id in ADMIN_IDS or CUR_PB.get():   # воронка — только grace (партнерские боты свою статистику видят в панели)
        return
    try:
        db_query("INSERT INTO events (user_id, step, ts, meta, via) VALUES (?, ?, ?, ?, ?)", (user_id, step, int(time.time()), meta, via if via in ("miniapp", "site") else None), commit=True)
    except Exception as e:
        logging.error(f"track error: {e}")

def start_source(args: list[str]) -> str:
    """откуда пришел человек (по параметру /start)"""
    if len(args) > 1:
        a = args[1]
        if a.startswith("ref_"): return "реферал"
        if a.startswith("promo_"): return "промокод " + a[6:]
        if a.startswith("src_"): return "реклама " + a[4:]
        if a.startswith("buy_"):   # buy_N_метка — ссылка из рекламы (buy_100_rv — радар подарков в RICH VPN)
            tag = a[4:].partition("_")[2]
            return ("реклама " + ("richvpn" if tag == RICH_SRC else tag)) if tag else "карточка inline"
    return "напрямую"

def create_sub_check(user_id: int, stars: int, amount_rub: float, recipient: str, pay_type: str):
    track(user_id, "sub_gate")
    pending = db_query("SELECT id FROM sub_checks WHERE user_id = ? AND status = 'pending' AND logged = 0", (user_id,), fetchone=True)
    if pending:
        db_query("UPDATE sub_checks SET stars = ?, amount_rub = ?, recipient = ?, pay_type = ?, created_at = ? WHERE id = ?",
                 (stars, amount_rub, recipient, pay_type, int(time.time()), pending[0]), commit=True)
    else:
        db_query("INSERT INTO sub_checks (user_id, stars, amount_rub, recipient, pay_type, status, created_at, logged) VALUES (?, ?, ?, ?, ?, 'pending', ?, 0)",
                 (user_id, stars, amount_rub, recipient, pay_type, int(time.time())), commit=True)

def pass_sub_check(user_id: int):
    sub_gates.pop(user_id, None)
    track(user_id, "sub_pass")
    db_query("UPDATE sub_checks SET status = 'passed', logged = 1 WHERE user_id = ? AND status = 'pending'", (user_id,), commit=True)

# --- вспомогательные функции ---

async def check_subscription(user_id: int) -> bool:
    if CUR_PB.get():   # партнерский бот: подписка на ЕГО канал (через его бота); канала нет — проверки нет
        r = pb_row()
        if not r or not r["channel"]:
            return True
        try:
            m = await _pb_bots[r["id"]].get_chat_member(chat_id=r["channel"], user_id=user_id)
            return m.status in ["member", "administrator", "creator"]
        except Exception as e:
            logging.warning(f"подписка на канал партнера {r['channel']}: {e}")
            return True
    try:
        member = await bot.get_chat_member(chat_id=CHANNEL_USERNAME, user_id=user_id)
        return member.status in ["member", "administrator", "creator"]
    except Exception as e:
        logging.warning(f"Ошибка проверки подписки на {CHANNEL_USERNAME} (возможно, бот не админ в канале): {e}")
        return True

_UID_IN_TEXT = re.compile(r"(?<![\w@/=.:#'\"&;-])(\d{6,12})(?![\w])((?:</(?:code|b|i|u)>)?)")

def with_usernames(text: str) -> str:
    """правило владельца: в логах рядом с telegram id всегда юзернейм. находит в тексте id пользователей из базы
    и дописывает после первого упоминания «(@ник)», если ника в тексте еще нет; у кого ника нет — «(без @, имя)».
    числа внутри ссылок/атрибутов (tg://user?id=…, emoji-id, хэши) не трогает"""
    try:
        if not text:
            return text
        ids = {int(m.group(1)) for m in _UID_IN_TEXT.finditer(text)}
        if not ids:
            return text
        rows = db_query(f"SELECT user_id, username FROM users WHERE user_id IN ({','.join('?' * len(ids))})", tuple(ids), fetchall=True) or []
        low = text.lower()
        names = {}
        for uid, un in rows:
            un = str(un or "").strip()
            if not un or (un.startswith("@") and un.lower() in low):
                continue   # ника нет в базе или он уже есть в тексте
            names[int(uid)] = un if un.startswith("@") else f"без @, {un}"
        if not names:
            return text
        done = set()
        def sub(m):
            uid = int(m.group(1))
            if uid not in names or uid in done:
                return m.group(0)
            done.add(uid)
            return f"{m.group(1)}{m.group(2)} ({names[uid]})"
        return _UID_IN_TEXT.sub(sub, text)
    except Exception as e:
        logging.warning(f"with_usernames: {e}")
        return text

async def log_to_group(text: str, topic_id: int = None):
    """сообщение в группу логов; возвращает отправленное сообщение (или None). id пользователей дополняются юзернеймами"""
    text = with_usernames(text)
    if LOG_GROUP_ID:
        try:
            return await bot.send_message(LOG_GROUP_ID, text, message_thread_id=topic_id)
        except Exception as e:
            logging.error(f"log group error (topic {topic_id}): {e}")
            if topic_id is not None:
                try:
                    return await bot.send_message(LOG_GROUP_ID, text)
                except Exception as e2:
                    logging.error(f"log group fallback error: {e2}")
    return None

def attach_purchase_log(user_id: int, msg, text: str):
    """запоминаем сообщение о продаже в логах у последней транзакции — туда потом допишется оценка покупателя"""
    if msg is None:
        return
    db_query("UPDATE transactions SET log_msg_id = ?, log_text = ? WHERE id = (SELECT MAX(id) FROM transactions WHERE user_id = ?)",
             (msg.message_id, text, user_id), commit=True)

async def append_purchase_log(tx_id: int, extra: str) -> bool:
    """дописывает строку к сообщению о продаже в логах (правкой, без нового сообщения)"""
    row = db_query("SELECT log_msg_id, log_text FROM transactions WHERE id = ?", (tx_id,), fetchone=True)
    if not row or not row[0] or not row[1] or not LOG_GROUP_ID:
        return False
    new_text = with_usernames(row[1] + extra)[:4000]
    try:
        await bot.edit_message_text(new_text, chat_id=LOG_GROUP_ID, message_id=row[0])
    except Exception as e:
        logging.warning(f"не удалось дописать оценку к логу покупки {tx_id}: {e}")
        return False
    db_query("UPDATE transactions SET log_text = ? WHERE id = ?", (new_text, tx_id), commit=True)
    return True

GIFT_QUEUE_MAX_TRIES = 5   # после стольких неудачных отправок подарок из очереди помечается failed

async def bot_stars_amount() -> int | None:
    """звезды на балансе самого бота или None, если telegram не ответил (None — не то же самое, что 0)"""
    res, err = await tg_api("getMyStarBalance", {})
    if err or res is None:
        return None
    return int(res.get("amount", 0))

def gift_queue_len() -> int:
    return db_query("SELECT COUNT(*) FROM pending_gifts WHERE status = 'pending'", fetchone=True)[0] or 0

async def gift_pick(gift_id: str) -> tuple[str, int | None]:
    """какой подарок отправить: нужный, а если он распродан — замена (дешевле 15 ⭐, иначе первый доступный).
    возвращает (id, цена в ⭐); цена None, если getAvailableGifts не ответил"""
    actual = str(gift_id)
    res, err = await tg_api("getAvailableGifts", {})
    if err or res is None:
        return actual, None
    gifts = res.get("gifts", [])
    valid = next((g for g in gifts if str(g.get("id")) == actual), None)
    if not valid or (valid.get("remaining_count") is not None and valid.get("remaining_count") == 0):
        affordable = [g for g in gifts if g.get("star_count", 9999) <= 15 and (g.get("remaining_count") is None or g.get("remaining_count") > 0)]
        if affordable:
            valid = affordable[0]
            logging.info(f"Оригинальный подарок распродан. Выбрана замена: ID {valid.get('id')}")
        elif gifts:
            valid = gifts[0]
            logging.info(f"Дешевых подарков нет, выбран первый доступный: ID {valid.get('id')}")
    if valid is None:
        return actual, None
    return str(valid.get("id")), int(valid.get("star_count", 0)) or None

GIFT_DEFAULT_STARS = 15   # цена обычного подарка (мишка/сердечко), если telegram не вернул цену

async def gift_send_api(user_id: int, gift_id: str, text: str) -> str | None:
    """sendGift: None при успехе, иначе текст ошибки telegram"""
    _, err = await tg_api("sendGift", {"user_id": user_id, "gift_id": gift_id, **({"text": text} if text else {})})
    return err

async def check_bot_star_balance():
    """баланс звезд бота (подарки): алерт в топик подарков, если меньше LOW_STARS_LIMIT (один раз при переходе порога)"""
    amount = await bot_stars_amount()
    if amount is None:
        logging.error("getMyStarBalance: нет ответа")
        return
    row = db_query("SELECT value FROM settings WHERE key = 'bot_stars_low'", fetchone=True)
    was_low = bool(row and row[0] == "1")
    if amount < LOW_STARS_LIMIT and not was_low:
        db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('bot_stars_low', '1')", commit=True)
        await log_to_group(
            f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>низкий баланс звезд бота!</b>\n\n"
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> осталось: <b>{amount} ⭐</b> (меньше {LOW_STARS_LIMIT})\n"
            f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> пополните баланс. подарки за первую покупку и ручные подарки уходят в очередь "
            f"({gift_queue_len()} в очереди) и отправятся, когда баланс снова будет не меньше {LOW_STARS_LIMIT} ⭐.",
            TOPIC_GIFT)
    elif amount >= LOW_STARS_LIMIT and was_low:
        db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('bot_stars_low', '0')", commit=True)
    if amount < LOW_STARS_LIMIT:
        await gift_autotopup(amount)

_topup_busy = False

async def gift_autotopup(have: int):
    """звезд для подарков мало: покупаем их через fragment на аккаунт админа и присылаем ему готовый счет на пополнение бота.
    оплатить счет должен сам админ в telegram (бот не может платить звездами со своего же аккаунта-плательщика).
    включается настройкой GIFT_AUTOTOPUP; не чаще раза в GIFT_TOPUP_GAP; при неопределенном исходе — только алерт, без повторов"""
    global _topup_busy
    if not GIFT_AUTOTOPUP or _topup_busy or fragment_paused() or get_low_balance_mode():
        return
    now = time.time()
    if now - float(_setting("gift_topup_ts", "0") or 0) < GIFT_TOPUP_GAP:
        return
    admin = next((a for a in ADMIN_IDS if (get_user(a) or [0, None])[1]), None)
    if admin is None:
        return
    uname = _uname((get_user(admin) or [0, None])[1])
    n = max(50, min(500, int(GIFT_TOPUP_STARS)))
    _topup_busy = True
    _set_setting("gift_topup_ts", str(int(now)))   # метка до покупки: даже при сбое не зацикливаемся и не покупаем дважды
    try:
        fctx: dict = {}
        ok = await issue_stars_via_fragment(uname, n, fctx, free=True)   # free: звезды для подарков — вне чистой прибыли, как и сами подарки
        if not ok:
            await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>автопополнение звезд для подарков не вышло</b>\n\nпопытка купить {n} ⭐ на {html.escape(uname)}: {html.escape(str(fctx.get('err_text') or 'неизвестная ошибка')[:150])}"
                               + ("\n<b>fragment не ответил вовремя — звезды могли уйти, проверьте кошелек и аккаунт</b>" if fctx.get("ambiguous") else "")
                               + f"\nна балансе бота {have} ⭐. пополните вручную. @cakewatch", TOPIC_GIFT)
            return
        link = await bot.create_invoice_link(title="пополнение баланса бота", description=f"{n} ⭐ на баланс бота grace (используются для подарков)",
                                             payload=f"fund_bot_stars:{admin}", provider_token="", currency="XTR", prices=[LabeledPrice(label="звезды", amount=n)])
        await log_to_group(f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> <b>автопополнение: куплено {n} ⭐ на {html.escape(uname)}</b>\n\n"
                           f"баланс бота был {have} ⭐ (меньше {LOW_STARS_LIMIT}). осталось оплатить счет — он у вас в личных сообщениях от бота.", TOPIC_GIFT)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=f"оплатить {n} ⭐", url=link, style="success")]])
        await bot.send_message(admin, f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> звезд у бота мало ({have} ⭐), я купил <b>{n} ⭐</b> на ваш аккаунт.\nнажмите кнопку и оплатите счет — звезды зачислятся на баланс бота, подарки из очереди уйдут.", reply_markup=kb)
    except Exception as e:
        logging.error(f"gift_autotopup: {e}")
        await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> автопополнение звезд: ошибка <code>{html.escape(str(e)[:150])}</code>. @cakewatch", TOPIC_GIFT)
    finally:
        _topup_busy = False

def record_gift_cost(user_id: int, stars: int, reason: str = "", ts: int | None = None, cost_rub: float | None = None):
    """расход на подарок от бота: звезды × себестоимость звезды сейчас (цена fragment × курс, по которому куплен TON на кошельке).
    рядом — «как в цене» (рынок + переплата) для курсовой разницы. вычитается из чистой прибыли (gifts_in_profit)"""
    try:
        mkt = None
        if cost_rub is None:
            ton = int(stars or 0) * get_star_cost_ton_db()
            last = float(_setting("last_ton_rub", 0) or 0)
            cost_rub = ton * (hist_rate("TON") or last)   # по курсу закупки TON (11.11.2026; раньше — по курсу «как в цене»)
            mkt = round(ton * (ton_cost_rate() or last), 4)
        db_query("INSERT INTO gift_costs (user_id, stars, cost_rub, created_at, reason, cost_mkt_rub) VALUES (?, ?, ?, ?, ?, ?)",
                 (user_id, int(stars or 0), round(cost_rub, 4), int(ts or time.time()), reason, mkt), commit=True)
    except Exception as e:
        logging.error(f"record_gift_cost: {e}")

def gift_closed(err) -> bool:
    """человек запретил принимать подарки (настройки приватности telegram) — повторять бессмысленно"""
    return "USER_DISALLOWED_STARGIFTS" in str(err or "").upper()

async def send_telegram_gift(user_id: int, gift_id: str, text: str, reason: str = "") -> str:
    """подарок от бота пользователю. возвращает:
    'sent' — отправлен; 'queued' — звезд на балансе бота не хватает, подарок в pending_gifts
    (flush_gift_queue отправит, когда баланс будет не меньше LOW_STARS_LIMIT); 'failed' — telegram отказал (в топик подарков с id)"""
    why = f" ({reason})" if reason else ""
    have = None
    try:
        gift, price = await gift_pick(gift_id)
        have = await bot_stars_amount()
        if price and have is not None and have < price:
            db_query("INSERT INTO pending_gifts (user_id, gift_id, price, text, created_at) VALUES (?, ?, ?, ?, ?)",
                     (user_id, gift, price, text, int(time.time())), commit=True)
            await log_to_group(
                f"<tg-emoji emoji-id='5323425394307671313'>✉️</tg-emoji> подарок пользователю <code>{user_id}</code>{why} в очереди: "
                f"на балансе бота {have} ⭐, нужно {price} ⭐. в очереди: {gift_queue_len()}",
                TOPIC_GIFT)
            await check_bot_star_balance()
            return "queued"
        err = await gift_send_api(user_id, gift, text)
        if err is None:
            record_gift_cost(user_id, price or GIFT_DEFAULT_STARS, reason or "подарок")
            asyncio.create_task(check_bot_star_balance())
            return "sent"
        err_text = str(err)
    except Exception as e:
        logging.error(f"send_telegram_gift {user_id}: {e}")
        err_text = f"{type(e).__name__}: {e}"
    if gift_closed(err_text):
        await log_to_group(
            f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> подарок пользователю <code>{user_id}</code>{why} не отправили: "
            f"у человека закрыт приём подарков в настройках telegram. звёзды не списаны", TOPIC_GIFT)
        return "failed"
    await log_to_group(
        f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> подарок пользователю <code>{user_id}</code>{why} не отправлен: "
        f"{html.escape(err_text[:200])}. баланс бота: {have if have is not None else 'не узнали'} ⭐",
        TOPIC_GIFT)
    return "failed"

async def backfill_gift_costs():
    """один раз: подарки, отправленные ботом до введения учета, берем из истории звезд бота (getStarTransactions) и записываем в gift_costs.
    стоимость — звезды × себестоимость звезды на тот момент (ближайшая по времени запись star_costs, не free); подарки с момента gift_costs_since пишутся вживую"""
    if _setting("gift_costs_backfilled"):
        return
    since = int(_setting("gift_costs_since") or time.time())
    allx, off = [], 0
    while True:
        res, err = await tg_api("getStarTransactions", {"offset": off, "limit": 100})
        if err or res is None:
            logging.warning(f"backfill_gift_costs: {err}")
            return   # попробуем при следующем запуске
        tx = res.get("transactions", [])
        allx += tx
        if len(tx) < 100:
            break
        off += 100
    costs = db_query("SELECT created_at, cost_rub / stars FROM star_costs WHERE stars > 0 AND COALESCE(free, 0) = 0 ORDER BY created_at", fetchall=True)
    now_rate = get_star_cost_ton_db() * (ton_cost_rate() or float(_setting("last_ton_rub", 0) or 0))
    n = total = 0
    for t in allx:
        rcv = t.get("receiver") or {}
        if rcv.get("transaction_type") != "gift_purchase" or int(t.get("date", 0)) >= since:
            continue
        ts = int(t["date"])
        rate = min(costs, key=lambda c: abs(c[0] - ts))[1] if costs else now_rate
        cost = int(t.get("amount", 0)) * rate
        db_query("INSERT INTO gift_costs (user_id, stars, cost_rub, created_at, reason) VALUES (?, ?, ?, ?, ?)", ((rcv.get("user") or {}).get("id"), int(t.get("amount", 0)), round(cost, 4), ts, "подарок (история бота)"), commit=True)
        n += 1; total += cost
    _set_setting("gift_costs_backfilled", "1")
    logging.info(f"backfill_gift_costs: {n} подарков на {total:.0f} руб.")
    await log_to_group(f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> учет подарков: записано {n} уже отправленных подарков на {total:.0f} ₽ (только справочно, в чистую прибыль не входят)", TOPIC_MAIN)

async def send_first_purchase_gift(user_id: int, uname: str):
    """мишка за первую покупку; лог «отправлен» — только при успехе (при очереди/сбое пишет send_telegram_gift)"""
    if CUR_PB.get():   # мишка — подарок grace, в партнерских ботах его нет
        return
    if await send_telegram_gift(user_id, GIFT_BEAR_ID, "поздравляем с первой покупкой!", reason="за первую покупку") == "sent":
        await log_to_group(f"<tg-emoji emoji-id='5323350541617637482'>💍</tg-emoji> пользователю {user_id} ({uname}) отправлен подарок за первую покупку!", TOPIC_GIFT)

async def flush_gift_queue():
    """отправляет подарки из очереди, когда баланс бота не меньше LOW_STARS_LIMIT; по порядку, пока хватает звезд на цену подарка"""
    rows = db_query("SELECT id, user_id, gift_id, price, text, attempts FROM pending_gifts WHERE status = 'pending' ORDER BY id", fetchall=True)
    if not rows:
        return
    have = await bot_stars_amount()
    if have is None or have < LOW_STARS_LIMIT:
        return
    for rid, uid, gift, price, text, attempts in rows:
        if have < price:
            break
        err = await gift_send_api(uid, gift, text)
        if err is None:
            have -= price
            record_gift_cost(uid, price or GIFT_DEFAULT_STARS, "подарок из очереди")
            db_query("UPDATE pending_gifts SET status = 'sent', sent_at = ?, attempts = ? WHERE id = ?", (int(time.time()), attempts + 1, rid), commit=True)
            await log_to_group(f"<tg-emoji emoji-id='5323350541617637482'>💍</tg-emoji> отправлен подарок из очереди пользователю <code>{uid}</code>. в очереди осталось: {gift_queue_len()}", TOPIC_GIFT)
        else:
            attempts += 1
            if gift_closed(err):   # приём подарков закрыт — больше не пробуем
                db_query("UPDATE pending_gifts SET attempts = ?, last_err = ?, status = 'failed' WHERE id = ?", (attempts, str(err)[:200], rid), commit=True)
                await log_to_group(
                    f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> подарок из очереди пользователю <code>{uid}</code> не отправили: "
                    f"у человека закрыт приём подарков в настройках telegram. звёзды не списаны, из очереди убран", TOPIC_GIFT)
                continue
            status = "failed" if attempts >= GIFT_QUEUE_MAX_TRIES else "pending"
            db_query("UPDATE pending_gifts SET attempts = ?, last_err = ?, status = ? WHERE id = ?", (attempts, str(err)[:200], status, rid), commit=True)
            await log_to_group(
                f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> подарок из очереди пользователю <code>{uid}</code> не отправлен "
                f"(попытка {attempts} из {GIFT_QUEUE_MAX_TRIES}): {html.escape(str(err)[:200])}"
                + (". больше не пробуем, см. базу" if status == "failed" else ""),
                TOPIC_GIFT)

async def gift_queue_scheduler():
    while True:
        try:
            await flush_gift_queue()
        except Exception as e:
            logging.error(f"gift_queue_scheduler: {e}")
        await asyncio.sleep(60)

_bal_cache = {"ts": 0.0, "val": None, "good_ts": 0.0}
_bal_lock = asyncio.Lock()
TONCENTER_API_KEY = (os.getenv("TONCENTER_API_KEY") or "").strip()

async def get_ton_balance_raw(address: str):
    """баланс кошелька в TON или None, если toncenter не ответил (ошибку нельзя путать с нулевым балансом!).
    запросы сериализованы и кэшируются на 4 с, на 429 — повтор с паузой"""
    if not address:
        return None
    async with _bal_lock:
        if time.time() - _bal_cache["ts"] < 4 and _bal_cache["val"] is not None:
            return _bal_cache["val"]
        headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
        for attempt in range(3):
            try:
                await tc_pace()
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
                    async with session.get(f"https://toncenter.com/api/v2/getAddressBalance?address={address}", headers=headers) as resp:
                        if resp.status == 200:
                            data = await resp.json()
                            if data.get("ok"):
                                val = int(data.get("result", 0)) / 1e9
                                _bal_cache.update(ts=time.time(), val=val, good_ts=time.time())
                                note_api("toncenter", True)
                                return val
                        elif resp.status == 429:
                            await asyncio.sleep(1.5 * (attempt + 1))
                            continue
            except Exception as e:
                logging.error(f"ton balance error: {e}")
            await asyncio.sleep(1.0)
        note_api("toncenter", False, "toncenter не ответил")
        return None

async def get_ton_balance(address: str) -> float:
    """для экранов: при сбое показываем последнее известное значение (до 30 минут), а не ноль"""
    val = await get_ton_balance_raw(address)
    if val is not None:
        return val
    if _bal_cache["val"] is not None and time.time() - _bal_cache["good_ts"] < 1800:
        return _bal_cache["val"]
    return 0.0

# --- USDT на кошельке (02.11.2026): fragment принимает оплату звезд и premium в USDT (сеть TON). владелец может пополнять кошелек долларами ---
USDT_MASTER = "EQCxE6mUtQJKFnGfaROTKOt1lZbDiiX1kCixRv7Nw2Id_sDs"
USDT_PAY = 1             # чем платить fragment: 0 — только TON, 1 — что дешевле по курсу закупки (и на что хватает), 2 — сначала USDT
USDT_GAS_EST_TON = 0.015  # оценка газа одного перевода USDT: fragment прикладывает 0,05 TON, излишек возвращается (уточнить по первой живой выдаче)
USDT_MIN_TON = 0.07      # без стольких TON на кошельке перевод USDT не отправить (газ платится в TON)
WALLET_TOPUP_MIN_USDT = 1.0
_usdt_cache = {"ts": 0.0, "val": None, "jw": None}
_usdt_lock = asyncio.Lock()

def _raw_addr(a) -> str:
    """адрес в сыром виде 0:hex (для сравнения EQ…/UQ…/0:…); не разобрался — как есть"""
    try:
        from pytoniq_core import Address
        return Address(str(a)).to_str(is_user_friendly=False).lower()
    except Exception:
        return str(a or "").lower()

async def get_usdt_balance_raw() -> float | None:
    """USDT на кошельке или None — toncenter не ответил (ошибку не путать с нулем). кэш 4 с; адрес нашего jetton-кошелька — в _usdt_cache['jw']"""
    if not WALLET_ADDRESS:
        return None
    async with _usdt_lock:
        if time.time() - _usdt_cache["ts"] < 4 and _usdt_cache["val"] is not None:
            return _usdt_cache["val"]
        headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
        for attempt in range(2):
            try:
                await tc_pace()
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session:
                    async with session.get("https://toncenter.com/api/v3/jetton/wallets", headers=headers,
                                           params={"owner_address": WALLET_ADDRESS, "jetton_address": USDT_MASTER, "limit": 1}) as resp:
                        status, data = resp.status, await resp.json(content_type=None)
                if status == 200 and isinstance(data, dict) and "jetton_wallets" in data:
                    w = (data["jetton_wallets"] or [None])[0]
                    val = int(w.get("balance") or 0) / 1e6 if w else 0.0
                    _usdt_cache.update(ts=time.time(), val=val, jw=_raw_addr(w["address"]) if w else None)
                    if abs(float(_setting("last_wallet_usdt", 0) or 0) - val) >= 0.000001:
                        _set_setting("last_wallet_usdt", round(val, 6))
                    return val
                if status == 429:
                    await asyncio.sleep(1.5 * (attempt + 1))
                    continue
            except Exception as e:
                logging.warning(f"usdt balance: {type(e).__name__}: {e}")
            await asyncio.sleep(1.0)
        return None

def usdt_per_star() -> float:
    """цена 1 ⭐ на fragment в USDT (по последней оплате в USDT; по умолчанию $0,015 — видно в заявке)"""
    try:
        v = float(_setting("usdt_per_star", 0.015) or 0.015)
    except ValueError:
        v = 0.015
    return v if v > 0 else 0.015

def ton_per_usdt() -> float:
    """курс fragment: сколько TON стоит 1 USDT покупки (цена звезды в TON / в USDT). по нему USDT-оплаты пересчитываются в TON:
    поиск оплаты в кошельке, запас кошелька, cost_ton у API-партнеров"""
    c = get_star_cost_ton_db()
    return c / usdt_per_star() if c > 0 else 0.0

def expected_usdt(kind: str, qty: int) -> float:
    if kind == "premium":
        v = float(_setting(f"premium_usdt_{int(qty)}", 0) or 0)
        k = ton_per_usdt()
        return v if v > 0 else (premium_ton(int(qty)) / k if k > 0 else 0.0)
    return int(qty) * usdt_per_star()

def usdt_cost_rate(market: float | None = None) -> float | None:
    """курс закупки USDT (₽ за 1 USDT) или None — не указан (тогда по рынку); плавает с рынком так же, как у TON"""
    f = _float_rate("USDT", market)
    if f:
        return f
    try:
        v = float(_setting("usdt_cost_rate") or 0)
    except ValueError:
        v = 0.0
    return v if v > 0 else None

async def usdt_rub_market() -> float:
    """рыночный курс USDT в рублях: курс TON в рублях / в долларах (тот же tonapi, что у TON)"""
    ton_rub, ton_usd = await get_rates()
    if ton_rub > 0 and ton_usd > 0:
        v = ton_rub / ton_usd
        _set_setting("last_usdt_rub", round(v, 4))
        return v
    return float(_setting("last_usdt_rub", 0) or 0)

async def usdt_rate_rub() -> float:
    """курс для себестоимости покупок в USDT: курс закупки, если указан, иначе рыночный"""
    m = await usdt_rub_market()
    return usdt_cost_rate(m) or m

def wallet_equiv_ton(ton: float, usdt: float | None = None) -> float:
    """запас кошелька в пересчете на TON по курсу fragment: TON + USDT. USDT считаются, только если есть TON на газ перевода"""
    if usdt is None:
        usdt = float(_setting("last_wallet_usdt", 0) or 0)
    k = ton_per_usdt()
    return max(0.0, ton or 0.0) + (usdt * k if usdt > 0 and k > 0 and (ton or 0) >= USDT_MIN_TON else 0.0)

def wallet_text(ton: float, usdt: float | None = None) -> str:
    """«12.34 TON» или «12.34 TON + 50.00 USDT»"""
    if usdt is None:
        usdt = float(_setting("last_wallet_usdt", 0) or 0)
    return f"{ton:.2f} TON" + (f" + {usdt:.2f} USDT" if usdt >= 0.01 else "")

_rates_cache = {"ts": 0.0, "val": (0.0, 0.0)}
_rates_lock = asyncio.Lock()

async def get_rates() -> tuple[float, float]:
    """курс TON (rub, usd); удачный ответ кэшируется на 30 с — раньше каждый вызов ходил в tonapi (мини-апп грузился ~0.8 с).
    курс старше 30 с, но не старше 10 мин отдаем сразу и обновляем в фоне"""
    age = time.time() - _rates_cache["ts"]
    if _rates_cache["val"][0] > 0 and age < 30:
        return _rates_cache["val"]
    if _rates_cache["val"][0] > 0 and age < 600:
        if not _rates_lock.locked():
            asyncio.create_task(_refresh_rates())
        return _rates_cache["val"]
    return await _refresh_rates()

async def _refresh_rates() -> tuple[float, float]:
    async with _rates_lock:
        if time.time() - _rates_cache["ts"] < 30 and _rates_cache["val"][0] > 0:
            return _rates_cache["val"]
        val = await _fetch_rates()
        if val[0] > 0:
            _rates_cache.update(ts=time.time(), val=val)
            _set_setting("last_ton_rub", val[0])   # сохраненный курс (админка, оценки себестоимости) — всегда свежий, а не с последней выдачи (владелец, 24.10.2026)
        return val

async def _fetch_rates() -> tuple[float, float]:
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get("https://tonapi.io/v2/rates?tokens=ton&currencies=rub,usd") as resp:
                if resp.status == 200:
                    data = await resp.json()
                    prices = data.get("rates", {}).get("TON", {}).get("prices", {})
                    ton_rub = float(prices.get("RUB", 0.0))
                    ton_usd = float(prices.get("USD", 0.0))
                    return ton_rub, ton_usd
    except Exception as e:
        logging.error(f"rates error: {e}")
    return 0.0, 0.0

WALLET_TOPUP_MIN_TON = 0.1  # меньшие приросты считаем шумом

async def notify_wallet_topup(wallet_balance: float, approx_stars: int):
    """уведомление в инфо, если баланс TON-кошелька вырос"""
    if wallet_balance <= 0:
        return  # get_ton_balance вернул 0 при ошибке сети — не трогаем сохраненное значение
    res = db_query("SELECT value FROM settings WHERE key = 'last_wallet_ton'", fetchone=True)
    last = float(res[0]) if res and res[0] else None
    last_ts = int(float(_setting("last_wallet_ts", 0) or 0))
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('last_wallet_ton', ?)", (str(wallet_balance),), commit=True)
    _set_setting("last_wallet_ts", int(time.time()))
    if last is not None and wallet_balance - last >= WALLET_TOPUP_MIN_TON:
        # сколько реально пришло — по входящим переводам в сети, а не по росту баланса: между проверками с кошелька могли уйти выдачи
        # (29.10.2026: пришло 12,4 TON, а рост баланса был 11,17 — выдача 100 ⭐ съела разницу, курс закупки записался 113 ₽ вместо 102)
        inc = await wallet_incoming_since(last_ts)
        ton = inc if inc and inc >= (wallet_balance - last) - 0.01 else wallet_balance - last
        before = max(0.0, wallet_balance - ton)
        spent = max(0.0, last - before)
        await log_to_group(
            f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>баланс кошелька пополнен!</b>\n\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> +{ton:.2f} TON (было {last:.2f}, стало <b>{wallet_balance:.2f} TON</b>"
            + (f", за это время ушло на выдачи {spent:.2f} TON" if spent >= 0.01 else "") + ")\n"
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> хватит примерно на: <b>{approx_stars} ⭐</b>",
            TOPIC_MAIN)
        try:
            await ask_ton_rate(ton, before)   # почём куплен — для себестоимости и прибыли
        except Exception as e:
            logging.error(f"ask_ton_rate: {e}")

async def wallet_incoming_since(since_ts: int) -> float | None:
    """сумма входящих переводов на кошелёк (TON) после since_ts по сети (toncenter); каждый перевод считается один раз
    (settings.topup_seen_lt). None — сеть не ответила или неизвестно, с какого момента считать"""
    if not WALLET_ADDRESS or since_ts <= 0:
        return None
    try:
        headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
        await tc_pace()
        async with aiohttp.ClientSession() as session:
            async with session.get("https://toncenter.com/api/v2/getTransactions", params={"address": WALLET_ADDRESS, "limit": 50},
                                   headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                data = await resp.json()
        if not data.get("ok"):
            return None
    except Exception as e:
        logging.warning(f"wallet_incoming_since: {e}")
        return None
    seen = int(_setting("topup_seen_lt", 0) or 0)
    total, mx = 0.0, seen
    for t in data.get("result", []):
        lt = int(t["transaction_id"]["lt"])
        v = int((t.get("in_msg") or {}).get("value") or 0)
        if v <= 0 or not (t.get("in_msg") or {}).get("source") or lt <= seen or int(t["utime"]) < since_ts - 30:
            continue
        if _usdt_cache.get("jw") and _raw_addr(t["in_msg"]["source"]) == _usdt_cache["jw"]:
            continue   # излишек газа перевода USDT и уведомления jetton-кошелька — не пополнение TON
        total += v / 1e9; mx = max(mx, lt)
    if mx > seen:
        _set_setting("topup_seen_lt", mx)
    return total or None

async def usdt_incoming_since(since_ts: int) -> float | None:
    """сумма входящих переводов USDT на кошелек после since_ts (toncenter v3, каждый перевод один раз — settings.usdt_seen_lt). None — сеть не ответила"""
    if not WALLET_ADDRESS or since_ts <= 0:
        return None
    try:
        headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
        await tc_pace()
        async with aiohttp.ClientSession() as session:
            async with session.get("https://toncenter.com/api/v3/jetton/transfers", headers=headers, timeout=aiohttp.ClientTimeout(total=10),
                                   params={"owner_address": WALLET_ADDRESS, "jetton_master": USDT_MASTER, "direction": "in", "limit": 50, "sort": "desc"}) as resp:
                data = await resp.json(content_type=None)
        rows = data.get("jetton_transfers") if isinstance(data, dict) else None
        if rows is None:
            return None
    except Exception as e:
        logging.warning(f"usdt_incoming_since: {e}")
        return None
    seen = int(_setting("usdt_seen_lt", 0) or 0)
    total, mx = 0.0, seen
    for t in rows:
        lt = int(t.get("transaction_lt") or 0)
        if lt <= seen or int(t.get("transaction_now") or 0) < since_ts - 30 or t.get("transaction_aborted"):
            continue
        total += int(t.get("amount") or 0) / 1e6; mx = max(mx, lt)
    if mx > seen:
        _set_setting("usdt_seen_lt", mx)
    return total or None

async def notify_usdt_topup(usdt: float, ton: float | None = None):
    """баланс USDT вырос — лог в инфо и вопрос владельцу «сколько рублей потратил» (курс закупки USDT для себестоимости, ДДС)"""
    last_raw = _setting("usdt_seen_bal")
    last_ts = int(float(_setting("usdt_seen_ts", 0) or 0))
    if last_raw is not None and abs(float(last_raw) - usdt) < 0.000001:
        return
    _set_setting("usdt_seen_bal", round(usdt, 6))
    _set_setting("usdt_seen_ts", int(time.time()))
    if last_raw is None:
        return   # первый запуск: только запоминаем
    last = float(last_raw)
    if usdt - last < WALLET_TOPUP_MIN_USDT:
        return
    inc = await usdt_incoming_since(last_ts)
    got = inc if inc and inc >= (usdt - last) - 0.01 else usdt - last
    before = max(0.0, usdt - got)
    k = ton_per_usdt()
    stars = int(wallet_equiv_ton(ton if ton is not None else float(_setting("last_wallet_ton", 0) or 0), usdt) / get_star_cost_ton_db()) if get_star_cost_ton_db() > 0 else 0
    await log_to_group(
        f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>кошелёк пополнен на {got:.2f} USDT</b>\n\n"
        f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> было {last:.2f}, стало <b>{usdt:.2f} USDT</b>"
        + (f" (≈ {usdt * k:.2f} TON по курсу fragment)" if k > 0 else "") + "\n"
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> всего на кошельке хватит примерно на: <b>{stars} ⭐</b>"
        + ("" if (ton or 0) >= USDT_MIN_TON else f"\n<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch на кошельке меньше {USDT_MIN_TON} TON — нечем платить газ перевода USDT, докиньте немного TON"),
        TOPIC_MAIN)
    try:
        await ask_ton_rate(got, before, "topup", "USDT")
    except Exception as e:
        logging.error(f"ask_ton_rate usdt: {e}")

WALLET_WATCH_INTERVAL = 10  # секунд между проверками баланса кошелька

async def wallet_watcher_scheduler():
    """быстрая проверка баланса: пополнение замечаем за ~10 секунд (раньше — до 5 минут), сразу шлем уведомление и снимаем режим низкого баланса"""
    last = None
    last_usdt = None
    while True:
        await asyncio.sleep(WALLET_WATCH_INTERVAL)
        try:
            bal = await get_ton_balance_raw(WALLET_ADDRESS) if WALLET_ADDRESS else None
            if bal is None or bal <= 0:
                continue  # ошибка сети — не сбрасываем сохраненное значение
            usdt = await get_usdt_balance_raw()
            if usdt is not None:
                await notify_usdt_topup(usdt, bal)
            cost = get_star_cost_ton_db()
            low_now = cost > 0 and int(max(0.0, wallet_equiv_ton(bal, usdt) - 0.05) / cost) < LOW_WALLET_STARS
            usdt_up = usdt is not None and last_usdt is not None and usdt - last_usdt >= 0.01
            if (last is not None and bal - last >= 0.01) or usdt_up or (low_now and not get_low_balance_mode()):
                await check_wallet_and_adjust_markup(bal)   # пополнение или кошелёк опустел — режим наценки меняется за ~10 с
            last = bal
            if usdt is not None:
                last_usdt = usdt
        except Exception as e:
            logging.error(f"wallet_watcher error: {e}")

async def check_wallet_and_adjust_markup(balance: float | None = None):
    if not WALLET_ADDRESS:
        return
    try:
        wallet_balance = balance if balance is not None else await get_ton_balance_raw(WALLET_ADDRESS)
        if wallet_balance is None:
            return  # toncenter не ответил — ничего не меняем, чтобы не включать режим низкого баланса по ошибке
        current_star_cost_ton = get_star_cost_ton_db()
        if current_star_cost_ton <= 0:
            return
            
        safe_balance = max(0.0, wallet_equiv_ton(wallet_balance) - 0.05)   # TON + USDT в пересчете по курсу fragment
        approx_stars = int(safe_balance / current_star_cost_ton)
        
        await notify_wallet_topup(wallet_balance, approx_stars)
        
        is_low = get_low_balance_mode()

        if approx_stars < LOW_WALLET_STARS and not is_low:
            current_m = get_base_markup()
            if current_m != 30.0:
                set_saved_markup_percent(current_m)
            set_markup_percent(30.0)
            set_low_balance_mode(True)
            await log_to_group(
                f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch <b>внимание! низкий баланс кошелька!</b>\n\n"
                f"осталось примерно на: <b>{approx_stars} ⭐</b> ({wallet_text(wallet_balance)}).\n"
                f"наценка автоматически увеличена до <b>30%</b>.", 
                TOPIC_MAIN
            )
            
        elif approx_stars >= LOW_WALLET_STARS and is_low:
            saved_m = get_saved_markup_percent()
            set_markup_percent(saved_m)
            set_low_balance_mode(False)
            asyncio.create_task(notify_price_back())   # подписавшимся «сообщить, когда цена вернётся»
            await log_to_group(
                f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> @cakewatch <b>баланс кошелька восстановлен!</b>\n\n"
                f"хватит примерно на: <b>{approx_stars} ⭐️</b> ({wallet_text(wallet_balance)}).\n"
                f"возвращена обычная наценка: <b>{saved_m}%</b>.", 
                TOPIC_MAIN
            )
        if get_low_balance_mode() != is_low:
            await refresh_star_price(force_log=True)   # новая цена и лог о ней — сразу, а не через 5 мин
    except Exception as e:
        logging.error(f"Ошибка проверки баланса для наценки: {e}")

# --- прямые вызовы bot api 10.x (rich messages, drafts) ---
# aiogram пока не знает методов sendRichMessage / sendRichMessageDraft и параметра rich_message,
# поэтому дергаем их напрямую через http.

_http_session: aiohttp.ClientSession | None = None

_net_log_ts: dict = {}

def _log_net_error(method: str, msg: str):
    """пишем в журнал не чаще раза в минуту на метод; таблица цен обновится на следующем тике"""
    now = time.time()
    if now - _net_log_ts.get(method, 0) >= 60:
        _net_log_ts[method] = now
        log = logging.warning if method == "editMessageText" else logging.error
        log(f"tg_api {method} network error: {msg}")

async def tg_api(method: str, payload: dict, _retry: bool = False):
    """возвращает (result, error_description). error_description == None при успехе."""
    global _http_session
    if _http_session is None or _http_session.closed:
        _http_session = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15))
    data = None
    attempts = 1 if method == "editMessageText" else 3
    request_opts = {"timeout": aiohttp.ClientTimeout(total=5)} if attempts == 1 else {}
    for attempt in range(attempts):
        try:
            async with _http_session.post(f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", json=payload, **request_opts) as resp:
                data = await resp.json()
            break
        except (aiohttp.ClientError, asyncio.TimeoutError, json.JSONDecodeError) as e:
            msg = f"{type(e).__name__}: {e}".rstrip(": ").replace(BOT_TOKEN, "[скрыто]")
            if attempt + 1 < attempts and _net_retry_safe(method, msg):
                await asyncio.sleep(0.7 * (attempt + 1))
                continue
            _log_net_error(method, msg)
            return None, "network: " + msg
    if data.get("ok"):
        return data.get("result"), None
    ra = (data.get("parameters") or {}).get("retry_after")
    if ra and ra <= 8 and method != "editMessageText" and not _retry:   # лимит telegram: ждем и пробуем один раз (живые правки главного экрана пропускают тик сами)
        await asyncio.sleep(ra + 0.3)
        return await tg_api(method, payload, _retry=True)
    return None, data.get("description", "unknown error")

def kb_to_json(kb: InlineKeyboardMarkup | None):
    return kb.model_dump(mode="json", exclude_none=True) if kb else None

# --- плавная генерация сообщений (sendMessageDraft / sendRichMessageDraft) ---

STREAM_STEPS = 8       # на сколько кусков режем сообщение (меньше — быстрее, но грубее)
STREAM_DELAY = 0.03    # пауза между шагами, сек (сам запрос к telegram уже занимает ~0.1–0.2 с)

_UNIT_RE = re.compile(
    r"<tg-emoji[^>]*>.*?</tg-emoji>"      # премиум-эмодзи целиком (1 видимый символ)
    r"|<tg-time[^>]*>.*?</tg-time>"       # время целиком
    r"|<[^>]+>"                           # любой другой тег
    r"|&\w+;|&#\d+;"                      # html-сущность целиком
    r"|.",                                # обычный символ
    re.S,
)
_VOID_TAGS = {"br", "hr", "img", "input", "tg-map", "video", "audio"}

def _is_plain_tag(u: str) -> bool:
    """обычный тег (не атомарные tg-emoji / tg-time, которые считаются одним видимым символом)"""
    return u.startswith("<") and not u.startswith("<tg-emoji") and not u.startswith("<tg-time")

def html_stream_steps(src: str, steps: int = STREAM_STEPS) -> list[str]:
    """режет html на нарастающие валидные префиксы (теги закрываются, эмодзи/сущности не рвутся,
    внутри таблицы режем только по границе строки). последний (полный) шаг не включается."""
    units = _UNIT_RE.findall(src)
    total = sum(1 for u in units if not _is_plain_tag(u))
    if total <= 1:
        return []
    step_size = max(1, total // steps)
    next_target = step_size
    stack: list[str] = []
    out: list[str] = []
    visible = 0
    table_depth = 0
    buf: list[str] = []
    for u in units:
        buf.append(u)
        if _is_plain_tag(u):
            m = re.match(r"<(/?)([a-zA-Z0-9-]+)", u)
            if not m:
                continue
            closing, name = m.group(1) == "/", m.group(2).lower()
            if closing:
                if name in stack:
                    while stack and stack.pop() != name:
                        pass
                if name == "table":
                    table_depth = max(0, table_depth - 1)
            elif not u.endswith("/>") and name not in _VOID_TAGS:
                stack.append(name)
                if name == "table":
                    table_depth += 1
            # граница строки таблицы — допустимая точка среза
            if closing and name == "tr" and visible >= next_target and visible < total:
                out.append("".join(buf) + "".join(f"</{t}>" for t in reversed(stack)))
                next_target = visible + step_size
            continue
        visible += 1
        if visible >= next_target and visible < total and table_depth == 0:
            out.append("".join(buf) + "".join(f"</{t}>" for t in reversed(stack)))
            next_target = visible + step_size
    return out

STREAM_DRAFTS = True   # False — полностью отключить анимацию печати (если на каком-то клиенте остается пустое место под сообщением)

_start_hist: dict = {}   # user_id -> времена последних /start (для автоопределения вылетающего клиента)
_lite_cache: dict = {}

def is_lite(user_id) -> bool:
    """упрощенный режим главного экрана: обычная картинка + текст, без rich, черновиков и правок каждые 10 с"""
    if user_id not in _lite_cache:
        r = db_query("SELECT home_mode FROM users WHERE user_id = ?", (user_id,), fetchone=True)
        _lite_cache[user_id] = bool(r and r[0] == "lite")
    return _lite_cache[user_id]

def set_lite(user_id: int, on: bool):
    db_query("UPDATE users SET home_mode = ? WHERE user_id = ?", ("lite" if on else None, user_id), commit=True)
    _lite_cache[user_id] = on

async def maybe_auto_lite(user_id: int):
    """клиент, который падает на rich-сообщении, перезапускают и снова жмут /start. два /start за 3 минуты
    (при том что человек не из админов) → переводим его в упрощенный режим. у остальных ничего не меняется."""
    if user_id in ADMIN_IDS or is_lite(user_id):
        return
    now = time.time()
    h = [t for t in _start_hist.get(user_id, []) if now - t < 180] + [now]
    _start_hist[user_id] = h[-5:]
    if len(h) >= 2:
        set_lite(user_id, True)

async def stream_draft(chat_id: int, html_text: str, rich: bool = False, delay: float = STREAM_DELAY):
    """плавно «печатает» сообщение черновиком (как официальный бот с кодами).
    работает только в личных чатах; любая ошибка просто молча отключает анимацию —
    итоговое сообщение все равно отправляется обычным способом."""
    if CUR_PB.get():   # черновики идут сырым запросом от основного бота — партнерскому человеку не нужны
        return
    if not STREAM_DRAFTS or not chat_id or chat_id < 0 or is_lite(chat_id):
        return
    html_text = re.sub(r"<img[^>]*/>", "", html_text)  # картинка в черновике не нужна (делает его высоким)
    try:
        draft_id = random.randint(1, 2_000_000_000)
        for part in html_stream_steps(html_text):
            if rich:
                _, err = await tg_api("sendRichMessageDraft", {"chat_id": chat_id, "draft_id": draft_id, "rich_message": {"html": part}})
            else:
                _, err = await tg_api("sendMessageDraft", {"chat_id": chat_id, "draft_id": draft_id, "text": part, "parse_mode": "HTML"})
            if err:
                logging.info(f"draft off ({'rich' if rich else 'text'}): {err}")
                return
            await asyncio.sleep(delay)
    except Exception as e:
        logging.error(f"stream_draft error: {e}")

# --- live-таблица цен на главном экране ---

LIVE_INTERVAL = 10          # секунд между обновлениями
LIVE_BATCH = 10            # правок главного экрана в секунду (лимит telegram на бота ~30 сообщений/с — остальное нужно для ответов клиентам)
LIVE_FORCE_EDIT = 60       # если цены не менялись — все равно обновляем не чаще раза в минуту (меньше перезагрузок картинки)
LIVE_TTL = 48 * 3600        # сколько секунд главное меню живет в live-режиме (пока не удалено/не заменено другим экраном)
LIVE_PACKS = (50, 100, 500, 1000)
STAR_EMOJI = "⭐"
HOME_PHOTO_ID = "stars"   # id медиа внутри rich-сообщения
_home_photo = {"file_id": None, "tried": False}

# chat_id -> {"msg_id", "is_admin", "expires"}: по одному live-сообщению на чат
class PersistentLive(dict):
    """live_home с сохранением в sqlite: после перезагрузки бот продолжает обновлять уже открытые главные меню"""
    def __setitem__(self, chat_id, st):
        super().__setitem__(chat_id, st)
        db_query("INSERT OR REPLACE INTO live_home (chat_id, msg_id, user_id, is_admin, expires) VALUES (?, ?, ?, ?, ?)",
                 (chat_id, st["msg_id"], st["user_id"], int(bool(st["is_admin"])), int(st["expires"])), commit=True)

    def pop(self, chat_id, *default):
        if chat_id in self:
            db_query("DELETE FROM live_home WHERE chat_id = ?", (chat_id,), commit=True)
        return super().pop(chat_id, *default)

    def load(self):
        for chat_id, msg_id, user_id, is_admin, expires in db_query("SELECT chat_id, msg_id, user_id, is_admin, expires FROM live_home", fetchall=True):
            dict.__setitem__(self, chat_id, {"msg_id": msg_id, "user_id": user_id, "is_admin": bool(is_admin),
                                             "expires": expires or time.time() + LIVE_TTL, "key": None, "edited_at": 0})

live_home = PersistentLive()
_unit_price_cache = {"ts": 0.0, "val": 0.0, "fixed_val": 0.0}

async def get_unit_price(user_id=None) -> float:
    """цена 1 звезды в рублях (та же формула, что при покупке), с кэшем на 8 секунд.
    для пользователей с 0 заказов — по фиксированной наценке"""
    if in_pb():   # партнерский бот — своя фиксированная наценка, мимо общего кэша
        return await pb_unit_cost_price()
    if at_cost(user_id):   # владелец — по себестоимости, мимо общего кэша
        ton_rub = await price_rate_rub()
        return get_star_cost_ton_db() * ton_rub if ton_rub > 0 else await get_dynamic_star_price()
    key = "fixed_val" if has_fixed_markup(user_id) else "val"
    if time.time() - _unit_price_cache["ts"] < 8 and _unit_price_cache[key] > 0:
        return _unit_price_cache[key]
    ton_rub = await price_rate_rub()
    if ton_rub > 0:
        base_cost = get_star_cost_ton_db() * ton_rub
        _unit_price_cache["val"] = base_cost * (1 + get_markup_percent() / 100.0)
        _unit_price_cache["fixed_val"] = base_cost * (1 + (newbie_markup() + newbie_test_extra()) / 100.0)
    else:
        _unit_price_cache["val"] = _unit_price_cache["fixed_val"] = await get_dynamic_star_price()
    _unit_price_cache["ts"] = time.time()
    return _unit_price_cache[key]

def home_plain_text(promo_msg: str = "") -> str:
    return (
        f"{promo_msg}"
        "<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> <b>добро пожаловать в grace!</b>\n\n"
        "<tg-emoji emoji-id='5323490746530050167'>❤</tg-emoji> только здесь вы можете быстро приобрести <b>звезды по низкой цене</b>\n\n"
        "<tg-emoji emoji-id='5323737599775386305'>❤️</tg-emoji> <b>новости — t.me/grace_stars</b>"
    )

def _home_photo_sig() -> str:
    st = os.stat("stars.jpg")
    return f"{st.st_size}:{int(st.st_mtime)}"

async def get_home_photo_id():
    """file_id для stars.jpg. хранится в settings и переживает перезапуски — картинка заливается заново,
    только если сам файл поменялся (раньше заливалась в лог-группу при каждом старте бота)"""
    if _home_photo["file_id"] or _home_photo["tried"]:
        return _home_photo["file_id"]
    _home_photo["tried"] = True
    try:
        sig = _home_photo_sig()
    except OSError:
        sig = ""
    saved = _setting("home_photo_file_id")
    if saved and _setting("home_photo_sig") == sig:
        _home_photo["file_id"] = saved
        return saved
    targets = [t for t in [*ADMIN_IDS, LOG_GROUP_ID] if t]   # сначала личка админа, не группа с логами
    for target in targets:
        try:
            m = await bot.send_photo(target, FSInputFile("stars.jpg"), disable_notification=True)
            _home_photo["file_id"] = m.photo[-1].file_id
            _set_setting("home_photo_file_id", _home_photo["file_id"])
            _set_setting("home_photo_sig", sig)
            try: await bot.delete_message(target, m.message_id)
            except Exception: pass
            return _home_photo["file_id"]
        except Exception as e:
            logging.warning(f"не удалось получить file_id для stars.jpg через {target}: {e}")
    return None

def home_rich_message(html_text: str) -> dict:
    msg = {"html": html_text}
    if _home_photo["file_id"]:
        msg["media"] = [{"id": HOME_PHOTO_ID, "media": {"type": "photo", "media": _home_photo["file_id"]}}]
    return msg

def get_user_discount(user_id: int, amount: int | None = None) -> float:
    """итоговая скидка пользователя: большая из личной (рулетка/серия/промокод) и действующей акции"""
    return float(current_discount_info(user_id, amount)[0] or 0)

def home_pack_prices(unit_price: float, user_id: int | None, packs) -> list:
    """[(n, цена со скидкой, цена без скидки или None)] — скидка считается на каждый пакет отдельно:
    «скидка от 300 ⭐» из рулетки действует только на пакеты от 300, обычная — на все"""
    out = []
    for n in packs:
        base = n * unit_price * volume_factor(n, user_id)
        d = float(current_discount_info(user_id, n)[0] or 0) if user_id else 0.0
        out.append((n, base * (1 - d / 100.0), base if 0 < d < 100 else None))
    return out

def home_discount_lines(user_id: int | None, rich: bool = True) -> list:
    """строки про личные плюшки на главном экране: скидка (с условием и сроком), бонусные звезды к следующей покупке.
    акция показывается отдельным баннером. rich=False — без tg-time (упрощенный экран)"""
    if not user_id:
        return []
    out = []
    pct, src = personal_discount_info(user_id)
    if pct:
        mn = discount_min_of(src)
        what = f"скидка {pct:g}%" + (f" на заказ от {mn} ⭐" if mn else "")
        origin = re.sub(r"\s*·\s*от \d+ ⭐$", "", str(src or "")).strip()
        exp = discount_expires_at(user_id)
        if exp:
            when = (f"<tg-time unix=\"{int(exp)}\" format=\"r\">скоро</tg-time>" if rich else f"через {left_text(exp)}")
            tail = f" — сгорит {when}"
        else:
            tail = ""
        out.append(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>у вас {what}</b>"
                   + (f" ({html.escape(origin)})" if origin else "") + tail)
    bs = bonus_stars_of(user_id)
    if bs:
        out.append(f"<tg-emoji emoji-id='5323406973192940601'>🏆</tg-emoji> <b>+{bs} ⭐ к следующей покупке</b> — придут вместе с заказом")
    return out

def build_home_rich_html(unit_price: float, promo_msg: str = "", discount: float = 0.0, user_id: int | None = None) -> str:
    fl = flash_best(user_id) if user_id else None
    if fl:
        banner = (f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>акция «{html.escape(fl[1])}»: скидка {fl[0]:g}%</b> — "
                  f"закончится <tg-time unix=\"{fl[2]}\" format=\"r\">скоро</tg-time>")
        promo_msg = (banner + "<br>" + promo_msg) if promo_msg else banner
    last = last_purchase_stars(user_id) if user_id else None
    packs = sorted(set(LIVE_PACKS) | ({last} if last else set()))
    # при скидке на пакет: старая цена зачеркнута, рядом цена со скидкой
    rows = "".join(
        f"<tr><td>{STAR_EMOJI} {n}" + (" · ваша прошлая" if n == last and n not in LIVE_PACKS else "") + "</td><td>"
        + (f"<s>{old:.2f}</s> <b>{price:.2f} ₽</b>" if old else f"{price:.2f} ₽") + "</td></tr>"
        for n, price, old in home_pack_prices(unit_price, user_id, packs)
    )
    perks = home_discount_lines(user_id)
    if perks:
        promo_msg = (promo_msg.strip() + "<br>" if promo_msg.strip() else "") + "<br>".join(perks)
    promo_block = f"<p>{promo_msg.strip()}</p>" if promo_msg.strip() else ""
    photo_block = f'<img src="tg://photo?id={HOME_PHOTO_ID}"/>' if _home_photo["file_id"] else ""
    discount_note = " · скидка учтена" if any(o for _, _, o in home_pack_prices(unit_price, user_id, packs)) else ""
    return (
        f"{photo_block}"
        f"{promo_block}"
        "<h1><tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> добро пожаловать в grace!</h1>"
        "<p><tg-emoji emoji-id='5323490746530050167'>❤</tg-emoji> только здесь вы можете быстро приобрести <b>звезды по низкой цене</b></p>"
        + (f"<footer>{reviews_badge()}</footer>" if reviews_badge() else "") +
        "<table bordered>"
        "<tr><th>звезды</th><th>цена</th></tr>"
        f"{rows}"
        "</table>"
        f"<footer>цены проверяются каждые {LIVE_INTERVAL} сек{discount_note} · обновлено "
        f"<tg-time unix=\"{int(time.time())}\" format=\"r\">только что</tg-time></footer>"
        "<p><tg-emoji emoji-id='5323737599775386305'>❤️</tg-emoji> <b>новости — t.me/grace_stars</b></p>"
    )

def _home_key(unit: float, user_id: int):
    # скидка «от N ⭐» не видна без объема — в ключ кладем скидку на крупный пакет и бонусные звезды
    d = get_user_discount(user_id)
    return (round(unit * (1 - d / 100.0), 2), d, get_user_discount(user_id, max(LIVE_PACKS)), discount_expires_at(user_id), bonus_stars_of(user_id))

async def show_home_lite(event, promo_msg: str, kb):
    """упрощенный главный экран: фото + обычный текст со ценой (без rich, таблицы и живых обновлений)"""
    is_cb = isinstance(event, types.CallbackQuery)
    chat_id = event.message.chat.id if is_cb else event.chat.id
    user_id = event.from_user.id
    unit = await get_unit_price(user_id)
    lines = "\n".join(f"{STAR_EMOJI} {n} — " + (f"<s>{old:.2f}</s> <b>{price:.2f} ₽</b>" if old else f"{price:.2f} ₽")
                      for n, price, old in home_pack_prices(unit, user_id, sorted(LIVE_PACKS)))
    perks = home_discount_lines(user_id, rich=False)
    text = home_plain_text(promo_msg) + f"\n\n<b>цены:</b>\n{lines}" + ("\n\n" + "\n".join(perks) if perks else "")
    rows = list(kb.inline_keyboard) + [[InlineKeyboardButton(text="полная версия", callback_data="home_rich", icon_custom_emoji_id="5323266149805240687")]]
    kb2 = InlineKeyboardMarkup(inline_keyboard=rows)
    try:
        await bot.send_photo(chat_id, FSInputFile("stars.jpg"), caption=text, reply_markup=kb2)
        if is_cb:
            try: await event.message.delete()
            except Exception: pass
    except Exception as e:
        logging.error(f"show_home_lite error: {e}")

async def show_home(event, promo_msg: str = ""):
    """главный экран: rich-сообщение с live-таблицей цен.
    из rich-экрана переходим правкой на месте (без удаления/отправки — нет «прыжка» чата),
    при ошибке откатываемся на старое фото-меню."""
    is_cb = isinstance(event, types.CallbackQuery)
    chat_id = event.message.chat.id if is_cb else event.chat.id
    user_id = event.from_user.id
    is_admin = is_staff(user_id)
    kb = main_menu_kb(is_admin, user_id)

    live_home.pop(chat_id, None)
    if is_lite(user_id):
        return await show_home_lite(event, promo_msg, kb)
    unit = await get_unit_price(user_id)
    await get_home_photo_id()
    html_text = build_home_rich_html(unit, promo_msg, get_user_discount(user_id), user_id=user_id)

    old_msg = event.message if is_cb else None

    # из callback: сначала отправляем новое сообщение внизу чата, потом удаляем старое —
    # так iOS не «уезжает» вверх из-за смены высоты сообщения
    if is_cb:
        res, err = await tg_api("sendRichMessage", {
            "chat_id": chat_id, "rich_message": home_rich_message(html_text), "reply_markup": kb_to_json(kb),
        })
        if res:
            try: await old_msg.delete()
            except Exception: pass
            live_home[chat_id] = {"msg_id": res["message_id"], "user_id": user_id, "is_admin": is_admin, "expires": time.time() + LIVE_TTL,
                                  "key": _home_key(unit, user_id), "edited_at": time.time()}
            return
        logging.warning(f"sendRichMessage из callback не удался ({err})")
        try: await old_msg.delete()
        except Exception: pass

    # анимируем только вступление: таблица приходит уже целиком в финальном сообщении
    await stream_draft(chat_id, html_text.split("<table")[0], rich=True)

    res, err = await tg_api("sendRichMessage", {
        "chat_id": chat_id,
        "rich_message": home_rich_message(html_text),
        "reply_markup": kb_to_json(kb),
    })
    if err or not res:
        logging.error(f"sendRichMessage failed, fallback to photo menu: {err}")
        try:
            await bot.send_photo(chat_id, FSInputFile("stars.jpg"), caption=home_plain_text(promo_msg), reply_markup=kb)
        except Exception as e:
            logging.error(f"fallback home error: {e}")
        return

    live_home[chat_id] = {"msg_id": res["message_id"], "user_id": user_id, "is_admin": is_admin, "expires": time.time() + LIVE_TTL,
                                "key": _home_key(unit, user_id), "edited_at": time.time()}

# временные ответы telegram: 08.11.2026 при 502 у telegram таблица цен навсегда остановилась у 7 человек
TG_TRANSIENT = ("bad gateway", "gateway timeout", "internal server error", "service unavailable",
                "canceled by new edit", "retry after")

async def _update_live_home(chat_id: int, st: dict, unit: float):
    unit = await get_unit_price(st["user_id"])  # цена зависит от пользователя (у новичков фиксированная наценка)
    discount = get_user_discount(st["user_id"])
    key = _home_key(unit, st["user_id"])
    # принудительное обновление раз в минуту, но не чаще, чем позволяет бюджет: при тысячах открытых меню интервал растет (n / 5 в секунду)
    force = max(LIVE_FORCE_EDIT, len(live_home) / (LIVE_BATCH * 0.5))
    if st.get("key") == key and time.time() - st.get("edited_at", 0) < force:
        return  # ничего не изменилось — не трогаем сообщение, чтобы не перезапускать загрузку картинки
    html_text = build_home_rich_html(unit, discount=discount, user_id=st["user_id"])
    _, err = await tg_api("editMessageText", {
        "chat_id": chat_id,
        "message_id": st["msg_id"],
        "rich_message": home_rich_message(html_text),
        "reply_markup": kb_to_json(main_menu_kb(st["is_admin"], st["user_id"])),
    })
    if not err or "not modified" in err.lower():
        st["key"], st["edited_at"] = key, time.time()
        return
    low = err.lower()
    if "too many requests" in low or low.startswith("network:") or any(w in low for w in TG_TRANSIENT):
        return  # пропустим этот тик, в следующий раз повторим (сбой сети или telegram — не повод переставать обновлять меню человеку)
    # сообщение удалено / недоступно / бот заблокирован — перестаем его обновлять
    if live_home.get(chat_id) is st:
        live_home.pop(chat_id, None)
    logging.info(f"live-обновление {chat_id} остановлено: {err}")

async def live_home_scheduler():
    """каждые LIVE_INTERVAL секунд редактирует главные сообщения с таблицей цен"""
    while True:
        await asyncio.sleep(LIVE_INTERVAL)
        try:
            if not live_home:
                continue
            now = time.time()
            for chat_id, st in list(live_home.items()):
                if now > st["expires"]:
                    live_home.pop(chat_id, None)
            items = list(live_home.items())
            if not items:
                continue
            unit = await get_unit_price()
            for i in range(0, len(items), LIVE_BATCH):  # пачками, чтобы не упереться в лимиты telegram
                await asyncio.gather(*(_update_live_home(cid, st, unit) for cid, st in items[i:i + LIVE_BATCH]))
                await asyncio.sleep(1)
        except Exception as e:
            logging.error(f"live_home_scheduler error: {e}")

CAPTION_LIMIT = 1000  # у подписи к фото лимит 1024 символа (считаются видимые символы без тегов)

def _visible_len(t: str) -> int:
    return len(html.unescape(re.sub(r"<[^>]+>", "", t)))

async def render_long_screen(event, text: str, kb: InlineKeyboardMarkup):
    """длинные экраны (карточка юзера, история заказов) — обычным текстовым сообщением вместо фото"""
    no_preview = types.LinkPreviewOptions(is_disabled=True)
    try:
        if isinstance(event, types.CallbackQuery):
            msg = event.message
            chat_id = msg.chat.id
            if msg.text and not msg.photo:
                try:
                    await msg.edit_text(text, reply_markup=kb, link_preview_options=no_preview)
                    return msg
                except TelegramBadRequest as e:
                    if "not modified" in str(e).lower():
                        return msg
            if live_home.get(chat_id, {}).get("msg_id") == msg.message_id:
                live_home.pop(chat_id, None)
            sent = await bot.send_message(chat_id, text, reply_markup=kb, link_preview_options=no_preview)
            try: await msg.delete()
            except Exception: pass
            return sent
        elif isinstance(event, types.Message):
            return await event.answer(text, reply_markup=kb, link_preview_options=no_preview)
    except Exception as e:
        logging.error(f"ошибка рендера длинного экрана: {e}")
    return None

# --- анимация вместо картинки (включается точечно: render_screen(..., anim=True)) ---
ANIM_ENABLED = os.getenv("ANIM_ENABLED", "1") == "1"
ANIM_FILE = "assets/welcome_final.mp4"  # mp4 без звука — telegram показывает как gif, но весит в разы меньше
_anim_fail_until = 0.0

async def send_anim_media(chat_id: int, text: str, kb: InlineKeyboardMarkup):
    """отправляет экран с анимацией; file_id берется из кэша (после первой загрузки). None — не вышло, нужен резерв"""
    global _anim_fail_until
    if not ANIM_ENABLED or time.time() < _anim_fail_until or not os.path.exists(ANIM_FILE):
        return None
    for attempt in range(2):
        fid = _setting("anim_file_id")
        try:
            sent = await bot.send_animation(chat_id, fid or FSInputFile(ANIM_FILE), caption=text, reply_markup=kb)
            if not fid and sent.animation:
                _set_setting("anim_file_id", sent.animation.file_id)
            return sent
        except Exception as e:
            logging.error(f"send_animation не удался ({'file_id' if fid else 'файл'}): {e}")
            if fid:
                db_query("DELETE FROM settings WHERE key = 'anim_file_id'", commit=True)  # кэш мог протухнуть — пробуем загрузить файл заново
                continue
            _anim_fail_until = time.time() + 600  # 10 минут не пытаемся — показываем обычную картинку
            return None
    return None

async def render_screen(event, text: str, kb: InlineKeyboardMarkup, anim: bool | None = None):
    """обычные экраны — фото + подпись (стабильная верстка на всех клиентах).
    anim=None (по умолчанию) — анимация на всех пользовательских экранах и обычная картинка на экранах админки;
    anim=True/False — принудительно (с резервом на фото, если анимация не получилась).
    rich-сообщением остается только главный экран (show_home)."""
    if event is not None and CUR_PB.get():   # экран на событие основного бота (админ в grace) — всегда от основного бота, даже внутри заказа партнера
        tok = CUR_PB.set(None)
        try:
            return await render_screen(event, text, kb, anim)
        finally:
            CUR_PB.reset(tok)
    if _visible_len(text) > CAPTION_LIMIT:
        return await render_long_screen(event, text, kb)
    if anim is None:
        anim = ANIM_ENABLED and _anim_ctx.get()
    photo = FSInputFile("stars.jpg")
    try:
        if isinstance(event, types.CallbackQuery):
            msg = event.message
            chat_id = msg.chat.id
            if anim and msg.animation or (not anim and msg.photo):
                try:
                    await msg.edit_caption(caption=text, reply_markup=kb)
                    return msg
                except TelegramBadRequest as e:
                    if "not modified" not in str(e).lower(): raise e
                    return msg
            # другой тип экрана / главный rich-экран: сначала новое сообщение внизу, потом удаляем старое
            if live_home.get(chat_id, {}).get("msg_id") == msg.message_id:
                live_home.pop(chat_id, None)
            sent = await send_anim_media(chat_id, text, kb) if anim else None
            if sent is None:
                sent = await bot.send_photo(chat_id, photo, caption=text, reply_markup=kb)
            try: await msg.delete()
            except Exception: pass
            return sent
        elif isinstance(event, types.Message):
            await stream_draft(event.chat.id, text)
            if anim:
                sent = await send_anim_media(event.chat.id, text, kb)
                if sent is not None:
                    return sent
            return await event.answer_photo(photo=photo, caption=text, reply_markup=kb)
    except Exception as e:
        logging.error(f"ошибка рендера экрана: {e}")
    return None

async def edit_or_send_screen(chat_id: int, msg_id: int, text: str, kb: InlineKeyboardMarkup):
    if chat_id and msg_id:
        try:
            await bot.edit_message_caption(chat_id=chat_id, message_id=msg_id, caption=text, reply_markup=kb)
            return
        except Exception:
            pass
    if chat_id:
        try:
            await stream_draft(chat_id, text)
            await bot.send_photo(chat_id=chat_id, photo=FSInputFile("stars.jpg"), caption=text, reply_markup=kb)
        except Exception as e:
            logging.error(f"Ошибка отправки экрана юзеру {chat_id}: {e}")

# --- platega: оплата криптой и иностранной картой ---

PLATEGA_METHODS = {"platega_crypto": 13, "platega_card": 12}

async def create_platega_payment(amount_rub: float, description: str, pay_method: str):
    """создает транзакцию в platega; возвращает объект, совместимый с платежом юkassa (.id, .confirmation.confirmation_url)"""
    body = {
        "paymentMethod": PLATEGA_METHODS[pay_method],
        "paymentDetails": {"amount": round(amount_rub, 2), "currency": "RUB"},
        "description": description[:200],
        "return": f"https://t.me/{BOT_USERNAME}",
        "failedUrl": f"https://t.me/{BOT_USERNAME}",
    }
    headers = {"X-MerchantId": PLATEGA_MERCHANT_ID, "X-Secret": PLATEGA_SECRET, "Content-Type": "application/json"}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        async with session.post(f"{PLATEGA_URL}/transaction/process", json=body, headers=headers) as resp:
            data = await resp.json(content_type=None)
            if resp.status != 200:
                raise RuntimeError(f"platega {resp.status}: {str(data)[:200]}")
    url = data.get("redirect") or data.get("url")
    tid = data.get("transactionId")
    if not url or not tid:
        raise RuntimeError(f"platega: неожиданный ответ {str(data)[:200]}")
    pid = f"platega:{tid}"
    db_query("INSERT OR REPLACE INTO pay_urls (payment_id, url) VALUES (?, ?)", (pid, url), commit=True)
    return SimpleNamespace(id=pid, status="pending", confirmation=SimpleNamespace(confirmation_url=url))

async def check_platega_payment(payment_id: str):
    """статус platega в формате юkassa: succeeded / pending / canceled"""
    headers = {"X-MerchantId": PLATEGA_MERCHANT_ID, "X-Secret": PLATEGA_SECRET}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        async with session.get(f"{PLATEGA_URL}/transaction/{payment_id.split(':', 1)[1]}", headers=headers) as resp:
            data = await resp.json(content_type=None)
            if resp.status != 200:
                raise RuntimeError(f"platega {resp.status}: {str(data)[:200]}")
    status = {"CONFIRMED": "succeeded", "PENDING": "pending"}.get(str(data.get("status")), "canceled")
    row = db_query("SELECT url FROM pay_urls WHERE payment_id = ?", (payment_id,), fetchone=True)
    return SimpleNamespace(id=payment_id, status=status, captured_at=None,
                           confirmation=SimpleNamespace(confirmation_url=row[0]) if row else None)

# --- cryptobot (Crypto Pay API): счет в рублях, пользователь платит любой монетой ---

def pay_method_ok(method: str) -> bool:
    return method in ("sbp", "bank_card") or (PLATEGA_ENABLED and method in PLATEGA_METHODS and (method != "platega_card" or PLATEGA_CARD_ENABLED)) or (CRYPTOBOT_ENABLED and method == "cryptobot")

async def create_cryptobot_payment(amount_rub: float, description: str):
    """счет в CryptoBot сразу в TON: сумма = рублевая цена (с наценкой) / курс TON/RUB, который знает бот; совместим с платежом юkassa"""
    rate = (await get_rates())[0] or float(_setting("last_ton_rub", 0) or 0)
    if rate <= 0:
        raise RuntimeError("cryptobot: неизвестен курс TON")
    amount_ton = math.ceil(amount_rub / rate * 10000) / 10000   # округляем вверх до 4 знаков
    params = {"currency_type": "crypto", "asset": "TON", "amount": f"{amount_ton:.4f}", "description": description[:200],
              "expires_in": 1800, "allow_comments": False, "allow_anonymous": False}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as session:
        async with session.post(f"{CRYPTOBOT_URL}/createInvoice", json=params, headers={"Crypto-Pay-API-Token": CRYPTOBOT_TOKEN}) as resp:
            data = await resp.json(content_type=None)
    if not data.get("ok"):
        raise RuntimeError(f"cryptobot: {str(data)[:200]}")
    inv = data["result"]
    url = inv.get("bot_invoice_url") or inv.get("pay_url")
    if not url or not inv.get("invoice_id"):
        raise RuntimeError(f"cryptobot: неожиданный ответ {str(inv)[:200]}")
    pid = f"cryptobot:{inv['invoice_id']}"
    db_query("INSERT OR REPLACE INTO pay_urls (payment_id, url) VALUES (?, ?)", (pid, url), commit=True)
    return SimpleNamespace(id=pid, status="pending", crypto_label=f"{amount_ton:.4f} TON", confirmation=SimpleNamespace(confirmation_url=url))

async def check_cryptobot_payment(payment_id: str):
    """статус счета cryptobot в формате юkassa: succeeded / pending / canceled"""
    inv_id = payment_id.split(":", 1)[1]
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
        async with session.get(f"{CRYPTOBOT_URL}/getInvoices", params={"invoice_ids": inv_id}, headers={"Crypto-Pay-API-Token": CRYPTOBOT_TOKEN}) as resp:
            data = await resp.json(content_type=None)
    if not data.get("ok"):
        raise RuntimeError(f"cryptobot: {str(data)[:200]}")
    items = (data.get("result") or {}).get("items") or []
    if not items:
        raise RuntimeError("cryptobot: счет не найден")
    inv = items[0]
    status = {"paid": "succeeded", "active": "pending"}.get(str(inv.get("status")), "canceled")
    row = db_query("SELECT url FROM pay_urls WHERE payment_id = ?", (payment_id,), fetchone=True)
    return SimpleNamespace(id=payment_id, status=status, captured_at=inv.get("paid_at"),
                           confirmation=SimpleNamespace(confirmation_url=row[0]) if row else None)

def payment_description(amount_rub: float, user_id: int) -> str:
    """единое описание платежа: «Пополнение баланса на N ₽ (ID tg-айди)», N — сколько заплатили"""
    n = f"{amount_rub:.2f}"
    if n.endswith(".00"):
        n = n[:-3]
    return f"Пополнение баланса на {n} ₽ (ID {user_id})"

async def create_yookassa_payment(amount_rub: float, description: str, pay_method: str = "sbp", user_id: int | None = None,
                                  qr: bool = False, return_url: str | None = None):
    """qr=True (только СБП юkassa) — подтверждение QR-кодом: ссылка НСПК в payment.confirmation.confirmation_data, ее рисует сайт.
    return_url — куда вернуть после оплаты на странице юkassa (по умолчанию бот)"""
    if user_id is not None:
        description = payment_description(amount_rub, user_id)
    if pay_method.startswith("platega_"):
        return await create_platega_payment(amount_rub, description, pay_method)
    if pay_method == "cryptobot":
        return await create_cryptobot_payment(amount_rub, description)
    def _create():
        return Payment.create({
            "amount": {"value": f"{amount_rub:.2f}", "currency": "RUB"},
            "payment_method_data": {"type": pay_method},
            "confirmation": {"type": "qr"} if qr and pay_method == "sbp" else {"type": "redirect", "return_url": return_url or f"https://t.me/{BOT_USERNAME}"},
            "capture": True,
            "description": description
        }, uuid.uuid4())
    return await yk_thread(_create)

API_HEALTH: dict = {}
ERR_RING = deque(maxlen=300)

def note_api(name: str, good: bool, err="") -> None:
    now = int(time.time())
    h = API_HEALTH.setdefault(name, {"ok": None, "ts": 0, "ok_ts": 0, "err": ""})
    h["ts"], h["ok"] = now, good
    if good:
        h["ok_ts"], h["err"] = now, ""
    else:
        h["err"] = str(err)[:200]

class _ErrRing(logging.Handler):
    def emit(self, record):
        try:
            msg = record.getMessage()
            if record.name == "aiogram.dispatcher" and msg.startswith(
                ("Failed to fetch updates - TelegramNetworkError:", "Failed to fetch updates - TelegramServerError:")
            ):
                return  # временный сбой связи с telegram; о восстановлении сообщает сессия polling
            ERR_RING.append((record.created, record.name, msg[:300]))
        except Exception:
            pass

POLL_DOWN_REPORT = 60   # сообщать, если telegram не отдавал апдейты дольше минуты

async def _poll_down_note(t0: float, t1: float, n: int):
    f = lambda t: datetime.datetime.fromtimestamp(t, MSK).strftime("%H:%M:%S")
    mins = (t1 - t0) / 60
    try:
        await log_to_group(
            f"<tg-emoji emoji-id='5321324858947184957'>❤️</tg-emoji> <b>бот восстановил получение обновлений Telegram</b>\n"
            f"перерыв {mins:.1f} мин, с {f(t0)} до {f(t1)} мск. неудачных запросов: {n}.", TOPIC_MAIN)
    except Exception as e:
        logging.warning(f"poll_down_note: {e}")

async def _noted(name: str, coro):
    try:
        res = await coro
    except Exception as e:
        note_api(name, False, e)
        raise
    note_api(name, True)
    return res

async def check_yookassa_payment(payment_id: str):
    if payment_id.startswith("platega:"):
        return await _noted("platega", check_platega_payment(payment_id))
    if payment_id.startswith("cryptobot:"):
        return await check_cryptobot_payment(payment_id)
    def _check(): return Payment.find_one(payment_id)
    return await _noted("yookassa", yk_thread(_check))

PROBE_PAYMENT_ID = "00000000-0000-4000-8000-000000000000"

async def probe_payment_apis():
    try:
        await yk_thread(Payment.find_one, PROBE_PAYMENT_ID)
        note_api("yookassa", True)
    except NotFoundError:
        note_api("yookassa", True)
    except Exception as e:
        note_api("yookassa", False, e)
    if PLATEGA_ENABLED:
        try:
            headers = {"X-MerchantId": PLATEGA_MERCHANT_ID, "X-Secret": PLATEGA_SECRET}
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)) as session:
                async with session.get(f"{PLATEGA_URL}/transaction/{PROBE_PAYMENT_ID}", headers=headers) as resp:
                    if resp.status not in (200, 404):
                        raise RuntimeError(f"platega {resp.status}")
            note_api("platega", True)
        except Exception as e:
            note_api("platega", False, e)

async def api_probe_scheduler():
    await asyncio.sleep(20)
    while True:
        try:
            await probe_payment_apis()
        except Exception as e:
            logging.error(f"api_probe_scheduler error: {e}")
        await asyncio.sleep(300)

# --- пауза продаж при недоступности fragment ---

def fragment_paused() -> bool:
    res = db_query("SELECT value FROM settings WHERE key = 'fragment_paused'", fetchone=True)
    return bool(res and res[0] in ('net', 'balance', 'auth'))

def fragment_pause_kind() -> str:
    res = db_query("SELECT value FROM settings WHERE key = 'fragment_paused'", fetchone=True)
    return res[0] if res and res[0] else '0'

def fragment_outage_kind(e: Exception):
    """тип сбоя, при котором надо ставить продажи на паузу; None — обычная ошибка (например, юзер не найден)"""
    if isinstance(e, RateLimitError): return None   # «слишком много запросов»/«занят» — сервис жив, продажи на паузу не ставим
    if isinstance(e, InsufficientBalanceError): return 'balance'
    if isinstance(e, AuthenticationError): return 'auth'
    if isinstance(e, (requests.exceptions.RequestException, FragmentServiceError, InvalidResponseError, QueueTimeoutError)): return 'net'
    if isinstance(e, FragmentAPIError) and getattr(e, 'error_code', '') == 'INTERNAL_ERROR': return 'net'
    return None

async def pause_fragment(kind: str, reason: str):
    if fragment_paused():
        return
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('fragment_paused', ?)", (kind,), commit=True)
    await log_to_group(
        f"<tg-emoji emoji-id='5321324858947184957'>❤️</tg-emoji> @cakewatch <b>{'на кошельке не хватает TON' if kind == 'balance' else 'fragment недоступен'} — покупка звезд поставлена на паузу!</b>\n\n"
        f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> причина: <code>{html.escape(reason[:300])}</code>\n"
        + ("продажи включатся автоматически, как только fragment ответит." if kind == 'net' else
           "продажи включатся автоматически, когда на кошельке появятся средства." if kind == 'balance' else
           "проверьте seed/доступ и перезапустите бота — после рестарта продажи включатся."),
        TOPIC_MAIN)

async def resume_fragment(note: str):
    global WATCH_WIDE
    if not fragment_paused():
        return
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('fragment_paused', '0')", commit=True)
    WATCH_WIDE = True  # догоняем оплаты, пришедшие во время паузы
    await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> @cakewatch <b>fragment снова доступен — покупка звезд возобновлена.</b>\n{note}", TOPIC_MAIN)

PAUSE_TEXT = ("<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>покупка звезд временно приостановлена</b>\n\n"
              "у нас технические работы, уже чиним. попробуйте через несколько минут — мы не потеряем ваши деньги.")

async def deny_if_paused(event) -> bool:
    """True — продажи на паузе, юзеру показан экран-заглушка"""
    if not fragment_paused():
        return False
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(event, PAUSE_TEXT, kb, anim=False)
    return True

async def direct_alive() -> tuple:
    """прямой путь жив: fragment.com отвечает (любой http-ответ, кроме 5xx — 403 у них на «голый» запрос это нормально) и toncenter отдаёт баланс кошелька"""
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20)) as sess:
            # 01.11.2026: главная fragment.com/ отдавала 500 часами, а покупка (stars/buy + api) работала — проверяем ту же страницу, что выдача
            async with sess.get("https://fragment.com/stars/buy", allow_redirects=False) as r:
                if r.status >= 500:
                    return False, f"fragment.com/stars/buy ответил {r.status}"
    except Exception as e:
        return False, f"нет связи с fragment.com: {type(e).__name__}: {str(e)[:120]}"
    if WALLET_ADDRESS and await get_ton_balance_raw(WALLET_ADDRESS) is None:
        return False, "toncenter не отдаёт состояние кошелька"
    return True, ""


async def fragment_health_scheduler():
    """раз в минуту: можно ли выдавать. при прямом пути (fragment.com + свой кошелёк) продажи на паузу — только если он недоступен;
    запасной fragment-api.space лишь отмечается в «состоянии систем». 26.10.2026: fragment-api.space не отвечал (таймауты, dns),
    проверка смотрела только на него и остановила продажи, хотя прямой путь работал и выдавал за 2–3 с"""
    fails = 0
    last_err = None
    while True:
        await asyncio.sleep(60)
        try:
            kind = None
            if fragment_direct_on():
                okd, why = await direct_alive()
                if not okd:   # страница fragment бывает с 500, а покупки при этом идут — свежая удачная выдача важнее проверки страницы
                    r = db_query("SELECT MAX(ts) FROM fragment_attempts WHERE ok = 1", fetchone=True)
                    if r and r[0] and time.time() - int(r[0]) < 300:
                        okd, why = True, ""
                note_api("fragment_direct", okd, why)
                if not okd:
                    kind, last_err = "net", why
                    logging.warning(f"fragment health (прямой путь): {why}")
                if time.time() - _frag_gate["ok_ts"] >= 150:   # запасной путь — только для «состояния систем»
                    try:
                        await asyncio.to_thread(fragment_client.get_queue_status)
                        note_api("fragment", True)
                    except Exception as e:
                        note_api("fragment", False, e)
            elif time.time() - _frag_gate["ok_ts"] < 150 and not fragment_paused():
                note_api("fragment", True)   # fragment-api только что отвечал (цены, выдача) — лишний запрос не шлем
            else:
                try:
                    await asyncio.to_thread(fragment_client.get_queue_status)
                    note_api("fragment", True)
                except Exception as e:
                    note_api("fragment", False, e)
                    kind = fragment_outage_kind(e)
                    last_err = e
                    if kind: logging.warning(f"fragment health: {e}")
            if kind:
                fails += 1
                if fails >= 3:
                    if isinstance(last_err, str):   # прямой путь
                        await pause_fragment('net', "прямая выдача недоступна 3 минуты подряд: " + last_err[:200])
                    else:
                        no_net = isinstance(last_err, requests.exceptions.ConnectionError)
                        await pause_fragment('net', ("нет связи с fragment-api с нашего сервера (сеть/dns) 3 минуты подряд: " if no_net else "fragment-api не отвечает 3 минуты подряд: ") + str(last_err)[:160])
                continue
            fails = 0
            pk = fragment_pause_kind()
            if pk == 'net':
                await resume_fragment("оплаченные во время паузы заказы будут выданы автоматически.")
            elif pk == 'balance':
                bal = await get_ton_balance_raw(WALLET_ADDRESS) if WALLET_ADDRESS else None
                if bal is None:
                    continue
                cost = get_star_cost_ton_db()
                if cost > 0 and (wallet_equiv_ton(bal, await get_usdt_balance_raw()) - 0.05) / cost >= 50:
                    await resume_fragment("баланс кошелька пополнен.")
        except Exception as e:
            logging.error(f"fragment_health_scheduler error: {e}")

# --- себестоимость и прибыль ---

async def get_ton_rub() -> float:
    ton_rub, _ = await get_rates()
    if ton_rub > 0:
        _set_setting("last_ton_rub", ton_rub)
        return ton_rub
    return float(_setting("last_ton_rub", 0.0))

async def current_star_cost_rub() -> float:
    return get_star_cost_ton_db() * await cost_rate_rub()   # себестоимость — по курсу закупки TON (если указан)

PRICE_BY_COST_RATE = 1   # 29.10.2026, владелец: цены для клиентов тоже по курсу закупки TON (0 — по рыночному, как было до 29.10)

def price_rate_sync() -> float:
    """курс TON для цены клиентам без запроса в сеть: курс закупки (если включено и указан), иначе последний рыночный"""
    return (PRICE_BY_COST_RATE and ton_cost_rate()) or float(_setting("last_ton_rub", 0) or 0)

async def price_rate_rub() -> float:
    """курс TON для цены клиентам: курс закупки (PRICE_BY_COST_RATE, если указан), иначе живой рыночный; 0 — курса нет"""
    m = (await get_rates())[0]
    r = ton_cost_rate(m) if PRICE_BY_COST_RATE else None
    return r or m

async def check_surge():
    """после каждой продажи: если за SURGE_WINDOW оплачено >= SURGE_MIN_ORDERS заказов — повышаем наценку на SURGE_PCT п.п."""
    try:
        now = time.time()
        if evening_peak_now():
            return  # вечером наценка и так повышена по времени суток — за спрос не добавляем
        n = db_query("SELECT COUNT(*) FROM transactions WHERE created_at >= ?", (int(now - SURGE_WINDOW),), fetchone=True)[0]
        if n < SURGE_MIN_ORDERS:
            return
        if float(_setting("surge_until", 0)) > now:
            return  # надбавка уже действует, срок не продлеваем
        _set_setting("surge_until", now + SURGE_HOLD)
        _unit_price_cache["ts"] = 0.0  # цена на главной пересчитается сразу
        await log_to_group(
            f"<tg-emoji emoji-id='5323616932669203686'>📈</tg-emoji> <b>резкий рост спроса</b>\n\n"
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> {n} оплаченных заказов за последние {SURGE_WINDOW // 60} минут — наценка повышена на {SURGE_PCT} п.п. "
            f"(сейчас {get_markup_percent():g}%) на {SURGE_HOLD // 60} минут.", TOPIC_MAIN)
    except Exception as e:
        logging.error(f"check_surge error: {e}")

async def surge_expiry_notice():
    until = float(_setting("surge_until", 0))
    if until and time.time() >= until:
        _set_setting("surge_until", 0)
        _unit_price_cache["ts"] = 0.0
        await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> спрос вернулся в норму — надбавка {SURGE_PCT} п.п. к наценке снята (сейчас {get_markup_percent():g}%).", TOPIC_MAIN)

def _to_float(v):
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None

def _b64_to_hex(h: str) -> str:
    try:
        return base64.b64decode(h + "=" * (-len(h) % 4)).hex()
    except Exception:
        return h

async def fetch_wallet_out_txs(limit: int = 30) -> list:
    """исходящие транзакции кошелька (toncenter): [(utime, nanoton, hash_hex)], новые первыми"""
    if not WALLET_ADDRESS:
        return []
    try:
        headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
        await tc_pace()
        async with aiohttp.ClientSession() as session:
            async with session.get("https://toncenter.com/api/v2/getTransactions", params={"address": WALLET_ADDRESS, "limit": limit},
                                   headers=headers, timeout=aiohttp.ClientTimeout(total=10)) as resp:
                data = await resp.json()
    except Exception as e:
        logging.warning(f"fetch_wallet_out_txs: {e}")
        return []
    out = []
    k = ton_per_usdt()
    for t in data.get("result", []) if data.get("ok") else []:
        outs = t.get("out_msgs") or []
        if not outs:
            continue
        val = 0
        for m in outs:
            v = int(m.get("value") or 0)
            u = _usdt_to_fragment(m)
            if u is not None and k > 0:   # оплата fragment в USDT: считаем ее сумму в TON по курсу fragment, а не 0,05 TON газа
                v = int(u * k * 1e9)
            val += v
        out.append((int(t["utime"]), val, _b64_to_hex(t["transaction_id"]["hash"])))
    return out

_FRAG_ADDRS: set = set()

def _usdt_to_fragment(m: dict, fragment_address: str | None = None) -> float | None:
    """исходящее сообщение — перевод USDT на адрес fragment? сколько USDT, иначе None"""
    body = (m.get("msg_data") or m.get("message_content") or {}).get("body")
    if not body or fragment_direct is None:
        return None
    try:
        if not _FRAG_ADDRS:
            _FRAG_ADDRS.update({_raw_addr(fragment_direct.FRAGMENT_TON_ADDRESS), _raw_addr(fragment_direct.FRAGMENT_PREMIUM_ADDRESS)})
        jt = fragment_direct.parse_jetton_transfer(fragment_direct.Cell.one_from_boc(fragment_direct.b64any(body)))
        addresses = {fragment_address} if fragment_address else _FRAG_ADDRS
        if jt and jt["dest"] is not None and _raw_addr(jt["dest"].to_str()) in addresses:
            return jt["amount"] / 1e6
    except Exception:
        pass
    return None

async def find_wallet_tx_hash(t_from: float, t_to: float, cost_ton: float | None = None, retries: int = 2):
    """хэш исходящей транзакции кошелька за интервал (fragment-api не отдает transaction_hash в ответе, а сама транзакция в сети уже есть).
    при нескольких кандидатах берем ближайшую по сумме"""
    for attempt in range(retries + 1):
        cands = [t for t in await fetch_wallet_out_txs() if t_from - 5 <= t[0] <= t_to + 5]
        if cands:
            if cost_ton:
                cands.sort(key=lambda t: abs(t[1] / 1e9 - cost_ton))
            return cands[0][2]
        if attempt < retries:
            await asyncio.sleep(1.5)
    return None

_tx_backfill_busy = False

async def backfill_tx_hashes():
    """проставляет tx_hash тем выдачам, где его нет: ближайшая по времени исходящая транзакция кошелька (за 2 мин до записи выдачи),
    каждая транзакция сети используется один раз. смотрим последние 100 транзакций кошелька"""
    global _tx_backfill_busy
    if _tx_backfill_busy:
        return 0
    _tx_backfill_busy = True
    try:
        rows = db_query("SELECT id, created_at FROM transactions WHERE (tx_hash IS NULL OR tx_hash = '') AND created_at > ? ORDER BY created_at",
                        (int(time.time()) - 30 * 86400,), fetchall=True)
        if not rows:
            return 0
        wallet = await fetch_wallet_out_txs(100)
        if not wallet:
            return 0
        used = used_tx_hashes()
        done = 0
        for tid, ts in rows:
            if time.time() - ts < 20:
                continue   # свежую выдачу сначала пробует определить сама выдача
            best = None
            for ut, val, h in wallet:
                if h in used or not (ts - 120 <= ut <= ts + 15):
                    continue
                d = abs(ts - ut)
                if best is None or d < best[0]:
                    best = (d, h)
            if best:
                db_query("UPDATE transactions SET tx_hash = ? WHERE id = ?", (best[1], tid), commit=True)
                used.add(best[1]); done += 1
        return done
    finally:
        _tx_backfill_busy = False

async def tx_hash_backfill_scheduler():
    while True:
        try:
            n = await backfill_tx_hashes()
            if n:
                logging.info(f"tx_hash проставлен для {n} выдач")
        except Exception as e:
            logging.error(f"tx_hash_backfill: {e}")
        await asyncio.sleep(120)

def _wallet_tx_spend_nano(tx: dict) -> int:
    before = (tx.get("account_state_before") or {}).get("balance")
    after = (tx.get("account_state_after") or {}).get("balance")
    if before is not None and after is not None:
        return int(before) - int(after)
    # Toncenter может не вернуть промежуточный баланс между отправкой и возвратом газа.
    # Из баланса также уходит остаток комиссии маршрутизации, приложенный к исходящему сообщению.
    outgoing = sum(int(m.get("value") or 0) + int(m.get("fwd_fee") or 0) + int(m.get("ihr_fee") or 0)
                   for m in tx.get("out_msgs") or [])
    incoming = int((tx.get("in_msg") or {}).get("value") or 0)
    return int(tx["total_fees"]) + outgoing - incoming

def _fragment_trace_spend(trace: dict, wallet: str, tx_hash: str, fragment_address: str) -> tuple[float, float] | None:
    """Расход TON кошелька за всю цепочку, включая комиссию и возврат газа, и сумма перевода USDT."""
    info = trace.get("trace_info") or {}
    if trace.get("is_incomplete") is not False or info.get("pending_messages") != 0:
        return None
    txs = trace["transactions"]
    root_hash = trace["trace"]["tx_hash"]
    if root_hash != tx_hash:
        return None
    root = txs[root_hash]
    if _raw_addr(root["account"]) != wallet or root["description"].get("aborted") or root.get("emulated"):
        return None
    messages = root["out_msgs"]
    usdt = sum(_usdt_to_fragment(m, fragment_address) or 0 for m in messages)
    if not usdt and not any(_raw_addr(m.get("destination")) == fragment_address for m in messages):
        return None
    # Вычитаем состояния каждой транзакции отдельно: между ними могли пройти другие платежи.
    ton = sum(_wallet_tx_spend_nano(t) for t in txs.values() if _raw_addr(t["account"]) == wallet) / 1e9
    return (ton, usdt) if ton > 0 else None

async def fragment_wallet_spend(tx_hash: str | None, *, premium: bool = False) -> tuple[float, float] | None:
    if not tx_hash or not WALLET_ADDRESS or fragment_direct is None:
        return None
    try:
        raw = bytes.fromhex(tx_hash) if re.fullmatch(r"[a-fA-F0-9]{64}", tx_hash) else fragment_direct.b64any(tx_hash)
        if len(raw) != 32:
            return None
        tx_hash = base64.b64encode(raw).decode()
    except (ValueError, TypeError):
        return None
    wallet = _raw_addr(WALLET_ADDRESS)
    fragment_address = _raw_addr(fragment_direct.FRAGMENT_PREMIUM_ADDRESS if premium else fragment_direct.FRAGMENT_TON_ADDRESS)
    headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
    async with aiohttp.ClientSession(headers=headers, timeout=aiohttp.ClientTimeout(total=4)) as session:
        for delay in (0, 3):
            if delay:
                await asyncio.sleep(delay)
            try:
                await tc_pace()
                async with session.get("https://toncenter.com/api/v3/traces", params={"tx_hash": tx_hash}) as resp:
                    resp.raise_for_status()
                    data = await resp.json()
                for trace in data.get("traces", []):
                    spend = _fragment_trace_spend(trace, wallet, tx_hash, fragment_address)
                    if spend is not None:
                        return spend
            except (aiohttp.ClientError, asyncio.TimeoutError, KeyError, ValueError, TypeError) as e:
                logging.warning(f"сверка себестоимости Fragment {tx_hash[:12]}: {type(e).__name__}")
    return None

async def _record_fragment_cost(stars: int, est_ton: float, result, free: bool, tx_hash: str | None):
    """Сначала пишем оценку, затем уточняем ту же строку по завершённой цепочке TON."""
    try:
        tx_hash = tx_hash or getattr(result, "transaction_hash", None)
        usdt = _to_float(getattr(result, "cost_usdt", None)) or 0.0
        if usdt > 0 and math.isfinite(usdt):
            ton = USDT_GAS_EST_TON
        else:
            usdt = 0.0
            reported = _to_float(getattr(result, "cost_ton", None)) or 0.0
            commission = _to_float(getattr(result, "commission_ton", None)) or 0.0
            amounts = [v for v in (reported, reported + commission) if v > 0 and math.isfinite(v)]
            ton = min(amounts, key=lambda v: abs(v - est_ton)) if amounts else est_ton
            ton += await get_network_fee_ton()
        c = await cost_parts(ton=ton, usdt=usdt)
        row_id = insert_star_cost(stars, c, free)
    except Exception:
        logging.exception("не удалось записать себестоимость Fragment")
        return None
    try:
        spend = await fragment_wallet_spend(tx_hash, premium=stars == 0)
        if spend is not None:
            ton, actual_usdt = spend
            usdt_rate = (c["usdt_rate"] or await hist_rate_rub("USDT")) if actual_usdt else 0.0
            usdt_market = (c["usdt_market"] or await usdt_rate_rub()) if actual_usdt else 0.0
            cost = ton * c["rate"] + actual_usdt * usdt_rate
            market = ton * c["ton_market"] + actual_usdt * usdt_market
            db_query("UPDATE star_costs SET ton = ?, usdt = ?, usdt_rate = ?, cost_rub = ?, cost_mkt_rub = ? WHERE id = ?",
                     (ton, actual_usdt or None, usdt_rate or None, cost, market, row_id), commit=True)
            c.update(ton=ton, usdt=actual_usdt or None, usdt_rate=usdt_rate or None, cost=cost, mkt=market)
        logging.info(f"себестоимость Fragment ({'кошелёк' if spend else 'оценка'}): {c['cost']:.4f} руб.")
    except Exception:
        logging.exception("не удалось уточнить себестоимость Fragment по кошельку")
    return c

async def record_star_cost(stars: int, result=None, free: bool = False, *, tx_hash: str | None = None):
    return await _record_fragment_cost(stars, stars * get_star_cost_ton_db(), result, free, tx_hash)

def schedule_fragment_cost(record, ctx: dict | None, free: bool):
    task = asyncio.create_task(record)
    if ctx is not None and free:
        ctx["cost_task"] = task   # у API-заказа себестоимость также хранится в api_orders

async def backfill_star_costs():
    """разово: оценка себестоимости уже проданных звезд по текущему курсу"""
    if db_query("SELECT value FROM settings WHERE key = 'costs_backfilled'", fetchone=True):
        return
    unit = await current_star_cost_rub()
    if unit <= 0:
        return
    rows = db_query("SELECT stars, created_at FROM transactions", fetchall=True)
    for stars, ts in rows:
        db_query("INSERT INTO star_costs (stars, cost_rub, created_at) VALUES (?, ?, ?)", (stars, stars * unit, ts), commit=True)
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('costs_backfilled', '1')", commit=True)

def backfill_referral_bonuses():
    """разово: восстанавливаем начисления рефералам за прошлые покупки звезд; баланс не трогаем — он уже включал их"""
    if db_query("SELECT value FROM settings WHERE key = 'referral_backfilled'", fetchone=True):
        return
    referrers = dict(db_query("SELECT user_id, referrer_id FROM users WHERE referrer_id IS NOT NULL", fetchall=True))
    logged = {(r, int(t)) for r, t in db_query("SELECT referee_id, created_at FROM referral_bonuses", fetchall=True)}
    seen: dict[int, int] = {}
    for _, uid, stars, prem, amount, ts in db_query("SELECT id, user_id, stars, premium_months, amount_rub, created_at FROM transactions ORDER BY created_at, id", fetchall=True):
        is_first = seen.get(uid, 0) == 0
        seen[uid] = seen.get(uid, 0) + 1
        ref = referrers.get(uid)
        if not ref or not stars or prem is not None:
            continue
        if any((uid, int(ts) + d) in logged for d in (-2, -1, 0, 1, 2)):
            continue
        bonus = amount * (REF_FIRST_PCT if is_first else REF_NEXT_PCT) / 100.0
        db_query("INSERT INTO referral_bonuses (referrer_id, referee_id, amount, created_at) VALUES (?, ?, ?, ?)", (ref, uid, bonus, ts), commit=True)
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('referral_backfilled', '1')", commit=True)

def net_profit(since: int = 0, until: int | None = None) -> tuple[float, float, float]:
    until = until if until is not None else 1 << 40
    rev = db_query(f"SELECT COALESCE(SUM(amount_rub), 0) FROM transactions WHERE created_at >= ? AND created_at < ? AND {OWN_OUT} AND {TX_REAL}", (since, until), fetchone=True)[0]
    cost = db_query("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", (since, until), fetchone=True)[0]
    plus = plus_income(since, until)[1]   # подписки grace plus: чистая выручка, себестоимости нет
    a_rev, a_cost, _ = api_partners.api_profit_rub(since, until)   # API-партнёры: списано с депозита − реально ушло TON (по курсу на момент выдачи)
    return rev + plus + a_rev, cost + a_cost, rev + plus + a_rev - cost - a_cost - sum(bonus_expense(since, until))

FREE_BALANCE_REASONS = ("reward", "promo", "admin", "cashback")
# покупки владельцев (ADMIN_IDS) — не выручка: это их же деньги (решение владельца 22.10.2026). их себестоимость остается расходом (звезды реально
# куплены), кроме покупок, после которых владелец в течение OWN_FUND_SEC пополнил звезды бота, — те ушли на подарки и уже вычитаются как подарки
# (star_costs.free = 1, owner_funding_mark). начисления владельцам на баланс (кэшбэк, рефбонусы, награды) — тоже не расход
OWN_OUT = "1 = 1"   # владелец 24.10.2026: «я такой же клиент, как все» — его покупки снова считаются выручкой (было user_id NOT IN NOT_ADMIN)
OWN_FUND_SEC = 300   # зачисления на баланс, за которые никто не платил
# 30.10.2026 (владелец): покупка владельца, после которой он за OWN_FUND_SEC пополнил звезды бота, — не выручка: это его же деньги по кругу
# (он → юkassa → он), а не продажа. себестоимость ее тоже не вычитается (star_costs.free), расход — стоимость каждого подарка в момент отправки.
# раньше такая покупка шла в выручку без себестоимости: прибыль дня раздувалась на всю сумму (29.10: +659 ₽), а подарки потом почти ничего не стоили
TX_REAL = "COALESCE(own_fund, 0) = 0"   # фильтр выручки/оборота по transactions (рядом с OWN_OUT)

def owner_funding_mark(owner: int, ts: int) -> list:
    """владелец пополнил звезды бота в ts: его покупки звезд за OWN_FUND_SEC до этого ушли на подарки — их себестоимость помечаем free
    (иначе вычлась бы дважды: как себестоимость и как подарки). возвращает количество звезд помеченных покупок"""
    out = []
    for tid, at, n, b in db_query("SELECT id, created_at, stars, COALESCE(bonus_stars, 0) FROM transactions WHERE user_id = ? AND stars > 0 AND created_at BETWEEN ? AND ?",
                                  (owner, ts - OWN_FUND_SEC, ts), fetchall=True) or []:
        c = db_query("SELECT id FROM star_costs WHERE stars = ? AND COALESCE(free, 0) = 0 AND ABS(created_at - ?) <= 180 ORDER BY ABS(created_at - ?) LIMIT 1", (n + b, at, at), fetchone=True)
        if c:
            db_query("UPDATE star_costs SET free = 1 WHERE id = ?", (c[0],), commit=True)
            out.append(n)
        db_query("UPDATE transactions SET own_fund = 1 WHERE id = ?", (tid,), commit=True)   # не выручка
    return out

def record_bot_funding(payer_id: int, payer: str, stars: int, ts: int, charge_id: str | None = None):
    """владелец пополнил звёзды бота своими деньгами → строка bot_fundings (её забирают ДДС eande.dev и бот задач E&E).
    сумма — что он заплатил за эти звёзды в grace за OWN_FUND_SEC до пополнения (own_fund покупки; если купил больше — пропорционально),
    чего не хватило — по себестоимости звезды (купил вне grace). возвращает (рубли, 'purchase'|'estimate'|'mixed') или None"""
    try:
        rows = db_query("SELECT stars + COALESCE(bonus_stars, 0), amount_rub FROM transactions WHERE user_id = ? AND stars > 0 AND COALESCE(own_fund, 0) = 1 "
                        "AND created_at BETWEEN ? AND ?", (payer_id, ts - OWN_FUND_SEC, ts), fetchall=True) or []
        got = sum(int(r[0] or 0) for r in rows)
        paid = sum(float(r[1] or 0) for r in rows)
        unit = get_star_cost_ton_db() * (ton_cost_rate() or float(_setting("last_ton_rub", 0) or 0))
        if got >= stars and got > 0:
            rub, src = paid * stars / got, "purchase"
        else:
            rub, src = paid + (stars - got) * unit, ("mixed" if got else "estimate")
        rub = round(rub, 2)
        if rub <= 0:
            return None
        db_query("INSERT OR IGNORE INTO bot_fundings (ts, payer_id, payer, stars, rub, rub_src, purchase_stars, charge_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (ts, payer_id, str(payer), int(stars), rub, src, got, charge_id or f"{payer_id}:{ts}"), commit=True)
        return rub, src
    except Exception as e:
        logging.error(f"record_bot_funding: {e}")
        return None

def own_fund_backfill():
    """разово (30.10.2026): прошлые покупки владельцев на пополнение звезд бота (уже помечены star_costs.free) → не выручка"""
    if _setting("own_fund_backfilled") == "1":
        return
    adm = ",".join(str(int(x)) for x in ADMIN_IDS) or "0"
    n = 0
    for cid, st, ts in db_query("SELECT id, stars, created_at FROM star_costs WHERE COALESCE(free, 0) = 1 AND stars > 0", fetchall=True) or []:
        tx = db_query(f"SELECT id FROM transactions WHERE user_id IN ({adm}) AND stars > 0 AND stars + COALESCE(bonus_stars, 0) = ? AND ABS(created_at - ?) <= 180 "
                      "ORDER BY ABS(created_at - ?) LIMIT 1", (st, ts, ts), fetchone=True)
        if tx:
            db_query("UPDATE transactions SET own_fund = 1 WHERE id = ?", (tx[0],), commit=True); n += 1
    _set_setting("own_fund_backfilled", "1")
    logging.info(f"own_fund_backfill: помечено {n} покупок владельцев на пополнение звезд бота")

async def owner_funding_backfill():
    """разово (22.10.2026): прошлые пополнения звезд бота владельцами из истории telegram (getStarTransactions) → пометить их покупки за 5 минут до"""
    if _setting("owner_funding_backfilled") == "1":
        return
    off, n = 0, []
    while True:
        res, err = await tg_api("getStarTransactions", {"offset": off, "limit": 100})
        if err:
            logging.warning(f"owner_funding_backfill: {err}")
            return
        tx = (res or {}).get("transactions", [])
        for t in tx:
            src = t.get("source") or {}
            uid = (src.get("user") or {}).get("id")
            if src.get("type") == "user" and uid in ADMIN_IDS:
                n += owner_funding_mark(uid, int(t["date"]))
        if len(tx) < 100:
            break
        off += 100
    _set_setting("owner_funding_backfilled", "1")
    logging.info(f"owner_funding_backfill: {n}")

def gifts_in_profit() -> bool:
    """подарки от бота вычитаются из чистой прибыли (решение владельца 21.10.2026; до этого, с 17.10, не вычитались). выключатель settings.gifts_in_profit = '0'"""
    return _setting("gifts_in_profit", "1") != "0"

def gift_in_profit(since: int = 0, until: int | None = None) -> float:
    return gift_expense(since, until) if gifts_in_profit() else 0.0

def gift_expense(since: int = 0, until: int | None = None) -> float:
    until = until if until is not None else 1 << 40
    return float(db_query("SELECT COALESCE(SUM(cost_rub), 0) FROM gift_costs WHERE created_at >= ? AND created_at < ?", (since, until), fetchone=True)[0] or 0)

def bonus_expense(since: int = 0, until: int | None = None) -> tuple[float, float]:
    """расход на бонусы за период: (реферальные бонусы, прочие бесплатные зачисления на баланс — награды, промокоды, выдачи админа).
    баланс пользователя — отдельный кошелек: начисление на него — расход в момент начисления (рефбонус вычитается из прибыли того заказа,
    за который начислен), а покупка с баланса потом — обычная продажа с полной выручкой. придержанный бонус становится расходом, когда его начислили"""
    until = until if until is not None else 1 << 40
    ref = db_query("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE created_at >= ? AND created_at < ?", (since, until), fetchone=True)[0]
    free = db_query(f"SELECT COALESCE(SUM(delta), 0) FROM balance_log WHERE reason IN ({', '.join('?' * len(FREE_BALANCE_REASONS))}) AND ts >= ? AND ts < ? AND {OWN_OUT}",
                    (*FREE_BALANCE_REASONS, since, until), fetchone=True)[0]
    # подарки от бота (gift_costs: звезды × себестоимость звезды на момент отправки) — расход в момент отправки подарка, идут во вторую часть.
    # пополнение звезд бота владельцем (free-выдачи) в прибыль не входит, поэтому двойного счета нет: деньги, потраченные на звезды для подарков, возвращаются
    # из прибыли по мере отправки подарков, а не «из кармана»
    # промокод партнера «+N ₽ на баланс» — строка kind 'promo' с минусом: оплачен из его заработка, поэтому расход grace на партнеров меньше
    # половина рефбонусов в партнерских ботах (kind 'ref', с минусом) — оплачена партнером: рефбонус в первой части целиком, здесь его доля партнера вычитается
    pbx = db_query("SELECT COALESCE(SUM(amount), 0) FROM partner_ledger WHERE kind IN ('earn', 'promo', 'ref') AND ts >= ? AND ts < ?", (since, until), fetchone=True)[0] or 0
    return ref, free + gift_in_profit(since, until) + float(pbx)   # заработок партнеров (их наценка) — тоже расход: деньги уходят им

def log_fragment_attempt(ok: bool, kind: str, sec: float, err: str = ""):
    try:
        db_query("INSERT INTO fragment_attempts (ts, ok, kind, sec, err) VALUES (?, ?, ?, ?, ?)", (int(time.time()), int(ok), kind, round(sec, 2), err[:200]), commit=True)
    except Exception as e:
        logging.error(f"log_fragment_attempt error: {e}")

def fragment_error_kind(e: Exception) -> str:
    if isinstance(e, UserNotFoundError): return "получатель не найден"
    k = fragment_outage_kind(e)
    if k == "net": return "сбой сети/сервиса"
    if k == "balance": return "не хватает средств"
    if k == "auth": return "ошибка доступа/seed"
    if isinstance(e, ValidationError): return "неверные данные"
    return "прочее"

FRAG_RETRIES = 2   # сколько раз повторяем выдачу после временной ошибки fragment-api

# --- прямая покупка на fragment.com без посредника (fragment_direct.py). включается settings.fragment_direct = '1' ---
try:
    import fragment_direct
except Exception as _direct_err:   # нет pytoniq-core — прямой путь недоступен, работаем через fragment-api
    fragment_direct = None
_direct: dict = {}

async def tc_pace():
    """общая очередь запросов к toncenter: фоновые проверки кошелька и прямая покупка не должны попадать в узел в одну секунду (иначе 429)"""
    if fragment_direct is not None:
        await fragment_direct.pace_toncenter(bool(TONCENTER_API_KEY))

def fragment_direct_on() -> bool:
    return fragment_direct is not None and _setting("fragment_direct", "0") == "1" and bool(FRAGMENT_COOKIES and FRAGMENT_LOCAL_STORAGE and FRAGMENT_SEED)

class WalletEmpty(Exception):
    """на кошельке не хватает TON: перевод не ушёл. через fragment-api НЕ повторяем — 25.10.2026 заказ #458: прямой путь увидел нехватку,
    откатился на fragment-api, тот через 88 с ответил «выдано» со стоимостью, а перевода с кошелька не было — клиенту написали «звёзды пришли»"""


async def wallet_empty_fail(what: str, ctx: dict | None, why: str = "на кошельке не хватает TON"):
    """нехватка TON: заказ не выдан (оплата картой → проблемный, с баланса → возврат), продажи на паузу «баланс» до пополнения кошелька
    (снимается сама в fragment_health_scheduler), алерт с @cakewatch. оплаченные во время паузы заказы выдадутся после пополнения"""
    why = (why or "на кошельке не хватает TON").removeprefix("WalletEmpty: ")
    log_fragment_attempt(False, why, 0, what)
    if ctx is not None:
        ctx["err_text"] = f"{why} — звёзды не отправлены"
        ctx["wallet_empty"] = True
    await pause_fragment("balance", f"{why}: {what}. пополните кошелёк (TON или USDT) — продажи включатся сами, заказ выдастся автоповтором")


async def pick_pay(kind: str, qty: int, expected_ton: float) -> tuple[str, float]:
    """чем платить fragment: ('ton', сумма в TON) или ('usdt', сумма в USDT).
    USDT_PAY=1 — что дешевле по курсу закупки (вместе с газом перевода USDT), но только из того, на что хватает; 2 — USDT, если хватает"""
    if USDT_PAY <= 0 or fragment_direct is None:
        return "ton", expected_ton
    # баланс USDT раз в 10 с обновляет wallet_watcher — берем из кэша и не ждем сеть в выдаче. кэша нет (старт бота, сбой сети) —
    # платим TON, а баланс обновляем в фоне: следующая выдача уже увидит USDT
    usdt = _usdt_cache["val"] if time.time() - _usdt_cache["ts"] < 60 else None
    if usdt is None:
        if not _usdt_lock.locked():
            asyncio.create_task(get_usdt_balance_raw())
        return "ton", expected_ton
    exp_u = expected_usdt(kind, qty)
    if not usdt or exp_u <= 0:
        return "ton", expected_ton
    ton = await get_ton_balance_raw(WALLET_ADDRESS)
    if ton is None:
        return "ton", expected_ton
    usdt_ok = usdt >= exp_u * 1.01 and ton >= USDT_MIN_TON
    ton_ok = ton >= expected_ton + 0.06
    if not usdt_ok:
        return "ton", expected_ton
    if not ton_ok or USDT_PAY >= 2:
        return "usdt", exp_u
    ton_rate = await cost_rate_rub()
    rub_ton = expected_ton * ton_rate
    rub_usdt = exp_u * await usdt_rate_rub() + USDT_GAS_EST_TON * ton_rate
    return ("usdt", exp_u) if 0 < rub_usdt < rub_ton else ("ton", expected_ton)

def _usdt_learn(kind: str, qty: int, cost_usdt: float):
    """запоминаем цену fragment в USDT по факту оплаты (по ней ждем сумму в следующей заявке и пересчитываем USDT в TON)"""
    try:
        if kind == "premium":
            if cost_usdt > 0:
                _set_setting(f"premium_usdt_{int(qty)}", round(cost_usdt, 4))
        elif qty > 0 and cost_usdt > 0 and 0.8 <= (cost_usdt / qty) / usdt_per_star() <= 1.25:
            _set_setting("usdt_per_star", round(cost_usdt / qty, 6))
    except Exception as e:
        logging.warning(f"usdt_learn: {e}")

async def direct_buy(kind: str, username: str, qty: int, expected_ton: float):
    """покупка напрямую: заявка на fragment.com + перевод TON или USDT (pick_pay), подписанный здесь же.
    None — не вышло до отправки денег (дальше обычный путь через fragment-api); если перевод ушел, а исход неизвестен — QueueTimeoutError («неопределенный исход»)"""
    t0 = time.time()
    try:
        if "wallet" not in _direct:
            w = fragment_direct.Wallet(FRAGMENT_SEED.strip().strip("'").strip('"'), WALLET_ADDRESS, TONCENTER_API_KEY)
            _direct["site"] = fragment_direct.FragmentSite(FRAGMENT_COOKIES.strip().strip("'").strip('"'), FRAGMENT_LOCAL_STORAGE.strip().strip("'").strip('"'), w.private_key)
            _direct["wallet"] = w
        try:
            pay, expected = await pick_pay(kind, qty, expected_ton)
        except Exception as e:
            logging.warning(f"pick_pay: {e} — платим TON")
            pay, expected = "ton", expected_ton
        if pay == "usdt":
            try:
                res = await fragment_direct.buy(_direct["site"], _direct["wallet"], kind, username, qty, expected, "usdt")
            except fragment_direct.DirectError as e:
                if e.sent or e.code in ("USER_NOT_FOUND",):
                    raise
                # USDT не прошли до оплаты (нет USDT/газа, сумма не сошлась, fragment не дал usdt) — тем же прямым путем в TON
                logging.warning(f"оплата fragment в USDT не прошла до перевода ({e.code or 'ошибка'}): {e} — платим TON")
                res = await fragment_direct.buy(_direct["site"], _direct["wallet"], kind, username, qty, expected_ton, "ton")
        else:
            res = await fragment_direct.buy(_direct["site"], _direct["wallet"], kind, username, qty, expected_ton, "ton")
        if getattr(res, "currency", "ton") == "usdt":
            k = ton_per_usdt()
            res.cost_ton = res.cost_usdt * k if k > 0 else expected_ton   # в пересчете на TON по курсу fragment (поиск оплаты, API-партнеры)
            _usdt_learn(kind, qty, res.cost_usdt)
            logging.info(f"⏱ fragment напрямую: {kind} {qty} для {username} — {time.time() - t0:.1f} с, {res.cost_usdt:.4f} USDT (≈ {res.cost_ton:.4f} TON) + газ {res.gas_ton:.3f} TON")
        else:
            logging.info(f"⏱ fragment напрямую: {kind} {qty} для {username} — {time.time() - t0:.1f} с, {res.cost_ton:.4f} TON")
        return res
    except fragment_direct.DirectError as e:
        if e.sent:
            raise QueueTimeoutError(f"прямая покупка: {e}", 408, "TIMEOUT")
        if e.code == "INSUFFICIENT_BALANCE":
            raise WalletEmpty(str(e))
        logging.warning(f"прямая покупка fragment не прошла до оплаты ({e.code or 'ошибка'}): {e} — идем через fragment-api")
        return None
    except Exception as e:   # сюда попадает только то, что случилось до отправки перевода: после нее fragment_direct сам сообщает sent=True
        logging.warning(f"прямая покупка fragment: {type(e).__name__}: {e} — идем через fragment-api")
        return None

_rcp_cache: dict = {}             # ник (нижний регистр) -> (время, ответ)
_rcp_calls: deque = deque()       # время обращений к fragment за последнюю минуту (общий предел на всех посетителей сайта)
RCP_PER_MIN = 30

async def recipient_lookup(username: str):
    """кто получит звезды: имя и фото аккаунта по @нику (поиск получателя на fragment.com, как при покупке; денег не тратит).
    {'ok': True, 'name', 'photo'} | {'ok': False, 'reason': 'not_found'|'not_user'} | None — проверить сейчас нельзя.
    кэш 10 мин и общий предел RCP_PER_MIN в минуту: это та же сессия fragment, что выдает звезды, ее нельзя завалить запросами"""
    key = username.lstrip("@").lower()
    hit = _rcp_cache.get(key)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    if fragment_direct is None or not (FRAGMENT_COOKIES and FRAGMENT_LOCAL_STORAGE and FRAGMENT_SEED):
        return None
    now = time.time()
    while _rcp_calls and now - _rcp_calls[0] > 60:
        _rcp_calls.popleft()
    if len(_rcp_calls) >= RCP_PER_MIN:
        return None
    _rcp_calls.append(now)
    try:
        if "wallet" not in _direct:
            w = fragment_direct.Wallet(FRAGMENT_SEED.strip().strip("'").strip('"'), WALLET_ADDRESS, TONCENTER_API_KEY)
            _direct["site"] = fragment_direct.FragmentSite(FRAGMENT_COOKIES.strip().strip("'").strip('"'), FRAGMENT_LOCAL_STORAGE.strip().strip("'").strip('"'), w.private_key)
            _direct["wallet"] = w
        j = await asyncio.wait_for(_direct["site"]._call("stars/buy", method="searchStarsRecipient", query=key, quantity="50"), 8)
        f = j.get("found") or {}
        m = re.search(r'src="([^"]+)"', str(f.get("photo") or ""))
        res = {"ok": True, "name": html.unescape(str(f.get("name") or "")), "photo": m.group(1) if m else None} if f.get("recipient") else {"ok": False, "reason": "not_found"}
    except fragment_direct.DirectError as e:
        low = str(e).lower()
        if "assigned to a user" in low:
            res = {"ok": False, "reason": "not_user"}
        elif "no telegram users" in low or "not found" in low:
            res = {"ok": False, "reason": "not_found"}
        else:
            logging.info(f"recipient_lookup {key}: {e}")
            return None
    except Exception as e:
        logging.info(f"recipient_lookup {key}: {type(e).__name__}: {e}")
        return None
    if len(_rcp_cache) > 2000:
        _rcp_cache.clear()
    _rcp_cache[key] = (time.time(), res)
    return res

def fragment_transient(e) -> str | None:
    """временная ошибка отправки заказа в fragment-api: 'busy' — занят другой покупкой (заказ точно не принят),
    'conn' — оборвалось соединение при отправке (заказ мог дойти — перед повтором сверяемся с кошельком). таймаут ответа сюда не входит"""
    if isinstance(e, RateLimitError) or any(x in str(e) for x in ("API_BUSY", "already running", "RATE_LIMIT", "Too many requests")):
        return "busy"
    if isinstance(e, requests.exceptions.ConnectionError):
        return "conn"
    return None

async def issue_stars_via_fragment(username: str, amount: int, ctx: dict | None = None, free: bool = False, _try: int = 0):
    global KYC_ACTIVE
    t_call = time.time()
    try:
        clean_username = username.replace("https://t.me/", "").replace("t.me/", "").strip()
        if not clean_username.startswith("@"):
            clean_username = f"@{clean_username}"
            
        clean_amount = int(amount)
        
        raw_seed = FRAGMENT_SEED.strip().strip("'").strip('"')
        seed_base64 = base64.b64encode(raw_seed.encode('utf-8')).decode('utf-8')
        
        logging.info(f"Отправка во Fragment: username='{clean_username}', amount={clean_amount}")
        
        buy_kwargs = dict(username=clean_username, amount=clean_amount, seed=seed_base64, payment_method="ton",
                          **({"cookies": FRAGMENT_COOKIES, "local_storage": FRAGMENT_LOCAL_STORAGE} if KYC_ACTIVE else {}))
        t_start = time.time()

        def _buy():
            # библиотека опрашивает очередь раз в 2 секунды (в среднем +1 с к выдаче) — опрашиваем сами, чаще
            try:
                from fragment_api.models import QueueStatus, PurchaseResult
                queued = fragment_client.buy_stars(wait=False, **buy_kwargs)
            except ImportError:
                return fragment_client.buy_stars(**buy_kwargs)
            # заказ уже в очереди fragment: что бы ни ответил опрос статуса (лимит запросов, сбой сети), покупку бросать нельзя —
            # она выполнится и спишет TON. поэтому любая ошибка опроса = подождать и спросить снова, до общего таймаута
            delay, deadline = 1.0, time.time() + fragment_client.poll_timeout
            while time.time() < deadline:
                try:
                    st = fragment_client.get_status(queued.request_id)
                except Exception as pe:
                    limited = isinstance(pe, RateLimitError)
                    logging.warning(f"fragment get_status {queued.request_id}: {pe} — покупка в очереди, продолжаем опрос")
                    time.sleep(6 if limited else 2.5)
                    if limited:
                        delay = 3.0
                    continue
                if st.status == QueueStatus.COMPLETED:
                    return fragment_client._purchase_result_from_dict(st.result or {})
                if st.status == QueueStatus.FAILED:
                    return PurchaseResult(success=False, error=st.error or "Unknown error")
                if st.status == QueueStatus.TIMEOUT:
                    break
                time.sleep(delay)
                delay = min(delay * 1.25, 3.0 if delay >= 3.0 else 2.0)
            raise QueueTimeoutError(f"Polling timed out: {queued.request_id}", 408, "TIMEOUT")

        result = None
        via_api = False
        if fragment_direct_on():
            try:
                result = await direct_buy("stars", clean_username, clean_amount, clean_amount * get_star_cost_ton_db())
            except WalletEmpty as we:
                await wallet_empty_fail(f"{clean_amount} ⭐ для {clean_username}", ctx, str(we))
                return False
        if result is None:
            via_api = True
            result = await asyncio.to_thread(_buy)
        logging.info(f"⏱ fragment: {clean_amount} ⭐ для {clean_username} — {time.time() - t_start:.1f} с")
        
        if ctx is not None:
            ctx["sec"] = time.time() - t_start
        if not getattr(result, 'success', False):
            err_msg = getattr(result, 'error', 'неизвестная ошибка fragment')
            logging.error(f"Fragment вернул ошибку при покупке: {err_msg}")
            log_fragment_attempt(False, "заказ отклонен fragment", time.time() - t_start, str(err_msg))
            if fragment_transient(err_msg) == "busy" and _try < FRAG_RETRIES:
                logging.warning(f"fragment занят другой покупкой — повтор через 8 с ({_try + 1}/{FRAG_RETRIES})")
                await asyncio.sleep(8)
                return await issue_stars_via_fragment(username, amount, ctx, free, _try + 1)
            if ctx is not None:
                ctx["err_text"] = str(err_msg)
        else:
            h = getattr(result, "transaction_hash", None) or await find_wallet_tx_hash(t_start, time.time(), _to_float(getattr(result, "cost_ton", None)))
            if via_api and not h:
                # fragment-api сказал «выдано» — верим, только если с кошелька реально ушёл перевод (иначе это ложная выдача, см. WalletEmpty)
                paid = await find_stars_payment(clean_amount, t_start - 5, wait=60, t_to=time.time() + 120)
                if paid:
                    h = paid[2]
                else:
                    logging.error(f"fragment-api: «выдано» {clean_amount} ⭐ для {clean_username}, но перевода с кошелька нет — не засчитываем")
                    log_fragment_attempt(False, "fragment-api: «выдано» без перевода с кошелька", time.time() - t_start)
                    if ctx is not None:
                        ctx["err_text"] = "fragment-api ответил «выдано», но перевода с кошелька нет"
                        ctx["ambiguous"] = True   # не выдаём вслепую: автопроверка ещё посмотрит кошелёк, дальше — вручную
                    return False
            log_fragment_attempt(True, "ok", time.time() - t_start)
            if ctx is not None:
                ctx["tx_hash"] = h
                ctx["cost_ton"] = _to_float(getattr(result, "cost_ton", None))   # сколько TON реально ушло (API-партнеры считают по нему)
            schedule_fragment_cost(record_star_cost(clean_amount, result, free, tx_hash=h), ctx, free)
            
        return getattr(result, 'success', False)
        
    except Exception as e:
        logging.error(f"Критическая ошибка fragment api: {e}")
        if KYC_ACTIVE and getattr(e, "error_code", "") in ("INVALID_COOKIES", "INVALID_FRAGMENT_COOKIES", "INVALID_FRAGMENT_LOCAL_STORAGE"):
            # куки протухли — не стопаем продажи, а покупаем без KYC (комиссия 0.25%) и зовем админа обновить куки
            KYC_ACTIVE = False
            await refresh_fragment_price()
            await log_to_group(
                f"<tg-emoji emoji-id='5321324858947184957'>❤️</tg-emoji> @cakewatch <b>куки fragment (KYC) устарели</b>\n\n"
                f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> покупки временно идут без KYC (комиссия 0.25%). обновите FRAGMENT_COOKIES в .env и перезапустите бота.\n"
                f"причина: <code>{html.escape(str(e)[:200])}</code>", TOPIC_MAIN)
            return await issue_stars_via_fragment(username, amount, ctx, free)
        tk = fragment_transient(e)
        if tk and _try < FRAG_RETRIES:
            log_fragment_attempt(False, fragment_error_kind(e), time.time() - t_call, str(e))
            if tk == "conn":   # заказ мог успеть уйти — повторная покупка без проверки выдала бы звезды дважды
                paid = await find_stars_payment(int(amount), t_call - 5, wait=75, t_to=t_call + 150)
                if paid:
                    logging.warning(f"{amount} ⭐ для {username}: соединение оборвалось, но в кошельке есть отправка {paid[1]:.4f} TON — считаем выданным")
                    if ctx is not None:
                        ctx["tx_hash"], ctx["from_wallet"], ctx["cost_ton"] = paid[2], True, paid[1]
                    log_fragment_attempt(True, "ok (подтверждено по кошельку после обрыва)", time.time() - t_call)
                    schedule_fragment_cost(record_star_cost(int(amount), SimpleNamespace(cost_ton=paid[1], transaction_hash=paid[2]), free), ctx, free)
                    return True
            logging.warning(f"временная ошибка fragment ({tk}): {e} — повтор {_try + 1}/{FRAG_RETRIES}")
            await asyncio.sleep(8 if tk == "busy" else 3)
            return await issue_stars_via_fragment(username, amount, ctx, free, _try + 1)
        if ctx is not None:
            ctx["err"] = e
            ctx["err_text"] = str(e)
            if isinstance(e, (QueueTimeoutError, requests.exceptions.ReadTimeout)):
                ctx["ambiguous"] = True
        log_fragment_attempt(False, fragment_error_kind(e), time.time() - t_call, str(e))
        kind = fragment_outage_kind(e)
        if kind:
            await pause_fragment(kind, str(e))
        return False

PROMO_CODE_RE = re.compile(r"[a-z0-9_-]{2,40}")

def promo_resolve(code: str):
    """ключ промокода в таблице: в партнерском боте сначала его собственный код, потом коды grace; в grace — только коды grace"""
    c = str(code or "").strip().lower()
    pb = CUR_PB.get()
    if pb:
        k = pb_promo_key(pb, c)
        if db_query("SELECT 1 FROM promocodes WHERE code = ? AND pb_id = ? AND deleted_at IS NULL", (k, int(pb)), fetchone=True):
            return k
    return c

async def apply_promo_code(user_id: int, tg_username: str | None, code: str, is_new: bool = False, where: str = "бот") -> tuple[bool, str]:
    """активация промокода: ссылка /start promo_<код> в боте и поле «промокод» на странице оплаты (мини-апп, сайт).
    (успех, текст для человека). правила те же: один раз на человека, личный промокод «другу» — не себе и только новичкам.
    коды партнерского бота (pb_id) работают только в нем; его скидку и «+₽ на баланс» оплачивает партнер из своей доли"""
    promo_code = str(code or "").strip().lower()
    if not PROMO_CODE_RE.fullmatch(promo_code):
        return False, "неверный или уже истекший промокод."
    shown = promo_code
    pb = CUR_PB.get()
    promo_code = promo_resolve(promo_code)
    row = db_query("SELECT type, value, uses_left, owner_id, COALESCE(new_only, 0), pb_id, expires_at, disc_hours FROM promocodes "
                   "WHERE code = ? AND deleted_at IS NULL AND deactivated_at IS NULL",
                   (promo_code,), fetchone=True)
    if row and row[5] and row[5] != pb:
        row = None   # код партнерского бота — только в его боте
    me_row = get_user(user_id)
    if not row or row[2] <= 0 or (row[6] and row[6] <= time.time()):
        return False, "неверный или уже истекший промокод."
    promo = row[:3]
    friend = (row[3], row[4])
    pbcode = bool(row[5])
    if friend[0] and friend[0] == user_id:
        return False, ("это промокод вашего бота — его вводят ваши покупатели." if pbcode else "это ваш промокод для друга — перешлите ссылку тому, кто еще не покупал.")
    if friend[1] and me_row and (me_row[3] or 0) > 0:
        return False, "этот промокод только для первой покупки, а вы уже покупали."
    if db_query("SELECT 1 FROM promo_uses WHERE code = ? AND user_id = ?", (promo_code, user_id), fetchone=True):
        return False, "вы уже активировали этот промокод."
    p_type, p_val, _ = promo
    if pbcode and p_type == 'balance':
        import partners as _P   # баланс по коду партнера — из его заработка; не хватает — код временно не работает
        if _P.balance(pb)["avail"] < p_val:
            return False, "промокод временно недоступен — попробуйте позже."
        balance_change(user_id, p_val, "pb_promo", shown)
        db_query("INSERT OR IGNORE INTO partner_ledger (bot_id, kind, amount, ref, user_id, ts, meta) VALUES (?, 'promo', ?, ?, ?, ?, ?)",
                 (pb, -round(float(p_val), 2), f"{promo_code}:{user_id}", user_id, int(time.time()), f"промокод {shown}"), commit=True)
        text = f"промокод успешно активирован! на баланс зачислено {p_val:g} руб."
    elif p_type == 'balance':
        balance_change(user_id, p_val, "promo", promo_code)
        text = f"промокод успешно активирован! на баланс зачислено {p_val} руб."
    elif p_type == 'discount':
        pct = min(float(p_val), pb_promo_cap()) if pbcode else p_val
        if pbcode and pct <= 0:
            return False, "промокод временно недоступен — попробуйте позже."
        exp = int(time.time()) + int(row[7]) * 3600 if pbcode and row[7] else None
        db_query("UPDATE users SET discount = ?, discount_expires = ?, discount_src = ? WHERE user_id = ?", (pct, exp, f"промокод {shown}", user_id), commit=True)
        text = f"промокод успешно активирован! вы получили скидку {pct:g}% на следующую покупку" + (f" — действует {left_text(exp)}." if exp else ".")
    elif p_type == 'stars' and not pbcode:
        if not tg_username:
            return False, "для получения звезд по промокоду у вас должен быть установлен @username."
        asyncio.create_task(send_promo_stars(user_id, f"@{tg_username}", int(p_val)))
        text = f"промокод успешно активирован! {int(p_val)} звезд скоро поступят на ваш аккаунт."
    else:
        return False, "неверный или уже истекший промокод."
    db_query("UPDATE promocodes SET uses_left = uses_left - 1, used_count = used_count + 1 WHERE code = ?", (promo_code,), commit=True)
    db_query("INSERT OR IGNORE INTO promo_uses (code, user_id, used_at, is_new) VALUES (?, ?, ?, ?)", (promo_code, user_id, int(time.time()), int(bool(is_new))), commit=True)
    uname = f"@{tg_username}" if tg_username else str(user_id)
    pbn = f" · партнерский бот @{html.escape((pb_row(pb) or {}).get('username') or str(pb))}" if pbcode else ""
    await log_to_group(f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> пользователь {user_id} ({html.escape(uname)}) применил промокод <b>{html.escape(shown)}</b>"
                       + (f" ({where})" if where != "бот" else "") + pbn, TOPIC_PROMO)
    return True, text

async def send_promo_stars(user_id: int, username: str, amount: int):
    success = await issue_stars_via_fragment(username, amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    if success:
        try: await bot.send_message(user_id, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> {amount} звезд по промокоду успешно доставлены на аккаунт {username}!", reply_markup=kb)
        except: pass
        await check_wallet_and_adjust_markup()
    else:
        try: await bot.send_message(user_id, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка fragment. промо-звезды не отправлены.", reply_markup=kb)
        except: pass

# --- серия покупок: 3 дня подряд — спин рулетки, 5 дней подряд — скидка 10% ---

STREAK_SPIN_DAYS, STREAK_DISCOUNT_DAYS, STREAK_DISCOUNT_PCT = 3, 5, 10

def streak_today() -> datetime.date:
    return datetime.datetime.now(MSK).date()

def current_streak(user_id: int) -> int:
    """сколько дней подряд (включая сегодня/вчера) юзер покупал звезды; 0 — серия прервана"""
    row = db_query("SELECT streak_count, streak_last FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    if not row or not row[1]:
        return 0
    last = datetime.date.fromisoformat(row[1])
    return row[0] or 0 if (streak_today() - last).days <= 1 else 0

async def register_purchase_day(user_id: int):
    """вызывается после успешной покупки звезд: двигает серию и выдает награды"""
    try:
        today = streak_today()
        row = db_query("SELECT streak_count, streak_last FROM users WHERE user_id = ?", (user_id,), fetchone=True)
        if not row:
            return
        count, last = row[0] or 0, row[1]
        if last == today.isoformat():
            return  # сегодня уже засчитано
        if last and (today - datetime.date.fromisoformat(last)).days == 1 and count < STREAK_DISCOUNT_DAYS:
            count += 1
        else:
            count = 1
        db_query("UPDATE users SET streak_count = ?, streak_last = ? WHERE user_id = ?", (count, today.isoformat(), user_id), commit=True)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        if count == STREAK_SPIN_DAYS:
            db_query("UPDATE users SET bonus_spins = bonus_spins + 1 WHERE user_id = ?", (user_id,), commit=True)
            await bot.send_message(user_id, f"<tg-emoji emoji-id='5323406973192940601'>🏆</tg-emoji> <b>{count} дня подряд!</b> дарим бонусный спин рулетки — он уже ждет вас в разделе «рулетка». держите серию дальше: за {STREAK_DISCOUNT_DAYS} дней подряд — скидка {STREAK_DISCOUNT_PCT}%.", reply_markup=kb)
            await log_to_group(f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> серия {count} дня: юзеру {user_id} выдан бонусный спин рулетки", TOPIC_MAIN)
        elif count == STREAK_DISCOUNT_DAYS:
            grant_discount(user_id, STREAK_DISCOUNT_PCT, "серия покупок")
            await bot.send_message(user_id, f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> <b>{count} дней подряд!</b> дарим скидку <b>{STREAK_DISCOUNT_PCT}%</b> на следующую покупку{discount_until_text(user_id)} — применится автоматически.", reply_markup=kb)
            await log_to_group(f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> серия {count} дней: юзеру {user_id} выдана скидка {STREAK_DISCOUNT_PCT}%", TOPIC_MAIN)
    except Exception as e:
        logging.error(f"register_purchase_day error: {e}")

def humanize_sec(sec: float) -> str:
    sec = max(0, int(round(sec)))
    if sec < 60: return f"{max(sec, 1)} сек"
    if sec < 3600: return f"{sec // 60} мин {sec % 60} сек" if sec % 60 else f"{sec // 60} мин"
    h, m = sec // 3600, (sec % 3600) // 60
    return f"{h} ч {m} мин" if m else f"{h} ч"

def receipt_savings(n: int, paid: float, uid=None) -> dict | None:
    """«сколько вы сэкономили» для чека (владелец, 23.10.2026): медианная свежая цена конкурентов за 1 ⭐ (парсер, заказ 500 ⭐, без пауз) × n
    против того, что клиент реально заплатил. на мелких заказах конкуренты обычно дороже за звезду — оценка осторожная. None — не показываем"""
    try:
        if not n or n <= 0 or not paid:
            return None
        if at_cost(uid):   # владелец купил по себестоимости — «экономия против конкурентов» тут бессмысленна
            return None
        now = time.time()
        comp = sorted(float(a["price"]) for h, a in load_auto_prices().items()
                      if h in COMPETITORS and h not in COMP_PAUSED and a.get("price") and now - a.get("ts", 0) < COMP_AUTO_FRESH_SEC)
        if not comp:
            return None
        k = len(comp)
        med = comp[k // 2] if k % 2 else (comp[k // 2 - 1] + comp[k // 2]) / 2   # честная медиана: при чётном числе — среднее двух средних
        market = med * n
        saved = market - float(paid)
        if saved < 1:
            return None
        return {"market": round(market, 2), "saved": round(saved, 2)}
    except Exception:
        return None

def savings_line(n: int, paid: float, uid=None) -> str:
    r = receipt_savings(n, paid, uid)
    if not r:
        return ""
    return (f"\n<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> у конкурентов эти звезды стоили бы ≈ {r['market']:.0f} ₽ — "
            f"вы сэкономили <b>{r['saved']:.0f} ₽</b>")

def delivery_time_line(sec: float, what: str = "звезды пришли") -> str:
    return f"\n<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> {what} через <b>{humanize_sec(sec)}</b> после оплаты"

def payment_paid_ts(payment):
    """момент оплаты по данным ЮKassa (captured_at); None — если нет"""
    cap = getattr(payment, "captured_at", None)
    if not cap:
        return None
    try:
        return datetime.datetime.fromisoformat(str(cap).replace("Z", "+00:00")).timestamp()
    except Exception:
        return None

# --- статус выдачи по шагам: полоска ▰▰▰▱ в одном сообщении, правится на месте ---
PROG_LEN = 4   # 1 ожидаем оплату → 2 оплата получена → 3 отправляем → 4 доставлено

def progress_bar(step: int) -> str:
    return "▰" * step + "▱" * (PROG_LEN - step)

PROG_DONE = f"{progress_bar(4)} <b>доставлено</b>"

def order_what(pay_type: str, stars: int, recipient: str) -> str:
    r = html.escape(str(recipient))
    if pay_type == "premium":
        return f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> telegram premium на {PREMIUM_NAMES.get(stars, stars)} для {r}"
    return f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> {stars} ⭐ для {r}"

def progress_text(what: str, step: int, status: str, extra: str = "") -> str:
    return f"{what}\n\n{progress_bar(step)} <b>{status}</b>" + (f"\n<i>{extra}</i>" if extra else "")

_deliver_avg_cache = {}

def avg_deliver_sec(premium: bool = False):
    """реальное время от оплаты до выдачи: медиана последних 30 выдач (кэш 10 мин). None — данных мало"""
    c = _deliver_avg_cache.get(premium)
    if c and time.time() - c[0] < 600:
        return c[1]
    cond = "premium_months > 0" if premium else "COALESCE(premium_months, 0) = 0"
    rows = db_query(f"SELECT deliver_sec FROM transactions WHERE deliver_sec IS NOT NULL AND deliver_sec > 0 AND {cond} ORDER BY id DESC LIMIT 30", fetchall=True) or []
    vals = sorted(r[0] for r in rows)
    med = None
    if len(vals) >= 3:
        mid = len(vals) // 2
        med = vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2
    _deliver_avg_cache[premium] = (time.time(), med)
    return med

def human_duration(sec: float) -> str:
    sec = max(1, int(round(sec)))
    if sec < 60:
        n = max(5, int(round(sec / 5.0)) * 5) if sec >= 10 else sec
        return f"{n} {ru_plural(n, 'секунду', 'секунды', 'секунд')}"
    m = sec / 60.0
    if m < 10 and abs(m - round(m)) >= 0.25:
        return f"{int(m)},5 минуты"
    n = int(round(m))
    return f"{n} {ru_plural(n, 'минуту', 'минуты', 'минут')}"

def sending_note(pay_type: str) -> str:
    med = avg_deliver_sec(pay_type == "premium")
    if med is None:
        return "обычно это занимает до пары минут" if pay_type != "premium" else "обычно это занимает несколько минут"
    return f"в среднем это занимает около {human_duration(med)}"

async def _slow_notice(chat_id: int, msg_id: int, what: str, kb, delay: int = 120):
    """если выдача идет дольше обычного — сообщаем, что заказ не потерян"""
    await asyncio.sleep(delay)
    await edit_or_send_screen(chat_id, msg_id, progress_text(what, 3, "отправляем — дольше обычного", "мы в курсе, заказ не потерян. сообщение придет сразу после выдачи."), kb)

def order_via(oid) -> str:
    r = db_query("SELECT via FROM orders WHERE id = ?", (oid,), fetchone=True)
    return (r[0] if r and r[0] else "bot")

FIRST_PURCHASE_LINE = "\n\n<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>первая покупка</b> этого пользователя!"

PAY_LABELS = {"sbp": "сбп · юkassa", "bank_card": "карта рф · юkassa", "platega_crypto": "криптовалюта · platega", "platega_card": "иностранная карта · platega",
              "cryptobot": "cryptobot · ton", "internal": "баланс бота"}

def pay_label(pay_method, payment_id=None) -> str:
    """человекочитаемый способ оплаты для лога продажи"""
    pid = str(payment_id or "")
    if pay_method in PAY_LABELS:
        return PAY_LABELS[pay_method]
    if pid.startswith("platega:"): return PAY_LABELS["platega_crypto"]
    if pid.startswith("cryptobot:"): return PAY_LABELS["cryptobot"]
    return "юkassa" if pid else "не определен"

def order_pay_label(oid) -> str:
    r = db_query("SELECT pay_method, payment_id, COALESCE(balance_part, 0) FROM orders WHERE id = ?", (oid,), fetchone=True)
    lbl = pay_label(*(r[:2] if r else (None, None)))
    return lbl + f" + баланс бота {r[2]:.2f} руб." if r and r[2] > 0 else lbl

def referee_label(uid: int, uname) -> str:
    return f"@{html.escape(str(uname).lstrip('@'))}" if uname else f"id {uid}"

def _ref_line(buyer_id: int) -> str:
    """строка в лог продажи: покупатель пришел по реферальной ссылке — от кого (id и @ник)"""
    try:
        r = db_query("SELECT referrer_id FROM users WHERE user_id = ?", (buyer_id,), fetchone=True)
        return f"\n<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> пришёл от реферала: {user_tag(r[0])}" if r and r[0] else ""
    except Exception:
        return ""

def sale_log_text(emoji: str, what: str, recipient: str, amount_rub: float, buyer_id: int, buyer_uname: str, method: str, src: str, discount_line: str = "", first: bool = False, sec: float | None = None) -> str:
    """сообщение о продаже в логах: заголовок, затем абзацы — что куплено, оплата, покупатель, скидка/первая покупка"""
    return (f"{emoji} <b>успешная продажа</b>\n"
            f"{what} для {html.escape(recipient)}\n\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> сумма: <b>{amount_rub:.2f} руб.</b>\n"
            f"<tg-emoji emoji-id='5323799404354776679'>❤️</tg-emoji> оплата: <b>{method}</b>\n"
            + (f"<tg-emoji emoji-id='5323560810331549119'>❤️</tg-emoji> куплено: <b>{'в мини-аппе' if src == 'miniapp' else 'на сайте' if src == 'site' else 'автопродлением' if src == 'auto' else 'в боте'}</b>\n" if src is not None else "")   # src=None — строку «куплено» не показываем (grace plus)
            + (f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> выдано за: <b>{humanize_sec(sec)}</b> после оплаты\n" if sec is not None else "") + "\n"
            f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> покупатель: {buyer_id} / {buyer_uname}"
            + _ref_line(buyer_id)
            + (("\n" + discount_line.lstrip("\n")) if discount_line else "")
            + (FIRST_PURCHASE_LINE if first else "")
            + _pb_sale_line())

def _pb_sale_line() -> str:
    """продажа в партнерском боте — внизу лога: через какой бот (владелец, 24.10.2026)"""
    r = pb_row()
    if not r:
        return ""
    return (f"\n\n<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> куплено через партнерского бота <b>@{html.escape(r['username'] or '')}</b>"
            f" (наценка партнера {r['markup']:g}%, владелец {r['owner_id']})")

def order_balance_part(oid) -> float:
    r = db_query("SELECT COALESCE(balance_part, 0) FROM orders WHERE id = ?", (oid,), fetchone=True)
    return float(r[0]) if r else 0.0

def tx_paid_from_balance(user_id: int, rub: float):
    """сколько из последней продажи покупателя оплачено с баланса бота: эти деньги не живые (рефбонусы, награды, возвраты) — в выручку не идут"""
    tx_stamp_price(user_id)   # эта функция вызывается сразу после каждой записи продажи — заодно запоминаем состав цены
    if rub and rub > 0:
        db_query("UPDATE transactions SET balance_rub = ? WHERE id = (SELECT MAX(id) FROM transactions WHERE user_id = ?)", (round(rub, 2), user_id), commit=True)

def backfill_balance_rub():
    """один раз: старые продажи без оплаченного заказа — это оплата с баланса"""
    if _setting("balance_rub_backfilled"):
        return
    txs = db_query("SELECT id, user_id, stars, COALESCE(premium_months, 0), created_at FROM transactions ORDER BY created_at", fetchall=True)
    orders = db_query("SELECT user_id, stars, pay_type, COALESCE(paid_at, created_at) FROM orders WHERE status = 'paid' AND pay_type IN ('stars', 'premium') ORDER BY COALESCE(paid_at, created_at)", fetchall=True)
    used = set()
    for uid, st, pt, pa in orders:
        m = next((t for t in txs if t[0] not in used and t[1] == uid and ((t[3] == st) if pt == "premium" else (t[2] == st and not t[3])) and pa - 5 <= t[4] <= pa + 12 * 3600), None)
        if m:
            used.add(m[0])
    ids = [t[0] for t in txs if t[0] not in used]
    for tid in ids:
        db_query("UPDATE transactions SET balance_rub = amount_rub WHERE id = ?", (tid,), commit=True)
    _set_setting("balance_rub_backfilled", "1")
    logging.info(f"balance_rub: {len(ids)} старых продаж помечены как оплаченные с баланса")

MIX_MIN_REST = 10.0   # оплата «баланс + доплата»: доплата не меньше этого (минимальная сумма счета у платежек)

def balance_split(balance: float, price: float):
    """(списать с баланса, доплатить) — когда баланс есть, но на весь заказ не хватает; иначе None"""
    balance = round(float(balance or 0), 2)
    if balance <= 0 or balance >= price:
        return None
    part = round(min(balance, price - MIX_MIN_REST), 2)
    if part <= 0:
        return None
    return part, round(price - part, 2)

async def charge_balance_part(oid: int, user_id: int, paid_rub: float, bp: float, pay_type: str, qty, recipient, chat_id, msg_id) -> bool:
    """счет «баланс + доплата» оплачен: списываем часть с баланса. если баланса уже не хватает (потратил, пока платил) —
    оплаченную доплату зачисляем на баланс, заказ не выдаем и закрываем. True — можно выдавать"""
    u = get_user(user_id)
    if u and u[2] + 0.005 >= bp:
        balance_change(user_id, -bp, "mix", f"заказ #{oid}")
        return True
    balance_change(user_id, paid_rub, "refund", f"заказ #{oid}: доплата, на балансе не хватило части заказа")
    db_query("UPDATE orders SET resolved = 1, resolution = 'доплата: на балансе не хватило части заказа — оплата зачислена на баланс', "
             "delivery_status = 'failed', fail_reason = ? WHERE id = ?", (f"на балансе не хватило {bp:.2f} руб. — оплаченные {paid_rub:.2f} руб. зачислены на ваш баланс, оформите заказ заново", oid), commit=True)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    await edit_or_send_screen(chat_id or user_id, msg_id,
        f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> заказ не выполнен: на балансе уже нет {bp:.2f} руб., которые должны были списаться.\n{order_what(pay_type, qty, recipient)}\n\n"
        f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> оплаченные {paid_rub:.2f} руб. зачислены на ваш баланс — оформите заказ заново.", kb)
    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> заказ #{oid} (баланс + доплата): на балансе пользователя {user_id} не хватило {bp:.2f} руб. — доплата {paid_rub:.2f} руб. зачислена на баланс, заказ не выдан.", TOPIC_MAIN)
    return False

# --- выдачи «в полете»: при остановке бота ждем их завершения, новые не начинаем (заказ останется pending и выдастся после старта) ---
BOOT_TS = time.time()
_inflight = {"n": 0}
_stopping = {"on": False}

def _deliver_guard(fn):
    import functools
    @functools.wraps(fn)
    async def wrap(*a, **k):
        _inflight["n"] += 1
        try:
            return await fn(*a, **k)
        finally:
            _inflight["n"] -= 1
    return wrap

@dp.shutdown()
async def _finish_running_updates():
    """остановка: aiogram перестает брать апдейты, но уже начатые обработчики (ответ на /start, нажатие кнопки) — задачи,
    которые при выходе процесса просто обрываются. telegram к этому моменту считает апдейт доставленным и повторно не пришлет —
    человек видел, что его /start удалился, и не получал ничего. ждем их до 10 с (сессия бота еще открыта)"""
    tasks = [t for t in getattr(dp, "_handle_update_tasks", ()) if not t.done()]
    if tasks:
        logging.warning(f"остановка: дожидаюсь ответов на {len(tasks)} апдейт(ов)")
        _, left = await asyncio.wait(tasks, timeout=10)
        if left:
            logging.error(f"остановка: не дождался {len(left)} апдейт(ов)")

async def wait_inflight(limit: float = 45.0):
    """вызывается при остановке: бот перестает брать новые оплаты и ждет текущие выдачи (иначе звезды уходят, а продажа не записывается)"""
    _stopping["on"] = True
    t0 = time.time()
    if _inflight["n"]:
        logging.warning(f"остановка: жду завершения выдач ({_inflight['n']})")
    while _inflight["n"] > 0 and time.time() - t0 < limit:
        await asyncio.sleep(0.3)
    if _inflight["n"]:
        logging.error(f"остановка: не дождался {_inflight['n']} выдач за {limit:.0f} с — их подберет восстановление после старта")

@_deliver_guard
async def process_successful_order(order_tuple, paid_ts: float | None = None):
    pb = (db_query("SELECT pb_id FROM orders WHERE id = ?", (order_tuple[0],), fetchone=True) or [None])[0]
    if pb and pb in _pb_bots:   # заказ из партнерского бота — все сообщения клиенту от его бота
        tok = CUR_PB.set(pb)
        try:
            return await _process_successful_order(order_tuple, paid_ts)
        finally:
            CUR_PB.reset(tok)
    return await _process_successful_order(order_tuple, paid_ts)

async def _process_successful_order(order_tuple, paid_ts: float | None = None):
    oid, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id = order_tuple
    if _stopping["on"]:
        return   # бот останавливается: заказ остается pending, после старта его подхватит опрос оплат
    
    if pay_type in ("stars", "premium") and fragment_paused():
        # оплата останется pending — выдадим автоматически, когда fragment оживет; пользователю говорим об этом один раз
        n = db_query("SELECT pause_notified FROM orders WHERE id = ?", (oid,), fetchone=True)
        if n is not None and not n[0]:
            db_query("UPDATE orders SET pause_notified = 1 WHERE id = ?", (oid,), commit=True)
            kb_p = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
            await edit_or_send_screen(chat_id or user_id, msg_id, progress_text(order_what(pay_type, stars, recipient), 2, "оплата получена",
                                      "fragment сейчас недоступен — заказ выдастся автоматически, как только сервис заработает. ничего делать не нужно."), kb_p)
        return
    if payment_id in payment_locks:
        return
    payment_locks.add(payment_id)
    
    try:
        curr = db_query("SELECT status FROM orders WHERE id = ?", (oid,), fetchone=True)
        if not curr or curr[0] == 'paid':
            return
            
        paid_ts = paid_ts or time.time()
        db_query("UPDATE orders SET status = 'paid', unpaid_logged = 1, paid_at = ? WHERE id = ?", (int(paid_ts), oid), commit=True)
        bp = float((db_query("SELECT COALESCE(balance_part, 0) FROM orders WHERE id = ?", (oid,), fetchone=True) or [0])[0] or 0)
        if bp > 0 and pay_type in ("stars", "premium"):
            if not await charge_balance_part(oid, user_id, amount_rub, bp, pay_type, stars, recipient, chat_id, msg_id):
                return
            amount_rub = round(amount_rub + bp, 2)   # дальше — полная цена заказа (продажа, рефералка, статистика)
        if pay_type in ("stars", "premium"):
            remember_pay_method(user_id, (db_query("SELECT pay_method FROM orders WHERE id = ?", (oid,), fetchone=True) or [None])[0])
        if pay_type == "stars":
            track(user_id, "paid", "platega" if str(payment_id).startswith("platega:") else "cryptobot" if str(payment_id).startswith("cryptobot:") else "yookassa", via=order_via(oid))
        
        user_before = get_user(user_id)
        buyer_uname = html.escape(str(user_before[1])) if user_before and user_before[1] else "без юзернейма"
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        
        if pay_type == "topup":
            # реферальный бонус начисляется только с покупки звезд, не с пополнения
            balance_change(user_id, amount_rub, "topup", f"заказ #{oid}")
            db_query("UPDATE users SET total_spent = total_spent + ? WHERE user_id = ?", (amount_rub, user_id), commit=True)
                
            await edit_or_send_screen(chat_id or user_id, msg_id, f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> баланс успешно пополнен на {amount_rub} руб.!", kb)
            await log_to_group(f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> пользователь {user_id} ({buyer_uname}) пополнил баланс на {amount_rub} руб.", TOPIC_MAIN)
            
        elif pay_type == "premium":
            await process_premium_paid(oid, user_id, amount_rub, int(stars), recipient, chat_id, msg_id, paid_ts, kb)

        elif pay_type == "stars":
            d0 = db_query("SELECT discount_src, discount_pct FROM orders WHERE id = ?", (oid,), fetchone=True)
            # личная скидка сгорает, только если заказ прошел по ней: акция ее не трогает, условная («от 300 ⭐») не сгорает на мелком заказе
            if d0 and d0[1] and not str(d0[0] or "").startswith("акция"):
                db_query("UPDATE users SET discount = 0 WHERE user_id = ?", (user_id,), commit=True)
            # сообщение «оплата получена» и запрос во fragment идут параллельно, а не друг за другом
            what = order_what("stars", stars, recipient)
            notice = asyncio.create_task(edit_or_send_screen(chat_id or user_id, msg_id, progress_text(what, 3, "оплата получена — отправляем", sending_note("stars")), kb))
            slow = asyncio.create_task(_slow_notice(chat_id or user_id, msg_id, what, kb))
            
            is_first_purchase = user_before and user_before[3] == 0
            fctx = {}
            gift_n = take_bonus_stars(user_id)   # приз рулетки «+N ⭐ к следующей покупке»: уходят этим же переводом
            if gift_n:
                db_query("UPDATE orders SET bonus_stars = ? WHERE id = ?", (gift_n, oid), commit=True)
            success = await issue_stars_via_fragment(recipient, stars + gift_n, fctx)
            if not success and gift_n and not fctx.get("ambiguous"):   # точно не ушло — бонус ждет следующей покупки; при таймауте не возвращаем (могло уйти)
                give_bonus_stars(user_id, gift_n)
                db_query("UPDATE orders SET bonus_stars = 0 WHERE id = ?", (oid,), commit=True)
            slow.cancel()
            await notice  # финальное сообщение должно прийти строго после «оплата получена»
            
            if success:
                deliver_sec = time.time() - paid_ts
                d_row = db_query("SELECT discount_pct, discount_src FROM orders WHERE id = ?", (oid,), fetchone=True)
                db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient, tx_hash, paid_at, deliver_sec, discount_pct, discount_src) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                         (user_id, amount_rub, stars, int(time.time()), recipient, fctx.get("tx_hash"), int(paid_ts), round(deliver_sec, 1), d_row[0] if d_row else None, d_row[1] if d_row else None), commit=True)
                tx_paid_from_balance(user_id, bp)
                tx_set_bonus(user_id, gift_n)
                db_query("UPDATE orders SET delivery_status = 'ok' WHERE id = ?", (oid,), commit=True)
                try:   # сообщение клиенту — сразу после записи продажи: статистика, серия и логи не должны его задерживать
                    await edit_or_send_screen(chat_id or user_id, msg_id, f"{PROG_DONE}\n\n<tg-emoji emoji-id='5323425394307671313'>✉️</tg-emoji> {stars} звезд успешно отправлены на аккаунт {html.escape(recipient)}!" + bonus_stars_line(gift_n) + delivery_time_line(deliver_sec) + savings_line(stars, amount_rub, user_id), kb)
                except Exception as e:
                    logging.warning(f"сообщение о выдаче не отправлено: {e}")
                ref_id, bonus = update_user_stats(user_id, amount_rub, stars)
                await register_purchase_day(user_id)
                track(user_id, "delivered", via=order_via(oid))
                asyncio.create_task(check_surge())
                asyncio.create_task(ask_review(user_id, chat_id or user_id, via=order_via(oid)))
                logging.info(f"⏱ заказ #{oid}: от оплаты до выдачи {deliver_sec:.1f} с")
                log_text = sale_log_text("<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji>", f"{stars} звезд" + (f" + {gift_n} бонусных (рулетка)" if gift_n else ""), recipient, amount_rub, user_id, buyer_uname,
                                         order_pay_label(oid), order_via(oid), discount_log_line(amount_rub, d_row[0] if d_row else None, d_row[1] if d_row else None), is_first_purchase, deliver_sec)
                attach_purchase_log(user_id, await log_to_group(log_text, TOPIC_BUY), log_text)

                if bonus > 0:
                    ref_u = get_user(ref_id)
                    ref_uname = html.escape(str(ref_u[1])) if ref_u and ref_u[1] else "без юзернейма"
                    await log_to_group(f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> начислен реф. бонус: {bonus:.2f} руб. юзеру id: {ref_id} ({ref_uname})\n<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> баланс юзера: {(ref_u[2] if ref_u else 0):.2f} руб.", TOPIC_REF)
                    try: await bot.send_message(ref_id, f"<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> ваш реферал {referee_label(user_id, user_before and user_before[1])} купил звезды! вам начислено <b>{bonus:.2f} руб.</b> на баланс.")
                    except: pass

                if is_first_purchase:
                    await send_first_purchase_gift(user_id, buyer_uname)
                    
                await check_wallet_and_adjust_markup()
            else:
                db_query("UPDATE orders SET delivery_status = 'failed', fail_reason = ? WHERE id = ?", (str(fctx.get("err_text", ""))[:200], oid), commit=True)
                if fctx.get("ambiguous") or _fragment_requires_review(fctx.get("err_text")): mark_ambiguous(oid)
                if fctx.get("ambiguous"):
                    await edit_or_send_screen(chat_id or user_id, msg_id, "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> fragment долго отвечает. мы проверяем, дошли ли звезды — оплата не потеряна, напишем сразу, как разберемся.", kb)
                    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch таймаут fragment при выдаче {stars} звезд для {html.escape(recipient)} (покупатель id: {user_id}, заказ #{oid}). звезды могли дойти — <b>не выдавайте повторно вслепую</b>: кнопка «выдать повторно» в «проблемных заказах» сама проверит кошелек.", TOPIC_MAIN)
                elif fctx.get("wallet_empty"):   # на кошельке не хватило TON: продажи уже на паузе, после пополнения заказ выдаст автоповтор
                    await edit_or_send_screen(chat_id or user_id, msg_id, "<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> оплата получена, но выдача задерживается на нашей стороне. звезды придут автоматически, как только всё восстановится — обычно в течение часа. ничего делать не нужно, деньги не потеряются.", kb)
                    await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch <b>заказ #{oid} не выдан — на кошельке не хватает TON</b>\n\n{stars} звезд для {html.escape(recipient)} (покупатель id: {user_id} / {buyer_uname}). заказ в «проблемных», клиенту написано, что звезды придут автоматически. пополните кошелёк — продажи включатся сами, заказ выдаст автоповтор.", TOPIC_MAIN)
                else:
                    await edit_or_send_screen(chat_id or user_id, msg_id, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка fragment. звезды не отправлены. обратитесь в поддержку.", kb)
                    await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка выдачи fragment: {stars} звезд для {html.escape(recipient)} (покупатель id: {user_id} / {buyer_uname}). заказ #{oid} попал в «проблемные заказы» — выдайте повторно или верните на баланс в админке.", TOPIC_MAIN)
    finally:
        payment_locks.discard(payment_id)

# --- планировщики ---

WATCH_CHECK_TIMEOUT = 12   # с: предел на один запрос статуса счета в платежке
# уведомления юkassa (30.10.2026): адрес уведомлений в кабинете — хук RICH VPN (магазин общий), nginx зеркалит запрос в grace (/yk-hook).
# уведомлению не верим — только будим опрос, и он сам спрашивает статус у юkassa: оплата видна сразу, а не через 1,5–60 с опроса
WATCH_KICK: set = set()          # payment_id, которые надо проверить на ближайшем проходе, независимо от возраста счета
_watch_wake = asyncio.Event()

def yk_hook_kick(payment_id: str) -> str | None:
    """уведомление юkassa о платеже: если это счет grace — проверить сейчас. возвращает, что это было ('order' / 'plus' / None — чужой)"""
    r = db_query("SELECT id FROM orders WHERE payment_id = ? AND status = 'pending'", (payment_id,), fetchone=True)
    if r:
        WATCH_KICK.add(payment_id)
        _watch_wake.set()
        return f"order #{r[0]}"
    r = db_query("SELECT id, payment_id, kind, created_at FROM plus_payments WHERE payment_id = ? AND status = 'pending'", (payment_id,), fetchone=True)
    if r:
        asyncio.create_task(plus_check(tuple(r)))
        return f"plus #{r[0]}"
    return None

async def auto_payment_watcher_scheduler():
    """фоновая задача: проверяет счета в ЮKassa и автоматически выдает звезды без нажатия кнопки.
    свежие счета (до 10 минут, юзер как раз платит) — каждые 1.5 с, более старые — реже (до часа ~15 с, до 3 суток раз в минуту), чтобы не нагружать api"""
    global WATCH_WIDE
    cycle = 0
    sem = asyncio.Semaphore(6)
    flying: set = set()            # счета, по которым запрос к платежке еще идет: их не спрашиваем повторно и не ждем
    warn = {"ts": 0.0, "n": 0}

    async def check(o):
        try:
            try:
                async with sem:
                    req = asyncio.create_task(check_yookassa_payment(o[1]))
                    payment = await asyncio.wait_for(asyncio.shield(req), WATCH_CHECK_TIMEOUT)
            except asyncio.TimeoutError:
                # освобождаем место для других счетов, но используем поздний ответ по этому счету
                payment = await req
            if payment.status == "succeeded":
                cap = getattr(payment, "captured_at", None)
                logging.info(f"⏱ заказ #{o[0]}: оплата обнаружена (captured_at={cap})")
                asyncio.create_task(process_successful_order(o[:9], payment_paid_ts(payment)))
        except Exception as e:
            warn["n"] += 1
            if time.time() - warn["ts"] > 60:   # не молчим, но и не заливаем лог: раз в минуту с числом сбоев
                logging.warning(f"опрос оплат: {warn['n']} сбоев за минуту, последний по заказу #{o[0]}: {type(e).__name__} {str(e)[:120]}")
                warn.update(ts=time.time(), n=0)
        finally:
            flying.discard(o[1])

    while True:
        cycle += 1
        try:
            now = int(time.time())
            recent_orders = db_query(
                "SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id, created_at FROM orders WHERE status = 'pending' AND created_at > ?",
                (now - 3 * 86400,), fetchall=True
            )
            for o in recent_orders:
                if o[1] in payment_locks or o[1] in flying:
                    continue
                # чем старше счет, тем реже спрашиваем: до 10 мин — каждые 1,5 с, до 15 — ~7 с, до часа — ~15 с, до 3 суток — раз в минуту.
                # раньше счета старше 15 минут не опрашивались вообще: оплата через 24 мин (заказ #348) ждала рестарта бота или кнопки «проверить»
                age = now - o[9]
                kicked = o[1] in WATCH_KICK
                if kicked or age <= 600 or WATCH_WIDE or (age <= 900 and cycle % 5 == 0) or (age <= 3600 and cycle % 10 == 0) or cycle % 40 == 0:
                    flying.add(o[1])
                    WATCH_KICK.discard(o[1])
                    asyncio.create_task(check(o))   # не ждем завершения: следующий проход через 1.5 с идет в любом случае
            WATCH_WIDE = False
            WATCH_KICK.intersection_update(o[1] for o in recent_orders)   # уже не pending — забываем
        except Exception as e:
            logging.error(f"Error in auto_payment_watcher: {e}")
        # пауза 1,5 с, но уведомление юkassa будит проход сразу. спим короткими шагами через asyncio.sleep (а не wait_for на событии):
        # так планировщик останавливается в смоук-тесте, который подменяет asyncio.sleep
        for _ in range(15):
            if _watch_wake.is_set():
                break
            await asyncio.sleep(0.1)
        _watch_wake.clear()

async def abandoned_invoice_reminder_scheduler():
    """через 5 минут после выставления счета, если не оплачен, напоминаем юзеру кнопкой «оплатить счет»"""
    while True:
        try:
            now = int(time.time())
            orders = db_query(
                "SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id FROM orders "
                "WHERE status = 'pending' AND reminded = 0 AND created_at <= ? AND created_at > ?",
                (now - 300, now - 3600), fetchall=True
            )
            for o in orders:
                oid, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id = o
                if pay_type in ("stars", "premium") and fragment_paused():
                    continue
                db_query("UPDATE orders SET reminded = 1 WHERE id = ?", (oid,), commit=True)
                newer = db_query("SELECT 1 FROM orders WHERE user_id = ? AND status = 'pending' AND id > ?", (user_id, oid), fetchone=True)
                if newer:
                    continue
                try:
                    payment = await check_yookassa_payment(payment_id)
                except Exception as e:
                    logging.error(f"reminder: ошибка ЮKassa для заказа #{oid}: {e}")
                    continue
                if payment.status == "succeeded":
                    asyncio.create_task(process_successful_order(o, payment_paid_ts(payment)))
                    continue
                if payment.status != "pending" or not getattr(payment, "confirmation", None):
                    continue
                pay_link = getattr(payment.confirmation, "confirmation_url", None) or getattr(payment.confirmation, "confirmation_data", None)   # у счета с сайта (QR СБП) ссылки нет — есть ссылка НСПК, она открывает банк на телефоне
                if not pay_link:
                    continue
                what = (f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> {stars} ⭐ для {html.escape(str(recipient))}" if pay_type == "stars"
                        else f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> telegram premium ({PREMIUM_NAMES.get(stars, stars)}) для {html.escape(str(recipient))}" if pay_type == "premium"
                        else "<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> пополнение баланса")
                text = (
                    "<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>вы не завершили оплату</b>\n\n"
                    f"{what}\n"
                    f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> к оплате: {amount_rub:.2f} руб.\n\n"
                    "счет еще активен — завершите оплату по кнопке ниже, и все придет автоматически."
                )
                kb = InlineKeyboardMarkup(inline_keyboard=[
                    [InlineKeyboardButton(text="оплатить счет", url=pay_link, style="success", icon_custom_emoji_id="5323467815699655644")],
                    [InlineKeyboardButton(text="проверить оплату", callback_data="check_payment", icon_custom_emoji_id="5323479888852727676")],
                    [InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")],
                ])
                pbo = (db_query("SELECT pb_id FROM orders WHERE id = ?", (oid,), fetchone=True) or [None])[0]
                tok = CUR_PB.set(pbo) if pbo in _pb_bots else None   # счет из партнерского бота — напоминание от его бота
                try:
                    await bot.send_message(chat_id or user_id, text, reply_markup=kb)
                except Exception as e:
                    logging.info(f"reminder: не удалось написать {user_id}: {e}")
                finally:
                    if tok is not None:
                        CUR_PB.reset(tok)
                await asyncio.sleep(0.2)
        except Exception as e:
            logging.error(f"Ошибка в abandoned_invoice_reminder_scheduler: {e}")
        await asyncio.sleep(30)

async def unpaid_orders_scheduler():
    while True:
        try:
            now = int(time.time())
            ten_mins_ago = now - 600
            five_mins_ago = now - 300
            
            # 1. Проверка неоплаченных счетов ЮKassa (10 минут)
            orders = db_query(
                "SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id FROM orders WHERE status = 'pending' AND unpaid_logged = 0 AND created_at <= ?",
                (ten_mins_ago,), fetchall=True
            )
            
            for o in orders:
                oid, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id = o
                
                is_paid = False
                try:
                    payment = await check_yookassa_payment(payment_id)
                    if payment.status == "succeeded":
                        is_paid = True
                        asyncio.create_task(process_successful_order(o, payment_paid_ts(payment)))
                except Exception as e:
                    logging.error(f"Ошибка проверки ЮKassa в планировщике для заказа #{oid}: {e}")
                    
                if not is_paid:
                    db_query("UPDATE orders SET unpaid_logged = 1 WHERE id = ?", (oid,), commit=True)
                    
                    user = get_user(user_id)
                    raw_uname = user[1] if user and user[1] else "без юзернейма"
                    safe_uname = html.escape(str(raw_uname))
                    safe_recip = html.escape(str(recipient))
                    
                    if pay_type in ('stars', 'premium'):
                        what_t = f"покупка звезд ({stars} ⭐ для {safe_recip})" if pay_type == 'stars' else f"telegram premium ({PREMIUM_NAMES.get(stars, stars)} для {safe_recip})"
                        msg = (
                            f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>неоплаченный заказ #{oid}</b> (прошло 10 минут)\n\n"
                            f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>пользователь:</b> <code>{user_id}</code> ({safe_uname})\n"
                            f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> <b>тип:</b> {what_t}\n\n"
                            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> <b>сумма:</b> {amount_rub:.2f} ₽\n"
                            f"<tg-emoji emoji-id='5323799404354776679'>❤️</tg-emoji> <b>метод оплаты:</b> {order_pay_label(oid)}"
                        )
                    else:
                        msg = (
                            f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>неоплаченный счет #{oid}</b> (прошло 10 минут)\n\n"
                            f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>пользователь:</b> <code>{user_id}</code> ({safe_uname})\n"
                            f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> <b>тип:</b> пополнение баланса\n\n"
                            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> <b>сумма:</b> {amount_rub:.2f} ₽\n"
                            f"<tg-emoji emoji-id='5323799404354776679'>❤️</tg-emoji> <b>метод оплаты:</b> {order_pay_label(oid)}"
                        )
                    await log_to_group(msg, TOPIC_UNPAID)

            # 2. Проверка отвала на этапе подписки на канал (5 минут)
            sub_abandons = db_query(
                "SELECT id, user_id, stars, amount_rub, recipient, pay_type FROM sub_checks WHERE status = 'pending' AND logged = 0 AND created_at <= ?",
                (five_mins_ago,), fetchall=True
            )
            
            for sa in sub_abandons:
                sid, user_id, stars, amount_rub, recipient, pay_type = sa
                db_query("UPDATE sub_checks SET logged = 1 WHERE id = ?", (sid,), commit=True)
                
                user = get_user(user_id)
                raw_uname = user[1] if user and user[1] else "без юзернейма"
                safe_uname = html.escape(str(raw_uname))
                safe_recip = html.escape(str(recipient))
                
                total_checks = db_query("SELECT COUNT(*) FROM sub_checks", fetchone=True)[0] or 0
                passed_checks = db_query("SELECT COUNT(*) FROM sub_checks WHERE status = 'passed'", fetchone=True)[0] or 0
                conv_rate = (passed_checks / total_checks * 100) if total_checks > 0 else 0.0
                
                type_str = (f"покупка звезд ({stars} ⭐️ для {safe_recip})" if pay_type == 'stars'
                            else f"telegram premium ({PREMIUM_NAMES.get(stars, stars)} для {safe_recip})" if pay_type == 'premium' else "пополнение баланса")
                
                msg = (
                    f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>остановился на подписке</b> (прошло 5 минут)\n\n"
                    f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>пользователь:</b> <code>{user_id}</code> ({safe_uname})\n"
                    f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> <b>хотел оформить:</b> {type_str}\n"
                    f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> <b>на сумму:</b> {amount_rub:.2f} ₽\n\n"
                    f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> <b>конверсия подписок:</b> {conv_rate:.1f}% ({passed_checks} из {total_checks})"
                )
                await log_to_group(msg, TOPIC_UNPAID)
                    
        except Exception as e:
            logging.error(f"Ошибка в unpaid_orders_scheduler: {e}")
            
        await asyncio.sleep(30)

def _delta(cur: float, prev: float) -> str:
    if not prev:
        return ""
    d = (cur - prev) / prev * 100
    return f" ({'+' if d >= 0 else ''}{d:.0f}% к пред. дню)"

def _rub(x: float) -> str:
    return f"{x:,.0f}".replace(",", " ") + " ₽"

def _rub2(x: float) -> str:
    return f"{x:,.2f}".replace(",", " ") + " ₽"

def _ref_name(uid, uname) -> str:
    return html.escape("@" + uname.lstrip("@") if uname else str(uid))

def referral_earnings(start_ts: int, end_ts: int) -> list:
    return db_query("SELECT rb.referrer_id, u.username, SUM(rb.amount), COUNT(*), COALESCE(u.balance, 0) FROM referral_bonuses rb LEFT JOIN users u ON u.user_id = rb.referrer_id WHERE rb.created_at >= ? AND rb.created_at < ? GROUP BY rb.referrer_id ORDER BY SUM(rb.amount) DESC", (start_ts, end_ts), fetchall=True)

def referral_day_lines(start_ts: int, end_ts: int) -> list[str]:
    rows = referral_earnings(start_ts, end_ts)
    if not rows:
        return []
    L = [f"\n<b>рефералы за день</b>", f"заработали {len(rows)} чел., начислено <b>{_rub2(sum(r[2] for r in rows))}</b>"]
    for uid, uname, s, n, bal in rows[:10]:
        L.append(f"{_ref_name(uid, uname)} — +{_rub2(s)} ({n} {ru_plural(n, 'начисление', 'начисления', 'начислений')}) · баланс {_rub2(bal)}")
    if len(rows) > 10:
        L.append(f"и ещё {len(rows) - 10}")
    return L

async def build_daily_report(start_ts: int, end_ts: int, title_dt: datetime.datetime) -> str:
    """расширенный отчет за сутки [start_ts, end_ts): деньги, клиенты, воронка, выдача, рулетка, состояние бота"""
    q = lambda sql, args=(): db_query(sql, args, fetchone=True)
    T = f"FROM transactions WHERE created_at >= ? AND created_at < ? AND {OWN_OUT} AND {TX_REAL}"   # без покупок владельцев на пополнение звезд бота
    rev, n_tx, stars, prem_n, bal_rub = q(f"SELECT COALESCE(SUM(amount_rub), 0), COUNT(*), COALESCE(SUM(stars), 0), COALESCE(SUM(premium_months IS NOT NULL), 0), COALESCE(SUM(balance_rub), 0) {T}", (start_ts, end_ts))
    prev_rev = q("SELECT COALESCE(SUM(amount_rub), 0) " + T, (start_ts - 86400, start_ts))[0]
    cost = q("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", (start_ts, end_ts))[0]
    prev_cost = q("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", (start_ts - 86400, start_ts))[0]
    ref_exp, free_exp = bonus_expense(start_ts, end_ts)
    plus_n, plus_sum = plus_income(start_ts, end_ts)
    api_rev, api_cost, api_n = api_partners.api_profit_rub(start_ts, end_ts)
    profit, prev_profit = rev + plus_sum - cost - ref_exp - free_exp + api_rev - api_cost, prev_rev + plus_income(start_ts - 86400, start_ts)[1] - prev_cost - sum(bonus_expense(start_ts - 86400, start_ts)) + (lambda r: r[0] - r[1])(api_partners.api_profit_rub(start_ts - 86400, start_ts))
    month_start = int(title_dt.replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
    m_rev = q("SELECT COALESCE(SUM(amount_rub), 0) " + T, (month_start, end_ts))[0]
    m_cost = q("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", (month_start, end_ts))[0]
    prem_rows = db_query("SELECT premium_months, COUNT(*) " + T + " AND premium_months IS NOT NULL GROUP BY premium_months ORDER BY premium_months", (start_ts, end_ts), fetchall=True)
    avg_check = rev / n_tx if n_tx else 0

    # клиенты
    users_total = q("SELECT COUNT(*) FROM users WHERE created_at < ?", (end_ts,))[0]
    users_new = q("SELECT COUNT(*) FROM users WHERE created_at >= ? AND created_at < ?", (start_ts, end_ts))[0]
    buyers = q("SELECT COUNT(DISTINCT user_id) " + T, (start_ts, end_ts))[0]
    first_buyers = q("SELECT COUNT(*) FROM (SELECT user_id, MIN(created_at) m FROM transactions GROUP BY user_id) WHERE m >= ? AND m < ?", (start_ts, end_ts))[0]
    new_bought = q("SELECT COUNT(DISTINCT t.user_id) FROM transactions t JOIN users u ON u.user_id = t.user_id WHERE t.created_at >= ? AND t.created_at < ? AND u.created_at >= ? AND u.created_at < ?", (start_ts, end_ts, start_ts, end_ts))[0]
    # оплата
    pays = db_query("SELECT payment_id, pay_type FROM orders WHERE status = 'paid' AND COALESCE(paid_at, created_at) >= ? AND COALESCE(paid_at, created_at) < ?", (start_ts, end_ts), fetchall=True)
    n_plat = sum(1 for p, t in pays if t != "topup" and (str(p).startswith("platega:") or str(p).startswith("cryptobot:")))
    n_yoo = sum(1 for p, t in pays if t != "topup" and not (str(p).startswith("platega:") or str(p).startswith("cryptobot:")))
    n_bal = max(0, n_tx - n_yoo - n_plat)
    top_n, top_sum = q("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM orders WHERE pay_type = 'topup' AND status = 'paid' AND COALESCE(paid_at, created_at) >= ? AND COALESCE(paid_at, created_at) < ?", (start_ts, end_ts))
    d_n, d_sum = q("SELECT COUNT(*), COALESCE(SUM(amount_rub / (1 - discount_pct / 100.0) - amount_rub), 0) " + T + " AND discount_pct > 0", (start_ts, end_ts))
    # воронка
    fun = {st: q("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = ? AND ts >= ? AND ts < ?", (st, start_ts, end_ts))[0] for st in ("start", "buy_open", "invoice", "paid", "delivered")}
    # выдача и fragment
    dl = [r[0] for r in db_query("SELECT deliver_sec " + T + " AND deliver_sec IS NOT NULL", (start_ts, end_ts), fetchall=True)]
    att = db_query("SELECT ok FROM fragment_attempts WHERE ts >= ? AND ts < ?", (start_ts, end_ts), fetchall=True)
    fails = sum(1 for (ok,) in att if not ok)
    prob = len(find_problem_orders())
    # рулетка
    spins = db_query("SELECT prize_type, COUNT(*) FROM roulette_history WHERE created_at >= ? AND created_at < ? GROUP BY prize_type", (start_ts, end_ts), fetchall=True)
    spin_n = sum(n for _, n in spins)
    won = {t: n for t, n in spins}

    L = [f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> <b>отчет за {title_dt.strftime('%d.%m.%Y')}</b>\n"]
    L.append(f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> выручка: <b>{_rub(rev)}</b>")
    # 15.10.2026 по просьбе владельца убраны: динамика к пред. дню, «из них с баланса», маржа, строка «на бонусы», оценки за день и блок «сейчас»
    L.append(f"<tg-emoji emoji-id='5323616932669203686'>📈</tg-emoji> чистая прибыль: <b>{_rub(profit)}</b>")
    fx = fx_gain(start_ts, end_ts)   # 11.11.2026: прибыль — по курсу, по которому куплен TON; часть от изменения курса — отдельной строкой
    if abs(fx) >= 1:
        L.append(f"<tg-emoji emoji-id='5323266149805240687'>⚽️</tg-emoji> в т.ч. курс TON: <b>{fx_rub(fx)}</b> ({'подорожал' if fx > 0 else 'подешевел'} после покупки)")
    if hist_rate("TON"):
        L.append(f"<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> TON куплен по <b>{hist_rate('TON'):.2f} ₽</b> · в цене {ton_cost_rate() or 0:.2f} ₽ (рынок {float(_setting('last_ton_rub', 0) or 0):.2f} ₽" + (f" {cost_prem() * 100:+.1f}%" if COST_RATE_FLOAT and cost_prem() is not None else "") + ")")
    if hist_rate("USDT"):
        L.append(f"<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> USDT куплен по <b>{hist_rate('USDT'):.2f} ₽</b> (рынок {float(_setting('last_usdt_rub', 0) or 0):.2f} ₽)")
    try:
        wp = await wallet_paper()
        if abs(wp["paper"]) >= 1:
            L.append(f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> запас на кошельке по курсу сейчас: <b>{fx_rub(wp['paper'])}</b> (ещё не в прибыли)")
    except Exception as e:
        logging.warning(f"daily report wallet_paper: {e}")
    if plus_n:
        L.append(f"<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> grace plus: <b>{plus_n}</b> оплат · {_rub(plus_sum)} (уже в прибыли)")
    if api_n:
        L.append(f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> API-партнёры: <b>{api_n}</b> выдач · списано {_rub(api_rev)} · наш доход {_rub(api_rev - api_cost)} (уже в прибыли)")
    L.append(f"<tg-emoji emoji-id='5323662583876594792'>❤️</tg-emoji> заказов: <b>{n_tx}</b> · средний чек {_rub(avg_check)}")
    L.append(f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> продано звезд: <b>{stars}</b>")
    if prem_rows:
        L.append(f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> premium: <b>{sum(n for _, n in prem_rows)}</b> (" + ", ".join(f"{m} мес. × {n}" for m, n in prem_rows) + ")")
    L.append(f"<tg-emoji emoji-id='5323439980016610880'>🏆</tg-emoji> с начала месяца: выручка {_rub(m_rev)} · прибыль {_rub(m_rev + plus_income(month_start, end_ts)[1] - m_cost - sum(bonus_expense(month_start, end_ts)) + (lambda r: r[0] - r[1])(api_partners.api_profit_rub(month_start, end_ts)))}")

    L.append(f"\n<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>клиенты</b>")
    L.append(f"новых пользователей: <b>{users_new}</b> (было {users_total - users_new} → стало {users_total})")
    L.extend(referral_day_lines(start_ts, end_ts))

    return "\n".join(L)

async def send_daily_report():
    if not LOG_GROUP_ID: return
    now_msk = datetime.datetime.now(MSK)
    yesterday = now_msk - datetime.timedelta(days=1)
    start_ts = int(yesterday.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    try:
        text = await build_daily_report(start_ts, start_ts + 86400, yesterday)
    except Exception as e:
        logging.error(f"build_daily_report: {e}")
        return
    text = with_usernames(text)   # юзернеймы рядом с id — до проверки длины подписи
    # отчет и бэкап базы — одним сообщением: файл с отчетом в подписи (лимит подписи 1024 видимых символа; длиннее — отчет отдельным текстом)
    fits = len(html.unescape(re.sub(r"<[^>]+>", "", text))) <= 1000
    ok = await send_db_backup(yesterday.strftime('%d.%m.%Y'), caption=text if fits else None)
    if not ok or not fits:
        await log_to_group(text, TOPIC_REPORTS)

async def build_monthly_report(start_ts: int, end_ts: int) -> str:
    """отчет за месяц [start_ts, end_ts): деньги, дни, клиенты, воронка, выдача, рефералы"""
    q = lambda sql, args=(): db_query(sql, args, fetchone=True)
    args = (start_ts, end_ts)
    T = f"FROM transactions WHERE created_at >= ? AND created_at < ? AND {OWN_OUT} AND {TX_REAL}"   # без покупок владельцев на пополнение звезд бота
    start_dt = datetime.datetime.fromtimestamp(start_ts, MSK)
    pm_start = int((start_dt - datetime.timedelta(days=1)).replace(day=1, hour=0, minute=0, second=0, microsecond=0).timestamp())
    rev, n_tx, stars, prem_n = q(f"SELECT COALESCE(SUM(amount_rub), 0), COUNT(*), COALESCE(SUM(stars), 0), COALESCE(SUM(premium_months IS NOT NULL), 0) {T}", args)
    cost = q("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", args)[0]
    p_rev = q("SELECT COALESCE(SUM(amount_rub), 0) " + T, (pm_start, start_ts))[0]
    p_cost = q("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", (pm_start, start_ts))[0]
    ref_exp, free_exp = bonus_expense(start_ts, end_ts)
    plus_n, plus_sum = plus_income(start_ts, end_ts)
    profit, p_profit = (rev + plus_sum - cost - ref_exp - free_exp + (lambda r: r[0] - r[1])(api_partners.api_profit_rub(start_ts, end_ts)),
                        p_rev + plus_income(pm_start, start_ts)[1] - p_cost - sum(bonus_expense(pm_start, start_ts)) + (lambda r: r[0] - r[1])(api_partners.api_profit_rub(pm_start, start_ts)))
    days = db_query("SELECT strftime('%d.%m', created_at + 10800, 'unixepoch') AS d, SUM(amount_rub) AS s " + T
                    + " GROUP BY strftime('%Y-%m-%d', created_at + 10800, 'unixepoch') ORDER BY s DESC", args, fetchall=True)

    users_new = q("SELECT COUNT(*) FROM users WHERE created_at >= ? AND created_at < ?", args)[0]
    buyers = q("SELECT COUNT(DISTINCT user_id) " + T, args)[0]
    first_buyers = q("SELECT COUNT(*) FROM (SELECT user_id, MIN(created_at) m FROM transactions GROUP BY user_id) WHERE m >= ? AND m < ?", args)[0]
    repeat = q("SELECT COUNT(*) FROM (SELECT user_id " + T + " GROUP BY user_id HAVING COUNT(*) >= 2)", args)[0]

    pays = db_query("SELECT payment_id, pay_type FROM orders WHERE status = 'paid' AND COALESCE(paid_at, created_at) >= ? AND COALESCE(paid_at, created_at) < ?", args, fetchall=True)
    n_plat = sum(1 for p, t in pays if t != "topup" and (str(p).startswith("platega:") or str(p).startswith("cryptobot:")))
    n_yoo = sum(1 for p, t in pays if t != "topup" and not (str(p).startswith("platega:") or str(p).startswith("cryptobot:")))
    n_bal = max(0, n_tx - n_yoo - n_plat)
    top_n, top_sum = q("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM orders WHERE pay_type = 'topup' AND status = 'paid' AND COALESCE(paid_at, created_at) >= ? AND COALESCE(paid_at, created_at) < ?", args)
    d_n, d_sum = q("SELECT COUNT(*), COALESCE(SUM(amount_rub / (1 - discount_pct / 100.0) - amount_rub), 0) " + T + " AND discount_pct > 0", args)

    fun = {st: q("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = ? AND ts >= ? AND ts < ?", (st, start_ts, end_ts))[0] for st in ("start", "buy_open", "invoice", "paid", "delivered")}
    ev_since = int(_setting("events_since", 0) or 0)
    avg_sec, n_sec = q("SELECT AVG(deliver_sec), COUNT(deliver_sec) " + T + " AND deliver_sec IS NOT NULL", args)
    att = db_query("SELECT ok FROM fragment_attempts WHERE ts >= ? AND ts < ?", args, fetchall=True)
    fails = sum(1 for (ok,) in att if not ok)
    spin_n = q("SELECT COUNT(*) FROM roulette_history WHERE created_at >= ? AND created_at < ?", args)[0]
    r_n, r_avg = q("SELECT COUNT(*), COALESCE(AVG(rating), 0) FROM reviews WHERE rating IS NOT NULL AND rated_at >= ? AND rated_at < ? AND user_id NOT IN " + NOT_ADMIN, args)

    refs = referral_earnings(start_ts, end_ts)
    ref_new = q("SELECT COUNT(*) FROM users WHERE referrer_id IS NOT NULL AND created_at >= ? AND created_at < ?", args)[0]

    L = [f"<b>отчет за {start_dt.strftime('%m.%Y')}</b>"]
    L.append(f"\n<b>деньги</b>")
    L.append(f"выручка: <b>{_rub(rev)}</b>{_delta(rev, p_rev)}")
    L.append(f"чистая прибыль: <b>{_rub(profit)}</b>{_delta(profit, p_profit)}" + (f", маржа {profit / rev * 100:.1f}%" if rev else ""))
    fx = fx_gain(start_ts, end_ts)
    if abs(fx) >= 1:
        L.append(f"в т.ч. курс TON: {fx_rub(fx)} ({'подорожал' if fx > 0 else 'подешевел'} после покупки" + (", считается с 06.11" if start_ts < FX_FROM else "") + ")")
    if plus_n:
        L.append(f"grace plus: {plus_n} оплат · {_rub(plus_sum)} (уже в прибыли)")
    gift_exp = gift_in_profit(start_ts, end_ts)
    other_exp = free_exp - gift_exp
    if ref_exp > 0.005 or abs(other_exp) > 0.005 or gift_exp > 0.005:
        L.append(f"на бонусы (уже вычтено из прибыли): рефералам {_rub(ref_exp)}" + (f", прочие зачисления на баланс {_rub(other_exp)}" if abs(other_exp) > 0.005 else "")
                 + (f", подарки бота {_rub(gift_exp)}" if gift_exp > 0.005 else ""))
    L.append(f"заказов: {n_tx} · средний чек {_rub(rev / n_tx if n_tx else 0)} · звёзд продано {stars}" + (f" · premium {prem_n}" if prem_n else ""))
    L.append(f"пополнения баланса: {top_n} на {_rub(top_sum)} · скидок отдано {d_n} на {_rub(d_sum)}")
    if days:
        L.append(f"лучший день: {days[0][0]} — {_rub(days[0][1])}" + (f", худший: {days[-1][0]} — {_rub(days[-1][1])}" if len(days) > 1 else ""))
    L.append(f"оплата: сбп/карта {n_yoo} · крипта {n_plat} · с баланса {n_bal}")

    L.append(f"\n<b>клиенты</b>")
    L.append(f"новых пользователей: <b>{users_new}</b> · покупали: {buyers}, впервые в этом месяце: {first_buyers}, купили 2+ раза: {repeat}")
    L.append(f"\n<b>воронка</b>" + (f" <i>(журнал с {datetime.datetime.fromtimestamp(ev_since, MSK).strftime('%d.%m')}, раньше шаги не писались)</i>" if ev_since > start_ts else ""))
    L.append(f"старт {fun['start']} → покупка открыта {fun['buy_open']} → счёт {fun['invoice']} → оплата {fun['paid']} → выдача {fun['delivered']}")
    L.append(f"\n<b>выдача и рулетка</b>")
    L.append(f"среднее время выдачи: {f'{avg_sec:.0f} сек' if n_sec else '—'} · попыток fragment {len(att)}, сбоев {fails}")
    L.append(f"спинов рулетки: {spin_n} · отзывов {r_n}" + (f", средняя ★ {r_avg:.1f}".replace(".", ",") if r_n else ""))

    L.append(f"\n<b>рефералы</b>")
    ref_total = sum(r[2] for r in refs)
    L.append(f"новых по ссылкам: {ref_new} · заработали {len(refs)} чел., начислено <b>{_rub2(ref_total)}</b>")
    for uid, uname, s, n, bal in refs[:15]:
        L.append(f"{_ref_name(uid, uname)} — +{_rub2(s)} ({n} {ru_plural(n, 'начисление', 'начисления', 'начислений')}) · баланс {_rub2(bal)}")
    if len(refs) > 15:
        L.append(f"и ещё {len(refs) - 15}")

    wal = float(_setting("last_wallet_ton", 0) or 0)
    L.append(f"\n<b>сейчас</b>")
    L.append(f"кошелек: {wal:.2f} TON, запас {runway_text(wal)} · проблемных заказов: {len(find_problem_orders())}")
    return "\n".join(L)

async def send_monthly_report(next_run: datetime.datetime):
    if not LOG_GROUP_ID: return
    prev = next_run - datetime.timedelta(days=1)
    start = prev.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    try:
        text = await build_monthly_report(int(start.timestamp()), int(next_run.timestamp()))
    except Exception as e:
        logging.error(f"build_monthly_report: {e}")
        return
    await log_to_group(text, TOPIC_REPORTS)

def hours_suggest_calc() -> dict:
    """расписание наценки по часам из реальных покупок за 30 дней (мск, без админов): сглаживаем соседними часами, чтобы не гнаться за шумом;
    час, где покупают вдвое чаще среднего, получает +2, где почти не покупают — до −3. меньше 100 покупок — enough=False"""
    since = int(time.time()) - 30 * 86400
    cnt = [0] * 24
    for (ts,) in db_query("SELECT created_at FROM transactions WHERE created_at >= ? AND user_id NOT IN " + NOT_ADMIN, (since,), fetchall=True):
        cnt[datetime.datetime.fromtimestamp(ts, MSK).hour] += 1
    total = sum(cnt)
    cur = [HOUR_MARKUP_ADJ.get(h, 0) for h in range(24)]
    if total < 100:
        return {"enough": False, "total": total, "need": 100, "current": cur}
    sm = [(cnt[h - 1] + 2 * cnt[h] + cnt[(h + 1) % 24]) / 4 for h in range(24)]
    avg = sum(sm) / 24
    hours = [max(-3, min(2, round((sm[h] / avg - 1) * 2.5))) for h in range(24)]
    return {"enough": True, "total": total, "hours": hours, "current": cur, "changed": sum(1 for a, b in zip(hours, cur) if a != b), "counts": cnt}

def hours_auto_on() -> bool:
    return _setting("hours_auto", "1") != "0"

async def hours_auto_apply():
    """00:00 мск: расписание наценки по часам пересчитывается по статистике покупок за 30 дней (выключатель settings.hours_auto, по умолчанию вкл).
    мало данных (<100 покупок) — ничего не меняет; каждое изменение — строка в инфо"""
    if not hours_auto_on():
        return
    r = hours_suggest_calc()
    if not r["enough"]:
        await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> автонаценка по часам: мало данных ({r['total']} покупок за 30 дней, нужно {r['need']}) — расписание не менялось", TOPIC_MAIN)
        return
    if not r["changed"]:
        return
    old = r["current"]
    HOUR_MARKUP_ADJ.clear(); HOUR_MARKUP_ADJ.update({h: int(x) for h, x in enumerate(r["hours"]) if int(x)})
    _set_setting(_cfg_key("HOUR_MARKUP_ADJ"), json.dumps({str(h): x for h, x in HOUR_MARKUP_ADJ.items()}))
    _unit_price_cache["ts"] = 0.0
    fmt = lambda v: f"{v:+d}" if v else "0"
    lines = ", ".join(f"{h:02d}:00 {fmt(old[h])}→{fmt(r['hours'][h])}" for h in range(24) if old[h] != r["hours"][h])
    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> автонаценка по часам по {r['total']} покупкам за 30 дней: изменилось {r['changed']} ч — {lines}", TOPIC_MAIN)

async def daily_stats_scheduler():
    while True:
        now_msk = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=3)))
        next_run = now_msk.replace(hour=0, minute=0, second=0, microsecond=0)
        if now_msk >= next_run: next_run += datetime.timedelta(days=1)
        await asyncio.sleep((next_run - now_msk).total_seconds())
        try:
            await hours_auto_apply()   # до отчёта: в отчёте и дальше уже новое расписание
        except Exception as e:
            logging.error(f"daily_stats_scheduler: автонаценка по часам: {e}")
        try:
            await send_daily_report()
        except Exception as e:
            logging.error(f"daily_stats_scheduler: дневной отчет: {e}")
        try:
            await api_partners.daily_summary()   # итоги дня по API-партнёрам — в их топик (TOPIC_API)
        except Exception as e:
            logging.error(f"daily_stats_scheduler: сводка API: {e}")
        if next_run.day == 1:
            try:
                await send_monthly_report(next_run)
            except Exception as e:
                logging.error(f"daily_stats_scheduler: месячный отчет: {e}")

_last_logged_price = 0.0

async def refresh_star_price(force_log: bool = False, ton_rub: float = 0.0, ton_usd: float = 0.0):
    """пересчитать цену 1 ⭐, записать точку графика и, если цена сдвинулась на 10 коп. (или force_log — сменился режим наценки),
    сразу написать в инфо. Вызывается планировщиком раз в 5 мин и сразу при входе/выходе из режима низкого баланса —
    раньше смена режима сама писала цену, и лог «автоматическое обновление цены» приходил только при следующем сдвиге цены"""
    global _last_logged_price
    if ton_rub <= 0:
        ton_rub, ton_usd = await get_rates()
    if ton_rub <= 0:
        return
    current_star_cost_ton = get_star_cost_ton_db()
    markup = get_markup_percent()
    cost_rub = current_star_cost_ton * (await price_rate_rub() or ton_rub)
    new_price = round(cost_rub * (1 + (markup / 100.0)), 2)
    res = db_query("SELECT value FROM settings WHERE key = 'star_price'", fetchone=True)
    old_price = round(float(res[0]), 2) if res and res[0] else 0.0
    if _last_logged_price == 0.0:
        _last_logged_price = old_price
    if new_price != old_price or not db_query("SELECT 1 FROM our_price_points LIMIT 1", fetchone=True):
        set_star_price(new_price)
        db_query("INSERT OR REPLACE INTO our_price_points (ts, price, markup) VALUES (?, ?, ?)", (int(time.time()), new_price, markup), commit=True)
    if (force_log and new_price != _last_logged_price) or abs(new_price - _last_logged_price) >= 0.10:
        log_msg = (
            f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> <b>автоматическое обновление цены</b>\n\n"
            f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> новый курс: <b>{new_price:.2f} руб.</b> за 1 <tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji>\n"
            f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> курс TON: {ton_rub:.2f} руб. (${ton_usd:.2f})\n"
            f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> цена 1 ⭐ на fragment: <b>{fragment_price_text(float(_setting('star_base_ton', current_star_cost_ton)), current_star_cost_ton, float(_setting('star_commission_pct', 0)))}</b>\n"
            f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> себестоимость 1 <tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji>: {cost_rub:.4f} руб.\n"
            f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> текущая наценка: {markup}%"
        )
        _last_logged_price = new_price
        await log_to_group(log_msg, TOPIC_MAIN)

async def price_update_scheduler():
    while True:
        try:
            ton_rub, ton_usd = await get_rates()
            await refresh_fragment_price()
            await check_wallet_and_adjust_markup()
            await check_bot_star_balance()
            await check_wallet_runway_alert()
            await surge_expiry_notice()
            record_competitor_points()
            await refresh_star_price(ton_rub=ton_rub, ton_usd=ton_usd)
        except Exception as e:
            logging.error(f"Ошибка в планировщике цен: {e}")
        await asyncio.sleep(300)

# --- обработчики меню ---

def last_purchase_stars(user_id: int):
    row = db_query("SELECT stars FROM transactions WHERE user_id = ? AND stars > 0 ORDER BY id DESC LIMIT 1", (user_id,), fetchone=True)
    return int(row[0]) if row and row[0] else None

def last_other_recipient(user_id: int, own_username: str | None):
    """последний @username, которому юзер покупал звезды (не себе)"""
    rows = db_query("SELECT recipient FROM transactions WHERE user_id = ? AND recipient IS NOT NULL ORDER BY id DESC LIMIT 20", (user_id,), fetchall=True)
    own = f"@{own_username}".lower() if own_username else None
    for (r,) in rows:
        if r and r.lower() != own:
            return r
    return None

WEBAPP_URL = os.getenv("WEBAPP_URL", "https://grace.richvpn.fun").rstrip("/")

def app_btn(text: str, page: str, fallback_cb: str, icon: str) -> InlineKeyboardButton:
    """кнопка, открывающая мини-апп сразу на нужной странице (WEBAPP_URL пустой — обычный callback)"""
    if WEBAPP_URL:
        return InlineKeyboardButton(text=text, web_app=WebAppInfo(url=f"{WEBAPP_URL}/?page={page}"), icon_custom_emoji_id=icon)
    return InlineKeyboardButton(text=text, callback_data=fallback_cb, icon_custom_emoji_id=icon)

def main_menu_kb(is_admin: bool = False, user_id: int | None = None):
    buttons = [
        [InlineKeyboardButton(text="купить звезды", callback_data="buy_menu", style="success", icon_custom_emoji_id="5323490746530050167")],
    ]
    last_n = last_purchase_stars(user_id) if user_id else None
    if last_n:
        buttons.append([InlineKeyboardButton(text=f"купить {last_n}⭐ еще раз", callback_data="repeat_buy", icon_custom_emoji_id="5323528744105716520")])
    buttons += [
        [app_btn("рулетка", "roulette", "roulette_menu", "5323561935612980423"),
         InlineKeyboardButton(text="premium", callback_data="premium_menu", icon_custom_emoji_id="5323623654293023163")],
        [app_btn("профиль", "profile", "profile_menu", "5323623654293023163"),
         app_btn("рефералы", "referrals", "ref_menu", "5323449209901326661")],
        [app_btn("grace plus", "plus", "start_menu", "5323408381942212983"),
         InlineKeyboardButton(text="RICH VPN", url="https://t.me/richvpn1_bot", icon_custom_emoji_id="5443000311780255693")],
    ]
    if is_admin:
        buttons.append([InlineKeyboardButton(text="админ-панель", callback_data="admin_panel", icon_custom_emoji_id="5323479888852727676")])
    buttons.append([InlineKeyboardButton(text="создать своего бота", callback_data="partner_info", icon_custom_emoji_id="5323449209901326661")])   # партнерка (владелец, 24.10.2026)
    return InlineKeyboardMarkup(inline_keyboard=buttons)

PZ_TITLES = {"slide": "пятнашки 4×4", "rotate": "поворот плиток 4×4", "lights": "погасите звёзды 5×5"}

def puzzle_test_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=f"{PZ_TITLES[k]} · −{pz_pct(k):g}%", callback_data=f"pzt_{k}", icon_custom_emoji_id="5323479888852727676")] for k in PZ_KINDS])

def puzzle_test_start(uid: int, kind: str) -> int:
    """тестовая головоломка для владельца: видна только ему, без рассылки и без скидки; прошлые его тесты закрываются"""
    now = int(time.time())
    db_query("UPDATE puzzle_events SET ends_at = ? WHERE test_uid = ? AND ends_at > ?", (now, uid, now), commit=True)
    img = "puzzle2.jpg" if kind == "rotate" else random.choice(PZ_IMAGES)
    return db_insert("INSERT INTO puzzle_events (starts_at, ends_at, pct, created_by, kind, img, test_uid) VALUES (?, ?, ?, ?, ?, ?, ?)",
                     (now, now + PUZZLE_MIN * 60, pz_pct(kind), uid, kind, img, uid))

@dp.message(Command("puzzle_test"))
async def cmd_puzzle_test(message: types.Message):
    if message.from_user.id not in ADMIN_IDS:
        return
    await message.answer("<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>тест головоломок</b>\n\nвыберите вид — откроется тестовая головоломка только для вас: без рассылки клиентам и без скидки.",
                         reply_markup=puzzle_test_kb())

@dp.callback_query(F.data.startswith("pzt_"))
async def cb_puzzle_test(callback: types.CallbackQuery):
    kind = callback.data[4:]
    if callback.from_user.id not in ADMIN_IDS or kind not in PZ_KINDS:
        return await callback.answer("нет доступа", show_alert=True)
    puzzle_test_start(callback.from_user.id, kind)
    await callback.answer()
    kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn(f"открыть: {PZ_TITLES[kind]}", "puzzle", "start_menu", "5323479888852727676")]])
    await callback.message.answer(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> тестовая головоломка «{PZ_TITLES[kind]}» на {PUZZLE_MIN} мин. — откройте кнопкой ниже.", reply_markup=kb)

@dp.message(Command("wordle_test"))
async def cmd_wordle_test(message: types.Message):
    """владельцы: тестовая игра «5 букв» только для себя — не тратит игры, приз не начисляется, в лог не пишется. /wordle_test слово — загадать своё"""
    if message.from_user.id not in ADMIN_IDS:
        return
    parts = (message.text or "").split(maxsplit=1)
    word = wl_norm(parts[1]) if len(parts) > 1 else None
    if word and not WL_RE.match(word):
        return await message.answer("<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> слово должно быть из 5 русских букв, например <code>/wordle_test книга</code>")
    st, e = wordle_start(message.from_user.id, test=True, word=word)
    if e:
        return await message.answer(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> {html.escape(e)}")
    secret = db_query("SELECT word FROM wordle_games WHERE user_id = ? AND test = 1 ORDER BY id DESC LIMIT 1", (message.from_user.id,), fetchone=True)[0]
    kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn("открыть «5 букв»", "wordle", "start_menu", "5323479888852727676")]])
    await message.answer(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>тестовая игра «5 букв»</b>\n\n"
                         f"слово: <tg-spoiler>{html.escape(secret)}</tg-spoiler>\n"
                         f"попыток {int(WORDLE_ATTEMPTS)}, игры клиента не тратятся, приз не начисляется, в лог не пишется. "
                         f"своё слово — <code>/wordle_test книга</code>", reply_markup=kb)

@dp.message(Command("puzzle"))
async def cmd_puzzle(message: types.Message):
    """владелец: запустить срочную головоломку прямо сейчас"""
    if message.from_user.id not in ADMIN_IDS:
        return
    eid = await start_puzzle(by=message.from_user.id)
    pp = puzzle_plan_today()
    when = datetime.datetime.fromtimestamp(pp["at"], MSK).strftime("%H:%M") if pp.get("at") else "сегодня не будет"
    await message.answer(("<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> головоломка запущена на " + f"{PUZZLE_MIN} мин., скидка " + f"{(db_query('SELECT pct FROM puzzle_events WHERE id = ?', (eid,), fetchone=True) or [PUZZLE_PCT])[0]:g}%." if eid
                          else "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> головоломка уже идет или продажи на паузе.") + f"\n\nслучайная по плану: {when}")

@dp.message(Command("golden"))
async def cmd_golden(message: types.Message):
    """владелец: запустить золотой час прямо сейчас (для проверки и вручную)"""
    if message.from_user.id not in ADMIN_IDS:
        return
    sid = await start_golden_hour(by=message.from_user.id)
    plan = golden_plan_today()
    when = datetime.datetime.fromtimestamp(plan["at"], MSK).strftime("%H:%M") if plan.get("at") else "сегодня не будет"
    await message.answer(("<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> золотой час запущен: скидка " + f"{GOLDEN_PCT:g}% на {GOLDEN_MIN} мин." if sid
                          else "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> золотой час уже идет или продажи на паузе.")
                         + f"\n\nслучайный по плану: {when}" + ("" if _setting("golden_on", "1") != "0" else " (случайные выключены)"))

# --- партнерские боты: подключение из основного бота (/partner, кнопка в профиле) и решения по выплатам ---
class PartnerReg(StatesGroup):
    token = State()

def _partner_info_text(uid: int) -> str:
    mine = db_query("SELECT id, username, markup FROM partner_bots WHERE owner_id = ? AND status = 'active'", (uid,), fetchall=True) or []
    lines = "".join(f"\n• @{html.escape(u or '')} — наценка {m:g}%" for _, u, m in mine)
    return ("<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>свой бот звёзд под вашим названием</b>\n\n"
            "подключите своего бота — и он будет продавать звёзды как grace: мини-апп, рулетка, рефералы, выдача за секунды. "
            "оплату и выдачу берём на себя.\n\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> вы сами ставите наценку сверху нашей цены (0–{partners.PB_MAX_MARKUP}%) — это ваш заработок с каждой покупки. "
            f"вывод по СБП от {partners.PB_MIN_PAYOUT} ₽.\n\n"
            "<b>как подключить:</b>\n1. в @BotFather — /newbot, придумайте имя и @username\n2. скопируйте токен и пришлите сюда\n"
            "3. откройте своего бота и нажмите «панель партнера» — там наценка, канал для подписки, название и вывод денег"
            + (f"\n\n<b>ваши боты:</b>{lines}" if lines else ""))

def _partner_kb(uid: int) -> InlineKeyboardMarkup:
    """кнопки: открыть свои боты (там «панель партнера»), создать бота в @BotFather, в меню"""
    rows = [[InlineKeyboardButton(text=f"открыть @{u}", url=f"https://t.me/{u}")] for (u,) in
            db_query("SELECT username FROM partner_bots WHERE owner_id = ? AND status = 'active'", (uid,), fetchall=True) or []]
    rows.append([InlineKeyboardButton(text="создать бота в @BotFather", url="https://t.me/BotFather", icon_custom_emoji_id="5323700903574808437")])
    rows.append([InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

@dp.message(Command("partner"))
async def cmd_partner(message: types.Message, state: FSMContext):
    await state.set_state(PartnerReg.token)
    await render_screen(message, _partner_info_text(message.from_user.id) + "\n\n<i>пришлите токен бота следующим сообщением</i>", _partner_kb(message.from_user.id))

@dp.callback_query(F.data == "partner_info")
async def cb_partner_info(callback: types.CallbackQuery, state: FSMContext):
    await state.set_state(PartnerReg.token)
    await render_screen(callback, _partner_info_text(callback.from_user.id) + "\n\n<i>пришлите токен бота следующим сообщением</i>", _partner_kb(callback.from_user.id))

@dp.message(PartnerReg.token)
async def partner_token(message: types.Message, state: FSMContext):
    try: await message.delete()   # токен — секрет: не оставляем его в чате
    except Exception: pass
    okp, res = await partners.register(message.from_user.id, message.text or "")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    if not okp:
        return await message.answer(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> {res}\n\nпришлите токен ещё раз или нажмите «в меню»", reply_markup=kb)
    await state.clear()
    kb2 = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=f"открыть @{res}", url=f"https://t.me/{res}", style="success")],
                                                [InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    await message.answer(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> готово! ваш бот @{html.escape(res)} уже работает.\n\n"
                         f"наценка по умолчанию {partners.PB_DEFAULT_MARKUP}%. откройте своего бота и нажмите «панель партнера» — там наценка, канал для подписки, название и вывод денег.\n"
                         f"рекламируйте своего бота — с каждой покупки в нём вам начисляется наценка.", reply_markup=kb2)

@dp.callback_query(F.data.regexp(r"^pbp_(ok|no)_\d+$"))
async def cb_partner_payout(callback: types.CallbackQuery):
    await partners.payout_decide(callback)

@dp.message(Command("lite"))
async def cmd_lite(message: types.Message):
    try: await message.delete()
    except Exception: pass
    set_lite(message.from_user.id, True)
    await show_home(message)

@dp.message(Command("rich"))
async def cmd_rich(message: types.Message):
    try: await message.delete()
    except Exception: pass
    set_lite(message.from_user.id, False)
    _start_hist.pop(message.from_user.id, None)
    await show_home(message)

@dp.callback_query(F.data == "home_rich")
async def cb_home_rich(callback: types.CallbackQuery):
    set_lite(callback.from_user.id, False)
    _start_hist.pop(callback.from_user.id, None)
    await callback.answer()
    await show_home(callback)

@dp.message(Command("start"))
async def cmd_start(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    # /start, присланные пока бот был выключен: каждому юзеру отвечаем один раз
    late = message.date.timestamp() < STARTUP_TS
    if late:
        if message.from_user.id in caught_up_start and not (message.text or "").split()[1:]:
            return
        caught_up_start.add(message.from_user.id)
    await state.clear()
    args = message.text.split()
    if not late:   # /start, присланный пока бот лежал, и повтор после старта — это «бот молчит», а не падение клиента: в упрощенный режим не переводим
        await maybe_auto_lite(message.from_user.id)
    if len(args) > 1 and args[1].startswith("sl_"):   # вход клиента на сайт grace.eande.dev
        return await webapp_api.approve_site_login(message, args[1][3:])
    if len(args) > 1 and args[1] == "partner":   # «создать своего бота» из мини-аппа/сайта
        return await cmd_partner(message, state)
    if len(args) > 1 and args[1].startswith("wl_"):   # вход в веб-админку через бота
        return await webapp_api.approve_web_login(message, args[1][3:])
    referrer_id = None
    promo_msg = ""
    
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            ref_id = int(args[1].split("_")[1])
            if ref_id != message.from_user.id: referrer_id = ref_id
        except ValueError: pass
    slug_ref = None
    if len(args) > 1 and not args[1].startswith(("ref_", "promo_", "src_", "buy_")):   # своя реф. ссылка grace plus: ?start=имя
        slug_ref = ref_slug_owner(args[1])
        if slug_ref and slug_ref != message.from_user.id:
            referrer_id = slug_ref
                
    username = f"@{message.from_user.username}" if message.from_user.username else html.escape(message.from_user.first_name)
    is_new, ref_id_db = register_user(message.from_user.id, username, referrer_id)
    src = "реферал" if slug_ref else start_source(args)
    track(message.from_user.id, "start", src)
    if is_new:
        db_query("UPDATE users SET source = ? WHERE user_id = ?", (src, message.from_user.id), commit=True)
    
    if is_new and ref_id_db:
        try: await bot.send_message(ref_id_db, f"<tg-emoji emoji-id='5323794959063625636'>❤️</tg-emoji> по вашей ссылке зарегистрировался новый пользователь: {username}")
        except: pass
            
    if len(args) > 1 and args[1].startswith("promo_"):
        okp, text = await apply_promo_code(message.from_user.id, message.from_user.username, args[1].replace("promo_", "", 1), is_new=bool(is_new))
        promo_msg = (f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> " if okp else f"<tg-emoji emoji-id='5323469821449382474'>👍</tg-emoji> ") + text + "\n\n"
    
    if len(args) > 1 and args[1].startswith("buy_"):
        n = parse_int(args[1][4:].partition("_")[0], MIN_STARS, MAX_STARS)
        if n and not await deny_if_paused(message):
            track(message.from_user.id, "buy_open", "inline" if "_" not in args[1][4:] else args[1][4:].partition("_")[2]); track(message.from_user.id, "amount", str(n))
            await state.update_data(amount=n)
            return await ask_recipient(message, state)
    await show_home(message, promo_msg)

@dp.callback_query(F.data.startswith(("site_ok:", "site_no:")))
async def cb_site_login(callback: types.CallbackQuery):
    act, nonce = callback.data.split(":", 1)
    await webapp_api.confirm_site_login(callback, nonce, act == "site_ok")

@dp.callback_query(F.data.startswith(("admin_wl_ok:", "admin_wl_no:")))
async def cb_web_login(callback: types.CallbackQuery):
    act, nonce = callback.data.split(":", 1)
    await webapp_api.confirm_web_login(callback, nonce, act == "admin_wl_ok")


@dp.callback_query(F.data == "start_menu")
async def back_to_start(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await show_home(callback)

# --- профиль и пополнение ---

@dp.callback_query(F.data == "profile_menu")
async def process_profile(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    if not user: return await callback.answer("ошибка. нажмите /start", show_alert=True)
        
    discount = user[8] if len(user) > 8 and user[8] else 0
    discount_txt = f"\n<tg-emoji emoji-id='5323539670502518495'>✉️</tg-emoji> <b>активная скидка:</b> {discount}%{discount_until_text(callback.from_user.id)}\n" if discount > 0 else ""
    fl_ = flash_best(callback.from_user.id)
    if fl_:
        discount_txt += f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>акция «{html.escape(fl_[1])}»:</b> скидка {fl_[0]:g}%, ещё {left_text(fl_[2])}\n"
    
    fast_buy = user[11] if len(user) > 11 and user[11] else 0
    fb_mark = "✅" if fast_buy else "❌"
    
    text = (
        f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>профиль пользователя:</b> {html.escape(str(user[1] or 'неизвестно'))}\n\n"
        f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> <b>баланс:</b> {user[2]:.2f} руб.\n"
        f"<tg-emoji emoji-id='5323539670502518495'>✉️</tg-emoji> <b>сделано заказов:</b> {user[3]}\n"
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> <b>куплено звезд:</b> {user[4]}\n"
        f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>приведено друзей:</b> {user[6]}\n{discount_txt}\n"
        f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> <b>серия покупок:</b> {current_streak(callback.from_user.id)} дн. подряд\n"
        f"{STREAK_SPIN_DAYS} дня подряд — бонусный спин рулетки, {STREAK_DISCOUNT_DAYS} дней подряд — скидка {STREAK_DISCOUNT_PCT}%\n\n"
        f"<tg-emoji emoji-id='5323573209902130357'>❤️</tg-emoji> <b>быстрая покупка:</b> функция активирует возможность просто отправлять боту число от 50 в чат — бот сразу пришлет счет СБП на оплату, и после оплаты звезды отправятся автоматически (нажимать «проверить» не нужно).\n\n"
        f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>радар подарков:</b> когда telegram выпускает новый подарок, бот сам напишет об этом — пока его не раскупили."
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"{fb_mark} быстрая покупка", callback_data="toggle_fast_buy")],
        [InlineKeyboardButton(text="пополнить баланс", callback_data="topup_start", icon_custom_emoji_id="5323467815699655644")],
        [InlineKeyboardButton(text="мои заказы", callback_data="my_orders_0", icon_custom_emoji_id="5323662583876594792"),
         InlineKeyboardButton(text="оповещение о цене", callback_data="price_alert", icon_custom_emoji_id="5321210703011422112")],
        [app_btn("поддержка", "support", "start_menu", "5323655978216893657")],
        [InlineKeyboardButton(text="свой бот звёзд — партнёрка", callback_data="partner_info", icon_custom_emoji_id="5323449209901326661")],
        [InlineKeyboardButton(text="оферта", url=OFFER_URL, icon_custom_emoji_id="5323362898238551250"),
         InlineKeyboardButton(text="политика", url=POLICY_URL, icon_custom_emoji_id="5323362898238551250")],
        [InlineKeyboardButton(text="назад", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
    ])
    await render_screen(callback, text, kb)

@dp.callback_query(F.data == "toggle_fast_buy")
async def process_toggle_fast_buy(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    if not user: return await callback.answer("нажмите /start", show_alert=True)
    current_fb = user[11] if len(user) > 11 and user[11] else 0
    new_fb = 0 if current_fb else 1
    db_query("UPDATE users SET fast_buy = ? WHERE user_id = ?", (new_fb, callback.from_user.id), commit=True)
    status_str = "включена <tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> " if new_fb else "выключена <tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> "
    await callback.answer(f"быстрая покупка {status_str}")
    await process_profile(callback)

@dp.callback_query(F.data == "bc_toggle_fast_buy")
async def process_bc_toggle_fast_buy(callback: types.CallbackQuery):
    user = get_user(callback.from_user.id)
    if not user:
        username = f"@{callback.from_user.username}" if callback.from_user.username else html.escape(callback.from_user.first_name)
        register_user(callback.from_user.id, username)
        user = get_user(callback.from_user.id)
        
    current_fb = user[11] if len(user) > 11 and user[11] else 0
    new_fb = 0 if current_fb else 1
    db_query("UPDATE users SET fast_buy = ? WHERE user_id = ?", (new_fb, callback.from_user.id), commit=True)
    status_str = "включена <tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> \nтеперь просто отправьте боту число звезд (от 50)!" if new_fb else "выключена <tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> "
    await callback.answer(f"быстрая покупка {status_str}", show_alert=True)

@dp.callback_query(F.data == "topup_start")
async def topup_start(callback: types.CallbackQuery, state: FSMContext):
    text = "введите сумму пополнения в рублях (минимум 50):"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, text, kb)
    await state.set_state(TopUp.amount)

@dp.message(TopUp.amount)
async def topup_amount(message: types.Message, state: FSMContext):
    await message.delete() 
    amount = parse_int(message.text, MIN_TOPUP, MAX_TOPUP)
    if amount is None:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, f"сумма должна быть числом от {MIN_TOPUP} до {MAX_TOPUP}.", kb)

    await state.update_data(topup_amount=amount)
    
    if not await check_subscription(message.from_user.id):
        create_sub_check(message.from_user.id, 0, amount, "", "topup")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="подписаться на канал", url=CHANNEL_URL, icon_custom_emoji_id="5323575945796298626")],
            [InlineKeyboardButton(text="проверить подписку", callback_data="check_sub_topup", icon_custom_emoji_id="5323615283401763691")],
            [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
        ])
        text = (
            "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>для пополнения баланса необходимо подписаться на наш новостной канал!</b>\n\n"
            "подпишитесь по кнопке ниже — бот сам заметит подписку и продолжит. если не продолжил, нажмите «проверить подписку»."
        )
        return register_sub_gate(message, await render_screen(message, text, kb), "topup")
        
    await execute_topup_creation(message, state, message.from_user.id, amount)

@dp.callback_query(F.data == "check_sub_topup")
async def check_sub_topup_handler(callback: types.CallbackQuery, state: FSMContext):
    if not await check_subscription(callback.from_user.id):
        return await callback.answer("вы еще не подписались на канал!", show_alert=True)
        
    pass_sub_check(callback.from_user.id)
    
    data = await state.get_data()
    amount = data.get('topup_amount')
    if not amount:
        return await callback.answer("время сессии истекло. начните заново.", show_alert=True)
        
    await execute_topup_creation(callback, state, callback.from_user.id, amount)

async def execute_topup_creation(event, state: FSMContext, user_id: int, amount: int):
    payment = await create_yookassa_payment(amount, "", "bank_card", user_id=user_id)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="оплатить картой РФ", url=payment.confirmation.confirmation_url, icon_custom_emoji_id="5323467815699655644")],
        [InlineKeyboardButton(text="проверить оплату", callback_data="check_payment", icon_custom_emoji_id="5323479888852727676")],
        [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
    ])
    text = f"счет на пополнение баланса: <b>{amount} руб.</b>\n\n<i>баланс пополнится автоматически сразу после оплаты!</i>"
    sent_msg = await render_screen(event, text, kb)
    
    chat_id = sent_msg.chat.id if sent_msg else user_id
    msg_id = sent_msg.message_id if sent_msg else 0
    
    db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, 0, ?, ?)",
             (payment.id, user_id, amount, 0, "", "topup", int(time.time()), chat_id, msg_id), commit=True)
    await state.clear()

@dp.callback_query(F.data == "ref_menu")
async def process_referral(callback: types.CallbackQuery):
    link = ref_link(callback.from_user.id)
    
    refs = db_query("SELECT username, stars_bought, orders_count, total_spent, user_id FROM users WHERE referrer_id = ? ORDER BY created_at DESC LIMIT 30", (callback.from_user.id,), fetchall=True)
    refs_text = ""
    if refs:
        refs_text = "\n\n<tg-emoji emoji-id='5323493177481539076'>❤️</tg-emoji> <b>ваши рефералы (последние 30):</b>\n"
        for r in refs:
            uname = html.escape(str(r[0])) if r[0] else f"ID:{r[4]}"
            stars = r[1]
            pct = ref_pcts(callback.from_user.id)[0 if r[2] == 0 else 1]
            refs_text += f"{uname} — {stars} ⭐ (ставка: {pct:g}%)\n"
    else:
        refs_text = "\n\n<i>у вас пока нет приглашенных друзей.</i>"
        
    text = (
        "<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>реферальная программа</b>\n\n"
        f"приглашайте друзей по вашей уникальной ссылке и получайте <b>{ref_pcts(callback.from_user.id)[0]:g}%</b> от суммы их первой покупки "
        f"и <b>{ref_pcts(callback.from_user.id)[1]:g}%</b> со всех последующих прямо на ваш баланс!" + ("\n<i>персональные условия установлены администратором</i>" if ref_custom_pcts(callback.from_user.id) is not None else "\n<i>повышенная ставка — благодаря grace plus</i>" if is_plus(callback.from_user.id) else "") + "\n\n"
        f"<tg-emoji emoji-id='5323700903574808437'>🎹</tg-emoji> <b>ваша ссылка:</b>\n<code>{link}</code>"
        + ("" if is_plus(callback.from_user.id) else "\n<i>своя ссылка с вашим именем — в grace plus</i>") + "\n"
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> бонус можно вывести звездами по себестоимости — в мини-аппе, раздел «рефералы»"
        f"{refs_text}"
    )
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, text, kb)

# --- рулетка ---

# --- рулетка: «барабан» из ячеек в rich-сообщении ---

ROULETTE_LABELS = ["3%", "5%", "7%", "10%", "15%", "50⭐", "спин", "vpn", "vpn\u00a0lte", "пусто"]
ROULETTE_FRAMES = 8
ROULETTE_DELAYS = [0.35, 0.4, 0.45, 0.55, 0.65, 0.8, 1.0, 1.1]   # пауза перед каждым кадром — барабан замедляется

def roulette_label(prize_type: str, prize_val: int) -> str:
    if prize_type == 'discount': return f"{prize_val}%"
    if prize_type == 'stars': return f"{prize_val}⭐"  # без пробела, чтобы ячейка не переносилась на 2 строки
    if prize_type == 'spin': return "спин"
    if prize_type == 'vpn_std': return "vpn"
    if prize_type == 'vpn_bypass': return "vpn\u00a0lte"
    if prize_type not in ('nothing', None): return prize_name(prize_type, prize_val)
    return "пусто"

# шансы в процентах: скидки 3/5/7 — основные, 10 и 15 — редкие, 50⭐ только тем, кто уже покупал
ROULETTE_ODDS_DEFAULT = [('discount', 3, 23), ('discount', 5, 22), ('discount_fast', 7, 5), ('discount_min', 7, 5), ('discount', 10, 1), ('discount', 15, 1),
                         ('vpn_std', 1, 5), ('vpn_bypass', 1, 1),
                         ('friend', 5, 5), ('trust', 5, 3)]   # 50 ⭐ и подарки telegram убраны (владелец, 24.10.2026); «+10 ⭐ к покупке» убран 10.11.2026
# новые призы (13.10.2026): discount_fast — скидка на DISC_FAST_HOURS часов; discount_min — скидка на заказ от DISC_MIN_STARS ⭐;
# bonus_stars — «+N ⭐ к следующей покупке»; friend — промокод на скидку другу (первая покупка); gift_* — подарок telegram без подписи (только покупавшим)
GIFT_HEART_ID = os.getenv("GIFT_HEART_ID", "5170145012310081615")
ROULETTE_GIFTS = {"gift_bear": (GIFT_BEAR_ID, "мишка"), "gift_heart": (GIFT_HEART_ID, "сердечко")}

def prize_name(t, v) -> str:
    """название приза рулетки для админки и логов"""
    if t == 'discount': return f"скидка {v:g}%"
    if t == 'discount_fast': return f"скидка {v:g}% на {DISC_FAST_HOURS} ч"
    if t == 'discount_min': return f"скидка {v:g}% на заказ от {DISC_MIN_STARS} ⭐"
    if t == 'bonus_stars': return f"+{v:g} ⭐ к следующей покупке"
    if t == 'friend': return f"скидка {v:g}% для друга"
    if t in ROULETTE_GIFTS: return f"подарок «{ROULETTE_GIFTS[t][1]}»"
    if t in VPN_TIERS: return f"подписка richvpn ({VPN_TIERS[t][1]})"
    if t == 'trust': return f"скидка {v:g}% в trust market"
    if t == 'stars': return f"{v:g} ⭐"
    if t == 'spin': return "бонусный спин"
    return "ничего"

def roulette_migrate_v2():
    """один раз: в сохраненные шансы (settings) добавляем новые призы, обычную скидку 7% превращаем в «7% на 2 часа»"""
    if _setting("roulette_prizes_v2"):
        return
    odds = [(("discount_fast" if (t == "discount" and float(v) == 7) else t), v, c) for t, v, c in ROULETTE_ODDS]
    have = {t for t, _, _ in odds}
    for t, v, c in ROULETTE_ODDS_DEFAULT:
        if t not in have and t in ("discount_min", "bonus_stars", "friend", "gift_bear", "gift_heart") and sum(x[2] for x in odds) + c <= 100:
            odds.append((t, v, c))
    ROULETTE_ODDS[:] = odds
    _save_odds()
    _set_setting("roulette_prizes_v2", "1")

# подписки richvpn: купоны лежат в таблице vpn_coupons (по тарифам), выдаются по одному
VPN_URL = "https://t.me/richvpn1_bot"
VPN_TIERS = {"vpn_std": ("std", "стандартный тариф"), "vpn_bypass": ("bypass", "обход глушилок")}

def vpn_stock(tier: str) -> int:
    return db_query("SELECT COUNT(*) FROM vpn_coupons WHERE tier = ? AND user_id IS NULL", (tier,), fetchone=True)[0]

def take_vpn_coupon(tier: str, user_id: int):
    """забирает один свободный купон тарифа, возвращает (код, ссылка) или None"""
    row = db_query("SELECT code FROM vpn_coupons WHERE tier = ? AND user_id IS NULL ORDER BY RANDOM() LIMIT 1", (tier,), fetchone=True)
    if not row:
        return None
    db_query("UPDATE vpn_coupons SET user_id = ?, used_at = ? WHERE code = ? AND user_id IS NULL", (user_id, int(time.time()), row[0]), commit=True)
    return row[0], f"{VPN_URL}?start=coupon_{row[0]}"

# trust market (наш магазин, t.me/trstmrktbot, trust.eande.dev): одноразовые промокоды −5% заведены в его базе (promo_codes, max_uses 1)
# и продублированы в trust_coupons; рулетка раздает по одному. новые: создать в trust и INSERT OR IGNORE INTO trust_coupons (code, created_at)
TRUST_BOT_URL = os.getenv("TRUST_BOT_URL", "https://t.me/trstmrktbot")
TRUST_SITE_URL = os.getenv("TRUST_SITE_URL", "https://trust.eande.dev")

def trust_stock() -> int:
    return db_query("SELECT COUNT(*) FROM trust_coupons WHERE user_id IS NULL", fetchone=True)[0]

def take_trust_coupon(user_id: int) -> str | None:
    row = db_query("SELECT code FROM trust_coupons WHERE user_id IS NULL ORDER BY RANDOM() LIMIT 1", fetchone=True)
    if not row:
        return None
    db_query("UPDATE trust_coupons SET user_id = ?, used_at = ? WHERE code = ? AND user_id IS NULL", (user_id, int(time.time()), row[0]), commit=True)
    return row[0]

def discount_src_backfill():
    """разово (22.10.2026): у старых скидок без источника (рулетка до 07.10, когда источник ещё не писался) проставить его —
    иначе в логе продажи «источник неизвестен». рулетка — если в её истории есть скидка того же размера, иначе «старая скидка»"""
    if _setting("discount_src_backfilled") == "1":
        return
    n = 0
    for uid, pct in db_query("SELECT user_id, discount FROM users WHERE discount > 0 AND COALESCE(discount_src, '') = ''", fetchall=True) or []:
        hit = db_query("SELECT 1 FROM roulette_history WHERE user_id = ? AND prize_type = 'discount' AND prize_val = ? LIMIT 1", (uid, int(pct)), fetchone=True)
        db_query("UPDATE users SET discount_src = ? WHERE user_id = ?", ("рулетка" if hit else "старая скидка", uid), commit=True)
        n += 1
    _set_setting("discount_src_backfilled", "1")
    logging.info(f"discount_src_backfill: {n}")

def roulette_add_trust():
    """один раз: приз «−5% в trust market» в сохраненные шансы (3% — из «пусто»)"""
    if _setting("roulette_prize_trust"):
        return
    if not any(t == "trust" for t, _, _ in ROULETTE_ODDS) and sum(c for _, _, c in ROULETTE_ODDS) + 3 <= 100:
        ROULETTE_ODDS.append(("trust", 5, 3))
        _save_odds()
    _set_setting("roulette_prize_trust", "1")

def roulette_drop_bonus_stars():
    """один раз (владелец, 10.11.2026): приз «+N ⭐ к следующей покупке» убран из рулетки — его доля уходит в «пусто»"""
    if _setting("roulette_no_bonus_stars"):
        return
    if any(t == "bonus_stars" for t, _, _ in ROULETTE_ODDS):
        ROULETTE_ODDS[:] = [x for x in ROULETTE_ODDS if x[0] != "bonus_stars"]
        _save_odds()
    _set_setting("roulette_no_bonus_stars", "1")

ROULETTE_ODDS = list(ROULETTE_ODDS_DEFAULT)

def roll_roulette_prize(has_purchase: bool):
    r = random.random() * 100
    acc = 0.0
    for ptype, val, chance in ROULETTE_ODDS:
        acc += chance
        if r < acc:
            if ptype == 'stars' and not has_purchase:
                # новичкам вместо 50⭐ — бонусный спин или скидка 7%
                return ('spin', 1) if random.random() < 0.5 else ('discount', 7)
            if ptype in VPN_TIERS and vpn_stock(VPN_TIERS[ptype][0]) <= 0:
                return 'spin', 1   # купоны закончились — вместо подписки бонусный спин
            if ptype == 'trust' and trust_stock() <= 0:
                return 'spin', 1
            if ptype in ROULETTE_GIFTS and not has_purchase:
                return 'spin', 1   # подарок стоит звезд с баланса бота: без покупок его не выдаем (иначе фермы аккаунтов)
            return ptype, val
    return 'nothing', 0

def photo_block_html() -> str:
    return f'<img src="tg://photo?id={HOME_PHOTO_ID}"/>' if _home_photo["file_id"] else ""

def plain_to_rich_html(text: str) -> str:
    """обычный html-текст экрана -> rich html (картинка сверху, абзацы, переносы строк)"""
    paras = [p for p in re.split(r"\n{2,}", text.strip().replace("\r", "")) if p.strip()]
    return photo_block_html() + "".join(f"<p>{p.strip().replace(chr(10), '<br>')}</p>" for p in paras)

def roulette_discount_lock(user_id: int) -> str | None:
    """пока действует скидка из рулетки/серии (с таймером), крутить нельзя — иначе можно перекручивать до большой скидки"""
    if is_plus(user_id):
        return None   # grace plus: действующая скидка не блокирует прокрутку
    user = get_user(user_id)
    cur = user[8] if user and len(user) > 8 and user[8] else 0
    if cur and discount_expires_at(user_id):
        mn = discount_min_of(personal_discount_info(user_id)[1])
        if mn:
            return f"у вас уже есть скидка {cur:g}% на заказ от {mn} ⭐{discount_until_text(user_id)}. используйте ее — после этого рулетка снова будет доступна."
        return f"у вас уже есть скидка {cur:g}%{discount_until_text(user_id)}. используйте ее при покупке — после этого рулетка снова будет доступна."
    return None

def roulette_app_kb() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [app_btn("открыть рулетку", "roulette", "start_menu", "5323561935612980423")],
        [InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])

async def roulette_moved(callback: types.CallbackQuery):
    """рулетка живет только в мини-аппе; старые кнопки из прошлых сообщений ведут туда"""
    await callback.answer()
    await render_screen(callback, "<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> <b>рулетка теперь в мини-аппе</b>\n\nоткройте ее по кнопке ниже — там скидки и подписка richvpn.", roulette_app_kb(), anim=False)

@dp.callback_query(F.data.in_({"roulette_menu", "roulette_spin", "check_sub_roulette"}))
async def process_roulette_moved(callback: types.CallbackQuery):
    await roulette_moved(callback)

ROULETTE_NOTIFY_HOURS = range(10, 22)   # пишем только днем по москве; ночью накопленные уйдут утром
ROULETTE_NOTIFY_LATE = 36 * 3600        # если рулетка доступна уже дольше — не напоминаем (защита от рассылки «всем» при запуске)

async def _roulette_ready_pass():
    now = int(time.time())
    if datetime.datetime.now(MSK).hour in ROULETTE_NOTIFY_HOURS:
        cand = db_query("SELECT user_id, last_roulette_spin, COALESCE(roulette_day, 0), COALESCE(roulette_day_n, 0) FROM users WHERE last_roulette_spin > ? "
                        "AND COALESCE(roulette_notified, 0) != last_roulette_spin LIMIT 600", (now - ROULETTE_NOTIFY_LATE - 86400,), fetchall=True)
        today = _msk_day(now)
        midnight = int(datetime.datetime.now(MSK).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
        rows = []
        for u, t, dday, dn in cand:
            # у всех (и у grace plus — спины восстанавливаются через 24 ч после траты) напоминаем, когда прошло 24 ч после последнего спина
            if t + 86400 <= now and t + 86400 >= now - ROULETTE_NOTIFY_LATE:
                rows.append((u, t))
        rows = rows[:30]
        kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn("крутить рулетку", "roulette", "roulette_menu", "5323561935612980423")]])
        for uid, spin_ts in rows:
            db_query("UPDATE users SET roulette_notified = ? WHERE user_id = ?", (spin_ts, uid), commit=True)
            if block_reason(uid) is not None or roulette_discount_lock(uid):
                continue   # заблокирован или еще действует скидка — крутить все равно нельзя
            if not notify_slot(uid):   # дневной лимит рекламных уведомлений
                continue
            try:
                await bot.send_message(uid, "<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> <b>рулетка снова доступна!</b>\n\n"
                                            "пора лудиться — крути и забирай скидку или подписку richvpn.", reply_markup=kb)
            except Exception as e:
                logging.info(f"roulette notify {uid}: {e}")
            await asyncio.sleep(0.05)

async def roulette_ready_scheduler():
    await asyncio.sleep(60)
    while True:
        try:
            await _roulette_ready_pass()
            await in_pbs(_roulette_ready_pass)   # и в каждом партнерском боте — его люди, его таблицы
        except Exception as e:
            logging.error(f"roulette_ready_scheduler: {e}")
        await asyncio.sleep(300)

DISCOUNT_WARN_HOURS = 6              # за сколько часов до сгорания напоминаем о скидке
DISCOUNT_WARN_MIN_LEFT = 3600        # меньше часа до конца — уже не напоминаем (не успеет)
DISCOUNT_WARN_HOURS_OK = range(10, 23)   # напоминаем только днём по мск

def _msk_when(ts: int) -> str:
    now = datetime.datetime.now(MSK); dt = datetime.datetime.fromtimestamp(ts, MSK)
    day = "сегодня" if dt.date() == now.date() else "завтра" if dt.date() == (now + datetime.timedelta(days=1)).date() else dt.strftime("%d.%m")
    return f"{day} в {dt.strftime('%H:%M')}"

async def _discount_expiry_pass():
    now = int(time.time())
    if datetime.datetime.now(MSK).hour in DISCOUNT_WARN_HOURS_OK:
        rows = db_query("SELECT user_id, discount, discount_expires, COALESCE(discount_src, '') FROM users WHERE discount > 0 AND discount_expires IS NOT NULL "
                        "AND discount_expires BETWEEN ? AND ? AND COALESCE(discount_notified, 0) != discount_expires LIMIT 30",
                        (now + DISCOUNT_WARN_MIN_LEFT, now + DISCOUNT_WARN_HOURS * 3600), fetchall=True)
        kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn("купить со скидкой", "buy", "buy_menu", "5323490746530050167")]])
        for uid, pct, exp, src in rows:
            db_query("UPDATE users SET discount_notified = ? WHERE user_id = ?", (exp, uid), commit=True)
            if f"{DISC_FAST_HOURS} ч" in src or block_reason(uid) is not None:
                continue
            mn = discount_min_of(src)
            if not notify_slot(uid):   # дневной лимит рекламных уведомлений
                continue
            try:
                await bot.send_message(uid, f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>скидка {pct:g}%{f' на заказ от {mn} ⭐' if mn else ''} скоро сгорит</b>\n\n"
                                            f"она сгорит через {left_text(exp)}. успейте купить звезды по сниженной цене.", reply_markup=kb)
            except Exception as e:
                logging.info(f"discount notify {uid}: {e}")
            await asyncio.sleep(0.05)

async def discount_expiry_scheduler():
    """напоминание «скидка сгорает»: у скидки из рулетки/серии срок 3 дня и многие её теряют. за DISCOUNT_WARN_HOURS часов до конца одно сообщение
    с кнопкой «купить» (users.discount_notified = срок, о котором уже напомнили). скидки на 2 часа не трогаем, заблокированным не шлём"""
    await asyncio.sleep(90)
    while True:
        try:
            await _discount_expiry_pass()
            await in_pbs(_discount_expiry_pass)   # и в каждом партнерском боте — его люди, его таблицы
        except Exception as e:
            logging.error(f"discount_expiry_scheduler: {e}")
        await asyncio.sleep(600)

# ---------------------------------------------------------------- grace plus: подписка 99 ₽ / 30 дней
# преимущества: рулетка 2 раза в сутки и скидка не блокирует прокрутку (webapp_api._roulette_state, roulette_discount_lock), цена без надбавок
# (markup_adjust_now / surge_adjust_now / volume_adj), кэшбэк на баланс (plus_cashback из update_user_stats), приоритет в поддержке (_ticket_label),
# значок в профиле, ранний доступ к акциям (flash_best / broadcast_flash), мгновенное оповещение о цене (price_alert_scheduler).
# платежи — ЮKassa с привязкой карты (save_payment_method), продления — списанием с сохраненной карты (payment_method_id) без участия клиента.
PLUS_PRICE = 99.0              # ₽ за период; у действующей подписки цена продления — та, что была при подключении (plus_subs.price)
PLUS_DAYS = 30
PLUS_CODES_N = 3                # grace plus: личных промокодов «скидка другу» в месяц
PLUS_CODES_PCT = 5.0            # скидка по такому коду (на первую покупку друга)
PLUS_THEMES = {"classic": "классика", "gold": "золото", "neon": "неон", "ice": "лёд"}   # темы мини-аппа для grace plus
PLUS_CASHBACK_PCT = 2.0        # % с каждой покупки звезд на баланс
PLUS_SPINS_PER_DAY = 2          # бесплатных спинов у grace plus, каждый восстанавливается через 24 ч после траты; у остальных — один раз в 24 часа после последнего

def _msk_day(ts) -> int:
    d = datetime.datetime.fromtimestamp(ts, MSK)
    return d.year * 10000 + d.month * 100 + d.day

def roulette_counter(last_spin, day, n, now=None) -> tuple[int, int]:
    """(сколько бесплатных спинов уже сделано сегодня по мск, сегодняшний день). у записей до введения счетчика его нет — считаем по времени последнего спина"""
    now = now or time.time()
    today = _msk_day(now)
    if day == today:
        return int(n or 0), today
    if not day and last_spin and _msk_day(last_spin) == today:
        return 1, today
    return 0, today

def roulette_slots(user_id: int, now=None) -> list:
    """grace plus (владелец, 24.10.2026): два бесплатных спина, каждый восстанавливается через 24 часа после того, как его потратили
    (раньше — два спина в календарные сутки по мск со сбросом в полночь). возвращает времена спинов за последние 24 ч"""
    now = now or time.time()
    r = db_query("SELECT roulette_slots, COALESCE(last_roulette_spin, 0), COALESCE(roulette_day, 0), COALESCE(roulette_day_n, 0) FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    if not r:
        return []
    if r[0] is None:   # до перехода на скользящие сутки — считаем спины «сегодня» сделанными в момент последнего спина
        n, _ = roulette_counter(r[1], r[2], r[3], now)
        slots = [r[1]] * min(n, PLUS_SPINS_PER_DAY) if r[1] else []
    else:
        try:
            slots = [float(x) for x in json.loads(r[0])]
        except Exception:
            slots = []
    return sorted(t for t in slots if t > now - 86400)

def roulette_plus_left(user_id: int) -> int:
    return max(0, PLUS_SPINS_PER_DAY - len(roulette_slots(user_id)))

def roulette_left_seconds(user_id, last_spin, day, n, now=None) -> int:
    """через сколько секунд будет доступен бесплатный спин (0 — можно крутить сейчас). grace plus: два спина, каждый восстанавливается
    через 24 часа после траты; остальные — 24 часа после последнего"""
    now = now or time.time()
    if is_plus(user_id):
        used = roulette_slots(user_id, now)
        if len(used) < PLUS_SPINS_PER_DAY:
            return 0
        return max(1, int(used[0] + 86400 - now))
    return max(0, int((last_spin or 0) + 86400 - now))

def roulette_row(user_id: int):
    r = db_query("SELECT COALESCE(last_roulette_spin, 0), COALESCE(roulette_day, 0), COALESCE(roulette_day_n, 0), COALESCE(bonus_spins, 0) FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    return r or (0, 0, 0, 0)

def roulette_free_spin_used(user_id: int):
    """записывает бесплатный спин: время последнего и счетчик за сегодня"""
    last, day, n, _ = roulette_row(user_id)
    used, today = roulette_counter(last, day, n)
    slots = (roulette_slots(user_id) + [int(time.time())])[-PLUS_SPINS_PER_DAY:]
    db_query("UPDATE users SET last_roulette_spin = ?, roulette_day = ?, roulette_day_n = ?, roulette_slots = ? WHERE user_id = ?",
             (int(time.time()), today, used + 1, json.dumps(slots), user_id), commit=True)
PLUS_FLASH_HEAD = 30 * 60      # на сколько раньше остальных plus видит акцию (но не больше четверти ее длительности)
PLUS_RENEW_BEFORE = 3600       # продлеваем за час до конца периода
PLUS_RETRY_EVERY = 86400       # неудачное списание повторяем раз в сутки
PLUS_RETRY_MAX = 3             # столько неудач подряд — автопродление выключается
PLUS_WARN_BEFORE = 3 * 86400   # без автопродления напоминаем за 3 дня
PLUS_REF_FIRST_PCT = 20.0      # реферальные проценты у приглашающего с grace plus (обычные — REF_FIRST_PCT / REF_NEXT_PCT), меняются в «настройках»
PLUS_REF_NEXT_PCT = 7.0

def ref_custom_pcts(user_id):
    row = db_query("SELECT ref_first_pct, ref_next_pct FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    return (float(row[0]), float(row[1])) if row and row[0] is not None and row[1] is not None else None


def set_ref_pcts(user_id, first=None, next_=None):
    """Обе ставки обязательны; два None возвращают автоматические условия."""
    if (first is None) != (next_ is None):
        raise ValueError("укажите оба процента")
    if first is not None:
        values = []
        for value in (first, next_):
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise ValueError("проценты должны быть числами от 0 до 50")
            try: number = float(str(value).replace(",", "."))
            except ValueError: raise ValueError("проценты должны быть числами от 0 до 50")
            if not math.isfinite(number) or not 0 <= number <= 50:
                raise ValueError("проценты должны быть числами от 0 до 50")
            values.append(number)
        first, next_ = values
    db_query("UPDATE users SET ref_first_pct = ?, ref_next_pct = ? WHERE user_id = ?", (first, next_, user_id), commit=True)


def ref_pcts(referrer_id) -> tuple[float, float]:
    """Личные ставки админа имеют абсолютный приоритет, включая нулевые."""
    custom = ref_custom_pcts(referrer_id)
    if custom is not None:
        return custom
    if is_plus(referrer_id):
        return max(REF_FIRST_PCT, PLUS_REF_FIRST_PCT), max(REF_NEXT_PCT, PLUS_REF_NEXT_PCT)
    return REF_FIRST_PCT, REF_NEXT_PCT

_plus_cache: dict = {}
_plus_locks: set = set()

def plus_until(user_id) -> int:
    """до какого момента действует grace plus (0 — нет подписки); кэш 15 с, сбрасывается при любом изменении подписки"""
    if not user_id:
        return 0
    c = _plus_cache.get(user_id)
    now = time.time()
    if c and now - c[1] < 15:
        return c[0]
    r = db_query("SELECT until FROM plus_subs WHERE user_id = ?", (user_id,), fetchone=True)
    u = int(r[0]) if r and r[0] else 0
    _plus_cache[user_id] = (u, now)
    return u

def is_plus(user_id) -> bool:
    if CUR_PB.get():   # grace plus — только в grace
        return False
    return plus_until(user_id) > time.time()

def plus_info(user_id: int) -> dict:
    r = db_query("SELECT until, pm_id, card, auto, price, started_at, fails, cancelled_at, renewals FROM plus_subs WHERE user_id = ?", (user_id,), fetchone=True)
    if not r:
        return {"active": False, "until": 0, "auto": False, "card": None, "has_pm": False, "price": PLUS_PRICE, "started_at": 0, "fails": 0, "renewals": 0, "ever": False}
    until, pm_id, card, auto, price, started, fails, cancelled, renewals = r
    return {"active": (until or 0) > time.time(), "until": int(until or 0), "auto": bool(auto and pm_id), "card": card, "has_pm": bool(pm_id), "price": float(price or PLUS_PRICE),
            "started_at": started or 0, "fails": fails or 0, "renewals": renewals or 0, "ever": True}

def plus_cashback(user_id: int, amount_rub: float):
    """кэшбэк % с покупки звезд на баланс; вызывается из update_user_stats (все выдачи звезд). в прибыли считается расходом (FREE_BALANCE_REASONS)"""
    try:
        if PLUS_CASHBACK_PCT > 0 and amount_rub > 0 and is_plus(user_id) and not at_cost(user_id):   # владелец берет по себестоимости — кэшбэк был бы в минус
            cb = round(amount_rub * PLUS_CASHBACK_PCT / 100.0, 2)
            if cb >= 0.01:
                balance_change(user_id, cb, "cashback", f"grace plus {PLUS_CASHBACK_PCT:g}% с {amount_rub:.2f} ₽")
    except Exception as e:
        logging.error(f"plus_cashback {user_id}: {e}")

def plus_cashback_total(user_id: int) -> float:
    return float(db_query("SELECT COALESCE(SUM(delta), 0) FROM balance_log WHERE user_id = ? AND reason = 'cashback'", (user_id,), fetchone=True)[0] or 0)

def plus_income(since: int = 0, until: int | None = None) -> tuple[int, float]:
    """(число оплат, сумма) за grace plus за период — выручка без себестоимости; комиссия юkassa, как везде, не вычитается"""
    until = until if until is not None else 1 << 40
    n, s = db_query(f"SELECT COUNT(*), COALESCE(SUM(amount), 0) FROM plus_payments WHERE status = 'paid' AND COALESCE(paid_at, created_at) >= ? AND COALESCE(paid_at, created_at) < ? AND {OWN_OUT}", (since, until), fetchone=True)
    return int(n or 0), float(s or 0)

def plus_activate(user_id: int, days: int, pm_id: str | None = None, card: str | None = None, price: float | None = None, kind: str = "first") -> int:
    """продлевает подписку на days дней от конца текущего периода (или от сейчас); pm_id — сохраненная карта (включает автопродление). возвращает новый срок"""
    now = int(time.time())
    _plus_cache.pop(user_id, None)
    row = db_query("SELECT until, pm_id FROM plus_subs WHERE user_id = ?", (user_id,), fetchone=True)
    cur = int(row[0] or 0) if row else 0
    until = max(cur, now) + int(days) * 86400
    if row is None:
        db_query("INSERT INTO plus_subs (user_id, until, pm_id, card, auto, price, started_at, renewals) VALUES (?, ?, ?, ?, ?, ?, ?, 0)",
                 (user_id, until, pm_id, card, 1 if pm_id else 0, price or PLUS_PRICE, now), commit=True)
    else:
        sets, args = ["until = ?", "fails = 0", "next_try = 0"], [until]
        if pm_id:
            sets += ["pm_id = ?", "card = ?", "auto = 1"]; args += [pm_id, card]
        if price:
            sets.append("price = ?"); args.append(price)
        if kind == "renew":
            sets.append("renewals = renewals + 1")
        if cur <= now:
            sets.append("started_at = ?"); args.append(now)
        db_query(f"UPDATE plus_subs SET {', '.join(sets)} WHERE user_id = ?", (*args, user_id), commit=True)
    _plus_cache.pop(user_id, None)
    return until

def plus_revoke(user_id: int):
    db_query("UPDATE plus_subs SET until = 0, auto = 0, cancelled_at = ? WHERE user_id = ?", (int(time.time()), user_id), commit=True)
    _plus_cache.pop(user_id, None)

def plus_set_auto(user_id: int, on: bool) -> str | None:
    """включает/выключает автопродление; возвращает текст ошибки или None"""
    r = db_query("SELECT pm_id, until FROM plus_subs WHERE user_id = ?", (user_id,), fetchone=True)
    if not r:
        return "подписки нет"
    if on:
        if not r[0]:
            return "карта не привязана — подключите plus заново, оплатив картой"
        db_query("UPDATE plus_subs SET auto = 1, fails = 0, next_try = 0, cancelled_at = NULL WHERE user_id = ?", (user_id,), commit=True)
    else:
        db_query("UPDATE plus_subs SET auto = 0, cancelled_at = ? WHERE user_id = ?", (int(time.time()), user_id), commit=True)
    _plus_cache.pop(user_id, None)
    return None

# --- рефоводам (22.10.2026): вывод реф. бонуса звездами по себестоимости и своя реф. ссылка для grace plus ---
REF_WD_MIN = 50   # минимум звезд для вывода (меньше fragment не продает)
_ref_wd_busy: set = set()

def ref_bonus_available(uid: int) -> float:
    """сколько реф. бонуса можно вывести звездами — только деньги, пришедшие с рефералов (владелец, 22.10.2026: иначе абуз «пополнил баланс →
    вывел звезды по себестоимости»). идем по журналу баланса: реф. начисления пополняют «реф. копилку», любое списание (покупка, доплата,
    вывод) тратит сначала её; пополнения, возвраты, промокоды и прочее в копилку не идут. до журнала (строка open) — реф. бонусы до этого
    момента, но не больше остатка"""
    pool = 0.0
    pbc = CUR_PB.get()   # в партнерском боте — его кошелек и его журнал
    for delta, reason, ts in db_query("SELECT delta, reason, ts FROM balance_log WHERE user_id = ? AND " + ("pb_id = ?" if pbc else "pb_id IS NULL") + " ORDER BY id",
                                      (uid, pbc) if pbc else (uid,), fetchall=True) or []:
        delta = float(delta or 0)
        if reason == "open":
            before = db_query("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referrer_id = ? AND created_at <= ?", (uid, ts), fetchone=True)[0] or 0
            pool = min(max(delta, 0.0), float(before))
        elif reason in ("ref", "ref_release"):
            pool += max(delta, 0.0)
        elif reason == "ref_stars":
            pool = max(0.0, pool + delta)   # вывод тратит копилку, возврат при сбое — возвращает
        elif delta < 0:
            pool = max(0.0, pool + delta)   # покупки с баланса тратят сначала реф. деньги
    bal = float((get_user(uid) or [0, 0, 0])[2] or 0)
    return round(max(0.0, min(pool, bal)), 2)

async def ref_star_cost(n: int) -> float | None:
    """цена n звезд по себестоимости: цена fragment в TON + комиссия сети × курс TON, вверх до копейки. без наценки и без надбавок"""
    ton_rub = await cost_rate_rub()   # по курсу закупки TON (29.10.2026): по рынку каждый вывод уходил в минус на разницу курсов
    if not ton_rub:
        return None
    return math.ceil((n * get_star_cost_ton_db() + await get_network_fee_ton()) * ton_rub * 100) / 100

async def ref_withdraw_stars(uid: int, username: str | None, n: int) -> str | None:
    """вывод реф. бонуса звездами себе по себестоимости. None — выдача запущена (итог придет сообщением), иначе причина отказа.
    в прибыли это ноль: бонус уже вычтен расходом при начислении, а продажа идет ровно по себестоимости. реф. бонус, кэшбэк,
    серии и подарок за первую покупку с такого вывода не начисляются"""
    if not username:
        return "для вывода нужен @username в настройках Telegram — звезды придут на него"
    if not isinstance(n, int) or n < REF_WD_MIN or n > MAX_STARS:
        return f"от {REF_WD_MIN} звезд"
    if fragment_paused():
        return "выдача временно приостановлена — fragment недоступен, попробуйте позже"
    if uid in _ref_wd_busy:
        return "предыдущий вывод ещё идёт"
    price = await ref_star_cost(n)
    if not price:
        return "курс обновляется — попробуйте через минуту"
    avail = ref_bonus_available(uid)
    if price > avail + 0.001:
        return f"не хватает бонуса: {n} ⭐ стоят {price:.2f} ₽, доступно {avail:.2f} ₽"
    _ref_wd_busy.add(uid)
    recipient = "@" + username.lstrip("@")
    balance_change(uid, -price, "ref_stars", f"{n} ⭐ на {recipient} по себестоимости")
    asyncio.create_task(_ref_withdraw_job(uid, recipient, n, price))
    return None

@_deliver_guard
async def _ref_withdraw_job(uid: int, recipient: str, n: int, price: float):
    t0 = time.time()
    try:
        ctx = {}
        ok = await issue_stars_via_fragment(recipient, n, ctx)
        if ok:
            db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient, tx_hash, paid_at, deliver_sec, discount_src) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (uid, price, n, int(time.time()), recipient, ctx.get("tx_hash"), int(t0), round(time.time() - t0, 1), "вывод реф. бонуса"), commit=True)
            tx_paid_from_balance(uid, price)
            try:
                await bot.send_message(uid, f"<tg-emoji emoji-id='5323425394307671313'>✉️</tg-emoji> <b>{n} ⭐</b> отправлены на {html.escape(recipient)} — реферальный бонус выведен по себестоимости ({price:.2f} ₽).")
            except Exception:
                pass
            await log_to_group(f"<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> вывод реф. бонуса звездами: {uid} — {n} ⭐ на {html.escape(recipient)} за {price:.2f} ₽ (себестоимость)", TOPIC_REF)
        elif ctx.get("ambiguous"):
            await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch вывод реф. бонуса {uid}: {n} ⭐ на {html.escape(recipient)} — таймаут fragment, {price:.2f} ₽ списаны и НЕ возвращены. проверьте кошелек.", TOPIC_MAIN)
            try:
                await bot.send_message(uid, "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> fragment долго отвечает — проверяем, дошли ли звезды. если нет — вернём бонус на баланс.")
            except Exception:
                pass
        else:
            balance_change(uid, price, "ref_stars", "возврат: выдача не прошла")   # та же причина — доступный бонус восстанавливается
            try:
                await bot.send_message(uid, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> звезды не отправлены — бонус вернулся на баланс, попробуйте позже.")
            except Exception:
                pass
    except Exception as e:
        logging.error(f"ref withdraw {uid}: {e}")
    finally:
        _ref_wd_busy.discard(uid)

REF_SLUG_RE = re.compile(r"^[a-z0-9_]{4,24}$")
REF_SLUG_RESERVED_PREFIX = ("ref_", "promo_", "src_", "buy_", "wl_", "sl_", "pay_", "admin")
REF_SLUG_RESERVED = {"grace", "gracestars", "support", "help", "start", "plus", "stars", "premium", "roulette", "profile", "referrals", "puzzle", "ttt"}
REF_SLUG_COOLDOWN = 86400   # менять не чаще раза в сутки

def ref_slug_of(uid: int) -> str | None:
    r = db_query("SELECT slug FROM ref_slugs WHERE user_id = ? ORDER BY created_at DESC LIMIT 1", (uid,), fetchone=True)
    return r[0] if r else None

def ref_slug_owner(slug: str) -> int | None:
    r = db_query("SELECT user_id FROM ref_slugs WHERE slug = ?", ((slug or "").lower(),), fetchone=True)
    return int(r[0]) if r else None

def ref_link(uid: int) -> str:
    """реф. ссылка: своя (grace plus) или обычная ref_<id>. старые свои ссылки человека продолжают работать и после смены и после конца plus"""
    slug = ref_slug_of(uid)
    return f"https://t.me/{BOT_USERNAME}?start={slug or f'ref_{uid}'}"

def ref_slug_set(uid: int, slug: str) -> str | None:
    """своя реф. ссылка (только grace plus). None — ок, иначе причина"""
    if not is_plus(uid):
        return "своя ссылка — преимущество grace plus"
    slug = (slug or "").strip().lower().lstrip("@")
    if not REF_SLUG_RE.match(slug):
        return "от 4 до 24 символов: латиница, цифры и «_»"
    if slug.isdigit() or slug.startswith(REF_SLUG_RESERVED_PREFIX) or slug in REF_SLUG_RESERVED:
        return "это имя занято"
    owner = ref_slug_owner(slug)
    if owner == uid:
        db_query("UPDATE ref_slugs SET created_at = ? WHERE slug = ?", (int(time.time()), slug), commit=True)   # вернуть себе старое имя
        return None
    if owner:
        return "это имя уже занято — попробуйте другое"
    last = db_query("SELECT MAX(created_at) FROM ref_slugs WHERE user_id = ?", (uid,), fetchone=True)[0]
    if last and time.time() - last < REF_SLUG_COOLDOWN:
        return "менять ссылку можно раз в сутки — снова можно через " + left_text(last + REF_SLUG_COOLDOWN)
    db_query("INSERT INTO ref_slugs (slug, user_id, created_at) VALUES (?, ?, ?)", (slug, uid, int(time.time())), commit=True)
    return None

# --- grace plus: промокоды для друзей на месяц и темы мини-аппа (23.10.2026) ---
def plus_month_key() -> str:
    return datetime.datetime.now(MSK).strftime("%Y-%m")

def plus_month_codes(uid: int) -> list:
    """личные коды «скидка другу» на текущий месяц (по мск): у подписчика их PLUS_CODES_N, выдаются при первом заходе в месяце.
    каждый — одна активация, только новичку и не самому владельцу (как приз рулетки «другу»). коды прошлых месяцев продолжают работать,
    показываем только текущие"""
    if not is_plus(uid) or PLUS_CODES_N <= 0:
        return []
    m = plus_month_key()
    have = [c for (c,) in db_query("SELECT code FROM plus_codes WHERE user_id = ? AND month = ? ORDER BY created_at", (uid, m), fetchall=True) or []]
    while len(have) < PLUS_CODES_N:
        code, _ = make_friend_promo(uid, PLUS_CODES_PCT)
        db_query("INSERT INTO plus_codes (user_id, month, code, created_at) VALUES (?, ?, ?, ?)", (uid, m, code, int(time.time())), commit=True)
        have.append(code)
    out = []
    for c in have[:max(PLUS_CODES_N, len(have))]:
        pr = db_query("SELECT value FROM promocodes WHERE code = ?", (c,), fetchone=True)
        used = db_query("SELECT u.user_id, us.username FROM promo_uses u LEFT JOIN users us ON us.user_id = u.user_id WHERE u.code = ? LIMIT 1", (c,), fetchone=True)
        out.append({"code": c, "pct": pr[0] if pr else PLUS_CODES_PCT, "link": f"https://t.me/{BOT_USERNAME}?start=promo_{c}",
                    "used": bool(used), "by": (str(used[1]) if used and str(used[1] or "").startswith("@") else ("друг" if used else None))})
    return out

def user_theme(uid: int) -> str:
    """тема мини-аппа: своя — только пока действует grace plus, иначе классика"""
    if not is_plus(uid):
        return "classic"
    r = db_query("SELECT theme FROM users WHERE user_id = ?", (uid,), fetchone=True)
    return r[0] if r and r[0] in PLUS_THEMES else "classic"

def set_user_theme(uid: int, theme: str) -> str | None:
    if theme not in PLUS_THEMES:
        return "нет такой темы"
    if theme != "classic" and not is_plus(uid):
        return "темы — преимущество grace plus"
    db_query("UPDATE users SET theme = ? WHERE user_id = ?", (theme, uid), commit=True)
    return None

def plus_perks_html(short: bool = False) -> str:
    """перечень преимуществ grace plus для сообщений бота. единый источник — при добавлении преимущества править только его (и экран Plus.html, оферту).
    числа берутся из текущих настроек, поэтому сообщения не устаревают"""
    rf, rn = max(REF_FIRST_PCT, PLUS_REF_FIRST_PCT), max(REF_NEXT_PCT, PLUS_REF_NEXT_PCT)
    if short:
        return f"рулетка ×2, цена без надбавок, кэшбэк {PLUS_CASHBACK_PCT:g}%, рефералы {rf:g}% и {rn:g}%, своя реф. ссылка, {PLUS_CODES_N} кода другу в месяц, ловец звёзд — {CATCH_TRIES_PLUS} попыток, темы мини-аппа"
    return (f"<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> рулетка: два спина, каждый восстанавливается через 24 часа, скидка не мешает крутить\n"
            f"<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> цена без надбавок — всегда базовая\n"
            f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> кэшбэк {PLUS_CASHBACK_PCT:g}% на баланс с покупок звезд\n"
            f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> рефералы: {rf:g}% с первой покупки друга и {rn:g}% с остальных\n"
            f"<tg-emoji emoji-id='5323700903574808437'>🎹</tg-emoji> своя реферальная ссылка с вашим именем: t.me/{BOT_USERNAME}?start=имя\n"
            f"<tg-emoji emoji-id='5323350541617637482'>💍</tg-emoji> {PLUS_CODES_N} промокода в месяц для друзей — скидка {PLUS_CODES_PCT:g}% на их первую покупку\n"
            f"<tg-emoji emoji-id='5323406973192940601'>🏆</tg-emoji> ловец звёзд: {CATCH_TRIES_PLUS} попыток вместо {CATCH_TRIES} за 24 часа\n"
            f"<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> свой вид мини-аппа: темы «золото», «неон», «лёд» и анимированная рамка аватарки\n"
            f"<tg-emoji emoji-id='5323655978216893657'>❤️</tg-emoji> приоритет в поддержке, ранний доступ к акциям и золотому часу, мгновенные оповещения о цене, подсказка, когда звёзды дешевле")

def _plus_date(ts: int) -> str:
    return datetime.datetime.fromtimestamp(ts, MSK).strftime("%d.%m.%Y")

def _plus_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[app_btn("grace plus", "plus", "start_menu", "5323408381942212983")]])

async def _plus_notify(user_id: int, text: str):
    try:
        await bot.send_message(user_id, text, reply_markup=_plus_kb())
    except Exception as e:
        logging.info(f"plus: не удалось написать {user_id}: {e}")

def _plus_payment_desc(user_id: int, amount: float | None = None) -> str:
    """описание платежа — в том же формате, что у пополнения баланса: «Пополнение баланса на 99 ₽ (ID …)» (так просил владелец)"""
    return payment_description(amount if amount is not None else PLUS_PRICE, user_id)

def _plus_method_label(pm) -> str | None:
    """как показать клиенту привязанный способ оплаты: «•••• 4242» для карты, «SberPay», «ЮMoney», «СБП»"""
    if pm is None:
        return None
    c = getattr(pm, "card", None)
    if c is not None and getattr(c, "last4", None):
        return f"•••• {c.last4}"
    return {"sberbank": "SberPay", "sber_loan": "SberPay", "yoo_money": "ЮMoney", "sbp": "СБП", "tinkoff_bank": "T-Pay", "bank_card": "карта"}.get(str(getattr(pm, "type", "") or ""))

async def plus_start_payment(user_id: int, auto: bool = True) -> str:
    """ссылка на оплату периода: карта РФ; при auto=True карта привязывается (save_payment_method) и на ней потом идут продления, при auto=False — разовая оплата на 30 дней,
    ничего не привязывается и не списывается. незавершенный счет с тем же выбором за последние 20 мин переиспользуем"""
    now = int(time.time())
    auto = bool(auto)
    pend = db_query("SELECT payment_id FROM plus_payments WHERE user_id = ? AND kind = 'first' AND status = 'pending' AND created_at > ? AND COALESCE(auto, 1) = ? ORDER BY id DESC LIMIT 1", (user_id, now - 1200, 1 if auto else 0), fetchone=True)
    if pend:
        u = db_query("SELECT url FROM pay_urls WHERE payment_id = ?", (pend[0],), fetchone=True)
        if u:
            return u[0]
    price = PLUS_PRICE
    def _create():
        return Payment.create({
            "amount": {"value": f"{price:.2f}", "currency": "RUB"},
            # способ оплаты не задаем: клиент выбирает на странице юkassa (карта, сбп, sberpay…); при save_payment_method показываются только способы, которые можно привязать
            "confirmation": {"type": "redirect", "return_url": f"https://t.me/{BOT_USERNAME}"},
            "capture": True,
            "save_payment_method": auto,
            "description": _plus_payment_desc(user_id, price),
        }, uuid.uuid4())
    payment = await _noted("yookassa", yk_thread(_create))
    url = payment.confirmation.confirmation_url
    db_query("INSERT OR REPLACE INTO pay_urls (payment_id, url) VALUES (?, ?)", (payment.id, url), commit=True)
    db_query("INSERT INTO plus_payments (user_id, payment_id, amount, days, kind, status, created_at, auto) VALUES (?, ?, ?, ?, 'first', 'pending', ?, ?)", (user_id, payment.id, price, PLUS_DAYS, now, 1 if auto else 0), commit=True)
    return url

async def plus_on_paid(payment_id: str, payment=None):
    """платеж за plus прошел: записываем оплату, продлеваем подписку, запоминаем карту (если юkassa ее сохранила), пишем клиенту. идемпотентно"""
    if payment_id in _plus_locks:
        return
    _plus_locks.add(payment_id)
    try:
        row = db_query("SELECT id, user_id, amount, days, kind, status, COALESCE(auto, 1) FROM plus_payments WHERE payment_id = ?", (payment_id,), fetchone=True)
        if not row or row[5] != "pending":
            return
        pid, uid, amount, days, kind, _, wanted_auto = row
        db_query("UPDATE plus_payments SET status = 'paid', paid_at = ? WHERE id = ?", (int(time.time()), pid), commit=True)
        pm = getattr(payment, "payment_method", None) if payment is not None else None
        pm_id = getattr(pm, "id", None) if pm is not None and getattr(pm, "saved", False) else None
        card = _plus_method_label(pm) if pm_id else None
        until = plus_activate(uid, days, pm_id=pm_id, card=card, price=amount if kind == "first" else None, kind=kind)
        info = plus_info(uid)
        track(uid, "plus_paid" if kind == "first" else "plus_renewed", f"{amount:g}")
        if kind == "renew":
            text = (f"<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> <b>grace plus продлён</b> до {_plus_date(until)}\n\n"
                    f"списали {amount:g} ₽ ({info['card'] or 'привязанный способ оплаты'}). отключить автопродление можно в любой момент в разделе plus.")
        else:
            auto = (f"автопродление включено: через {days} дней спишем {amount:g} ₽ ({info['card'] or 'привязанный способ оплаты'}). отключить можно в любой момент в разделе plus — доступ сохранится до конца оплаченного периода."
                    if info["auto"] else ("автопродление не включено — вы отказались от него при оплате, больше ничего списываться не будет. продлить можно в разделе plus."
                                          if not wanted_auto else "способ оплаты сохранить не удалось (выбранный способ не поддерживает автосписание), поэтому автопродления нет — продлить можно в разделе plus."))
            text = (f"<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> <b>grace plus подключён!</b> действует до {_plus_date(until)}\n\n"
                    f"{plus_perks_html()}\n\n{auto}")
        await _plus_notify(uid, text)
        u = get_user(uid)
        who = html.escape(str(u[1])) if u and u[1] else "без юзернейма"
        # в топик покупок — как обычная продажа (сумма, оплата, где куплено, покупатель); автопродление помечено
        auto_note = "автопродление включено" if info["auto"] else "без автопродления"
        what = f"grace plus: {'продление' if kind == 'renew' else 'подписка'} на {days} дн. (до {_plus_date(until)}, {auto_note})"   # эмодзи уже в заголовке — во второй строке не дублируем
        uname = str(u[1]).lstrip("@") if u and u[1] else ""   # username в базе хранится уже с «@» — раньше получалось «@@user»
        log_text = sale_log_text("<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji>", what, f"@{uname}" if uname else f"id {uid}", amount, uid, who,
                                 "юkassa" + (" · автосписание" if kind == "renew" else (f" · {info['card']}" if info["card"] else "")), None, "", False)
        await log_to_group(log_text, TOPIC_BUY)
    finally:
        _plus_locks.discard(payment_id)

async def plus_on_canceled(payment_id: str, payment=None):
    row = db_query("SELECT id, user_id, kind, status FROM plus_payments WHERE payment_id = ?", (payment_id,), fetchone=True)
    if not row or row[3] != "pending":
        return
    db_query("UPDATE plus_payments SET status = 'canceled' WHERE id = ?", (row[0],), commit=True)
    if row[2] == "renew":
        cd = getattr(payment, "cancellation_details", None) if payment is not None else None
        await plus_renew_failed(row[1], str(getattr(cd, "reason", "") or ""))

async def plus_renew_failed(user_id: int, reason: str = ""):
    """продление не прошло (нет денег на карте, карта закрыта…): пробуем еще раз завтра, после PLUS_RETRY_MAX неудач выключаем автопродление"""
    now = int(time.time())
    r = db_query("SELECT fails, until FROM plus_subs WHERE user_id = ?", (user_id,), fetchone=True)
    if not r:
        return
    fails = (r[0] or 0) + 1
    last = fails >= PLUS_RETRY_MAX
    db_query("UPDATE plus_subs SET fails = ?, next_try = ?, auto = ? WHERE user_id = ?", (fails, now + PLUS_RETRY_EVERY, 0 if last else 1, user_id), commit=True)
    _plus_cache.pop(user_id, None)
    until = int(r[1] or 0)
    left = f" доступ сохранится до {_plus_date(until)}." if until > now else ""
    if last:
        text = (f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>grace plus: не получилось списать оплату</b>\n\nпосле нескольких попыток автопродление отключено.{left} "
                "чтобы продолжить, подключите plus заново в мини-аппе.")
    else:
        text = (f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>grace plus: не получилось списать {PLUS_PRICE:g} ₽</b>\n\nпопробуем ещё раз завтра — проверьте, что на карте или счёте достаточно денег.{left}")
    await _plus_notify(user_id, text)
    await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> grace plus: продление {user_id} не прошло ({fails} из {PLUS_RETRY_MAX}){': ' + reason if reason else ''}", TOPIC_MAIN)

async def plus_check(row):
    """один платеж за plus: спрашиваем юkassa и применяем результат"""
    pid, payment_id, kind, created = row
    payment = await asyncio.wait_for(check_yookassa_payment(payment_id), WATCH_CHECK_TIMEOUT)
    if payment.status == "succeeded":
        await plus_on_paid(payment_id, payment)
    elif payment.status == "canceled":
        await plus_on_canceled(payment_id, payment)
    elif time.time() - created > 3 * 3600 and kind == "first":
        db_query("UPDATE plus_payments SET status = 'expired' WHERE id = ? AND status = 'pending'", (pid,), commit=True)

async def plus_payments_scheduler():
    """опрос счетов за plus: свежие — каждые 3 с (человек как раз платит), старые — реже"""
    cycle = 0
    while True:
        try:
            cycle += 1
            now = int(time.time())
            for pid, payment_id, kind, created in db_query("SELECT id, payment_id, kind, created_at FROM plus_payments WHERE status = 'pending' AND created_at > ?", (now - 3 * 86400,), fetchall=True):
                if now - created <= 900 or cycle % 20 == 0:
                    try:
                        await plus_check((pid, payment_id, kind, created))
                    except Exception as e:
                        logging.warning(f"plus: проверка платежа {payment_id}: {type(e).__name__} {str(e)[:100]}")
        except Exception as e:
            logging.error(f"plus_payments_scheduler: {e}")
        await asyncio.sleep(3)

async def plus_renew_pass():
    now = int(time.time())
    rows = db_query("SELECT user_id, until, pm_id, price, fails FROM plus_subs WHERE auto = 1 AND pm_id IS NOT NULL AND until <= ? AND until >= ? AND next_try <= ? LIMIT 20",
                    (now + PLUS_RENEW_BEFORE, now - PLUS_RETRY_MAX * PLUS_RETRY_EVERY - 3600, now), fetchall=True)
    for uid, until, pm_id, price, fails in rows:
        if block_reason(uid) is not None:
            continue
        if db_query("SELECT 1 FROM plus_payments WHERE user_id = ? AND kind = 'renew' AND status = 'pending' AND created_at > ?", (uid, now - 6 * 3600), fetchone=True):
            continue
        amount = float(price or PLUS_PRICE)
        db_query("UPDATE plus_subs SET next_try = ? WHERE user_id = ?", (now + 900, uid), commit=True)   # если дальше что-то упадет — повтор через 15 минут, а не каждые 5
        key = f"plus-{uid}-{until}-{fails}"   # один и тот же ключ на одну попытку: повтор после сбоя сети не создаст второй платеж
        def _charge():
            return Payment.create({
                "amount": {"value": f"{amount:.2f}", "currency": "RUB"},
                "capture": True,
                "payment_method_id": pm_id,
                "description": _plus_payment_desc(uid, amount),
            }, key)
        try:
            payment = await _noted("yookassa", yk_thread(_charge))
        except Exception as e:
            logging.error(f"plus: списание продления {uid}: {e}")
            continue
        try:
            db_query("INSERT INTO plus_payments (user_id, payment_id, amount, days, kind, status, created_at) VALUES (?, ?, ?, ?, 'renew', 'pending', ?)", (uid, payment.id, amount, PLUS_DAYS, now), commit=True)
        except sqlite3.IntegrityError:
            pass   # тот же платеж уже записан (повтор с тем же ключом)
        if payment.status == "succeeded":
            await plus_on_paid(payment.id, payment)
        elif payment.status == "canceled":
            await plus_on_canceled(payment.id, payment)
        await asyncio.sleep(0.2)
    # напоминания: без автопродления — за 3 дня до конца и когда закончилось (по разу)
    for uid, until, warned in db_query("SELECT user_id, until, warned_until FROM plus_subs WHERE until > ? AND until <= ? AND (auto = 0 OR pm_id IS NULL) AND warned_until != until LIMIT 30", (now, now + PLUS_WARN_BEFORE), fetchall=True):
        db_query("UPDATE plus_subs SET warned_until = ? WHERE user_id = ?", (until, uid), commit=True)
        if block_reason(uid) is None:
            await _plus_notify(uid, f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>grace plus закончится {_plus_date(until)}</b>\n\nавтопродления нет — продлите в разделе plus, чтобы не потерять: " + plus_perks_html(True) + ".")
    for uid, until in db_query("SELECT user_id, until FROM plus_subs WHERE until > 0 AND until <= ? AND until > ? AND (auto = 0 OR pm_id IS NULL OR fails >= ?) AND warned_until != -until LIMIT 30", (now, now - 86400, PLUS_RETRY_MAX), fetchall=True):
        db_query("UPDATE plus_subs SET warned_until = ? WHERE user_id = ?", (-until, uid), commit=True)
        _plus_cache.pop(uid, None)
        if block_reason(uid) is None:
            await _plus_notify(uid, "<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>grace plus закончился</b>\n\nподключите заново в разделе plus — всё вернётся: " + plus_perks_html(True) + ".")

async def plus_renew_scheduler():
    await asyncio.sleep(120)
    while True:
        try:
            await plus_renew_pass()
        except Exception as e:
            logging.error(f"plus_renew_scheduler: {e}")
        await asyncio.sleep(300)

# ---------------------------------------------------------------- отложенные рассылки
# строка в scheduled_posts (key — имя из SCHEDULED_CONTENT, run_at — unix). планировщик каждые 20 с берет готовые: pending → running → done.
# получатели — все не заблокированные кроме владельца и тех, кому рассылка не нужна (content['skip']); кому отправлено — в scheduled_sent (после перезапуска бота продолжает с места остановки, повторов нет).
# rich-сообщение шлем тем, у кого обычный главный экран, «упрощенным» (is_lite) — обычный текст; если rich не прошел — запасной обычный текст.

def plus_promo_content() -> dict:
    E = lambda i, f: f"<tg-emoji emoji-id='{i}'>{f}</tg-emoji>"
    rf, rn = max(REF_FIRST_PCT, PLUS_REF_FIRST_PCT), max(REF_NEXT_PCT, PLUS_REF_NEXT_PCT)
    price = f"{PLUS_PRICE:g}"
    rich = (photo_block_html() +
            f"<h1>{E('5323408381942212983', '💎')} grace plus</h1>"
            f"<p>звезды <b>всегда по базовой цене</b> — всего <b>{price} ₽</b> за {PLUS_DAYS} дней</p>"
            "<table bordered><tr><th>что получаешь</th><th>как это работает</th></tr>"
            f"<tr><td>{E('5323561935612980423', '🎯')} рулетка</td><td><b>{PLUS_SPINS_PER_DAY} спина в день</b>, а скидка не мешает крутить</td></tr>"
            f"<tr><td>{E('5323300187421059466', '💰')} цена</td><td>без надбавок: вечерних, за спрос и за мелкий заказ</td></tr>"
            f"<tr><td>{E('5323785381286554819', '🏦')} кэшбэк</td><td><b>{PLUS_CASHBACK_PCT:g}%</b> на баланс с каждой покупки звезд</td></tr>"
            f"<tr><td>{E('5323449209901326661', '🤝')} рефералы</td><td><b>{rf:g}% и {rn:g}%</b> вместо <s>{REF_FIRST_PCT:g}% и {REF_NEXT_PCT:g}%</s></td></tr>"
            f"<tr><td>{E('5323655978216893657', '🌬')} и еще</td><td>приоритет в поддержке, ранний доступ к акциям, мгновенные оповещения о цене</td></tr></table>"
            "<blockquote><b>автопродление — по желанию.</b> оно включено по умолчанию, но снимается одной галочкой: тогда оплата разовая и ничего больше не спишется.</blockquote>"
            "<h2>как подключить</h2>"
            "<ol><li>открой раздел <b>plus</b> в мини-аппе</li><li>выбери способ оплаты: карта, сбп или sberpay</li><li>все плюшки включаются сразу</li></ol>"
            f"<footer>{price} ₽ · {PLUS_DAYS} дней · отключить автопродление можно в любой момент</footer>")
    plain = (f"{E('5323408381942212983', '💎')} <b>grace plus — звезды всегда по базовой цене</b>\n\n{price} ₽ за {PLUS_DAYS} дней, и вот что получаешь:\n\n"
             f"{E('5323561935612980423', '🎯')} рулетка: {PLUS_SPINS_PER_DAY} спина в день, а скидка не мешает крутить\n"
             f"{E('5323300187421059466', '💰')} цена без надбавок — вечерних, за спрос и за мелкий заказ\n"
             f"{E('5323785381286554819', '🏦')} кэшбэк {PLUS_CASHBACK_PCT:g}% на баланс с каждой покупки звезд\n"
             f"{E('5323449209901326661', '🤝')} рефералы: {rf:g}% и {rn:g}% вместо {REF_FIRST_PCT:g}% и {REF_NEXT_PCT:g}%\n"
             f"{E('5323655978216893657', '🌬')} приоритет в поддержке, ранний доступ к акциям и мгновенные оповещения о цене\n\n"
             "автопродление включено по умолчанию, но его можно снять галочкой — тогда оплата разовая и ничего больше не спишется.\n\nжми кнопку ниже")
    kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn("grace plus", "plus", "start_menu", "5323408381942212983")]])
    return {"rich": rich, "plain": plain, "kb": kb, "skip": lambda uid: is_plus(uid), "title": "grace plus"}

SCHEDULED_CONTENT = {"plus_promo_1": plus_promo_content}
_sched_running: set = set()

async def _send_scheduled_one(uid: int, content: dict) -> str:
    """'sent' | 'blocked' | 'failed'"""
    kb = content["kb"]
    try:
        if not is_lite(uid):
            _, err = await tg_api("sendRichMessage", {"chat_id": uid, "rich_message": home_rich_message(content["rich"]), "reply_markup": kb_to_json(kb)})
            if not err:
                return "sent"
            low = err.lower()
            if any(x in low for x in ("blocked", "deactivated", "chat not found", "forbidden", "user is deactivated")):
                return "blocked"
        await bot.send_message(uid, content["plain"], reply_markup=kb)   # упрощенный режим или rich не прошел
        return "sent"
    except TelegramForbiddenError:
        return "blocked"
    except Exception as e:
        s = str(e).lower()
        if "blocked" in s or "deactivated" in s or "chat not found" in s:
            return "blocked"
        logging.info(f"рассылка {uid}: {e}")
        return "failed"

async def run_scheduled_post(post_id: int, key: str):
    if post_id in _sched_running:
        return
    _sched_running.add(post_id)
    try:
        make = SCHEDULED_CONTENT.get(key)
        if not make:
            db_query("UPDATE scheduled_posts SET status = 'error' WHERE id = ?", (post_id,), commit=True)
            return
        content = make()
        await get_home_photo_id()
        content = make()   # после получения file_id картинка попадает в rich-текст
        db_query("UPDATE scheduled_posts SET status = 'running' WHERE id = ?", (post_id,), commit=True)
        owner = ADMIN_IDS[0] if ADMIN_IDS else None
        users = [u[0] for u in get_filtered_users_for_broadcast("all") if u[0] != owner]
        done = {r[0] for r in db_query("SELECT user_id FROM scheduled_sent WHERE post_id = ?", (post_id,), fetchall=True)}
        db_query("UPDATE scheduled_posts SET total = ? WHERE id = ?", (len(users), post_id), commit=True)
        sent = blocked = failed = skipped = 0
        for uid in users:
            if uid in done:
                continue
            if content["skip"](uid):
                skipped += 1; continue
            db_query("INSERT OR IGNORE INTO scheduled_sent (post_id, user_id) VALUES (?, ?)", (post_id, uid), commit=True)   # до отправки: лучше пропустить одного, чем отправить дважды
            res = await _send_scheduled_one(uid, content)
            if res == "sent": sent += 1
            elif res == "blocked": blocked += 1
            else: failed += 1
            await asyncio.sleep(0.05)
        tot = db_query("SELECT COUNT(*) FROM scheduled_sent WHERE post_id = ?", (post_id,), fetchone=True)[0]
        db_query("UPDATE scheduled_posts SET status = 'done', sent = sent + ?, blocked = blocked + ?, failed = failed + ?, skipped = skipped + ?, finished_at = ? WHERE id = ?",
                 (sent, blocked, failed, skipped, int(time.time()), post_id), commit=True)
        r = db_query("SELECT total, sent, blocked, failed, skipped FROM scheduled_posts WHERE id = ?", (post_id,), fetchone=True)
        await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>отложенная рассылка «{html.escape(content['title'])}» завершена</b>\n\nвыбрано: <b>{r[0]}</b>\nдоставлено: <b>{r[1]}</b>\n"
                           f"бот заблокирован или аккаунт недоступен: <b>{r[2]}</b>\nпрочие ошибки: <b>{r[3]}</b>\nпропущено (уже с plus): <b>{r[4]}</b>", TOPIC_MAIN)
    except Exception as e:
        logging.error(f"run_scheduled_post {post_id}: {e}")
    finally:
        _sched_running.discard(post_id)

async def scheduled_posts_scheduler():
    """каждые 20 с: берет рассылки, время которых пришло (pending), и недоделанные после перезапуска бота (running)"""
    await asyncio.sleep(45)
    while True:
        try:
            now = int(time.time())
            for pid, key in db_query("SELECT id, key FROM scheduled_posts WHERE status IN ('pending', 'running') AND run_at <= ?", (now,), fetchall=True):
                if pid not in _sched_running:
                    asyncio.create_task(run_scheduled_post(pid, key))
        except Exception as e:
            logging.error(f"scheduled_posts_scheduler: {e}")
        await asyncio.sleep(20)

# --- автопродолжение после подписки на канал: бот сам видит подписку и продолжает с того же места ---

SUB_GATE_TTL = 15 * 60          # сколько ждем подписку после показа экрана «подпишитесь»
sub_gates: dict[int, dict] = {} # user_id -> {kind, msg (экран-заглушка), user, ts}

def register_sub_gate(event, sent, kind: str):
    """запоминаем экран «подпишитесь на канал», чтобы продолжить автоматически"""
    if sent is not None:
        sub_gates[event.from_user.id] = {"kind": kind, "msg": sent, "user": event.from_user, "ts": time.time()}
    return sent

async def is_subscribed_strict(user_id: int):
    """True/False; None — не удалось проверить (тогда не продолжаем)"""
    try:
        m = await bot.get_chat_member(chat_id=CHANNEL_USERNAME, user_id=user_id)
        return m.status in ("member", "administrator", "creator")
    except Exception:
        return None

async def resume_after_sub(uid: int, g: dict):
    kind, msg = g["kind"], g["msg"]
    cq = types.CallbackQuery(id="auto-sub", from_user=g["user"], chat_instance="auto-sub", message=msg, data="auto_sub").as_(_main_bot)
    state = FSMContext(storage=dp.storage, key=StorageKey(bot_id=bot.id, chat_id=msg.chat.id, user_id=uid))
    data = await state.get_data()
    if kind != "roulette":
        if fragment_paused():
            return
        pass_sub_check(uid)
    logging.info(f"подписка {uid} замечена автоматически — продолжаем ({kind})")
    if kind == "yoo" and all(k in data for k in ("final_price", "amount", "recipient", "pay_method")):
        await execute_yoo_payment_creation(cq, state, data, data["pay_method"], user_id=uid)
    elif kind == "internal" and all(k in data for k in ("final_price", "amount", "recipient")):
        await execute_internal_payment(cq, state, data)
    elif kind == "topup" and data.get("topup_amount"):
        await execute_topup_creation(cq, state, uid, data["topup_amount"])
    elif kind == "prem" and _prem_data_ok(data) and data.get("prem_method"):
        await premium_dispatch(cq, state, data, data["prem_method"])
    elif kind == "roulette":
        await roulette_moved(cq)

async def sub_gate_watcher():
    while True:
        await asyncio.sleep(3)
        try:
            now = time.time()
            for uid, g in list(sub_gates.items()):
                if now - g["ts"] > SUB_GATE_TTL:
                    sub_gates.pop(uid, None)
                    continue
                if await is_subscribed_strict(uid) and sub_gates.get(uid) is g:
                    sub_gates.pop(uid, None)
                    try:
                        await resume_after_sub(uid, g)
                    except Exception as e:
                        logging.warning(f"автопродолжение после подписки {uid}: {e}")
        except Exception as e:
            logging.error(f"sub_gate_watcher: {e}")

# --- покупка звезд ---

async def start_fast_order(event, state: FSMContext, user_id: int, amount: int, recipient: str, discount: float = None):
    """сразу выставляем счет СБП (с проверкой подписки) — для быстрой покупки и кнопок «еще раз»"""
    if await deny_if_paused(event):
        return
    for st_ in ("buy_open", "amount", "recipient", "pay_method"):  # быстрый путь «проходит» все шаги разом
        track(user_id, st_, "fast")
    if discount is None:
        discount = current_discount_info(user_id, amount)[0]
    price_rub = amount * (get_star_cost_ton_db() * await price_rate_rub()) * (1 + (get_markup_percent(user_id) / 100.0)) * volume_factor(amount, user_id)
    if price_rub <= 0:
        price_rub = amount * await get_dynamic_star_price()
    if discount > 0:
        price_rub *= (1 - discount / 100.0)
    order_data = {'amount': amount, 'recipient': recipient, 'final_price': price_rub, 'pay_method': 'sbp'}
    await state.update_data(**order_data)

    if not await check_subscription(user_id):
        create_sub_check(user_id, amount, price_rub, recipient, "stars")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="подписаться на канал", url=CHANNEL_URL, icon_custom_emoji_id="5323575945796298626")],
            [InlineKeyboardButton(text="проверить подписку", callback_data="check_sub_yoo", icon_custom_emoji_id="5323615283401763691")],
            [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
        ])
        text = (
            "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>для быстрой покупки необходимо подписаться на наш новостной канал!</b>\n\n"
            "подпишитесь по кнопке ниже — бот сам заметит подписку и продолжит. если не продолжил, нажмите «проверить подписку»."
        )
        return register_sub_gate(event, await render_screen(event, text, kb), "yoo")
    await execute_yoo_payment_creation(event, state, order_data, "sbp", user_id=user_id)

@dp.callback_query(F.data == "repeat_buy")
async def process_repeat_buy(callback: types.CallbackQuery, state: FSMContext):
    n = last_purchase_stars(callback.from_user.id)
    if not n:
        return await callback.answer("нет прошлых покупок", show_alert=True)
    if not callback.from_user.username:
        return await callback.answer("для покупки в один клик нужен @username в настройках Telegram. выберите «купить звезды».", show_alert=True)
    await callback.answer()
    await start_fast_order(callback, state, callback.from_user.id, n, f"@{callback.from_user.username}")

@dp.callback_query(F.data == "repeat_other")
async def process_repeat_other(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    recipient = last_other_recipient(callback.from_user.id, callback.from_user.username)
    if 'amount' not in data or not recipient:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    await callback.answer()
    await state.update_data(recipient=recipient)
    await choose_payment_method(callback, state, callback.from_user.id)

@dp.callback_query(F.data == "buy_menu")
async def process_buy_menu(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    track(callback.from_user.id, "buy_open")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="50 ⭐", callback_data="amount_50"), InlineKeyboardButton(text="100 ⭐️", callback_data="amount_100")],
        [InlineKeyboardButton(text="200 ⭐", callback_data="amount_200"), InlineKeyboardButton(text="300 ⭐️", callback_data="amount_300")],
        [InlineKeyboardButton(text="500 ⭐️", callback_data="amount_500"), InlineKeyboardButton(text="1000 ⭐", callback_data="amount_1000")],
        [InlineKeyboardButton(text="ввести свое количество", callback_data="amount_custom", icon_custom_emoji_id="5323700903574808437")],
        [InlineKeyboardButton(text="назад", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
    ])
    await render_screen(callback, "выберите количество звезд (минимум 50):", kb)

@dp.callback_query(F.data.startswith("amount_"))
async def process_amount_selection(callback: types.CallbackQuery, state: FSMContext):
    action = callback.data.split("_")[1]
    if action == "custom":
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(callback, "введите количество звезд числом (от 50):", kb)
        await state.set_state(Order.amount)
    else:
        amount = parse_int(action, MIN_STARS, MAX_STARS)
        if amount is None:
            return await callback.answer("неверное количество", show_alert=True)
        track(callback.from_user.id, "amount", str(amount))
        await state.update_data(amount=amount)
        await ask_recipient(callback, state)

@dp.message(Order.amount)
async def process_custom_amount(message: types.Message, state: FSMContext):
    await message.delete()
    amount = parse_int(message.text, MIN_STARS, MAX_STARS)
    if amount is None:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, f"пожалуйста, введите корректное число от {MIN_STARS} до {MAX_STARS}.", kb)
    track(message.from_user.id, "amount", str(amount))
    await state.update_data(amount=amount)
    await ask_recipient(message, state)

async def ask_recipient(event, state: FSMContext):
    other = last_other_recipient(event.from_user.id, event.from_user.username)
    rows = [
        [InlineKeyboardButton(text="мне (на этот аккаунт)", callback_data="recipient_self", icon_custom_emoji_id="5323623654293023163")],
        [InlineKeyboardButton(text="другому пользователю (@username)", callback_data="recipient_other", icon_custom_emoji_id="5323449209901326661")],
    ]
    if other:
        rows.append([InlineKeyboardButton(text=f"другому {other} еще раз", callback_data="repeat_other", icon_custom_emoji_id="5323449209901326661")])
    rows.append([InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")])
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    await render_screen(event, "кому отправим звезды?", kb)

@dp.callback_query(F.data.startswith("recipient_"))
async def process_recipient(callback: types.CallbackQuery, state: FSMContext):
    action = callback.data.split("_")[1]
    if action == "self":
        username = callback.from_user.username
        if not username:
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="другому пользователю (@username)", callback_data="recipient_other", icon_custom_emoji_id="5323449209901326661")],
                [InlineKeyboardButton(text="назад", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
            ])
            return await render_screen(callback, "у вас не установлен @username. выберите 'другому' и введите ссылку.", kb)
        await state.update_data(recipient=f"@{username}")
        await choose_payment_method(callback, state, callback.from_user.id)
    else:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(callback, "введите @username получателя (например: @durov):", kb)
        await state.set_state(Order.recipient)

@dp.message(Order.recipient)
async def process_custom_recipient(message: types.Message, state: FSMContext):
    await message.delete()
    if not USERNAME_RE.match((message.text or "").strip()):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "введите корректный @username (5–32 символа: латиница, цифры, _), например @durov", kb)
    await state.update_data(recipient=message.text.strip())
    await choose_payment_method(message, state, message.from_user.id)

def remember_pay_method(user_id: int, method):
    if method:
        db_query("UPDATE users SET last_pay_method = ? WHERE user_id = ?", (method, user_id), commit=True)

def payment_method_rows(user_id: int, balance: float, price: float, cb, mix_cb: str | None = None) -> list:
    """кнопки способов оплаты; способ, которым человек платил в прошлый раз, — первым и зеленым (по умолчанию СБП).
    баланса не хватает на весь заказ — первой кнопкой «баланс + доплатить» (mix_cb)"""
    money, card = "5323467815699655644", "5323799404354776679"
    items = []
    if balance >= price:
        items.append(("internal", f"списать с баланса ({balance:.2f} руб.)", money))
    items += [("sbp", "оплатить через СБП", money), ("bank_card", "оплатить картой РФ", card)]
    if PLATEGA_ENABLED:
        items.append(("platega_crypto", "оплатить криптой", money))
    if PLATEGA_CARD_ENABLED:
        items.append(("platega_card", "иностранной картой", card))
    if CRYPTOBOT_ENABLED:
        items.append(("cryptobot", "оплатить через cryptobot", money))
    row = db_query("SELECT last_pay_method FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    last = row[0] if row and row[0] else None
    fav = last if last in [m for m, _, _ in items] else "sbp"
    items.sort(key=lambda x: x[0] != fav)   # стабильная сортировка: любимый — наверх, остальные в прежнем порядке
    rows = []
    split = balance_split(balance, price) if mix_cb else None
    if split:
        rows.append([InlineKeyboardButton(text=f"баланс {split[0]:.2f} + доплатить {split[1]:.2f} руб.", callback_data=mix_cb, icon_custom_emoji_id="5323785381286554819")])
    for m, text, icon in items:
        rows.append([InlineKeyboardButton(text=text, callback_data=cb(m), icon_custom_emoji_id=icon, **({"style": "success"} if m == fav else {}))])
    return rows

async def choose_payment_method(event, state: FSMContext, user_id: int, track_step: bool = True):
    if track_step:
        track(user_id, "recipient")
    data = await state.get_data()
    amount = data.get('amount')
    user = get_user(user_id)
    balance = user[2] if user else 0
    discount, discount_src_label = current_discount_info(user_id, amount)
    
    current_star_cost_ton = get_star_cost_ton_db()
    ton_rub_rate = await price_rate_rub()
    price_rub = (amount * (current_star_cost_ton * ton_rub_rate) * (1 + (get_markup_percent(user_id) / 100.0)) if ton_rub_rate > 0 else amount * await get_dynamic_star_price()) * volume_factor(amount, user_id)
    
    discount_txt = ""
    if discount > 0: 
        price_rub *= (1 - discount / 100.0)
        discount_txt = f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> применена скидка: {discount:g}%{(' (' + str(discount_src_label) + ')') if discount_src_label else ''}\n"

    await state.update_data(final_price=price_rub, use_balance=False)
    
    kb_buttons = payment_method_rows(user_id, balance, price_rub, lambda m: "pay_internal" if m == "internal" else f"pay_yoo_{m}", mix_cb="pay_mix")
    kb_buttons.append([InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")])
    
    text = (
        f"<b>подтверждение заказа</b>\n\n"
        f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> получатель: {html.escape(data['recipient'])}\n"
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> количество: {amount} ⭐\n"
        f"{discount_txt}"
        f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> к оплате: {price_rub:.2f} руб.\n\n"
        "выберите способ оплаты:"
    )
    await render_screen(event, text, InlineKeyboardMarkup(inline_keyboard=kb_buttons))

async def mix_methods_screen(callback: types.CallbackQuery, price: float, what: str, cb, back_cb: str):
    """«баланс + доплата»: сколько спишется и чем доплатить остаток"""
    user = get_user(callback.from_user.id)
    split = balance_split(user[2] if user else 0, price)
    if not split:
        return await callback.answer("баланс изменился — выберите способ оплаты заново", show_alert=True)
    rows = payment_method_rows(callback.from_user.id, 0, split[1], cb)
    rows.append([InlineKeyboardButton(text="без баланса", callback_data=back_cb, icon_custom_emoji_id="5323458882167676451")])
    text = (f"<b>оплата балансом + доплата</b>\n\n"
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> {what}\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> цена: {price:.2f} руб.\n"
            f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> с баланса: {split[0]:.2f} руб. (спишется после оплаты)\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> доплатить: <b>{split[1]:.2f} руб.</b>\n\n"
            "выберите способ доплаты:")
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data == "pay_mix")
async def process_pay_mix(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if 'final_price' not in data or 'amount' not in data or 'recipient' not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    track(callback.from_user.id, "pay_method", "mix")
    await state.update_data(use_balance=True)
    await mix_methods_screen(callback, data['final_price'], f"{data['amount']} ⭐ для {html.escape(data['recipient'])}", lambda m: f"pay_yoo_{m}", "pay_nomix")

@dp.callback_query(F.data == "pay_nomix")
async def process_pay_nomix(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if 'amount' not in data or 'recipient' not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    await choose_payment_method(callback, state, callback.from_user.id, track_step=False)

@dp.callback_query(F.data == "pay_internal")
async def process_pay_internal(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    track(callback.from_user.id, "pay_method", "balance")
    data = await state.get_data()
    if 'final_price' not in data or 'amount' not in data or 'recipient' not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
        
    if not await check_subscription(callback.from_user.id):
        create_sub_check(callback.from_user.id, data['amount'], data['final_price'], data['recipient'], "stars")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="подписаться на канал", url=CHANNEL_URL, icon_custom_emoji_id="5323575945796298626")],
            [InlineKeyboardButton(text="проверить подписку", callback_data="check_sub_internal", icon_custom_emoji_id="5323615283401763691")],
            [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
        ])
        text = (
            "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>для покупки звезд необходимо подписаться на наш новостной канал!</b>\n\n"
            "подпишитесь по кнопке ниже — бот сам заметит подписку и продолжит. если не продолжил, нажмите «проверить подписку»."
        )
        return register_sub_gate(callback, await render_screen(callback, text, kb), "internal")

    await execute_internal_payment(callback, state, data)

@dp.callback_query(F.data == "check_sub_internal")
async def check_sub_internal_handler(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    if not await check_subscription(callback.from_user.id):
        return await callback.answer("вы еще не подписались на канал!", show_alert=True)
        
    pass_sub_check(callback.from_user.id)
    
    data = await state.get_data()
    if 'final_price' not in data or 'amount' not in data or 'recipient' not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
        
    await execute_internal_payment(callback, state, data)

async def execute_internal_payment(callback: types.CallbackQuery, state: FSMContext, data: dict):
    user = get_user(callback.from_user.id)
    if not user or user[2] < data['final_price']: 
        return await callback.answer("недостаточно средств на балансе!", show_alert=True)
        
    prev_discount = user[8] if len(user) > 8 and user[8] else 0
    prev_discount_exp = discount_expires_at(callback.from_user.id)
    pay_click_ts = time.time()
    eff_pct, eff_src = current_discount_info(callback.from_user.id, data['amount'])
    flash_wins = bool(eff_src and str(eff_src).startswith("акция"))  # скидка по акции не «сжигает» личную скидку
    track(callback.from_user.id, "invoice", "balance"); track(callback.from_user.id, "paid", "balance")
    remember_pay_method(callback.from_user.id, "internal")
    if flash_wins:
        balance_change(callback.from_user.id, -data['final_price'], "purchase", f"{data['amount']} ⭐ для {data['recipient']}")
    else:
        balance_change(callback.from_user.id, -data['final_price'], "purchase", f"{data['amount']} ⭐ для {data['recipient']}")
        if eff_pct:   # сгорает только скидка, которая применилась (условная «от 300 ⭐» на мелком заказе остается)
            db_query("UPDATE users SET discount = 0 WHERE user_id = ?", (callback.from_user.id,), commit=True)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    notice = asyncio.create_task(render_screen(callback, progress_text(order_what("stars", data['amount'], data['recipient']), 3, "оплата с баланса получена — отправляем", sending_note("stars")), kb))
    await execute_star_delivery(callback, data, callback.from_user.id, data['final_price'], refund_discount=prev_discount, refund_discount_exp=prev_discount_exp, notice=notice, discount_src=eff_src, paid_ts=pay_click_ts, applied_pct=eff_pct, applied_src=eff_src)
    await state.clear()

@dp.callback_query(F.data.startswith("pay_yoo_"))
async def process_pay_yookassa(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    track(callback.from_user.id, "pay_method", callback.data.replace("pay_yoo_", ""))
    data = await state.get_data()
    if 'final_price' not in data or 'amount' not in data or 'recipient' not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
        
    pay_method = callback.data.replace("pay_yoo_", "") 
    if not pay_method_ok(pay_method):
        return await callback.answer("этот способ оплаты недоступен", show_alert=True)
    await state.update_data(pay_method=pay_method)
    
    if not await check_subscription(callback.from_user.id):
        create_sub_check(callback.from_user.id, data['amount'], data['final_price'], data['recipient'], "stars")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="подписаться на канал", url=CHANNEL_URL, icon_custom_emoji_id="5323575945796298626")],
            [InlineKeyboardButton(text="проверить подписку", callback_data="check_sub_yoo", icon_custom_emoji_id="5323615283401763691")],
            [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
        ])
        text = (
            "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>для перехода к оплате необходимо подписаться на наш новостной канал!</b>\n\n"
            "подпишитесь по кнопке ниже — бот сам заметит подписку и продолжит. если не продолжил, нажмите «проверить подписку»."
        )
        return register_sub_gate(callback, await render_screen(callback, text, kb), "yoo")
        
    await execute_yoo_payment_creation(callback, state, data, pay_method)

@dp.callback_query(F.data == "check_sub_yoo")
async def check_sub_yoo_handler(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    if not await check_subscription(callback.from_user.id):
        return await callback.answer("вы еще не подписались на канал!", show_alert=True)
        
    pass_sub_check(callback.from_user.id)
    
    data = await state.get_data()
    if 'final_price' not in data or 'amount' not in data or 'recipient' not in data or 'pay_method' not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
        
    await execute_yoo_payment_creation(callback, state, data, data['pay_method'])

async def execute_yoo_payment_creation(event, state: FSMContext, data: dict, pay_method: str, user_id: int = None):
    if user_id is None:
        user_id = event.from_user.id
    price_rub = data['final_price']
    split = balance_split((get_user(user_id) or [0, 0, 0])[2], price_rub) if data.get('use_balance') else None
    bp, invoice_rub = split if split else (0.0, price_rub)
    
    try:
        payment = await create_yookassa_payment(invoice_rub, "", pay_method, user_id=user_id)
    except Exception as e:
        logging.error(f"не удалось создать счет ({pay_method}): {e}")
        kb_err = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(event, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> не удалось создать счет. попробуйте другой способ оплаты или повторите позже.", kb_err, anim=False)
        return
    
    btn_text = {"bank_card": "оплатить картой", "platega_crypto": "оплатить криптой", "platega_card": "оплатить иностранной картой", "cryptobot": "оплатить через cryptobot"}.get(pay_method, "оплатить через СБП")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=btn_text, url=payment.confirmation.confirmation_url, **({"style": "success"} if pay_method == "sbp" else {}), icon_custom_emoji_id="5323467815699655644")],
        [InlineKeyboardButton(text="проверить оплату", callback_data="check_payment", icon_custom_emoji_id="5323479888852727676")],
        [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]
    ])
    text = (
        f"<b>счет сформирован</b>\n{progress_bar(1)} <b>ожидаем оплату</b>\n\n"
        f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> получатель: {html.escape(data['recipient'])}\n"
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> количество: {data['amount']} ⭐\n"
        + (f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> с баланса: {bp:.2f} руб. (спишется после оплаты)\n" if bp else "") +
        f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> к оплате: {invoice_rub:.2f} руб." + (f" (<b>{payment.crypto_label}</b>)" if getattr(payment, "crypto_label", None) else "") + "\n\n"
        f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <i>звезды отправятся автоматически сразу после оплаты!</i>"
    )
    sent_msg = await render_screen(event, text, kb)
    
    chat_id = sent_msg.chat.id if sent_msg else user_id
    msg_id = sent_msg.message_id if sent_msg else 0
    
    track(user_id, "invoice", pay_method)
    d_pct, d_src = current_discount_info(user_id, data['amount'])
    db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id, discount_pct, discount_src, pay_method, balance_part) VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, 0, ?, ?, ?, ?, ?, ?)",
             (payment.id, user_id, invoice_rub, data['amount'], data['recipient'], "stars", int(time.time()), chat_id, msg_id, d_pct or None, d_src, pay_method, bp), commit=True)
    order_stamp_price(payment.id, user_id, int(data['amount']))
    await state.clear()

@dp.callback_query(F.data == "check_payment")
async def process_check_payment(callback: types.CallbackQuery):
    pending = db_query("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id FROM orders WHERE user_id = ? AND status = 'pending' ORDER BY created_at DESC LIMIT 1", (callback.from_user.id,), fetchone=True)
    if not pending: return await callback.answer("активных неоплаченных счетов не найдено (возможно, заказ уже автоматически обработан).", show_alert=True)
        
    payment = await check_yookassa_payment(pending[1])
    if payment.status == "succeeded":
        await process_successful_order(pending, payment_paid_ts(payment))
    else:
        await callback.answer("оплата еще не поступила. как только вы оплатите, бот автоматически выдаст звезды!", show_alert=True)

@_deliver_guard
async def execute_star_delivery(event, data: dict, buyer_id: int, price_rub: float, refund_discount: float | None = None, refund_discount_exp: int | None = None, notice=None, discount_src: str | None = None, paid_ts: float | None = None, applied_pct=None, applied_src=None):
    """refund_discount не None — заказ оплачен с баланса: при сбое fragment деньги (и скидка) возвращаются"""
    user_before = get_user(buyer_id)
    buyer_uname = html.escape(str(user_before[1])) if user_before and user_before[1] else "без юзернейма"
    is_first_purchase = user_before and user_before[3] == 0
    paid_ts = paid_ts or time.time()
    log_pct = applied_pct if applied_pct is not None else refund_discount
    log_src = applied_src if applied_pct is not None else discount_src
    
    ctx = {}
    gift_n = take_bonus_stars(buyer_id)   # приз рулетки «+N ⭐ к следующей покупке»
    success = await issue_stars_via_fragment(data['recipient'], int(data['amount']) + gift_n, ctx)
    if not success and gift_n and not ctx.get("ambiguous"):
        give_bonus_stars(buyer_id, gift_n)
    if notice is not None:
        await notice  # «оплата успешна» должна отрисоваться раньше итогового экрана
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    
    if success:
        deliver_sec = time.time() - paid_ts
        db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient, tx_hash, paid_at, deliver_sec, discount_pct, discount_src) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (buyer_id, price_rub, data['amount'], int(time.time()), data['recipient'], ctx.get("tx_hash"), int(paid_ts), round(deliver_sec, 1), log_pct or None, log_src), commit=True)
        tx_paid_from_balance(buyer_id, price_rub)   # execute_star_delivery — только оплата с баланса (бот и мини-апп)
        tx_set_bonus(buyer_id, gift_n)
        try:   # сообщение клиенту — сразу после записи продажи: статистика, серия и логи не должны его задерживать
            await render_screen(event, f"{PROG_DONE}\n\n<tg-emoji emoji-id='5323425394307671313'>✉️</tg-emoji> {data['amount']} звезд успешно отправлены на аккаунт {html.escape(data['recipient'])}!" + bonus_stars_line(gift_n) + delivery_time_line(deliver_sec) + savings_line(int(data['amount']), price_rub, buyer_id), kb)
        except Exception as e:
            logging.warning(f"сообщение о выдаче не отправлено: {e}")
        ref_id, bonus = update_user_stats(buyer_id, price_rub, data['amount'])
        await register_purchase_day(buyer_id)
        track(buyer_id, "delivered", via="miniapp" if event is None else None)
        asyncio.create_task(check_surge())
        asyncio.create_task(ask_review(buyer_id, via="miniapp" if event is None else "bot"))
        
        log_text = sale_log_text("<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji>", f"{data['amount']} звезд" + (f" + {gift_n} бонусных (рулетка)" if gift_n else ""), data['recipient'], price_rub, buyer_id, buyer_uname,
                                 PAY_LABELS["internal"], "miniapp" if event is None else "bot", discount_log_line(price_rub, log_pct, log_src), is_first_purchase, deliver_sec)
        attach_purchase_log(buyer_id, await log_to_group(log_text, TOPIC_BUY), log_text)

        if bonus > 0:
            ref_u = get_user(ref_id)
            ref_uname = html.escape(str(ref_u[1])) if ref_u and ref_u[1] else "без юзернейма"
            await log_to_group(f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> начислен реф. бонус: {bonus:.2f} руб. юзеру id: {ref_id} ({ref_uname})\n<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> баланс юзера: {(ref_u[2] if ref_u else 0):.2f} руб.", TOPIC_REF)
            try: await bot.send_message(ref_id, f"<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> ваш реферал {referee_label(buyer_id, user_before and user_before[1])} купил звезды! вам начислено <b>{bonus:.2f} руб.</b> на баланс.")
            except: pass

        if is_first_purchase:
            await send_first_purchase_gift(buyer_id, buyer_uname)
            
        await check_wallet_and_adjust_markup()
        return True

    fail_info = f"{data['amount']} звезд для {html.escape(data['recipient'])} (покупатель id: {buyer_id} / {buyer_uname})"
    err_txt = html.escape(str(ctx.get("err", "fragment вернул неуспех"))[:200])
    if refund_discount is None:
        await render_screen(event, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка fragment. звезды не отправлены. обратитесь в поддержку.", kb)
        await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка выдачи fragment: {fail_info}. требуется ручной возврат!", TOPIC_MAIN)
    elif ctx.get("ambiguous"):
        # таймаут очереди или ответа: звезды могли дойти — автоматически не возвращаем, чтобы не отдать деньги дважды
        await render_screen(event, "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> fragment долго отвечает. мы проверяем, дошли ли звезды, и вернем деньги, если нет. напишите в поддержку, если вопрос не решится.", kb)
        await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch таймаут fragment при оплате с баланса: {fail_info}. деньги списаны и НЕ возвращены — проверьте, дошли ли звезды, и верните вручную.", TOPIC_MAIN)
    else:
        balance_change(buyer_id, price_rub, "refund", f"сбой выдачи: {data['amount']} ⭐ для {data['recipient']}")
        db_query("UPDATE users SET discount = ?, discount_expires = ? WHERE user_id = ?", (refund_discount, refund_discount_exp, buyer_id), commit=True)
        await render_screen(event, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка fragment. звезды не отправлены, но деньги ({price_rub:.2f} руб.) уже вернулись на ваш баланс — попробуйте позже.", kb)
        await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка выдачи fragment при оплате с баланса: {fail_info}.\nпричина: <code>{err_txt}</code>\n<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> {price_rub:.2f} руб. автоматически возвращены на баланс.", TOPIC_MAIN)
    return False

# --- telegram premium (3 / 6 / 12 месяцев): цена = fragment * курс * (1 + PREMIUM_MARKUP); скидки и реферальный бонус не применяются ---

PREMIUM_MONTHS = (3, 6, 12)
PREMIUM_MARKUP = 10.0   # наценка на premium, % (меняется в «настройках»)
PREMIUM_NAMES = {3: "3 месяца", 6: "6 месяцев", 12: "12 месяцев"}

def premium_ton(months: int) -> float:
    return float(_setting(f"premium_ton_{months}", 0) or 0)

async def premium_price_rub(months: int, uid=None):
    """цена premium для клиента в рублях (целые, округление вверх); None — цена fragment еще неизвестна"""
    ton = premium_ton(months)
    if ton <= 0:
        await refresh_fragment_price()
        ton = premium_ton(months)
    ton_rub = await price_rate_rub()
    if ton <= 0 or ton_rub <= 0:
        return None
    fee = await get_network_fee_ton()
    mk = pb_our_markup() if in_pb() else 0.0 if at_cost(uid) else PREMIUM_MARKUP   # партнерский бот — фиксированная; владелец — по себестоимости
    return float(math.ceil((ton + fee) * ton_rub * (1 + mk / 100.0) * pb_mult()))   # pb_mult — наценка партнерского бота (вне его — 1)

async def premium_eligible(username: str):
    """(можно ли подарить premium этому @username, причина). при сбое проверки не блокируем покупку"""
    try:
        clean = username.replace("https://t.me/", "").replace("t.me/", "").strip().lstrip("@")
        r = await asyncio.to_thread(fragment_client.check_premium_eligibility, clean)
        if r.get("eligible"):
            return True, ""
        return False, str(r.get("reason") or "")
    except Exception as e:
        logging.warning(f"проверка premium для {username}: {e}")
        return True, ""

async def find_premium_payment(months: int, t_from: float, wait: float = 0.0, **kw):
    return await find_wallet_payment(premium_ton(months), t_from, wait, **kw)

async def find_stars_payment(stars: int, t_from: float, wait: float = 0.0, **kw):
    return await find_wallet_payment(stars * get_star_cost_ton_db(), t_from, wait, **kw)

def used_tx_hashes() -> set:
    """хэши транзакций кошелька, уже привязанные к выдаче: продажи grace и выдачи API-партнеров (api_partners.py).
    поиск оплаты по кошельку и проставление хэшей не должны «присвоить» чужую отправку"""
    out = {r[0] for r in db_query("SELECT tx_hash FROM transactions WHERE tx_hash IS NOT NULL AND tx_hash != ''", fetchall=True)}
    try:
        out |= {r[0] for r in db_query("SELECT tx_hash FROM api_orders WHERE tx_hash IS NOT NULL AND tx_hash != ''", fetchall=True)}
    except sqlite3.OperationalError:
        pass   # таблицы еще нет (до первого запуска api_partners)
    return out

async def find_wallet_payment(est: float, t_from: float, wait: float = 0.0, t_to: float | None = None, min_age: float = 0, limit: int = 30):
    """исходящая транзакция кошелька на сумму est TON (±8%) после t_from, которой еще нет ни в одной выдаче: (время, TON, hash) или None.
    wait — сколько секунд еще подождать, если транзакции пока не видно; t_to — не позже этого времени;
    min_age — транзакция не моложе N секунд (чтобы обычные выдачи успели привязать к себе свои хэши)"""
    if est <= 0:
        return None
    deadline = time.time() + wait
    while True:
        used = used_tx_hashes()
        newest = time.time() - min_age
        cands = [(ts, val / 1e9, h) for ts, val, h in await fetch_wallet_out_txs(limit)
                 if t_from - 5 <= ts <= min(newest, t_to if t_to is not None else newest) and h not in used and abs(val / 1e9 - est) / est <= 0.08]
        if cands:
            return min(cands)
        if time.time() >= deadline:
            return None
        await asyncio.sleep(5)

async def record_premium_cost(months: int, result=None, free: bool = False, *, tx_hash: str | None = None):
    return await _record_fragment_cost(0, premium_ton(months), result, free, tx_hash)

async def issue_premium_via_fragment(username: str, months: int, ctx: dict | None = None, _try: int = 0, free: bool = False):
    global KYC_ACTIVE
    t_call = time.time()
    t_start = t_call
    try:
        clean = username.replace("https://t.me/", "").replace("t.me/", "").strip()
        if not clean.startswith("@"):
            clean = f"@{clean}"
        raw_seed = FRAGMENT_SEED.strip().strip("'").strip('"')
        seed_base64 = base64.b64encode(raw_seed.encode("utf-8")).decode("utf-8")
        logging.info(f"Отправка во Fragment premium: username='{clean}', months={months}")
        kw = dict(username=clean, duration=int(months), seed=seed_base64, payment_method="ton",
                  **({"cookies": FRAGMENT_COOKIES, "local_storage": FRAGMENT_LOCAL_STORAGE} if KYC_ACTIVE else {}))
        t_start = time.time()
        result = None
        via_api = False
        if fragment_direct_on():
            try:
                result = await direct_buy("premium", clean, int(months), premium_ton(months))
            except WalletEmpty as we:
                await wallet_empty_fail(f"premium {months} мес. для {clean}", ctx, str(we))
                return False
        if result is None:
            via_api = True
            result = await asyncio.to_thread(lambda: fragment_client_premium.buy_premium(**kw))
        if ctx is not None:
            ctx["sec"] = time.time() - t_start
        if not getattr(result, "success", False):
            err_msg = getattr(result, "error", None) or "неизвестная ошибка fragment"
            logging.error(f"Fragment вернул ошибку при покупке premium: {err_msg}")
            log_fragment_attempt(False, "заказ отклонен fragment", time.time() - t_start, str(err_msg))
            if fragment_transient(err_msg) == "busy" and _try < FRAG_RETRIES:
                await asyncio.sleep(8)
                return await issue_premium_via_fragment(username, months, ctx, _try + 1, free)
            if ctx is not None:
                ctx["err_text"] = str(err_msg)
            return False
        h = getattr(result, "transaction_hash", None) or await find_wallet_tx_hash(t_call, time.time(), _to_float(getattr(result, "cost_ton", None)))
        if via_api and not h:   # «выдано» без перевода с кошелька не засчитываем (см. WalletEmpty)
            paid = await find_premium_payment(int(months), t_start - 5, wait=60, t_to=time.time() + 120)
            if paid:
                h = paid[2]
            else:
                logging.error(f"fragment-api: «выдано» premium {months} мес. для {clean}, но перевода с кошелька нет — не засчитываем")
                log_fragment_attempt(False, "fragment-api: «выдано» без перевода с кошелька", time.time() - t_start)
                if ctx is not None:
                    ctx["err_text"] = "fragment-api ответил «выдано», но перевода с кошелька нет"
                    ctx["ambiguous"] = True
                return False
        log_fragment_attempt(True, "ok", time.time() - t_start)
        if ctx is not None:
            ctx["tx_hash"] = h
            ctx["cost_ton"] = _to_float(getattr(result, "cost_ton", None))
        schedule_fragment_cost(record_premium_cost(months, result, free, tx_hash=h), ctx, free)
        return True
    except Exception as e:
        logging.error(f"Критическая ошибка fragment api (premium): {e}")
        if KYC_ACTIVE and getattr(e, "error_code", "") in ("INVALID_COOKIES", "INVALID_FRAGMENT_COOKIES", "INVALID_FRAGMENT_LOCAL_STORAGE"):
            KYC_ACTIVE = False
            await refresh_fragment_price()
            await log_to_group(
                f"<tg-emoji emoji-id='5321324858947184957'>❤️</tg-emoji> @cakewatch <b>куки fragment (KYC) устарели</b>\n\n"
                f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> покупки временно идут без KYC (комиссия 0.25%). обновите FRAGMENT_COOKIES в .env и перезапустите бота.\n"
                f"причина: <code>{html.escape(str(e)[:200])}</code>", TOPIC_MAIN)
            return await issue_premium_via_fragment(username, months, ctx, _try, free)
        tk = fragment_transient(e)
        if tk and _try < FRAG_RETRIES:
            log_fragment_attempt(False, fragment_error_kind(e), time.time() - t_call, str(e))
            if tk == "conn":
                paid = await find_premium_payment(months, t_call - 5, wait=90, t_to=t_call + 300)
                if paid:
                    if ctx is not None:
                        ctx["tx_hash"], ctx["from_wallet"], ctx["cost_ton"] = paid[2], True, paid[1]
                    log_fragment_attempt(True, "ok (подтверждено по кошельку после обрыва)", time.time() - t_call)
                    schedule_fragment_cost(record_premium_cost(months, SimpleNamespace(cost_ton=paid[1], transaction_hash=paid[2]), free), ctx, free)
                    return True
            logging.warning(f"временная ошибка fragment premium ({tk}): {e} — повтор {_try + 1}/{FRAG_RETRIES}")
            await asyncio.sleep(8 if tk == "busy" else 3)
            return await issue_premium_via_fragment(username, months, ctx, _try + 1, free)
        if isinstance(e, (requests.exceptions.ReadTimeout, QueueTimeoutError)):
            # запрос ушел, а ответа нет (или прямой перевод отправлен, но не подтвердился): покупка могла пройти. сверяемся с кошельком, а не считаем сбоем
            paid = await find_premium_payment(months, t_start, wait=90)
            if paid:
                logging.warning(f"premium {months} мес. для {username}: ответ fragment не пришел, но в кошельке есть оплата {paid[1]:.4f} TON ({paid[2][:12]}) — считаем выданным")
                if ctx is not None:
                    ctx["tx_hash"], ctx["cost_ton"] = paid[2], paid[1]
                    ctx["from_wallet"] = True
                log_fragment_attempt(True, "ok (подтверждено по кошельку после таймаута)", time.time() - t_start, str(e)[:120])
                schedule_fragment_cost(record_premium_cost(months, SimpleNamespace(cost_ton=paid[1], transaction_hash=paid[2]), free), ctx, free)
                return True
            if ctx is not None:
                ctx["ambiguous"] = True
        if ctx is not None:
            ctx["err"] = e
            ctx["err_text"] = str(e)
        log_fragment_attempt(False, fragment_error_kind(e), time.time() - t_call, str(e))
        kind = fragment_outage_kind(e)
        if kind and not (ctx or {}).get("ambiguous"):
            await pause_fragment(kind, str(e))
        return False

def update_user_stats_premium(user_id: int, amount_rub: float):
    """покупка premium считается покупкой, но без реферального бонуса и без звезд"""
    db_query("UPDATE users SET orders_count = orders_count + 1, total_spent = total_spent + ? WHERE user_id = ?", (amount_rub, user_id), commit=True)

async def stars_sale_log(buyer_id: int, amount_rub: float, stars: int, recipient: str, method: str, src: str, disc_pct, disc_src, is_first: bool):
    """лог продажи звезд в топик покупок (для ручной выдачи из проблемных заказов); запоминает сообщение у последней транзакции покупателя"""
    u = get_user(buyer_id)
    buyer_uname = html.escape(str(u[1])) if u and u[1] else "без юзернейма"
    log_text = sale_log_text("<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji>", f"{stars} звезд", recipient, amount_rub, buyer_id, buyer_uname,
                             method, src, discount_log_line(amount_rub, disc_pct, disc_src), is_first)
    attach_purchase_log(buyer_id, await log_to_group(log_text, TOPIC_BUY), log_text)

async def premium_sale_log(buyer_id: int, price: float, months: int, recipient: str, method: str, src: str, is_first: bool, sec: float | None = None):
    """лог продажи premium в топик покупок; запоминает сообщение у последней транзакции покупателя (для оценки)"""
    u = get_user(buyer_id)
    buyer_uname = html.escape(str(u[1])) if u and u[1] else "без юзернейма"
    plog = sale_log_text("<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji>", f"telegram premium на {PREMIUM_NAMES[months]}", recipient, price, buyer_id, buyer_uname, method, src, "", is_first, sec)
    attach_purchase_log(buyer_id, await log_to_group(plog, TOPIC_BUY), plog)

async def premium_finalize_success(buyer_id: int, price: float, months: int, recipient: str, fctx: dict, paid_ts: float, via: str, src: str = "bot", method: str | None = None, balance_rub: float = 0):
    """запись продажи premium: статистика, транзакция, лог, подарок за первую покупку. возвращает секунды от оплаты до выдачи"""
    user_before = get_user(buyer_id)
    buyer_uname = html.escape(str(user_before[1])) if user_before and user_before[1] else "без юзернейма"
    is_first = bool(user_before and user_before[3] == 0)
    update_user_stats_premium(buyer_id, price)
    track(buyer_id, "premium_delivered", via=src)
    deliver_sec = time.time() - paid_ts
    db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient, tx_hash, paid_at, deliver_sec, premium_months) VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?)",
             (buyer_id, price, int(time.time()), recipient, fctx.get("tx_hash"), int(paid_ts), round(deliver_sec, 1), months), commit=True)
    tx_paid_from_balance(buyer_id, balance_rub)
    await premium_sale_log(buyer_id, price, months, recipient, method or (PAY_LABELS["internal"] if "баланс" in via else "платежная система"), src, is_first, deliver_sec)
    if is_first:
        await send_first_purchase_gift(buyer_id, buyer_uname)
    await check_wallet_and_adjust_markup()
    return deliver_sec

def premium_done_text(months: int, recipient: str, deliver_sec: float) -> str:
    return (f"{PROG_DONE}\n\n<tg-emoji emoji-id='5323425394307671313'>✉️</tg-emoji> telegram premium на {PREMIUM_NAMES[months]} активирован для {html.escape(recipient)}!"
            + delivery_time_line(deliver_sec, "premium активирован"))

@_deliver_guard
async def execute_premium_delivery(event, data: dict, buyer_id: int, price: float, paid_ts: float, notice=None):
    """оплата premium с баланса: при сбое fragment деньги возвращаются на баланс"""
    months, recipient = data["prem_months"], data["prem_recipient"]
    fctx = {}
    ok = await issue_premium_via_fragment(recipient, months, fctx)
    if notice is not None:
        await notice
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    if ok:
        sec = await premium_finalize_success(buyer_id, price, months, recipient, fctx, paid_ts, "оплата с баланса", "miniapp" if event is None else "bot", balance_rub=price)
        asyncio.create_task(ask_review(buyer_id, via="miniapp" if event is None else "bot"))
        return await render_screen(event, premium_done_text(months, recipient, sec), kb)
    u = get_user(buyer_id)
    who = f"id: {buyer_id} / {html.escape(str(u[1])) if u and u[1] else 'без юзернейма'}"
    err = html.escape(str(fctx.get("err_text", "fragment вернул неуспех"))[:200])
    ambiguous = isinstance(fctx.get("err"), (QueueTimeoutError, requests.exceptions.Timeout))
    if ambiguous:
        await render_screen(event, "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> fragment долго отвечает. мы проверяем, активировался ли premium, и вернем деньги, если нет. напишите в поддержку, если вопрос не решится.", kb)
        await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch таймаут fragment при оплате premium с баланса: {PREMIUM_NAMES[months]} для {html.escape(recipient)} ({who}). деньги {price:.2f} руб. списаны и НЕ возвращены — проверьте и верните вручную.", TOPIC_MAIN)
        return
    balance_change(buyer_id, price, "refund", f"сбой выдачи: premium {months} мес.")
    await render_screen(event, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка fragment. premium не активирован, но деньги ({price:.2f} руб.) уже вернулись на ваш баланс — попробуйте позже.", kb)
    await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка выдачи premium при оплате с баланса: {PREMIUM_NAMES[months]} для {html.escape(recipient)} ({who}).\nпричина: <code>{err}</code>\n<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> {price:.2f} руб. автоматически возвращены на баланс.", TOPIC_MAIN)

async def process_premium_paid(oid: int, user_id: int, amount_rub: float, months: int, recipient: str, chat_id: int, msg_id: int, paid_ts: float, kb):
    """счет за premium оплачен через платежную систему — активируем"""
    what = order_what("premium", months, recipient)
    notice = asyncio.create_task(edit_or_send_screen(chat_id or user_id, msg_id, progress_text(what, 3, "оплата получена — подключаем premium", sending_note("premium")), kb))
    slow = asyncio.create_task(_slow_notice(chat_id or user_id, msg_id, what, kb))
    fctx = {}
    ok = await issue_premium_via_fragment(recipient, months, fctx)
    slow.cancel()
    await notice
    if ok:
        sec = await premium_finalize_success(user_id, amount_rub, months, recipient, fctx, paid_ts, "оплата через платежную систему", order_via(oid), order_pay_label(oid), balance_rub=order_balance_part(oid))
        db_query("UPDATE orders SET delivery_status = 'ok' WHERE id = ?", (oid,), commit=True)
        await edit_or_send_screen(chat_id or user_id, msg_id, premium_done_text(months, recipient, sec), kb)
        asyncio.create_task(ask_review(user_id, chat_id or user_id, via=order_via(oid)))
        logging.info(f"⏱ заказ premium #{oid}: от оплаты до выдачи {sec:.1f} с")
    else:
        u = get_user(user_id)
        db_query("UPDATE orders SET delivery_status = 'failed', fail_reason = ? WHERE id = ?", (str(fctx.get("err_text", ""))[:200], oid), commit=True)
        if fctx.get("ambiguous") or _fragment_requires_review(fctx.get("err_text")): mark_ambiguous(oid)
        if fctx.get("ambiguous"):
            await edit_or_send_screen(chat_id or user_id, msg_id, "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> fragment долго отвечает. мы проверяем, активировался ли premium — оплата не потеряна, напишем сразу, как разберемся.", kb)
            await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch таймаут fragment при выдаче premium: {PREMIUM_NAMES[months]} для {html.escape(recipient)} (покупатель id: {user_id}, заказ #{oid}). оплаты в кошельке не нашел — <b>не выдавайте повторно, пока не проверите кошелек и fragment</b> (кнопка «выдать повторно» сама проверит кошелек).", TOPIC_MAIN)
            return
        if fctx.get("wallet_empty"):
            await edit_or_send_screen(chat_id or user_id, msg_id, "<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> оплата получена, но выдача задерживается на нашей стороне. premium активируется автоматически, как только всё восстановится — обычно в течение часа. ничего делать не нужно, деньги не потеряются.", kb)
            await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch <b>заказ #{oid} (premium) не выдан — на кошельке не хватает TON</b>\n\n{PREMIUM_NAMES[months]} для {html.escape(recipient)} (покупатель id: {user_id}). пополните кошелёк — продажи включатся сами, заказ выдаст автоповтор.", TOPIC_MAIN)
            return
        await edit_or_send_screen(chat_id or user_id, msg_id, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка fragment. premium не активирован. обратитесь в поддержку.", kb)
        await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка выдачи premium: {PREMIUM_NAMES[months]} для {html.escape(recipient)} (покупатель id: {user_id} / {html.escape(str(u[1])) if u and u[1] else 'без юзернейма'}). заказ #{oid} попал в «проблемные заказы» — выдайте повторно или верните на баланс в админке.", TOPIC_MAIN)

# --- экраны premium ---

def _back_kb(cb: str = "start_menu", text: str = "назад") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=text, callback_data=cb, icon_custom_emoji_id="5323458882167676451")]])

@dp.callback_query(F.data == "premium_menu")
async def premium_menu(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    await state.clear()
    track(callback.from_user.id, "premium_open")
    prices = {m: await premium_price_rub(m, callback.from_user.id) for m in PREMIUM_MONTHS}
    if not all(prices.values()):
        return await render_screen(callback, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> цены на premium сейчас обновляются. попробуйте через минуту.", _back_kb(), anim=False)
    lines = "".join(f"• <b>{PREMIUM_NAMES[m]}</b> — {prices[m]:.0f} ₽\n" for m in PREMIUM_MONTHS)
    text = ("<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>telegram premium</b>\n\n"
            "подписка активируется на аккаунт по @username — входить в аккаунт и сообщать пароль не нужно. "
            "подключение происходит автоматически сразу после оплаты.\n\n"
            f"{lines}\n"
            "<i>скидки из рулетки и акций на premium не действуют.</i>")
    rows = [[InlineKeyboardButton(text=f"{PREMIUM_NAMES[m]} · {prices[m]:.0f} ₽", callback_data=f"prem_{m}", icon_custom_emoji_id="5323623654293023163")] for m in PREMIUM_MONTHS]
    rows.append([InlineKeyboardButton(text="назад", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^prem_(3|6|12)$"))
async def premium_pick(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    months = int(callback.data.split("_")[1])
    await state.update_data(prem_months=months)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="мне (на этот аккаунт)", callback_data="premr_self", icon_custom_emoji_id="5323623654293023163")],
        [InlineKeyboardButton(text="другому пользователю (@username)", callback_data="premr_other", icon_custom_emoji_id="5323449209901326661")],
        [InlineKeyboardButton(text="назад", callback_data="premium_menu", icon_custom_emoji_id="5323458882167676451")],
    ])
    await render_screen(callback, f"кому подключим premium на {PREMIUM_NAMES[months]}?", kb)

@dp.callback_query(F.data == "premr_self")
async def premium_recipient_self(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "prem_months" not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    username = callback.from_user.username
    if not username:
        return await callback.answer("у вас не установлен @username. выберите «другому пользователю» и введите его вручную.", show_alert=True)
    await callback.answer()
    await premium_check_and_choose(callback, state, f"@{username}")

@dp.callback_query(F.data == "premr_other")
async def premium_recipient_other(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if "prem_months" not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    await state.set_state(Order.prem_recipient)
    await render_screen(callback, "введите @username получателя (например: @durov):", _back_kb("premium_menu", "отмена"))

@dp.message(Order.prem_recipient)
async def premium_recipient_text(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    name = (message.text or "").strip()
    if not USERNAME_RE.match(name):
        return await render_screen(message, "введите корректный @username (5–32 символа: латиница, цифры, _), например @durov", _back_kb("premium_menu", "отмена"))
    await premium_check_and_choose(message, state, name)

async def premium_check_and_choose(event, state: FSMContext, recipient: str):
    ok, reason = await premium_eligible(recipient)
    if not ok:
        low = reason.lower()
        logging.info(f"premium: {recipient} не подходит: {reason}")
        if "not found" in low:
            why = f"аккаунт {html.escape(recipient)} не найден в telegram — проверьте написание @username."
        elif "already" in low:
            why = f"у аккаунта {html.escape(recipient)} уже есть активная подписка telegram premium — подключить еще одну нельзя."
        else:
            why = f"premium сейчас нельзя подключить на {html.escape(recipient)}: аккаунт не принимает подписку в подарок."
        text = f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> {why} выберите другого получателя."
        return await render_screen(event, text, _back_kb("premium_menu", "назад"), anim=False)
    await state.update_data(prem_recipient=recipient)
    await state.set_state(None)
    await premium_choose_payment(event, state, event.from_user.id)

async def premium_choose_payment(event, state: FSMContext, user_id: int):
    data = await state.get_data()
    months = data["prem_months"]
    price = await premium_price_rub(months, user_id)
    if not price:
        return await render_screen(event, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> цена premium сейчас обновляется. попробуйте через минуту.", _back_kb("premium_menu"), anim=False)
    await state.update_data(prem_price=price, prem_use_balance=False)
    user = get_user(user_id)
    balance = user[2] if user else 0
    rows = payment_method_rows(user_id, balance, price, lambda m: f"pprem_{m}", mix_cb="pmix_on")
    rows.append([InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")])
    text = (f"<b>подтверждение заказа</b>\n\n"
            f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> получатель: {html.escape(data['prem_recipient'])}\n"
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> telegram premium: {PREMIUM_NAMES[months]}\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> к оплате: {price:.2f} руб.\n\n"
            "выберите способ оплаты:")
    await render_screen(event, text, InlineKeyboardMarkup(inline_keyboard=rows))

def _prem_data_ok(data: dict) -> bool:
    return all(k in data for k in ("prem_months", "prem_recipient", "prem_price"))

@dp.callback_query(F.data == "pmix_on")
async def premium_pay_mix(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not _prem_data_ok(data):
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    track(callback.from_user.id, "premium_pay", "mix")
    await state.update_data(prem_use_balance=True)
    await mix_methods_screen(callback, data["prem_price"], f"telegram premium {PREMIUM_NAMES[data['prem_months']]} для {html.escape(data['prem_recipient'])}", lambda m: f"pprem_{m}", "pmix_off")

@dp.callback_query(F.data == "pmix_off")
async def premium_pay_nomix(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    if not _prem_data_ok(data):
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    await premium_choose_payment(callback, state, callback.from_user.id)

@dp.callback_query(F.data.startswith("pprem_"))
async def premium_pay(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    method = callback.data[len("pprem_"):]
    data = await state.get_data()
    if not _prem_data_ok(data):
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    if method != "internal" and not pay_method_ok(method):
        return await callback.answer("этот способ оплаты недоступен", show_alert=True)
    track(callback.from_user.id, "premium_pay", method)
    await state.update_data(prem_method=method)
    if not await check_subscription(callback.from_user.id):
        create_sub_check(callback.from_user.id, data["prem_months"], data["prem_price"], data["prem_recipient"], "premium")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="подписаться на канал", url=CHANNEL_URL, icon_custom_emoji_id="5323575945796298626")],
            [InlineKeyboardButton(text="проверить подписку", callback_data="check_sub_prem", icon_custom_emoji_id="5323615283401763691")],
            [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")],
        ])
        return register_sub_gate(callback, await render_screen(callback, "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>для покупки premium необходимо подписаться на наш новостной канал!</b>\n\nподпишитесь по кнопке ниже — бот сам заметит подписку и продолжит. если не продолжил, нажмите «проверить подписку».", kb), "prem")
    await premium_dispatch(callback, state, data, method)

@dp.callback_query(F.data == "check_sub_prem")
async def check_sub_prem(callback: types.CallbackQuery, state: FSMContext):
    if await deny_if_paused(callback):
        return
    if not await check_subscription(callback.from_user.id):
        return await callback.answer("вы еще не подписались на канал!", show_alert=True)
    pass_sub_check(callback.from_user.id)
    data = await state.get_data()
    if not _prem_data_ok(data) or "prem_method" not in data:
        return await callback.answer("время сессии истекло. пожалуйста, начните заново.", show_alert=True)
    await premium_dispatch(callback, state, data, data["prem_method"])

async def premium_dispatch(callback: types.CallbackQuery, state: FSMContext, data: dict, method: str):
    if method == "internal":
        await premium_pay_balance(callback, state, data)
    else:
        await premium_create_invoice(callback, state, data, method)

async def premium_pay_balance(callback: types.CallbackQuery, state: FSMContext, data: dict):
    uid = callback.from_user.id
    price = data["prem_price"]
    user = get_user(uid)
    if not user or user[2] < price:
        return await callback.answer("недостаточно средств на балансе!", show_alert=True)
    paid_ts = time.time()
    track(uid, "premium_paid", "balance")
    remember_pay_method(uid, "internal")
    balance_change(uid, -price, "purchase", f"premium {data['prem_months']} мес. для {data['prem_recipient']}")
    kb = _back_kb("start_menu", "в меню")
    notice = asyncio.create_task(render_screen(callback, progress_text(order_what("premium", data['prem_months'], data['prem_recipient']), 3, "оплата с баланса получена — подключаем premium", sending_note("premium")), kb))
    await state.clear()
    await execute_premium_delivery(callback, data, uid, price, paid_ts, notice)

async def premium_create_invoice(event, state: FSMContext, data: dict, pay_method: str):
    user_id = event.from_user.id
    price, months, recipient = data["prem_price"], data["prem_months"], data["prem_recipient"]
    split = balance_split((get_user(user_id) or [0, 0, 0])[2], price) if data.get("prem_use_balance") else None
    bp, invoice_rub = split if split else (0.0, price)
    try:
        payment = await create_yookassa_payment(invoice_rub, "", pay_method, user_id=user_id)
    except Exception as e:
        logging.error(f"не удалось создать счет premium ({pay_method}): {e}")
        return await render_screen(event, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> не удалось создать счет. попробуйте другой способ оплаты или повторите позже.", _back_kb("start_menu", "в меню"), anim=False)
    btn_text = {"bank_card": "оплатить картой", "platega_crypto": "оплатить криптой", "platega_card": "оплатить иностранной картой", "cryptobot": "оплатить через cryptobot"}.get(pay_method, "оплатить через СБП")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=btn_text, url=payment.confirmation.confirmation_url, **({"style": "success"} if pay_method == "sbp" else {}), icon_custom_emoji_id="5323467815699655644")],
        [InlineKeyboardButton(text="проверить оплату", callback_data="check_payment", icon_custom_emoji_id="5323479888852727676")],
        [InlineKeyboardButton(text="отмена", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")],
    ])
    text = (f"<b>счет сформирован</b>\n{progress_bar(1)} <b>ожидаем оплату</b>\n\n"
            f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> получатель: {html.escape(recipient)}\n"
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> telegram premium: {PREMIUM_NAMES[months]}\n"
            + (f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> с баланса: {bp:.2f} руб. (спишется после оплаты)\n" if bp else "") +
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> к оплате: {invoice_rub:.2f} руб." + (f" (<b>{payment.crypto_label}</b>)" if getattr(payment, "crypto_label", None) else "") + "\n\n"
            "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <i>premium подключится автоматически сразу после оплаты!</i>")
    sent = await render_screen(event, text, kb)
    chat_id = sent.chat.id if sent else user_id
    msg_id = sent.message_id if sent else 0
    track(user_id, "premium_invoice", pay_method)
    db_query("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id, pay_method, balance_part) VALUES (?, ?, ?, ?, ?, 'premium', 'pending', ?, 0, ?, ?, ?, ?)",
             (payment.id, user_id, invoice_rub, months, recipient, int(time.time()), chat_id, msg_id, pay_method, bp), commit=True)
    order_stamp_price(payment.id, user_id, months, premium=True)
    await state.clear()

# --- отзывы и рейтинг: после выдачи просим оценку 1–5, на главном экране «★ 4,9 · 312 отзывов» ---

class ReviewStates(StatesGroup):
    text = State()

REVIEWS_MIN_SHOW = 25        # рейтинг на главном показываем, когда отзывов хотя бы столько
_rev_cache = {"ts": 0.0, "val": (0.0, 0)}

def left_text(ts: float) -> str:
    """сколько осталось до момента — для клиентов вместо «до HH:MM по москве» (владелец, 22.10.2026): «10 минут», «2 часа», «3 дня»"""
    sec = max(0, ts - time.time())
    m = max(1, math.ceil(sec / 60))
    if m < 60:
        return f"{m} {ru_plural(m, 'минуту', 'минуты', 'минут')}"
    if sec < 36 * 3600:
        h = max(1, round(sec / 3600))
        return f"{h} {ru_plural(h, 'час', 'часа', 'часов')}"
    d = round(sec / 86400)
    return f"{d} {ru_plural(d, 'день', 'дня', 'дней')}"

def ru_plural(n: int, one: str, few: str, many: str) -> str:
    n = abs(n) % 100
    if 11 <= n <= 14: return many
    n %= 10
    return one if n == 1 else few if 2 <= n <= 4 else many

def reviews_summary() -> tuple[float, int]:
    """(средняя оценка, число оценок) без админов; кэш 60 с"""
    if time.time() - _rev_cache["ts"] < 60:
        return _rev_cache["val"]
    avg, n = db_query("SELECT COALESCE(AVG(rating), 0), COUNT(*) FROM reviews WHERE rating IS NOT NULL AND user_id NOT IN " + NOT_ADMIN, fetchone=True)
    _rev_cache.update(ts=time.time(), val=(float(avg), int(n)))
    return _rev_cache["val"]

DELIVERY_AVG_N = 10   # по скольким последним выдачам считаем среднее время для главного экрана
_dlv_cache = {"ts": 0.0, "val": None}

def delivery_avg_sec() -> float | None:
    """среднее время от оплаты до выдачи звезд по последним выдачам; None — данных мало. кэш 60 с"""
    if time.time() - _dlv_cache["ts"] < 60:
        return _dlv_cache["val"]
    rows = db_query("SELECT deliver_sec FROM transactions WHERE stars > 0 AND deliver_sec IS NOT NULL AND deliver_sec > 0 ORDER BY id DESC LIMIT ?", (DELIVERY_AVG_N,), fetchall=True)
    val = sum(r[0] for r in rows) / len(rows) if len(rows) >= 5 else None
    _dlv_cache.update(ts=time.time(), val=val)
    return val

def reviews_badge() -> str:
    """строка под главным экраном: рейтинг (когда оценок достаточно) и среднее время выдачи"""
    avg, n = reviews_summary()
    parts = []
    if n >= REVIEWS_MIN_SHOW:
        parts.append(f"★ {avg:.1f}".replace(".", ",") + f" · {n} {ru_plural(n, 'отзыв', 'отзыва', 'отзывов')}")
    dlv = delivery_avg_sec()
    if dlv:
        parts.append(f"выдача за {humanize_sec(dlv)}")
    return " · ".join(parts)

def _review_item(tx_id: int) -> str:
    r = db_query("SELECT stars, COALESCE(premium_months, 0), amount_rub, recipient FROM transactions WHERE id = ?", (tx_id,), fetchone=True)
    if not r:
        return "—"
    what = f"premium {r[1]} мес." if r[1] else f"{r[0]} ⭐"
    return f"{what} для {html.escape(str(r[3] or '—'))}, {r[2]:.2f} ₽"

def _rating_kb(tx_id: int) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=f"{n} ★", callback_data=f"rv_{tx_id}_{n}") for n in range(1, 6)]])

def review_offer(user_id: int):
    """оценка в мини-аппе: id транзакции, которую можно оценить сейчас (None — не надо спрашивать).
    повторный вызов для той же покупки возвращает тот же id, пока человек не поставил оценку"""
    tx = db_query("SELECT MAX(id) FROM transactions WHERE user_id = ?", (user_id,), fetchone=True)[0]
    if not tx:
        return None
    row = db_query("SELECT rating FROM reviews WHERE user_id = ? AND tx_id = ?", (user_id, tx), fetchone=True)
    if row is not None:
        return tx if not row[0] else None
    db_query("INSERT OR IGNORE INTO reviews (user_id, tx_id, created_at) VALUES (?, ?, ?)", (user_id, tx, int(time.time())), commit=True)
    return tx

async def rate_tx(user_id: int, tx: int, n: int):
    """сохранить оценку (мини-апп): те же записи в лог продажи и алерт на плохую оценку, что и в боте. возвращает текст ошибки или None"""
    row = db_query("SELECT id, user_id, rating FROM reviews WHERE tx_id = ?", (tx,), fetchone=True)
    if not row or row[1] != user_id:
        return "эта оценка недоступна"
    if row[2]:
        return "вы уже оценили эту покупку"
    if n not in (1, 2, 3, 4, 5):
        return "оценка — от 1 до 5"
    db_query("UPDATE reviews SET rating = ?, rated_at = ? WHERE id = ?", (n, int(time.time()), row[0]), commit=True)
    _rev_cache["ts"] = 0.0
    stars_line = "★" * n + "☆" * (5 - n)
    u = get_user(user_id)
    who = f"{user_id} ({html.escape(str(u[1])) if u and u[1] else 'без юзернейма'})"
    await append_purchase_log(tx, f"\n\n<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> оценка покупателя: {stars_line} ({n}/5), мини-апп")
    if n <= 3:
        await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch низкая оценка {n}/5 от {who}\nпокупка: {_review_item(tx)}", TOPIC_MAIN)
    return None

async def review_text_set(user_id: int, tx: int, txt: str):
    row = db_query("SELECT id, user_id, rating FROM reviews WHERE tx_id = ?", (tx,), fetchone=True)
    txt = (txt or "").strip()[:500]
    if not row or row[1] != user_id or not row[2]:
        return "отзыв недоступен"
    if not txt:
        return "напишите хотя бы пару слов"
    db_query("UPDATE reviews SET text = ? WHERE id = ?", (txt, row[0]), commit=True)
    u = get_user(user_id)
    who = f"{user_id} ({html.escape(str(u[1])) if u and u[1] else 'без юзернейма'})"
    await append_purchase_log(tx, f"\n<tg-emoji emoji-id='5323305508885539743'>🌬</tg-emoji> отзыв:<blockquote>{html.escape(txt)}</blockquote>")
    if row[2] <= 3:
        await log_to_group(f"<tg-emoji emoji-id='5323305508885539743'>🌬</tg-emoji> отзыв {row[2]}/5 от {who}:\n<blockquote>{html.escape(txt)}</blockquote>покупка: {_review_item(tx)}", TOPIC_MAIN)
    return None

REVIEW_MINIAPP_FALLBACK = 180

async def ask_review(user_id: int, chat_id: int | None = None, delay: float = 2.5, via: str = "bot"):
    """после успешной выдачи — отдельное сообщение с оценкой после каждого заказа.
    покупка из мини-аппа: сначала ждем экран «готово» (review_offer создает строку в reviews); если за 3 мин
    его не было (оплатил СБП в банке и не вернулся) — спрашиваем в чате"""
    if CUR_PB.get():   # партнерский бот: кнопок оценки в нем нет, оценку спрашивает экран «готово» мини-аппа
        return
    if via in ("miniapp", "site"):   # на сайте оценку тоже спрашивает экран «готово»
        delay = max(delay, REVIEW_MINIAPP_FALLBACK)
    try:
        await asyncio.sleep(delay)
        tx = db_query("SELECT MAX(id) FROM transactions WHERE user_id = ?", (user_id,), fetchone=True)[0]
        if not tx or db_query("SELECT 1 FROM reviews WHERE tx_id = ?", (tx,), fetchone=True):
            return
        db_query("INSERT OR IGNORE INTO reviews (user_id, tx_id, created_at) VALUES (?, ?, ?)", (user_id, tx, int(time.time())), commit=True)
        await bot.send_message(chat_id or user_id,
                               "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>как вам покупка?</b>\n"
                               "оцените от 1 до 5 — это займет секунду и поможет нам стать лучше.",
                               reply_markup=_rating_kb(tx))
    except Exception as e:
        logging.warning(f"ask_review {user_id}: {e}")

@dp.callback_query(F.data.regexp(r"^rv_\d+_[1-5]$"))
async def review_rate(callback: types.CallbackQuery, state: FSMContext):
    _, tx, n = callback.data.split("_")
    tx, n = int(tx), int(n)
    row = db_query("SELECT id, user_id, rating FROM reviews WHERE tx_id = ?", (tx,), fetchone=True)
    if not row or row[1] != callback.from_user.id:
        return await callback.answer("эта оценка недоступна", show_alert=True)
    if row[2]:
        return await callback.answer("вы уже оценили эту покупку, спасибо!", show_alert=True)
    db_query("UPDATE reviews SET rating = ?, rated_at = ? WHERE id = ?", (n, int(time.time()), row[0]), commit=True)
    _rev_cache["ts"] = 0.0
    await callback.answer()
    stars_line = "★" * n + "☆" * (5 - n)
    if n >= 4:
        text = f"<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> спасибо за оценку {stars_line}!\n\nхотите добавить пару слов? это необязательно."
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="написать отзыв", callback_data=f"rvt_{row[0]}", icon_custom_emoji_id="5323305508885539743")]])
    else:
        text = (f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> спасибо за честную оценку {stars_line}.\n\n"
                "напишите, что пошло не так — мы разберемся и ответим.")
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="написать, что не так", callback_data=f"rvt_{row[0]}", icon_custom_emoji_id="5323305508885539743")],
            [app_btn("поддержка", "support", "start_menu", "5323655978216893657")],
        ])
    try: await callback.message.edit_text(text, reply_markup=kb)
    except Exception: pass
    u = get_user(callback.from_user.id)
    who = f"{callback.from_user.id} ({html.escape(str(u[1])) if u and u[1] else 'без юзернейма'})"
    await append_purchase_log(tx, f"\n\n<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> оценка покупателя: {stars_line} ({n}/5)")
    if n <= 3:   # плохие оценки — отдельным алертом, на них нужно отреагировать
        await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch низкая оценка {n}/5 от {who}\nпокупка: {_review_item(tx)}", TOPIC_MAIN)

@dp.callback_query(F.data.regexp(r"^rvt_\d+$"))
async def review_text_start(callback: types.CallbackQuery, state: FSMContext):
    rid = int(callback.data.split("_")[1])
    row = db_query("SELECT user_id, rating FROM reviews WHERE id = ?", (rid,), fetchone=True)
    if not row or row[0] != callback.from_user.id or not row[1]:
        return await callback.answer("отзыв недоступен", show_alert=True)
    await state.set_state(ReviewStates.text)
    await state.update_data(review_id=rid)
    await callback.answer()
    try: await callback.message.edit_text("<tg-emoji emoji-id='5323305508885539743'>🌬</tg-emoji> напишите отзыв одним сообщением (до 500 символов):")
    except Exception: pass

@dp.message(ReviewStates.text)
async def review_text_save(message: types.Message, state: FSMContext):
    data = await state.get_data()
    await state.clear()
    txt = (message.text or "").strip()[:500]
    rid = data.get("review_id")
    row = db_query("SELECT user_id, rating, tx_id FROM reviews WHERE id = ?", (rid,), fetchone=True) if rid else None
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
    if not txt or not row or row[0] != message.from_user.id:
        return await message.answer("не получилось сохранить отзыв — нужен обычный текст.", reply_markup=kb)
    db_query("UPDATE reviews SET text = ? WHERE id = ?", (txt, rid), commit=True)
    await message.answer("<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> спасибо! отзыв сохранен." + (" мы разберемся и ответим вам." if row[1] <= 3 else ""), reply_markup=kb)
    u = get_user(message.from_user.id)
    who = f"{message.from_user.id} ({html.escape(str(u[1])) if u and u[1] else 'без юзернейма'})"
    await append_purchase_log(row[2], f"\n<tg-emoji emoji-id='5323305508885539743'>🌬</tg-emoji> отзыв:<blockquote>{html.escape(txt)}</blockquote>")
    if row[1] <= 3:
        await log_to_group(f"<tg-emoji emoji-id='5323305508885539743'>🌬</tg-emoji> отзыв {row[1]}/5 от {who}:\n<blockquote>{html.escape(txt)}</blockquote>покупка: {_review_item(row[2])}", TOPIC_MAIN)

# --- бэкап базы в ежедневный отчет ---

def _make_db_backup(path_gz: str):
    """консистентная копия sqlite (через backup api, без остановки бота) + gzip"""
    tmp = path_gz[:-3]
    src = sqlite3.connect("data/database.db")
    dst = sqlite3.connect(tmp)
    try:
        src.backup(dst)
    finally:
        dst.close(); src.close()
    with open(tmp, "rb") as fi, gzip.open(path_gz, "wb") as fo:
        shutil.copyfileobj(fi, fo)
    os.remove(tmp)

async def send_db_backup(day_label: str, caption: str | None = None) -> bool:
    """бэкап базы файлом в инфо; caption — подпись (отчет за день). True — файл отправлен"""
    if not LOG_GROUP_ID:
        return False
    path = f"/tmp/grace_db_{day_label}.db.gz"
    try:
        await asyncio.to_thread(_make_db_backup, path)
        doc = FSInputFile(path, filename=f"grace_db_{day_label}.db.gz")
        try:
            await bot.send_document(LOG_GROUP_ID, doc, caption=caption, message_thread_id=TOPIC_REPORTS)
        except Exception:
            await bot.send_document(LOG_GROUP_ID, FSInputFile(path, filename=f"grace_db_{day_label}.db.gz"), caption=caption)
        return True
    except Exception as e:
        logging.error(f"send_db_backup: {e}")
        await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch не удалось сделать бэкап базы: <code>{html.escape(str(e)[:200])}</code>", TOPIC_MAIN)
        return False
    finally:
        try: os.remove(path)
        except OSError: pass

# --- умные напоминания: по частоте покупок конкретного юзера ---

REMIND_HOURS = range(11, 22)   # шлем только днем по москве
DEFAULT_REMIND_DAYS = 14       # для тех, кто купил один раз
MAX_REMIND_LATE_DAYS = 14      # не будим давно ушедших

def purchase_interval_days(timestamps: list[int]) -> float:
    """типичный интервал между покупками: медиана по датам (в днях), 2..45; один заказ — DEFAULT_REMIND_DAYS"""
    days = sorted({datetime.datetime.fromtimestamp(t, MSK).date() for t in timestamps})
    if len(days) < 2:
        return DEFAULT_REMIND_DAYS
    gaps = sorted((b - a).days for a, b in zip(days, days[1:]))
    med = gaps[len(gaps) // 2]
    return float(min(45, max(2, med)))

async def _purchase_reminder_pass():
    now = int(time.time())
    if datetime.datetime.now(MSK).hour not in REMIND_HOURS:
        return
    pbc = CUR_PB.get()   # в партнерском боте — только его покупки, в grace — только покупки grace
    rows = db_query("SELECT user_id, created_at, stars FROM transactions WHERE stars > 0 AND " + ("pb_id = ?" if pbc else "pb_id IS NULL") + " ORDER BY created_at",
                    (pbc,) if pbc else (), fetchall=True)
    by_user: dict[int, list] = {}
    for uid, ts, stars in rows:
        by_user.setdefault(uid, []).append((ts, stars))
    sent = 0
    for uid, items in by_user.items():
        if sent >= 20:
            break
        last_ts, last_stars = items[-1]
        interval = purchase_interval_days([t for t, _ in items])
        due = last_ts + interval * 86400
        if now < due or now - due > MAX_REMIND_LATE_DAYS * 86400:
            continue
        if db_query("SELECT 1 FROM reminders WHERE user_id = ? AND for_purchase_ts = ?", (uid, last_ts), fetchone=True):
            continue
        if db_query("SELECT 1 FROM orders WHERE user_id = ? AND status = 'pending'", (uid,), fetchone=True):
            continue
        if block_reason(uid) is not None:
            continue
        db_query("INSERT OR REPLACE INTO reminders (user_id, for_purchase_ts, sent_at) VALUES (?, ?, ?)", (uid, last_ts, now), commit=True)
        user = get_user(uid)
        rows_kb = []
        if user and user[1] and str(user[1]).startswith("@"):
            rows_kb.append([InlineKeyboardButton(text=f"купить {last_stars}⭐ еще раз", callback_data="repeat_buy", icon_custom_emoji_id="5323490746530050167")])
        rows_kb.append([InlineKeyboardButton(text="купить звезды", callback_data="buy_menu", style="success", icon_custom_emoji_id="5323490746530050167")])
        n = int(interval)
        text = (f"<tg-emoji emoji-id='5323662583876594792'>❤️</tg-emoji> <b>пора пополнить звезды?</b>\n\n"
                + (f"вы обычно покупаете примерно раз в {n} дн." if len(items) > 1 else "вы покупали звезды у нас пару недель назад")
                + f" — последняя покупка была {(now - last_ts) // 86400} дн. назад ({last_stars} ⭐).\n"
                "цены обновляются каждые несколько секунд, актуальные — в главном меню.")
        if not notify_slot(uid):   # дневной лимит рекламных уведомлений
            continue
        try:
            await bot.send_message(uid, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=rows_kb))
            sent += 1
        except Exception as e:
            logging.info(f"напоминание {uid} не доставлено: {e}")
        await asyncio.sleep(0.1)
    if sent:
        logging.info(f"отправлено напоминаний о покупке: {sent}")

async def purchase_reminder_scheduler():
    while True:
        await asyncio.sleep(900)
        try:
            await _purchase_reminder_pass()
            await in_pbs(_purchase_reminder_pass)   # и в каждом партнерском боте — его люди, его таблицы
        except Exception as e:
            logging.error(f"purchase_reminder_scheduler error: {e}")

# --- статистика по промокодам ---

def tx_costs(stars: int, premium_months: int, bonus_stars: int, ts: int):
    """(себестоимость по курсу закупки, «как в цене» или None до 06.11) по записи star_costs этой выдачи (ближайшая по времени, ±180 с); None — записи нет"""
    r = db_query("SELECT cost_rub, cost_mkt_rub FROM star_costs WHERE stars = ? AND COALESCE(free, 0) = 0 AND created_at BETWEEN ? AND ? ORDER BY ABS(created_at - ?) LIMIT 1",
                 (0 if premium_months else int(stars or 0) + int(bonus_stars or 0), ts - 180, ts + 180, ts), fetchone=True)
    return (r[0], r[1]) if r else None

def tx_real_cost(stars: int, premium_months: int, bonus_stars: int, ts: int):
    """себестоимость продажи по записи star_costs этой выдачи (ближайшая по времени, ±180 с); None — записи нет (старые продажи)"""
    c = tx_costs(stars, premium_months, bonus_stars, ts)
    return c[0] if c else None

async def promo_stats(code: str) -> dict:
    """окупаемость промокода: что купили активировавшие его после активации. прибыль — по настоящей себестоимости каждой продажи
    (раньше была «звезды × текущая цена»: premium шел с нулевой себестоимостью и завышал прибыль в разы) минус рефбонусы за эти покупки"""
    rows = db_query("SELECT user_id, COALESCE(used_at, 0), COALESCE(is_new, 0) FROM promo_uses WHERE code = ?", (code,), fetchall=True)
    revenue = cost = bonuses = 0.0
    orders = buyers = est = 0
    unit_cost = await current_star_cost_rub()
    for uid, ts, _ in rows:
        txs = db_query("SELECT amount_rub, stars, COALESCE(premium_months, 0), COALESCE(bonus_stars, 0), created_at FROM transactions WHERE user_id = ? AND created_at >= ?", (uid, ts), fetchall=True)
        buyers += 1 if txs else 0
        for amt, stars, pm, bn, tts in txs:
            orders += 1; revenue += amt
            c = tx_real_cost(stars, pm, bn, tts)
            if c is None:   # записи себестоимости нет — оцениваем: звезды по текущей цене, premium по его наценке
                c = (amt / (1 + PREMIUM_MARKUP / 100.0)) if pm else (int(stars or 0) + int(bn or 0)) * unit_cost
                est += 1
            cost += c
        if txs:
            bonuses += db_query("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referee_id = ? AND created_at >= ?", (uid, ts), fetchone=True)[0] or 0
    profit = revenue - cost - bonuses
    promo = db_query("SELECT type, value, used_count FROM promocodes WHERE code = ?", (code,), fetchone=True)
    ptype, val, used = promo if promo else ("", 0, 0)
    if ptype == "balance":
        spent = val * used
    elif ptype == "stars":
        spent = val * used * unit_cost
    else:
        spent = 0.0  # скидка уже сидит в цене покупок (выручка меньше) — отдельным расходом не считается
    return {"users": len(rows), "new_users": sum(r[2] for r in rows), "buyers": buyers, "orders": orders,
            "revenue": revenue, "cost": cost, "ref_bonuses": bonuses, "estimated": est, "profit": profit, "spent": spent, "type": ptype, "net": profit - spent}

async def promo_stats_text(code: str) -> str:
    st = await promo_stats(code)
    note = " (скидка уже учтена в цене покупок)" if st["type"] == "discount" else ""
    return (f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> привел людей: <b>{st['users']}</b> (новых в боте: {st['new_users']}, купили: {st['buyers']})\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> принесли денег: <b>{st['revenue']:.2f} руб.</b> ({st['orders']} заказов)\n"
            f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> прибыль с них: <b>{st['profit']:.2f} руб.</b> (себестоимость {st['cost']:.2f}" + (f", рефбонусы {st['ref_bonuses']:.2f}" if st['ref_bonuses'] else "") + ")\n"
            f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> раздали по промокоду: <b>{st['spent']:.2f} руб.</b>{note}\n"
            f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> итого: <b>{st['net']:+.2f} руб.</b>")

@dp.callback_query(F.data == "admin_promo_stats")
async def admin_promo_stats(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    codes = db_query("SELECT code, deleted_at FROM promocodes WHERE owner_id IS NULL", fetchall=True)
    lines = []
    for c, deleted_at in codes:
        st = await promo_stats(c)
        mark = " (удалён)" if deleted_at else ""
        lines.append((st["net"], f"<b>{html.escape(c)}</b>{mark}: людей {st['users']} (новых {st['new_users']}), купили {st['buyers']}, оборот {st['revenue']:.0f} ₽, раздали {st['spent']:.0f} ₽ → <b>{st['net']:+.0f} ₽</b>"))
    lines.sort(key=lambda x: -x[0])
    text = ("<tg-emoji emoji-id='5323439980016610880'>🏆</tg-emoji> <b>статистика по промокодам</b>\n\n"
            + ("\n".join(l for _, l in lines) if lines else "промокодов пока нет.")
            + "\n\n<i>прибыль — оценка по текущей себестоимости звезд; итого = прибыль с привлеченных минус то, что раздали.</i>")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, text, kb)

# --- журнал баланса: каждое изменение баланса идет через balance_change и остается в balance_log с причиной ---

BAL_REASONS = {"ref": "реферальный бонус", "ref_release": "придержанный рефбонус начислен", "purchase": "покупка с баланса", "mix": "часть заказа с баланса",
               "refund": "возврат", "topup": "пополнение", "promo": "промокод", "reward": "награда за достижение", "admin": "изменено админом",
               "open": "остаток на момент включения журнала", "fix": "баланс принят админом (сверка с журналом)", "cashback": "кэшбэк grace plus",
               "ref_stars": "реф. бонус выведен звездами", "pb_promo": "промокод партнерского бота"}

def pb_balance(user_id: int, pb: int) -> float:
    r = db_query("SELECT balance FROM pb_balances WHERE user_id = ? AND bot_id = ?", (user_id, pb), fetchone=True)
    return float(r[0] or 0) if r else 0.0

def balance_change(user_id: int, delta: float, reason: str, meta: str = "", actor: int | None = None) -> float:
    """единственный способ менять баланс: обновляет users.balance и пишет строку в журнал. возвращает новый баланс.
    в контексте партнерского бота (CUR_PB) — его отдельный кошелек pb_balances (владелец, 24.10.2026: баланс grace там не виден и не тратится)"""
    delta = float(delta)
    pb = CUR_PB.get()
    if pb:
        db_query("INSERT INTO pb_balances (user_id, bot_id, balance) VALUES (?, ?, ?) ON CONFLICT(user_id, bot_id) DO UPDATE SET balance = balance + excluded.balance",
                 (user_id, pb, delta), commit=True)
        after = pb_balance(user_id, pb)
        db_query("INSERT INTO balance_log (user_id, delta, balance_after, reason, meta, actor, ts, pb_id) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                 (user_id, round(delta, 2), round(after, 2), reason, str(meta or "")[:200], actor, int(time.time()), pb), commit=True)
        return after
    db_query("UPDATE users SET balance = balance + ? WHERE user_id = ?", (delta, user_id), commit=True)
    row = db_query("SELECT balance FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    after = float(row[0] or 0) if row else 0.0
    db_query("INSERT INTO balance_log (user_id, delta, balance_after, reason, meta, actor, ts) VALUES (?, ?, ?, ?, ?, ?, ?)",
             (user_id, round(delta, 2), round(after, 2), reason, str(meta or "")[:200], actor, int(time.time())), commit=True)
    return after

def balance_log_start():
    """один раз: фиксируем текущие балансы как точку отсчета журнала"""
    if _setting("balance_log_started"):
        return
    now = int(time.time())
    for uid, bal in db_query("SELECT user_id, balance FROM users WHERE ABS(COALESCE(balance, 0)) > 0.004", fetchall=True):
        db_query("INSERT INTO balance_log (user_id, delta, balance_after, reason, meta, actor, ts) VALUES (?, ?, ?, 'open', '', NULL, ?)", (uid, round(bal, 2), round(bal, 2), now), commit=True)
    _set_setting("balance_log_started", "1")

def balance_history(user_id: int, limit: int = 15) -> list[dict]:
    rows = db_query("SELECT delta, balance_after, reason, meta, actor, ts FROM balance_log WHERE user_id = ? AND pb_id IS NULL ORDER BY id DESC LIMIT ?", (user_id, limit), fetchall=True)
    return [{"delta": r[0], "after": r[1], "reason": BAL_REASONS.get(r[2], r[2]), "meta": r[3] or "", "actor": r[4], "ts": r[5]} for r in rows]

def balance_drift() -> dict:
    """пользователи, у которых баланс не сходится с журналом (изменен мимо бота): {uid: (баланс, по журналу)}"""
    last = dict(db_query("SELECT user_id, balance_after FROM balance_log WHERE id IN (SELECT MAX(id) FROM balance_log WHERE pb_id IS NULL GROUP BY user_id)", fetchall=True))
    out = {}
    for uid, bal in db_query("SELECT user_id, COALESCE(balance, 0) FROM users", fetchall=True):
        exp = last.get(uid, 0.0)
        if abs(bal - exp) > 0.02:
            out[uid] = (bal, exp)
    return out

# --- связь аккаунтов по ip мини-аппа (храним не сам ip, а его хэш) ---

IP_GROUP_MAX = 5     # с одного ip больше стольких аккаунтов — это общая сеть (мобильный оператор, офис), связью не считаем
_ip_seen: dict = {}

def ip_hash(ip: str) -> str:
    return hmac.new(BOT_TOKEN.encode(), str(ip).encode(), hashlib.sha256).hexdigest()[:16]

def note_user_ip(user_id: int, ip: str):
    if not ip or ip in ("?", "127.0.0.1", "::1") or user_id in ADMIN_IDS:
        return
    now = time.time()
    if now - _ip_seen.get((user_id, ip), 0) < 600:
        return
    if len(_ip_seen) > 5000:
        _ip_seen.clear()
    _ip_seen[(user_id, ip)] = now
    db_query("INSERT INTO user_ips (user_id, iph, first_ts, last_ts, hits) VALUES (?, ?, ?, ?, 1) "
             "ON CONFLICT(user_id, iph) DO UPDATE SET last_ts = excluded.last_ts, hits = hits + 1", (user_id, ip_hash(ip), int(now), int(now)), commit=True)

def ip_groups() -> list[set]:
    g = defaultdict(set)
    for iph, uid in db_query("SELECT iph, user_id FROM user_ips", fetchall=True):
        g[iph].add(uid)
    return [s for s in g.values() if 2 <= len(s) <= IP_GROUP_MAX]

# --- придержанные реферальные бонусы ---

def _norm_un(u) -> str:
    return str(u or "").strip().lstrip("@").lower()

def ref_hold_reason(referrer_id: int, referee_id: int) -> str | None:
    """почему бонус рефоводу за эту покупку не начисляем сразу, а оставляем на решение админа"""
    r = db_query("SELECT username, COALESCE(ref_frozen, 0), COALESCE(blocked, 0) FROM users WHERE user_id = ?", (referrer_id,), fetchone=True)
    if not r:
        return None
    if r[2]:
        return "рефовод заблокирован"
    if r[1]:
        return "бонусы рефовода заморожены"
    last = db_query("SELECT recipient FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (referee_id,), fetchone=True)
    if last and _norm_un(r[0]) and _norm_un(last[0]) == _norm_un(r[0]):
        return "реферал купил звезды на аккаунт самого рефовода"
    if any(referrer_id in g and referee_id in g for g in ip_groups()):
        return "реферал и рефовод заходили в мини-апп с одного ip"
    return None

def ref_holds_of(user_id: int) -> list[dict]:
    rows = db_query("SELECT id, referee_id, amount, reason, created_at FROM ref_holds WHERE referrer_id = ? AND status = 'pending' ORDER BY id", (user_id,), fetchall=True)
    return [{"id": r[0], "referee": r[1], "referee_name": _uname((get_user(r[1]) or [0, None])[1]), "amount": r[2], "reason": r[3], "ts": r[4]} for r in rows]

async def alert_ref_hold(hid: int):
    h = db_query("SELECT referrer_id, referee_id, amount, reason FROM ref_holds WHERE id = ?", (hid,), fetchone=True)
    if not h:
        return
    rn, en = html.escape(_uname((get_user(h[0]) or [0, None])[1])), html.escape(_uname((get_user(h[1]) or [0, None])[1]))
    await log_to_group(f"<tg-emoji emoji-id='5323495732987078635'>🎭</tg-emoji> @cakewatch <b>реферальный бонус придержан: {h[2]:.2f} руб.</b>\n\n"
                       f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> рефовод: {rn} (<code>{h[0]}</code>)\n"
                       f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> покупатель: {en} (<code>{h[1]}</code>)\n"
                       f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> причина: {html.escape(h[3])}\n\n"
                       "начислить или отклонить: админка → подозрительные → карточка рефовода.", TOPIC_MAIN)

async def ref_hold_decide(hid: int, approve: bool, admin_id: int) -> str:
    h = db_query("SELECT referrer_id, referee_id, amount, status, pb_id FROM ref_holds WHERE id = ?", (hid,), fetchone=True)
    if not h or h[3] != "pending":
        return "этот бонус уже обработан"
    if h[4] and not CUR_PB.get():   # бонус из партнерского бота: в кошелек рефовода в этом боте, сообщение — от него, половина — с партнера
        tok = CUR_PB.set(h[4])
        try:
            return await ref_hold_decide(hid, approve, admin_id)
        finally:
            CUR_PB.reset(tok)
    rid, eid, amount = h[0], h[1], h[2]
    db_query("UPDATE ref_holds SET status = ?, decided_by = ?, decided_at = ? WHERE id = ?", ("released" if approve else "rejected", admin_id, int(time.time()), hid), commit=True)
    _risk_cache["ts"] = 0
    if not approve:
        await log_to_group(f"<tg-emoji emoji-id='5323469821449382474'>👍</tg-emoji> админ {admin_id} отклонил придержанный рефбонус {amount:.2f} руб. рефоводу {rid} (покупка {eid}).", TOPIC_REF)
        return f"бонус {amount:.2f} руб. отклонен"
    after = balance_change(rid, amount, "ref_release", f"покупка реферала {eid}", admin_id)
    rbid = db_insert("INSERT INTO referral_bonuses (referrer_id, referee_id, amount, created_at) VALUES (?, ?, ?, ?)", (rid, eid, amount, int(time.time())))
    pb_ref_split(rbid, rid, eid, amount)
    try: await bot.send_message(rid, f"<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> ваш реферал {referee_label(eid, (get_user(eid) or [None, None])[1])} купил звезды! вам начислено <b>{amount:.2f} руб.</b> на баланс.")
    except Exception: pass
    await log_to_group(f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> админ {admin_id} начислил придержанный рефбонус {amount:.2f} руб. юзеру id: {rid}. баланс: {after:.2f} руб.", TOPIC_REF)
    return f"бонус {amount:.2f} руб. начислен"

# --- подозрительные аккаунты: оценка риска по нескольким признакам, у каждого признака — причина словами ---

RISK_LIST = 3     # от стольких баллов аккаунт попадает в список «подозрительные»
RISK_ALERT = 5    # от стольких — алерт в инфо (один раз на каждую новую причину)
_risk_cache = {"ts": 0.0, "data": {}}

def risk_cleared_keys(user_id: int) -> set:
    r = db_query("SELECT keys FROM risk_marks WHERE user_id = ?", (user_id,), fetchone=True)
    try:
        return set(json.loads(r[0])) if r and r[0] else set()
    except Exception:
        return set()

def risk_scan(force: bool = False) -> dict:
    """{uid: {id, name, score, level, reasons: [(ключ, баллы, текст)], linked: [uid], frozen, holds}} — только аккаунты с непогашенными причинами"""
    if not force and time.time() - _risk_cache["ts"] < 60:
        return _risk_cache["data"]
    users = {r[0]: r for r in db_query("SELECT user_id, username, referrer_id, COALESCE(orders_count, 0), COALESCE(created_at, 0), COALESCE(blocked, 0), COALESCE(ref_frozen, 0) FROM users", fetchall=True)}
    cleared = {r[0]: set(json.loads(r[1] or "[]")) for r in db_query("SELECT user_id, keys FROM risk_marks", fetchall=True)}
    name = lambda uid: _uname(users[uid][1]) if uid in users else str(uid)
    raw: dict = {}

    def add(uid, key, pts, text, linked=()):
        if uid in ADMIN_IDS or uid not in users or key in cleared.get(uid, ()):
            return
        r = raw.setdefault(uid, {"reasons": [], "linked": set()})
        if all(k != key for k, _, _ in r["reasons"]):
            r["reasons"].append((key, pts, text))
        r["linked"].update(x for x in linked if x != uid)

    by_user = defaultdict(list)
    for uid, rc, ts in db_query("SELECT user_id, recipient, created_at FROM transactions ORDER BY id", fetchall=True):
        by_user[uid].append((rc, ts))
    groups = ip_groups()
    linked_ip = defaultdict(set)
    for g in groups:
        for a in g:
            linked_ip[a] |= g - {a}

    kids = defaultdict(list)
    for uid, u in users.items():
        if u[2]:
            kids[u[2]].append(uid)
    for rid, ks in kids.items():
        if rid not in users:
            continue
        rname = _norm_un(users[rid][1])
        rcpt, buyers, fast = defaultdict(set), 0, 0
        for k in ks:
            if k in linked_ip.get(rid, ()):
                add(rid, f"ip_ref:{k}", 4, f"реферал {name(k)} заходил в мини-апп с того же ip, что и рефовод", (k,))
                add(k, f"ip_ref_to:{rid}", 4, f"заходил в мини-апп с того же ip, что и его рефовод {name(rid)}", (rid,))
            t = by_user.get(k)
            if not t:
                continue
            buyers += 1
            if users[k][4] and t[0][1] - users[k][4] < 600:
                fast += 1
            for rc, _ in t:
                n = _norm_un(rc)
                if not n:
                    continue
                if rname and n == rname:
                    add(rid, f"self_ref:{k}", 5, f"реферал {name(k)} купил звезды на аккаунт самого рефовода", (k,))
                    add(k, f"self_ref_to:{rid}", 5, f"купил звезды на аккаунт своего рефовода {name(rid)}", (rid,))
                elif n != _norm_un(users[k][1]):
                    rcpt[n].add(k)
        for n, who in rcpt.items():
            if len(who) >= 2:
                add(rid, f"shared_rcpt:{n}", 3 if len(who) == 2 else 4, f"рефералов, купивших на один и тот же чужой аккаунт @{n}: {len(who)} ({', '.join(name(x) for x in sorted(who)[:4])})", who)
        if buyers >= 3 and fast / buyers >= 0.6:
            add(rid, "fast_ref", 2, f"{fast} из {buyers} купивших рефералов купили в первые 10 минут после регистрации")

    promo_users = defaultdict(set)
    for code, uid in db_query("SELECT code, user_id FROM promo_uses", fetchall=True):
        promo_users[code].add(uid)
    for g in groups:
        for code, who in promo_users.items():
            both = g & who
            if len(both) >= 2:
                for uid in both:
                    add(uid, f"promo_ring:{code}", 2 if len(both) == 2 else 3, f"промокод {code} активировали {len(both)} аккаунта с одного ip", both)
        once = {u for u in g if u in users and users[u][3] == 1}
        if len(once) >= 3:
            for uid in once:
                add(uid, "gift_farm", 3, f"{len(once)} аккаунта с одного ip, у каждого ровно одна покупка (подарок за первую покупку)", once)

    for uid, (bal, exp) in balance_drift().items():
        add(uid, f"bal_drift:{bal:.0f}", 5, f"баланс {bal:.2f} руб. не сходится с журналом ({exp:.2f} руб.) — изменен мимо бота")

    holds = dict(db_query("SELECT referrer_id, COUNT(*) FROM ref_holds WHERE status = 'pending' GROUP BY referrer_id", fetchall=True))
    out = {}
    for uid, r in raw.items():
        score = sum(p for _, p, _ in r["reasons"])
        out[uid] = {"id": uid, "name": users[uid][1], "score": score, "level": "high" if score >= RISK_ALERT else "mid" if score >= RISK_LIST else "low",
                    "reasons": sorted(r["reasons"], key=lambda x: -x[1]), "linked": sorted(r["linked"]), "frozen": bool(users[uid][6]), "blocked": bool(users[uid][5]), "holds": holds.get(uid, 0)}
    for uid, n in holds.items():   # придержанный бонус — повод показать рефовода, даже если причин больше нет
        if uid in users and uid not in out:
            out[uid] = {"id": uid, "name": users[uid][1], "score": RISK_LIST, "level": "mid", "reasons": [], "linked": [], "frozen": bool(users[uid][6]), "blocked": bool(users[uid][5]), "holds": n}
    _risk_cache["ts"], _risk_cache["data"] = time.time(), out
    return out

def risk_of(user_id: int) -> dict:
    u = db_query("SELECT username, COALESCE(ref_frozen, 0), COALESCE(blocked, 0) FROM users WHERE user_id = ?", (user_id,), fetchone=True)
    r = risk_scan().get(user_id)
    base = {"id": user_id, "name": u[0] if u else None, "score": 0, "level": "none", "reasons": [], "linked": [], "frozen": bool(u[1]) if u else False, "blocked": bool(u[2]) if u else False, "holds": 0}
    return dict(base, **r) if r else base

def find_suspicious() -> list[dict]:
    """аккаунты для списка «подозрительные»: набрали RISK_LIST баллов (или ждут решения по придержанному бонусу) и не заблокированы"""
    return sorted((r for r in risk_scan().values() if (r["score"] >= RISK_LIST or r["holds"]) and not r["blocked"]), key=lambda x: (-x["score"], x["id"]))

def risk_clear(user_id: int, admin_id: int):
    """«всё чисто»: текущие причины гасятся (новые причины снова поднимут аккаунт); расхождение баланса принимается в журнал"""
    r = risk_scan(True).get(user_id)
    keys = risk_cleared_keys(user_id) | ({k for k, _, _ in r["reasons"]} if r else set())
    db_query("INSERT OR REPLACE INTO risk_marks (user_id, keys, by, ts) VALUES (?, ?, ?, ?)", (user_id, json.dumps(sorted(keys)), admin_id, int(time.time())), commit=True)
    d = balance_drift().get(user_id)
    if d:
        db_query("INSERT INTO balance_log (user_id, delta, balance_after, reason, meta, actor, ts) VALUES (?, ?, ?, 'fix', '', ?, ?)", (user_id, round(d[0] - d[1], 2), round(d[0], 2), admin_id, int(time.time())), commit=True)
    _risk_cache["ts"] = 0

def risk_freeze(user_id: int, on: bool):
    db_query("UPDATE users SET ref_frozen = ? WHERE user_id = ?", (1 if on else 0, user_id), commit=True)
    _risk_cache["ts"] = 0

FREEBIE_SCORE = 4  # спин = 1 балл, промокод = 2, выигранные звезды = +3

def find_freebie_hunters() -> list[dict]:
    """тихий список: только забирают рулетку/промокоды и ничего не покупают. денег на них не теряем — в алерты не идут"""
    out = []
    now = int(time.time())
    for uid, uname, created in db_query("SELECT user_id, username, created_at FROM users WHERE orders_count = 0 AND total_spent = 0 AND balance <= 0", fetchall=True):
        if uid in ADMIN_IDS or now - (created or now) < 2 * 86400:
            continue
        spins = db_query("SELECT COUNT(*) FROM roulette_history WHERE user_id = ?", (uid,), fetchone=True)[0]
        promos = db_query("SELECT COUNT(*) FROM promo_uses WHERE user_id = ?", (uid,), fetchone=True)[0]
        won = db_query("SELECT COALESCE(SUM(prize_val), 0) FROM roulette_history WHERE user_id = ? AND prize_type = 'stars'", (uid,), fetchone=True)[0]
        score = spins + 2 * promos + (3 if won > 0 else 0)
        if score >= FREEBIE_SCORE:
            out.append({"id": uid, "name": uname, "spins": spins, "promos": promos, "won": won, "score": score, "age": (now - (created or now)) // 86400})
    out.sort(key=lambda x: -x["score"])
    return out

async def risk_scheduler():
    """раз в 10 минут пересчитывает риск; по аккаунтам с RISK_ALERT баллов шлет в инфо алерт — один раз на каждую новую причину"""
    await asyncio.sleep(90)
    while True:
        try:
            for r in risk_scan(True).values():
                if r["score"] < RISK_ALERT or r["blocked"]:
                    continue
                seen = {x[0] for x in db_query("SELECT key FROM risk_seen WHERE user_id = ?", (r["id"],), fetchall=True)}
                fresh = [(k, p, t) for k, p, t in r["reasons"] if k not in seen]
                if not fresh:
                    continue
                for k, _, _ in r["reasons"]:
                    db_query("INSERT OR IGNORE INTO risk_seen (user_id, key, ts) VALUES (?, ?, ?)", (r["id"], k, int(time.time())), commit=True)
                await log_to_group(
                    f"<tg-emoji emoji-id='5323495732987078635'>🎭</tg-emoji> @cakewatch <b>подозрительный аккаунт</b> · риск {r['score']}\n\n"
                    f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> {html.escape(_uname(r['name']))} (<code>{r['id']}</code>)\n"
                    + "\n".join(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> {html.escape(t)}" for _, _, t in fresh)
                    + "\n\nразобрать: админка → подозрительные.", TOPIC_MAIN)
        except Exception as e:
            logging.error(f"risk_scheduler error: {e}")
        await asyncio.sleep(600)

def _risk_card(user_id: int) -> tuple[str, "InlineKeyboardMarkup"]:
    r = risk_of(user_id)
    u = get_user(user_id)
    holds = ref_holds_of(user_id)
    lvl = {"high": "высокий", "mid": "средний", "low": "низкий", "none": "причин нет"}[r["level"]]
    L = [f"<tg-emoji emoji-id='5323495732987078635'>🎭</tg-emoji> <b>{html.escape(_uname(r['name']))}</b> (<code>{user_id}</code>)",
         f"риск: <b>{lvl}</b>" + (f" · {r['score']} б." if r["score"] else "") + (" · бонусы заморожены" if r["frozen"] else "") + (" · заблокирован" if r["blocked"] else ""),
         f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> баланс: {(u[2] if u else 0):.2f} руб. · заказов: {(u[3] if u else 0)}"]
    if r["reasons"]:
        L.append("\n<b>за что помечен:</b>")
        L += [f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> {html.escape(t)} (+{p})" for _, p, t in r["reasons"]]
    if r["linked"]:
        L.append("\n<b>связанные аккаунты:</b> " + ", ".join(f"{html.escape(_uname((get_user(x) or [0, None])[1]))} (<code>{x}</code>)" for x in r["linked"][:8]))
    if holds:
        L.append("\n<b>придержанные бонусы:</b>")
        L += [f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> {h['amount']:.2f} руб. за покупку {html.escape(h['referee_name'])} — {html.escape(h['reason'])}" for h in holds]
    rows = [[InlineKeyboardButton(text=f"начислить {h['amount']:.2f}", callback_data=f"rh_ok_{h['id']}", style="success", icon_custom_emoji_id="5323615283401763691"),
             InlineKeyboardButton(text="отклонить", callback_data=f"rh_no_{h['id']}", icon_custom_emoji_id="5323469821449382474")] for h in holds[:4]]
    rows.append([InlineKeyboardButton(text="всё чисто", callback_data=f"rk_ok_{user_id}", icon_custom_emoji_id="5323615283401763691"),
                 InlineKeyboardButton(text="разморозить бонусы" if r["frozen"] else "заморозить бонусы", callback_data=f"rk_fz_{user_id}", icon_custom_emoji_id="5323524165670578490")])
    if not r["blocked"]:
        rows.append([InlineKeyboardButton(text="заблокировать", callback_data=f"rk_bl_{user_id}", style="danger", icon_custom_emoji_id="5323510593573923702")])
    rows.append([InlineKeyboardButton(text="журнал баланса", callback_data=f"rk_bal_{user_id}", icon_custom_emoji_id="5323785381286554819"),
                 InlineKeyboardButton(text="карточка", callback_data=f"ucard_{user_id}", icon_custom_emoji_id="5323623654293023163")])
    rows.append([InlineKeyboardButton(text="к списку", callback_data="admin_suspicious", icon_custom_emoji_id="5323458882167676451")])
    return "\n".join(L), InlineKeyboardMarkup(inline_keyboard=rows)

@dp.callback_query(F.data == "admin_suspicious")
async def admin_suspicious(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    items = find_suspicious()[:12]
    rows = [[InlineKeyboardButton(text=f"{_uname(u['name'])[:18]} · риск {u['score']}" + (f" · бонусов ждет {u['holds']}" if u["holds"] else ""), callback_data=f"rk_{u['id']}",
                                  **({"style": "danger"} if u["level"] == "high" else {}))] for u in items]
    free = len(find_freebie_hunters())
    rows.append([InlineKeyboardButton(text=f"халявщики рулетки ({free})", callback_data="admin_freebies", icon_custom_emoji_id="5323561935612980423")])
    rows.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    text = ("<tg-emoji emoji-id='5323495732987078635'>🎭</tg-emoji> <b>подозрительные аккаунты</b>\n"
            "<i>рефералка «сам себе», связанные аккаунты, баланс мимо журнала</i>\n\n"
            + (f"требуют внимания: <b>{len(items)}</b>. нажмите на аккаунт — причины и действия." if items else "сейчас никого: признаков накрутки нет."))
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data == "admin_freebies")
async def admin_freebies(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    items = find_freebie_hunters()[:25]
    lines = [f"<code>{u['id']}</code> {html.escape(str(u['name'] or '—'))}: спинов {u['spins']}, промо {u['promos']}, выиграно {u['won']} ⭐, {u['age']} дн." for u in items]
    text = ("<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> <b>халявщики рулетки</b>\n"
            "<i>крутят рулетку и вводят промокоды, но ничего не покупают. без покупок рулетка дает только скидки — денег на них не теряем</i>\n\n"
            + ("\n".join(lines) if lines else "таких аккаунтов нет."))
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад", callback_data="admin_suspicious", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, text, kb)

@dp.callback_query(F.data.regexp(r"^rk_\d+$"))
async def risk_card_open(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    text, kb = _risk_card(int(callback.data.split("_")[1]))
    await render_screen(callback, text, kb)

@dp.callback_query(F.data.regexp(r"^rk_(ok|fz|bl)_\d+$"))
async def risk_card_action(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    _, act, uid = callback.data.split("_"); uid = int(uid)
    admin = callback.from_user.id
    name = html.escape(_uname((get_user(uid) or [0, None])[1]))
    if act == "ok":
        risk_clear(uid, admin)
        await callback.answer("отмечено: всё чисто. новые причины снова поднимут аккаунт в список", show_alert=True)
        await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {admin} снял подозрения с {name} (<code>{uid}</code>).", TOPIC_MAIN)
    elif act == "fz":
        on = not risk_of(uid)["frozen"]
        risk_freeze(uid, on)
        await callback.answer("бонусы заморожены: новые реферальные начисления будут ждать вашего решения" if on else "бонусы разморожены", show_alert=True)
        await log_to_group(f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> админ {admin} {'заморозил' if on else 'разморозил'} реферальные бонусы {name} (<code>{uid}</code>).", TOPIC_MAIN)
    else:
        why = "; ".join(t for _, _, t in risk_of(uid)["reasons"])[:200] or "подозрительная активность"
        db_query("UPDATE users SET blocked = 1, block_reason = ?, blocked_at = ? WHERE user_id = ?", (why, int(time.time()), uid), commit=True)
        _risk_cache["ts"] = 0
        live_home.pop(uid, None)
        await callback.answer("пользователь заблокирован", show_alert=True)
        await log_to_group(f"<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> админ {admin} заблокировал {name} (<code>{uid}</code>): {html.escape(why)}", TOPIC_MAIN)
    text, kb = _risk_card(uid)
    await render_screen(callback, text, kb)

@dp.callback_query(F.data.regexp(r"^rk_bal_\d+$"))
async def risk_card_balance(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    rows = balance_history(uid, 20)
    lines = [f"{_fmt_dt(r['ts'])[:16]} · <b>{r['delta']:+.2f}</b> → {r['after']:.2f} · {html.escape(r['reason'])}" + (f" ({html.escape(r['meta'])})" if r["meta"] else "") for r in rows]
    text = (f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> <b>журнал баланса</b> <code>{uid}</code>\n<i>последние операции, новые сверху</i>\n\n"
            + ("\n".join(lines) if lines else "операций нет: журнал ведется с 12.10.2026, баланс с тех пор не менялся."))
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад", callback_data=f"rk_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, text, kb)

@dp.callback_query(F.data.regexp(r"^rh_(ok|no)_\d+$"))
async def ref_hold_action(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    _, act, hid = callback.data.split("_"); hid = int(hid)
    h = db_query("SELECT referrer_id FROM ref_holds WHERE id = ?", (hid,), fetchone=True)
    if not h: return await callback.answer("не найдено", show_alert=True)
    await callback.answer(await ref_hold_decide(hid, act == "ok", callback.from_user.id), show_alert=True)
    text, kb = _risk_card(h[0])
    await render_screen(callback, text, kb)

# --- конкуренты (цены: автоматически из scraper-контейнера, запасной вариант — вручную) ---

COMPETITORS = ["@lamestarsbot", "@coltmarketbot", "@stars901_bot", "@npmpy_bot", "@FishStarsBot", "@starsovbot"]
COMP_PAUSED = {"@lamestarsbot": "отключен владельцем 27.10.2026 (цена была только по оплате криптой)"}   # парсинг на паузе: в сравнение цен и алерты не идут (то же в scraper/run.py PAUSED)
COMP_AUTO_FILE = "/comp_prices/prices.json"
COMP_AUTO_FRESH_SEC = 12 * 3600

def load_auto_prices() -> dict:
    try:
        with open(COMP_AUTO_FILE) as f:
            return json.load(f)
    except Exception:
        return {}

def _ago(sec: int) -> str:
    sec = max(0, int(sec))
    return f"{sec // 60} мин" if sec < 3600 else f"{sec // 3600} ч"

async def competitors_text() -> str:
    ours = await get_unit_price() * volume_factor(500)   # конкуренты сравниваются по цене заказа на 500 ⭐
    rows = {h: (p, t) for h, p, t in db_query("SELECT handle, price, updated_at FROM competitors", fetchall=True)}
    autos = load_auto_prices()
    now = int(time.time())
    lines = []
    for h in COMPETITORS:
        if h in COMP_PAUSED:
            lines.append(f"{html.escape(h)}: парсинг на паузе — {html.escape(COMP_PAUSED[h])}")
            continue
        a = autos.get(h) or {}
        price = ts = None
        src = ""
        if a.get("price") and now - a.get("ts", 0) < COMP_AUTO_FRESH_SEC:
            price, ts, src = a["price"], a["ts"], "авто"
        elif h in rows and rows[h][0]:
            price, ts, src = rows[h][0], rows[h][1] or 0, "вручную"
        if price:
            diff = (ours - price) / price * 100
            mark = "дороже" if diff > 0.05 else ("дешевле" if diff < -0.05 else "так же")
            lines.append(f"{html.escape(h)}: <b>{price:.2f} ₽</b> — мы {mark} на {abs(diff):.1f}% ({src}, {_ago(now - ts)} назад)")
        else:
            lines.append(f"{html.escape(h)}: цена не получена")
        if a.get("err") and a.get("err_ts", 0) > a.get("ts", 0):
            lines.append(f"   <i>парсер: не вышло обновить ({_ago(now - a['err_ts'])} назад)</i>")
    return ("<tg-emoji emoji-id='5323466703303126713'>✉️</tg-emoji> <b>цены конкурентов (за 1 ⭐)</b>\n\n"
            f"наша цена сейчас: <b>{ours:.2f} ₽</b>\n\n" + "\n".join(lines)
            + "\n\n<i>цены берутся с последнего экрана перед оплатой на 500 ⭐ (по сбп), обновляются сами примерно раз в 3 часа. кнопками ниже можно ввести цену вручную.</i>")

async def competitor_watch_scheduler():
    """алерт в инфо, если парсер конкурента не обновлялся >9 ч (не чаще раза в сутки на бота)."""
    await asyncio.sleep(120)
    while True:
        try:
            autos = load_auto_prices()
            now = int(time.time())
            for h, a in autos.items():
                if h not in COMPETITORS or h in COMP_PAUSED or not a.get("err"):
                    continue
                if now - a.get("ts", 0) < 9 * 3600:
                    continue
                key = f"comp_alert_{h}"
                if now - int(_setting(key, 0) or 0) < 86400:
                    continue
                _set_setting(key, now)
                await log_to_group(
                    f"<tg-emoji emoji-id='5323466703303126713'>✉️</tg-emoji> парсер цен {html.escape(h)} не обновляется "
                    f"{_ago(now - a.get('ts', 0)) if a.get('ts') else 'совсем'}: <code>{html.escape(str(a['err']))}</code>\n"
                    "вероятно, бот конкурента поменял кнопки — нужно поправить сценарий.", TOPIC_MAIN)
        except Exception as e:
            logging.warning(f"competitor_watch: {e}")
        await asyncio.sleep(600)

@dp.callback_query(F.data == "admin_competitors")
async def admin_competitors(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    rows = [[InlineKeyboardButton(text=f"цена {h}", callback_data=f"comp_set_{i}", icon_custom_emoji_id="5323467815699655644")] for i, h in enumerate(COMPETITORS)]
    rows.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(callback, await competitors_text(), InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.startswith("comp_set_"))
async def admin_comp_set(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    idx = int(callback.data.split("_")[2])
    if idx >= len(COMPETITORS):
        return await callback.answer()
    await state.update_data(comp_handle=COMPETITORS[idx])
    await state.set_state(AdminStates.comp_price)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_competitors", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"введите цену 1 ⭐ у {html.escape(COMPETITORS[idx])} в рублях (например 1.45):", kb)

@dp.message(AdminStates.comp_price)
async def admin_comp_price(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    try:
        price = float((message.text or "").replace(",", "."))
        if not 0.1 <= price <= 100: raise ValueError
    except ValueError:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_competitors", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "введите число, например 1.45", kb)
    data = await state.get_data()
    db_query("INSERT OR REPLACE INTO competitors (handle, price, updated_at) VALUES (?, ?, ?)", (data["comp_handle"], price, int(time.time())), commit=True)
    await state.clear()
    rows = [[InlineKeyboardButton(text=f"цена {h}", callback_data=f"comp_set_{i}", icon_custom_emoji_id="5323467815699655644")] for i, h in enumerate(COMPETITORS)]
    rows.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(message, await competitors_text(), InlineKeyboardMarkup(inline_keyboard=rows))

# --- оповещение о цене (профиль) ---

PRICE_ALERT_COOLDOWN = 6 * 3600  # не чаще раза в 6 часов

def get_price_alert(user_id: int):
    return db_query("SELECT threshold, armed, last_sent FROM price_alerts WHERE user_id = ?", (user_id,), fetchone=True)

async def effective_user_price(user_id: int) -> float:
    return await get_unit_price(user_id) * (1 - get_user_discount(user_id) / 100.0)

async def price_alert_screen(event, user_id: int):
    cur = await effective_user_price(user_id)
    al = get_price_alert(user_id)
    status = (f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> сообщу, когда 1 ⭐ станет дешевле <b>{al[0]:.2f} ₽</b>" if al
              else "оповещение не настроено")
    text = ("<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> <b>оповещение о цене</b>\n\n"
            f"сейчас: <b>{cur:.2f} ₽</b> за 1 ⭐{' (с вашей скидкой)' if get_user_discount(user_id) > 0 else ''}\n"
            f"{status}\n\n"
            "цена меняется в течение суток и вместе с курсом TON — ночью обычно дешевле. укажите цену за 1 ⭐, и бот напишет, когда она опустится до нее.")
    rows = [[InlineKeyboardButton(text="изменить цену" if al else "установить цену", callback_data="price_alert_set", icon_custom_emoji_id="5323467815699655644")]]
    if al:
        rows.append([InlineKeyboardButton(text="выключить", callback_data="price_alert_off", icon_custom_emoji_id="5323780888750763308")])
    rows.append([InlineKeyboardButton(text="назад", callback_data="profile_menu", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(event, text, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data == "price_alert")
async def price_alert_menu(callback: types.CallbackQuery, state: FSMContext):
    await state.clear()
    await price_alert_screen(callback, callback.from_user.id)

@dp.callback_query(F.data == "price_alert_set")
async def price_alert_set(callback: types.CallbackQuery, state: FSMContext):
    cur = await effective_user_price(callback.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="price_alert", icon_custom_emoji_id="5323458882167676451")]])
    await state.set_state(PriceAlert.threshold)
    await render_screen(callback, f"введите цену за 1 ⭐ в рублях, при которой прислать оповещение (ниже текущей {cur:.2f} ₽), например {cur * 0.97:.2f}:", kb)

@dp.message(PriceAlert.threshold)
async def price_alert_threshold(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    cur = await effective_user_price(message.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="price_alert", icon_custom_emoji_id="5323458882167676451")]])
    try:
        thr = round(float((message.text or "").replace(",", ".")), 2)
    except ValueError:
        return await render_screen(message, f"введите число, например {cur * 0.97:.2f}", kb)
    if thr <= 0.5:
        return await render_screen(message, "слишком низкая цена — такой цены не будет. введите другое число:", kb)
    if thr >= cur:
        return await render_screen(message, f"сейчас цена уже {cur:.2f} ₽ — введите значение ниже текущей, например {cur * 0.97:.2f}:", kb)
    db_query("INSERT OR REPLACE INTO price_alerts (user_id, threshold, armed, last_sent) VALUES (?, ?, 1, 0)", (message.from_user.id, thr), commit=True)
    await state.clear()
    await price_alert_screen(message, message.from_user.id)

@dp.callback_query(F.data == "price_alert_off")
async def price_alert_off(callback: types.CallbackQuery):
    db_query("DELETE FROM price_alerts WHERE user_id = ?", (callback.from_user.id,), commit=True)
    await callback.answer("оповещение выключено")
    await price_alert_screen(callback, callback.from_user.id)

async def _price_alert_pass():
    rows = db_query("SELECT user_id, threshold, armed, last_sent FROM price_alerts", fetchall=True)
    if not rows:
        return
    now = int(time.time())
    for uid, thr, armed, last_sent in rows:
        if block_reason(uid) is not None:
            continue
        eff = await effective_user_price(uid)
        if not armed:
            if eff > thr * 1.005:  # цена вышла выше порога — снова ждем падения
                db_query("UPDATE price_alerts SET armed = 1 WHERE user_id = ?", (uid,), commit=True)
            continue
        if eff <= thr and now - (last_sent or 0) >= (0 if is_plus(uid) else PRICE_ALERT_COOLDOWN) and not fragment_paused():   # grace plus: мгновенно, без паузы 6 ч
            db_query("UPDATE price_alerts SET armed = 0, last_sent = ? WHERE user_id = ?", (now, uid), commit=True)
            kb = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="купить звезды", callback_data="buy_menu", style="success", icon_custom_emoji_id="5323490746530050167")],
                [InlineKeyboardButton(text="изменить оповещение", callback_data="price_alert", icon_custom_emoji_id="5321210703011422112")]])
            try:
                await bot.send_message(uid, f"<tg-emoji emoji-id='5323795899661463954'>📉</tg-emoji> <b>цена упала!</b>\n\n1 ⭐ сейчас стоит <b>{eff:.2f} ₽</b> (ваш порог — {thr:.2f} ₽).", reply_markup=kb)
            except Exception as e:
                logging.info(f"оповещение о цене не доставлено {uid}: {e}")
                db_query("DELETE FROM price_alerts WHERE user_id = ?", (uid,), commit=True)
            await asyncio.sleep(0.1)

async def price_alert_scheduler():
    while True:
        await asyncio.sleep(30)
        try:
            await _price_alert_pass()
            await in_pbs(_price_alert_pass)   # и в каждом партнерском боте — его люди, его таблицы
        except Exception as e:
            logging.error(f"price_alert_scheduler error: {e}")

# --- inline-режим: «@бот 500» -> карточка с ценой и кнопкой «купить» ---

INLINE_PACKS = (50, 100, 200, 300, 500, 1000)

def _inline_card(n: int, unit: float) -> types.InlineQueryResultArticle:
    price = n * unit * volume_factor(n)
    return types.InlineQueryResultArticle(
        id=f"p{n}",
        title=f"{n} ⭐ — {price:.2f} ₽",
        description="нажмите, чтобы отправить карточку в чат",
        input_message_content=types.InputTextMessageContent(
            message_text=f"<b>{n} ⭐</b> за <b>{price:.2f} ₽</b>\nзвезды по низкой цене — выдаем за секунды\n<i>цена на момент отправки</i>",
            parse_mode=ParseMode.HTML),
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="купить", url=f"https://t.me/{BOT_USERNAME}?start=buy_{n}")]]),
    )

@dp.inline_query()
async def inline_prices(q: types.InlineQuery):
    if block_reason(q.from_user.id) is not None:
        return await q.answer([], cache_time=5)
    unit = await get_unit_price()
    text = (q.query or "").strip().lower().replace(" ", "")
    m = re.fullmatch(r"(\d{1,6})(р|₽|руб\w*|rub|r)?", text)
    results = []
    if m:
        val = int(m.group(1))
        if m.group(2):  # сумма в рублях -> сколько звезд влезает
            n = int(val // unit)
        else:
            n = val
        if MIN_STARS <= n <= MAX_STARS:
            results.append(_inline_card(n, unit))
    if not results:
        results = [_inline_card(n, unit) for n in INLINE_PACKS]
    await q.answer(results, cache_time=5)

# --- мои заказы (профиль) ---

ORDERS_PER_PAGE = 5

def _fmt_dt(ts: int) -> str:
    return datetime.datetime.fromtimestamp(ts, MSK).strftime("%d.%m.%Y %H:%M")

def build_order_history(user_id: int) -> list[dict]:
    """единая история: выдачи звезд (из transactions) + пополнения + неоплаченные/зависшие счета (из orders)"""
    pbc = CUR_PB.get()   # история в grace — только заказы grace, в партнерском боте — только его (владелец, 24.10.2026)
    cond, cargs = ("pb_id = ?", (pbc,)) if pbc else ("pb_id IS NULL", ())
    txs = db_query(f"SELECT id, amount_rub, stars, created_at, recipient, tx_hash, COALESCE(premium_months, 0) FROM transactions WHERE user_id = ? AND {cond} ORDER BY created_at", (user_id, *cargs), fetchall=True)
    # сумма заказа — полная цена: по счёту (amount_rub) + часть, списанная с баланса (баланс — отдельный кошелёк клиента)
    orders = db_query(f"SELECT id, payment_id, amount_rub + COALESCE(balance_part, 0), stars, recipient, pay_type, status, created_at FROM orders WHERE user_id = ? AND {cond} ORDER BY created_at", (user_id, *cargs), fetchall=True)
    used_tx: set[int] = set()
    items: list[dict] = []
    now = int(time.time())
    for oid, pid, amt, stars, recip, ptype, status, ts in orders:
        provider = "platega (крипта / иностранная карта)" if str(pid).startswith("platega:") else "cryptobot (крипта)" if str(pid).startswith("cryptobot:") else "юkassa (СБП / карта)"
        if ptype == "topup":
            st = "оплачено, баланс пополнен" if status == "paid" else ("ожидает оплаты" if now - ts < 3600 else "не оплачен")
            items.append({"ts": ts, "kind": "topup", "id": oid, "amount": amt, "status": st, "provider": provider})
            continue
        kind = "premium" if ptype == "premium" else "stars"
        if status != "paid":
            items.append({"ts": ts, "kind": kind, "id": oid, "stars": stars, "recipient": recip, "amount": amt,
                          "status": "ожидает оплаты" if now - ts < 3600 else "не оплачен", "provider": provider, "tx": None})
            continue
        match = next((t for t in txs if t[0] not in used_tx and ((t[6] == stars) if kind == "premium" else (t[2] == stars and not t[6])) and t[3] >= ts - 5 and t[3] - ts < 3 * 3600), None)
        if match:
            used_tx.add(match[0])
            items.append({"ts": ts, "kind": kind, "id": oid, "stars": stars, "recipient": recip, "amount": amt,
                          "status": "выдано ✓", "provider": provider, "tx": match[5], "done_ts": match[3]})
        else:
            items.append({"ts": ts, "kind": kind, "id": oid, "stars": stars, "recipient": recip, "amount": amt,
                          "status": "оплачено, выдача не завершена — напишите в поддержку", "provider": provider, "tx": None})
    for ppid, pdays, pamt, pts, pkind in db_query("SELECT id, days, amount, COALESCE(paid_at, created_at), kind FROM plus_payments WHERE user_id = ? AND status = 'paid'", (user_id,), fetchall=True):
        items.append({"ts": pts, "kind": "plus", "id": None, "tid": None, "pid": ppid, "plus": True, "stars": pdays, "recipient": "grace plus", "amount": pamt,
                      "status": "выдано ✓", "provider": "юkassa" + (" (автопродление)" if pkind == "renew" else ""), "tx": None, "done_ts": pts})
    for tid, amt, stars, ts, recip, h, pm in txs:
        if tid not in used_tx:  # покупка без счета юkassa — оплата с баланса
            items.append({"ts": ts, "kind": "premium" if pm else "stars", "id": None, "tid": tid, "stars": pm or stars, "recipient": recip or "—", "amount": amt,
                          "status": "выдано ✓", "provider": "баланс бота", "tx": h, "done_ts": ts})
    items.sort(key=lambda x: -x["ts"])
    return items

def _order_text(it: dict) -> str:
    if it["kind"] == "plus":
        return (f"<b>grace plus #P{it.get('pid')}</b> · {_fmt_dt(it['ts'])}\n"
                f"подписка на {it['stars']} дн. · {it['amount']:.2f} ₽\nоплата: {it['provider']}\nстатус: {it['status']}")
    num = f"#{it['id']}" if it.get("id") else f"#T{it['tid']}"
    if it["kind"] == "topup":
        return (f"<b>пополнение {num}</b> · {_fmt_dt(it['ts'])}\n"
                f"сумма: {it['amount']:.2f} ₽ · оплата: {it['provider']}\nстатус: {it['status']}")
    what = f"premium на {PREMIUM_NAMES.get(it['stars'], it['stars'])}" if it["kind"] == "premium" else f"{it['stars']} ⭐"
    lines = [f"<b>покупка {num}</b> · {_fmt_dt(it['ts'])}",
             f"{what} для {html.escape(str(it['recipient']))} · {it['amount']:.2f} ₽",
             f"оплата: {it['provider']}", f"статус: {it['status']}"]
    if it.get("done_ts"):
        lines.append(f"выдано: {_fmt_dt(it['done_ts'])}")
    if it.get("tx"):
        lines.append(f"транзакция в сети TON: <a href=\"https://tonviewer.com/transaction/{html.escape(str(it['tx']))}\">посмотреть</a>")
    elif it["status"].startswith("выдано"):
        lines.append("транзакция в сети TON: нет данных (старый заказ)")
    return "\n".join(lines)

@dp.callback_query(F.data.startswith("my_orders_"))
async def my_orders(callback: types.CallbackQuery):
    page = max(0, int(callback.data.rsplit("_", 1)[1]))
    items = build_order_history(callback.from_user.id)
    total = len(items)
    pages = max(1, -(-total // ORDERS_PER_PAGE))
    page = min(page, pages - 1)
    chunk = items[page * ORDERS_PER_PAGE:(page + 1) * ORDERS_PER_PAGE]
    spent = sum(i["amount"] for i in items if i["kind"] == "stars" and i["status"].startswith("выдано"))
    stars = sum(i["stars"] for i in items if i["kind"] == "stars" and i["status"].startswith("выдано"))
    head = (f"<tg-emoji emoji-id='5323662583876594792'>❤️</tg-emoji> <b>мои заказы</b> (стр. {page + 1} из {pages})\n"
            f"всего заказов: {total} · куплено {stars} ⭐ на {spent:.2f} ₽\n\n")
    body = "\n\n".join(_order_text(i) for i in chunk) if chunk else "заказов пока нет."
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="назад", callback_data=f"my_orders_{page - 1}", icon_custom_emoji_id="5323458882167676451"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton(text="вперед", callback_data=f"my_orders_{page + 1}", icon_custom_emoji_id="5323458882167676451"))
    rows = ([nav] if nav else []) + [[InlineKeyboardButton(text="в профиль", callback_data="profile_menu", icon_custom_emoji_id="5323458882167676451")]]
    await render_screen(callback, head + body, InlineKeyboardMarkup(inline_keyboard=rows))

# --- прогноз запаса кошелька ---

def sales_rate_stars_per_day(days: int = 7) -> float:
    """среднее число проданных звезд в день за последние days дней (по фактическим выдачам)"""
    now = int(time.time())
    first = db_query("SELECT MIN(created_at) FROM star_costs", fetchone=True)[0] or now
    window = max(1.0, min(days, (now - first) / 86400.0))
    total = db_query("SELECT COALESCE(SUM(stars), 0) FROM star_costs WHERE created_at >= ?", (now - days * 86400,), fetchone=True)[0]
    return total / window

def wallet_runway(balance_ton: float) -> tuple[float | None, float]:
    """(дней запаса, звезд/день); None — продаж нет, прогноз невозможен"""
    rate = sales_rate_stars_per_day()
    need_per_day = rate * get_star_cost_ton_db()
    # расход кошелька считаем по всем выдачам в рублях себестоимости (звезды, premium, призы): у premium в star_costs звезд 0,
    # и «звезды в день × цена звезды» его не видел, хотя один premium на 3 месяца — это ~8,7 TON, как 800 звезд
    try:
        now = int(time.time()); days = 7
        first = db_query("SELECT MIN(created_at) FROM star_costs", fetchone=True)[0] or now
        window = max(1.0, min(days, (now - first) / 86400.0))
        spent_rub = db_query("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ?", (now - days * 86400,), fetchone=True)[0] or 0
        ton_rub = float(_setting("last_ton_rub", 0) or 0)
        if ton_rub > 0 and spent_rub > 0:
            need_per_day = max(need_per_day, spent_rub / window / ton_rub)
    except Exception as e:
        logging.warning(f"wallet_runway: {e}")
    if need_per_day <= 0:
        return None, rate
    return max(0.0, wallet_equiv_ton(balance_ton) - 0.05) / need_per_day, rate   # TON + USDT в пересчете по курсу fragment

def runway_text(balance_ton: float) -> str:
    days, rate = wallet_runway(balance_ton)
    if days is None:
        return "нет продаж за последнюю неделю — прогноз недоступен"
    d = f"{days:.1f}" if days < 10 else f"{days:.0f}"
    return f"~{d} дн. (продается ~{rate:.0f} ⭐/день за 7 дн.)"

RUNWAY_ALERT_DAYS = 1

async def check_wallet_runway_alert():
    """раз в сутки предупреждаем в инфо, если запаса кошелька не больше RUNWAY_ALERT_DAYS дней (по умолчанию 1)"""
    if not WALLET_ADDRESS:
        return
    bal = await get_ton_balance_raw(WALLET_ADDRESS)
    if bal is None or bal <= 0:
        return
    days, rate = wallet_runway(bal)
    if days is None or days > RUNWAY_ALERT_DAYS:
        return
    if time.time() - float(_setting("runway_alert_ts", 0)) < 86400:
        return
    _set_setting("runway_alert_ts", time.time())
    await log_to_group(
        f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>запас кошелька заканчивается</b>\n\n"
        f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> баланс: {wallet_text(bal)}\n"
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> при текущих продажах (~{rate:.0f} ⭐/день) хватит на: <b>{runway_text(bal)}</b>\n"
        "пополните кошелек заранее.", TOPIC_MAIN)

# --- воронка продаж: аналитика + автоматические напоминания по шагам ---

FUNNEL_STEPS = [
    ("start", "запустили бота"),
    ("buy_open", "открыли «купить звезды»"),
    ("amount", "выбрали количество"),
    ("recipient", "выбрали получателя"),
    ("pay_method", "выбрали способ оплаты"),
    ("invoice", "создали счет"),
    ("paid", "оплатили"),
    ("delivered", "получили звезды"),
]
FUNNEL_BAR = 10

def period_start(p: str) -> int:
    now = datetime.datetime.now(MSK)
    if p == "t":
        return int(now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    if p == "7":
        return int(time.time()) - 7 * 86400
    if p == "30":
        return int(time.time()) - 30 * 86400
    return 0

PERIOD_NAMES = {"t": "сегодня", "7": "7 дней", "30": "30 дней", "a": "все время"}

def backfill_events():
    """разово: восстанавливаем из истории шаги, которые раньше нигде не записывались (запуск, подписка, счета, оплата, выдача)"""
    if db_query("SELECT value FROM settings WHERE key = 'events_backfilled'", fetchone=True):
        return
    ins = lambda uid, st, ts, meta="история": db_query("INSERT INTO events (user_id, step, ts, meta) VALUES (?, ?, ?, ?)", (uid, st, ts, meta), commit=True)
    for uid, created in db_query("SELECT user_id, COALESCE(created_at, 0) FROM users", fetchall=True):
        ins(uid, "start", created)
    for uid, st, ts in db_query("SELECT user_id, status, created_at FROM sub_checks", fetchall=True):
        ins(uid, "sub_gate", ts)
        if st == "passed": ins(uid, "sub_pass", ts)
    for uid, st, ts in db_query("SELECT user_id, status, created_at FROM orders WHERE pay_type = 'stars'", fetchall=True):
        ins(uid, "invoice", ts)
        if st == "paid": ins(uid, "paid", ts)
    for uid, ts in db_query("SELECT user_id, created_at FROM transactions", fetchall=True):
        ins(uid, "delivered", ts)
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('events_backfilled', '1')", commit=True)
    db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('events_since', ?)", (str(int(time.time())),), commit=True)

FUNNEL_VIA = {"all": "всё", "bot": "бот", "miniapp": "мини-апп"}

def funnel_counts(since: int, via: str | None = None, until: int | None = None) -> dict:
    """via: None/'all' — все, 'bot' — только бот, 'miniapp' — только мини-апп (первый шаг = открыли мини-апп)"""
    out = {}
    until = until if until is not None else 1 << 40
    cond = " AND COALESCE(via, 'bot') = 'bot'" if via == "bot" else " AND via = 'miniapp'" if via == "miniapp" else ""
    for step, _ in FUNNEL_STEPS:
        if via == "miniapp" and step == "start":
            out[step] = db_query("SELECT COUNT(DISTINCT user_id) FROM events WHERE via = 'miniapp' AND ts >= ? AND ts < ? AND user_id NOT IN " + NOT_ADMIN, (since, until), fetchone=True)[0]
            continue
        out[step] = db_query("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = ? AND ts >= ? AND ts < ? AND user_id NOT IN " + NOT_ADMIN + cond, (step, since, until), fetchone=True)[0]
    return out

def _pct(a, b) -> str:
    return f"{a / b * 100:.0f}%" if b else "—"

def nudge_stats(since: int) -> dict:
    res = {}
    for kind in ("cart", "invoice", "idle"):
        rows = db_query("SELECT user_id, ts FROM funnel_nudges WHERE kind = ? AND ts >= ? AND user_id NOT IN " + NOT_ADMIN, (kind, since), fetchall=True)
        paid = sum(1 for uid, ts in rows if db_query("SELECT 1 FROM events WHERE user_id = ? AND step = 'paid' AND ts > ? AND ts <= ?", (uid, ts, ts + 48 * 3600), fetchone=True))
        res[kind] = (len(rows), paid)
    return res

def newbie_test_stats(days: int = 7) -> dict:
    """новички, которым показали счет: группа по суткам первого счета, оплатили ли в течение недели"""
    since = int(time.time()) - days * 86400
    # один запрос вместо «запрос на каждого новичка»: первая оплата в течение недели после первого счета
    rows = db_query("WITH f AS (SELECT e.user_id AS uid, MIN(e.ts) AS ts FROM events e WHERE e.step = 'invoice' AND e.ts >= ? AND e.user_id NOT IN " + NOT_ADMIN +
                    " AND NOT EXISTS (SELECT 1 FROM transactions t WHERE t.user_id = e.user_id AND t.created_at < e.ts) GROUP BY e.user_id) "
                    "SELECT uid, ts, EXISTS(SELECT 1 FROM events p WHERE p.user_id = f.uid AND p.step = 'paid' AND p.ts >= f.ts AND p.ts <= f.ts + 604800) FROM f", (since,), fetchall=True)
    out = {"A": [0, 0], "B": [0, 0]}
    for uid, ts, paid in rows:
        arm = "B" if newbie_test_arm(ts) else "A"
        out[arm][0] += 1
        if paid:
            out[arm][1] += 1
    return out

def funnel_text(p: str, via: str = "all") -> str:
    since = period_start(p)
    c = funnel_counts(since, via)
    top = max(c["start"], 1)
    since_ev = int(_setting("events_since", 0) or 0)
    lines = []
    prev = None
    worst = None
    for step, name in FUNNEL_STEPS:
        n = c[step]
        if via == "miniapp" and step == "start":
            name = "открыли мини-апп"
        if since < since_ev and step in _FUNNEL_MID and n == 0:  # шаг начали записывать позже, чем начинается период
            lines.append(f"{name}: <i>нет данных</i>")
            prev = None
            continue
        filled = min(FUNNEL_BAR, max(1 if n else 0, round(n / top * FUNNEL_BAR)))
        bar = "▰" * filled + "▱" * (FUNNEL_BAR - filled)  # обычный текст, не <code> (в нём блоки рисуются тёмными плашками)
        extra = f" ({_pct(n, prev)} от прошлого шага)" if prev is not None else ""
        lines.append(f"{name}: <b>{n}</b>{extra}\n{bar}")
        if prev is not None and prev >= 5 and n > 0:
            conv = n / prev if prev else 1
            if worst is None or conv < worst[0]:
                worst = (conv, FUNNEL_STEPS[FUNNEL_STEPS.index((step, name)) - 1][1], name, prev - n)
        prev = n
    sg = db_query("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = 'sub_gate' AND ts >= ? AND user_id NOT IN " + NOT_ADMIN, (since,), fetchone=True)[0]
    sp = db_query("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = 'sub_pass' AND ts >= ? AND user_id NOT IN " + NOT_ADMIN, (since,), fetchone=True)[0]
    repeat = db_query("SELECT COUNT(*) FROM (SELECT user_id FROM transactions WHERE user_id NOT IN " + NOT_ADMIN + " GROUP BY user_id HAVING COUNT(*) >= 2 AND MAX(created_at) >= ?)", (since,), fetchone=True)[0]
    ns = nudge_stats(since)
    on = _setting("funnel_nudges", "1") == "1"
    text = (f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> <b>воронка продаж — {PERIOD_NAMES[p]}" + (f" · {FUNNEL_VIA[via]}" if via != "all" else "") + "</b>\n\n" + "\n".join(lines) + "\n\n"
            f"<tg-emoji emoji-id='5323616932669203686'>📈</tg-emoji> старт → оплата: <b>{_pct(c['paid'], c['start'])}</b> · купили повторно: <b>{repeat}</b>\n"
            f"<tg-emoji emoji-id='5323575945796298626'>❤️</tg-emoji> подписка на канал: дошли {sg}, прошли {sp} ({_pct(sp, sg)})\n")
    ab = newbie_test_stats(7)
    if AB_NEWBIE_ON or ab["A"][0] or ab["B"][0]:
        def _ab(k):
            n, paid = ab[k]
            return f"{paid} из {n} ({_pct(paid, n)})"
        text += (f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> <b>тест наценки новичков</b>\n"
                 f"оплатили в течение 7 дней после первого счёта:\n"
                 f"· обычные дни, наценка {newbie_markup():g}%: {_ab('A')}\n"
                 f"· тестовые дни, наценка {newbie_markup() + AB_NEWBIE_EXTRA:g}%: {_ab('B')}\n")
        if min(ab["A"][0], ab["B"][0]) < 30:
            text += "<i>пока мало данных, разница может быть случайной</i>\n"
        if not AB_NEWBIE_ON:
            text += "<i>тест сейчас выключен</i>\n"
    if worst:
        text += f"<tg-emoji emoji-id='5323795899661463954'>📉</tg-emoji> больше всего теряем: «{worst[1]}» → «{worst[2]}» (ушли {worst[3]}, конверсия {worst[0] * 100:.0f}%)\n"
    text += (f"\n<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> авто-напоминания: <b>{'включены' if on else 'выключены'}</b>\n"
             f"брошенная покупка: {ns['cart'][0]} → оплатили {ns['cart'][1]} · истекший счет: {ns['invoice'][0]} → {ns['invoice'][1]} · не открывшим бота: {ns['idle'][0]} → {ns['idle'][1]}")
    if since < since_ev:
        text += f"\n\n<i>шаги «открыли купить» … «способ оплаты» записываются с {_fmt_dt(since_ev)[:10]}, раньше их не фиксировали — за более ранний период они занижены.</i>"
    return text

_funnel_via = {}  # админ → выбранный канал воронки

def funnel_kb(p: str, via: str = "all") -> InlineKeyboardMarkup:
    per = [InlineKeyboardButton(text=("• " if p == k else "") + name, callback_data=f"admin_funnel_{k}") for k, name in PERIOD_NAMES.items()]
    vrow = [InlineKeyboardButton(text=("• " if via == k else "") + name, callback_data=f"admin_funnelvia_{k}_{p}") for k, name in FUNNEL_VIA.items()]
    on = _setting("funnel_nudges", "1") == "1"
    return InlineKeyboardMarkup(inline_keyboard=[
        per[:2], per[2:], vrow,
        [InlineKeyboardButton(text="по источникам", callback_data=f"admin_funnel_src_{p}", icon_custom_emoji_id="5323449209901326661"),
         InlineKeyboardButton(text="авто-напоминания: " + ("выкл" if on else "вкл"), callback_data=f"admin_funnel_nudge_{p}", icon_custom_emoji_id="5323617336396130060")],
        [InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])

@dp.callback_query(F.data.regexp(r"^admin_funnel_(t|7|30|a)$"))
async def admin_funnel(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    p = callback.data.rsplit("_", 1)[1]
    via = _funnel_via.get(callback.from_user.id, "all")
    await render_screen(callback, funnel_text(p, via), funnel_kb(p, via))

@dp.callback_query(F.data.regexp(r"^admin_funnelvia_(all|bot|miniapp)_(t|7|30|a)$"))
async def admin_funnel_via(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    _, _, via, p = callback.data.split("_")
    _funnel_via[callback.from_user.id] = via
    await render_screen(callback, funnel_text(p, via), funnel_kb(p, via))

@dp.callback_query(F.data.regexp(r"^admin_funnel_nudge_(t|7|30|a)$"))
async def admin_funnel_nudge_toggle(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    p = callback.data.rsplit("_", 1)[1]
    _set_setting("funnel_nudges", "0" if _setting("funnel_nudges", "1") == "1" else "1")
    await callback.answer("авто-напоминания " + ("включены" if _setting("funnel_nudges") == "1" else "выключены"))
    via = _funnel_via.get(callback.from_user.id, "all")
    await render_screen(callback, funnel_text(p, via), funnel_kb(p, via))

@dp.callback_query(F.data.regexp(r"^admin_funnel_src_(t|7|30|a)$"))
async def admin_funnel_sources(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    p = callback.data.rsplit("_", 1)[1]
    since = period_start(p)
    rows = db_query("SELECT COALESCE(source, 'не определен'), COUNT(*) FROM users WHERE COALESCE(created_at, 0) >= ? AND user_id NOT IN " + NOT_ADMIN + " GROUP BY 1 ORDER BY 2 DESC", (since,), fetchall=True)
    lines = []
    for src, n in rows[:20]:
        if src == "не определен":
            cond, args = "u.source IS NULL", (since,)
        else:
            cond, args = "u.source = ?", (src, since)
        buyers, rev = db_query(f"SELECT COUNT(DISTINCT t.user_id), COALESCE(SUM(t.amount_rub), 0) FROM users u JOIN transactions t ON t.user_id = u.user_id WHERE {cond} AND COALESCE(u.created_at, 0) >= ? AND u.user_id NOT IN {NOT_ADMIN}", args, fetchone=True)
        lines.append(f"<b>{html.escape(src)}</b>: пришло {n}, купили {buyers} ({_pct(buyers, n)}), принесли {rev:.0f} ₽")
    text = (f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>источники трафика — {PERIOD_NAMES[p]}</b>\n"
            "<i>новые пользователи по тому, откуда пришли (ссылка /start)</i>\n\n" + ("\n".join(lines) if lines else "новых пользователей за период нет.")
            + "\n\n<i>рекламные ссылки вида t.me/бот?start=src_название попадут сюда как «реклама название».</i>")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к воронке", callback_data=f"admin_funnel_{p}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, text, kb)

# --- авто-напоминания по шагам воронки ---

NUDGE_HOURS = range(11, 22)
NUDGE_COOLDOWN = 48 * 3600
NUDGE_PER_RUN = 15
_FUNNEL_MID = ("buy_open", "amount", "recipient", "pay_method")

def _nudge_ok(uid: int, now: int) -> bool:
    if uid in ADMIN_IDS or block_reason(uid) is not None or not get_user(uid):
        return False
    if db_query("SELECT 1 FROM funnel_nudges WHERE user_id = ? AND ts >= ?", (uid, now - NUDGE_COOLDOWN), fetchone=True):
        return False
    return not db_query("SELECT 1 FROM orders WHERE user_id = ? AND status = 'pending' AND created_at >= ?", (uid, now - 3600), fetchone=True)

async def _send_nudge(uid: int, kind: str, text: str, kb: InlineKeyboardMarkup):
    if not notify_slot(uid):   # дневной лимит рекламных уведомлений — напоминание не шлем и не засчитываем
        return
    db_query("INSERT INTO funnel_nudges (user_id, kind, ts) VALUES (?, ?, ?)", (uid, kind, int(time.time())), commit=True)
    try:
        await bot.send_message(uid, text, reply_markup=kb)
    except Exception as e:
        logging.info(f"напоминание воронки {kind} не доставлено {uid}: {e}")
    await asyncio.sleep(0.1)

def _buy_kb(n: int | None) -> InlineKeyboardMarkup:
    if n:
        btn = InlineKeyboardButton(text=f"купить {n}⭐", url=f"https://t.me/{BOT_USERNAME}?start=buy_{n}", style="success", icon_custom_emoji_id="5323490746530050167")
    else:
        btn = InlineKeyboardButton(text="купить звезды", callback_data="buy_menu", style="success", icon_custom_emoji_id="5323490746530050167")
    return InlineKeyboardMarkup(inline_keyboard=[[btn]])

async def run_funnel_nudges() -> int:
    """один проход: возвращает число отправленных; вынесено из планировщика, чтобы тестировать"""
    now = int(time.time())
    sent = 0
    # 1) открыл «купить», но счет не создал (прошло 24–48 часов с последнего шага)
    mid = ",".join(f"'{x}'" for x in _FUNNEL_MID)
    for uid, last in db_query(f"SELECT user_id, MAX(ts) FROM events WHERE step IN ({mid}) AND ts >= ? AND user_id NOT IN {NOT_ADMIN} GROUP BY user_id HAVING MAX(ts) <= ?", (now - 48 * 3600, now - 24 * 3600), fetchall=True):
        if sent >= NUDGE_PER_RUN: return sent
        if db_query("SELECT 1 FROM events WHERE user_id = ? AND step IN ('invoice', 'paid') AND ts >= ?", (uid, last - 5), fetchone=True) or not _nudge_ok(uid, now):
            continue
        am = db_query("SELECT meta FROM events WHERE user_id = ? AND step = 'amount' AND ts <= ? AND meta GLOB '[0-9]*' ORDER BY ts DESC LIMIT 1", (uid, last + 5), fetchone=True)
        n = int(am[0]) if am and am[0].isdigit() and MIN_STARS <= int(am[0]) <= MAX_STARS else None
        price = await get_unit_price(uid)
        txt = ("<tg-emoji emoji-id='5323662583876594792'>❤️</tg-emoji> <b>вы не закончили покупку</b>\n\n"
               + (f"вы выбирали <b>{n} ⭐</b> — сейчас это <b>{n * price:.2f} ₽</b>.\n" if n else f"сейчас 1 ⭐ стоит <b>{price:.2f} ₽</b>.\n")
               + "завершите заказ за минуту — звезды придут сразу после оплаты.")
        await _send_nudge(uid, "cart", txt, _buy_kb(n)); sent += 1
    # 2) счет выставлен, но не оплачен и уже истек (24–48 часов)
    for oid, uid, stars, created in db_query("SELECT id, user_id, stars, created_at FROM orders WHERE pay_type = 'stars' AND status = 'pending' AND created_at >= ? AND created_at <= ?", (now - 48 * 3600, now - 24 * 3600), fetchall=True):
        if sent >= NUDGE_PER_RUN: return sent
        if not _nudge_ok(uid, now) or db_query("SELECT 1 FROM transactions WHERE user_id = ? AND created_at >= ?", (uid, created), fetchone=True):
            continue
        txt = (f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>ваш счет на {stars} ⭐ устарел</b>\n\n"
               "оплата не поступила, а ссылка на оплату действует недолго. создайте новый счет — это одно нажатие.")
        await _send_nudge(uid, "invoice", txt, _buy_kb(stars if MIN_STARS <= stars <= MAX_STARS else None)); sent += 1
    # 3) запустил бота 2–24 часа назад и ничего не открыл
    ev_since = int(_setting("events_since", 0) or 0)  # до запуска журнала действия людей не записывались — по ним «ничего не открыл» утверждать нельзя
    for uid, st_ts in db_query("SELECT user_id, MIN(ts) FROM events WHERE step = 'start' AND ts >= ? AND ts <= ? AND ts >= ? AND user_id NOT IN " + NOT_ADMIN + " GROUP BY user_id", (now - 24 * 3600, now - 2 * 3600, ev_since), fetchall=True):
        if sent >= NUDGE_PER_RUN: return sent
        u = get_user(uid)
        if not u or (u[3] or 0) > 0 or not _nudge_ok(uid, now):
            continue
        if db_query("SELECT 1 FROM events WHERE user_id = ? AND ts > ? AND step NOT IN ('start')", (uid, st_ts + 5), fetchone=True):
            continue
        price = await get_unit_price(uid)
        txt = ("<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>рады, что вы с нами!</b>\n\n"
               f"сейчас 1 ⭐ стоит <b>{price:.2f} ₽</b>, звезды приходят сразу после оплаты. загляните в рулетку — там скидки на первую покупку.")
        await _send_nudge(uid, "idle", txt, _buy_kb(None)); sent += 1
    return sent

async def funnel_nudge_scheduler():
    while True:
        await asyncio.sleep(1200)
        try:
            if _setting("funnel_nudges", "1") != "1" or datetime.datetime.now(MSK).hour not in NUDGE_HOURS:
                continue
            n = await run_funnel_nudges()
            if n:
                logging.info(f"авто-напоминания воронки отправлено: {n}")
        except Exception as e:
            logging.error(f"funnel_nudge_scheduler error: {e}")

# --- радар новых подарков telegram: бот видит новый подарок раньше, чем о нем узнают в чатах, и зовет подписанных покупать звезды ---

GIFT_RADAR_INTERVAL = 60

def gift_amount(star_count: int) -> int:
    """сколько звезд предложить купить под подарок: не меньше минимального заказа"""
    return max(MIN_STARS, int(star_count or 0))

def _render_gift_png(data: bytes, kind: str) -> bytes:
    """картинка подарка на белом фоне 1000×1000: из анимированного стикера (tgs) берется самый «полный» кадр"""
    from PIL import Image
    import io
    S = 1000
    bg = Image.new("RGBA", (S, S), (255, 255, 255, 255))
    if kind == "tgs":
        from rlottie_python import LottieAnimation
        tmp = f"/tmp/gift_{int(time.time() * 1000)}.tgs"
        with open(tmp, "wb") as f:
            f.write(data)
        try:
            anim = LottieAnimation.from_tgs(tmp)
            n = max(1, anim.lottie_animation_get_totalframe())
            best, best_area = None, -1
            for fr in (0, n // 8, n // 4, n // 2):
                im = anim.render_pillow_frame(frame_num=min(fr, n - 1), width=760, height=760).convert("RGBA")
                area = sum(1 for a in im.getchannel("A").getdata() if a > 40)
                if area > best_area:
                    best, best_area = im, area
        finally:
            try: os.remove(tmp)
            except OSError: pass
        im = best
    else:
        im = Image.open(io.BytesIO(data)).convert("RGBA")
        im.thumbnail((760, 760))
    bg.alpha_composite(im, ((S - im.width) // 2, (S - im.height) // 2))
    out = io.BytesIO()
    bg.convert("RGB").save(out, "PNG", optimize=True)
    return out.getvalue()

async def gift_image(g: dict):
    """PNG подарка на белом фоне или None (тогда оповещение уйдет текстом)"""
    st = g.get("sticker") or {}
    try:
        if st.get("is_video"):
            fid, kind = (st.get("thumbnail") or {}).get("file_id"), "img"
        else:
            fid, kind = st.get("file_id"), ("tgs" if st.get("is_animated") else "img")
        if not fid:
            return None
        f = await bot.get_file(fid)
        buf = await bot.download_file(f.file_path)
        return await asyncio.to_thread(_render_gift_png, buf.read(), kind)
    except Exception as e:
        logging.warning(f"gift_image: {e}")
        return None

async def _gift_alert_text(g: dict) -> tuple[str, "InlineKeyboardMarkup"]:
    price = int(g.get("star_count") or 0)
    amt = gift_amount(price)
    limit = ""
    if g.get("total_count"):
        limit = f"\nлимитированный: всего {g['total_count']}" + (f", осталось {g['remaining_count']}" if g.get("remaining_count") is not None else "")
    note = f"\n(минимальная покупка у нас — {MIN_STARS} ⭐)" if price < MIN_STARS else ""
    ce = (g.get("sticker") or {}).get("custom_emoji_id")   # стикер подарка — кастомный эмодзи: стикером его отправить нельзя, показываем в тексте
    icon = f"<tg-emoji emoji-id='{ce}'>🎁</tg-emoji>" if ce else "<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji>"
    text = (f"{icon} <b>вышел новый подарок!</b>\n\n"
            f"<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> цена: <b>{price} ⭐</b>{limit}{note}\n"
            "новые подарки раскупают за минуты — успейте пополнить звезды.")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"купить {amt}⭐", url=f"https://t.me/{BOT_USERNAME}?start=buy_{amt}", style="success", icon_custom_emoji_id="5323490746530050167")],
    ])
    return text, kb

async def send_gift_alerts(new_gifts: list, pngs: dict | None = None) -> tuple[int, int]:
    """рассылка ВСЕМ пользователям бота (кроме заблокированных нами); возвращает (отправлено, всего)"""
    rows = db_query("SELECT user_id FROM users WHERE COALESCE(blocked, 0) = 0", fetchall=True) or []
    ids = [r[0] for r in rows]
    sent = 0
    for g in new_gifts:
        text, kb = await _gift_alert_text(g)
        png = pngs.get(str(g["id"])) if pngs is not None else await gift_image(g)
        photo_id = None   # после первой отправки используем file_id — картинка заливается один раз
        async def one(uid):
            nonlocal photo_id
            try:
                if png:
                    m = await bot.send_photo(uid, photo_id or BufferedInputFile(png, filename="gift.png"), caption=text, reply_markup=kb)
                    if not photo_id and m.photo:
                        photo_id = m.photo[-1].file_id
                else:
                    await bot.send_message(uid, text, reply_markup=kb)
                return True
            except Exception as e:
                logging.info(f"gift alert {uid}: {e}")
                return False
        for i in range(0, len(ids), 20):
            res = await asyncio.gather(*(one(u) for u in ids[i:i + 20]))
            sent += sum(res)
            await asyncio.sleep(1)
    return sent, len(ids)

# --- радар подарков в RICH VPN (бот bedolaga на этом же сервере): то же оповещение, но купить — в grace ---
# список людей — из API RICH VPN (/users?status=active), шлём сами токеном бота RICH VPN:
# у API рассылок bedolaga кнопки только встроенные (баланс, партнерка), ссылку на grace туда не поставить.
RICH_BOT_TOKEN = os.getenv("RICH_BOT_TOKEN", "").strip()
RICH_API_URL = os.getenv("RICH_API_URL", "https://hooks.richvpn.fun").rstrip("/")
RICH_API_TOKEN = os.getenv("RICH_API_TOKEN", "").strip()
RICH_SRC = "rv"   # метка источника в ссылке: ?start=buy_N_rv → «реклама rv» (из RICH VPN)
_rich_bot = None

def rich_on() -> bool:
    return bool(RICH_BOT_TOKEN and RICH_API_TOKEN) and _setting("rich_gift_radar", "1") == "1"

def rich_bot():
    global _rich_bot
    if _rich_bot is None:
        _rich_bot = Bot(token=RICH_BOT_TOKEN, default=DefaultBotProperties(parse_mode="HTML"))
    return _rich_bot

async def rich_user_ids() -> list[int]:
    """telegram id активных пользователей RICH VPN (по страницам по 200)"""
    ids, off = [], 0
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=60)) as sess:
        while True:
            async with sess.get(f"{RICH_API_URL}/users", params={"status": "active", "limit": 200, "offset": off},
                                headers={"X-API-Key": RICH_API_TOKEN}) as r:
                if r.status != 200:
                    raise RuntimeError(f"RICH VPN /users ответил {r.status}")
                j = await r.json()
            items = j.get("items") or []
            ids += [int(u["telegram_id"]) for u in items if u.get("telegram_id")]
            off += len(items)
            if not items or off >= int(j.get("total") or 0):
                break
    return list(dict.fromkeys(ids))

def _rich_gift_text(g: dict) -> tuple[str, "InlineKeyboardMarkup"]:
    """тот же текст, что в grace, но обычные эмодзи (пак grace у бота RICH VPN не отрисуется) и «купить можно в grace»"""
    price = int(g.get("star_count") or 0)
    amt = gift_amount(price)
    limit = ""
    if g.get("total_count"):
        limit = f"\nлимитированный: всего {g['total_count']}" + (f", осталось {g['remaining_count']}" if g.get("remaining_count") is not None else "")
    note = f"\n(минимальная покупка в grace — {MIN_STARS} ⭐)" if price < MIN_STARS else ""
    text = ("🎁 <b>вышел новый подарок в Telegram!</b>\n\n"
            f"💰 цена: <b>{price} ⭐</b>{limit}{note}\n"
            "новые подарки раскупают за минуты — успейте пополнить звезды.\n\n"
            "⭐ купить звезды можно в нашем боте <b>grace</b>: дешевле, чем в Telegram, звезды приходят за секунды после оплаты.")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"купить {amt}⭐ в grace", url=f"https://t.me/{BOT_USERNAME}?start=buy_{amt}_{RICH_SRC}", style="success")],
    ])
    return text, kb

async def send_gift_alerts_rich(new_gifts: list, pngs: dict) -> tuple[int, int, int]:
    """рассылка пользователям RICH VPN; кто уже есть в grace, получил оповещение там — им не шлём.
    возвращает (отправлено, получателей, пропущено как клиенты grace)"""
    ids = await rich_user_ids()
    ours = {r[0] for r in db_query("SELECT user_id FROM users", fetchall=True) or []}
    to = [u for u in ids if u not in ours]
    rb = rich_bot()
    sent = 0
    for g in new_gifts:
        text, kb = _rich_gift_text(g)
        png = pngs.get(str(g["id"]))
        photo_id = None
        async def one(uid):
            nonlocal photo_id
            for _ in range(2):
                try:
                    if png:
                        m = await rb.send_photo(uid, photo_id or BufferedInputFile(png, filename="gift.png"), caption=text, reply_markup=kb)
                        if not photo_id and m.photo:
                            photo_id = m.photo[-1].file_id
                    else:
                        await rb.send_message(uid, text, reply_markup=kb)
                    return True
                except TelegramRetryAfter as e:
                    await asyncio.sleep(min(e.retry_after, 30) + 1)
                except Exception as e:
                    logging.info(f"rich gift alert {uid}: {e}")
                    return False
            return False
        if png and to:   # первая отправка заливает картинку — дальше file_id параллельно
            sent += await one(to[0])
            rest = to[1:]
        else:
            rest = to
        for i in range(0, len(rest), 20):
            res = await asyncio.gather(*(one(u) for u in rest[i:i + 20]))
            sent += sum(res)
            await asyncio.sleep(1)
    return sent, len(to), len(ids) - len(to)

async def _rich_radar(new: list, pngs: dict) -> str:
    if not rich_on():
        return ""
    try:
        s, t, skip = await send_gift_alerts_rich(new, pngs)
        return f"\nв RICH VPN: оповещено {s} из {t} (ещё {skip} уже клиенты grace — им пришло тут)."
    except Exception as e:
        logging.error(f"rich gift radar: {e}")
        return f"\nв RICH VPN не разослано: {html.escape(str(e))[:200]} @cakewatch"

async def check_gift_upgrades(gifts: list):
    """апгрейд подарка в nft: telegram отдает upgrade_star_count у подарков, которые можно апгрейдить.
    новый апгрейд или новая цена — в инфо радара (подписчикам не рассылаем)"""
    now = {str(g["id"]): int(g["upgrade_star_count"]) for g in gifts if g.get("upgrade_star_count")}
    raw = _setting("known_upgrades", "")
    if not raw:   # первый запуск: запоминаем текущие апгрейды, никого не оповещаем
        _set_setting("known_upgrades", json.dumps(now))
        return
    known = {k: int(v) for k, v in json.loads(raw).items()}
    if now == known:
        return
    _set_setting("known_upgrades", json.dumps(now))
    by_id = {str(g["id"]): g for g in gifts}
    lines = []
    for gid, price in now.items():
        if known.get(gid) == price:
            continue
        was = f" (было {known[gid]} ⭐)" if gid in known else ""
        lines.append(f"подарок {by_id[gid].get('star_count')} ⭐ → апгрейд в nft: <b>{price} ⭐</b>{was}")
    if lines:
        await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>радар апгрейдов:</b>\n" + "\n".join(lines), TOPIC_MAIN)

async def check_new_gifts():
    res, err = await tg_api("getAvailableGifts", {})
    if err or not res:
        logging.warning(f"getAvailableGifts: {err}")
        return
    gifts = res.get("gifts", [])
    await check_gift_upgrades(gifts)
    ids = [str(g["id"]) for g in gifts]
    raw = _setting("known_gifts", "")
    if not raw:   # первый запуск: запоминаем текущий список, никого не оповещаем
        _set_setting("known_gifts", json.dumps(ids))
        return
    known = set(json.loads(raw))
    new = [g for g in gifts if str(g["id"]) not in known]
    if not new:
        return
    _set_setting("known_gifts", json.dumps(sorted(known | set(ids))))
    pngs = {str(g["id"]): await gift_image(g) for g in new}   # картинка рендерится один раз на оба бота
    (sent, total), rich = await asyncio.gather(send_gift_alerts(new, pngs), _rich_radar(new, pngs))
    names = ", ".join(f"{g.get('star_count')} ⭐" for g in new)
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>радар подарков:</b> вышло новых подарков: {len(new)} ({names}). оповещено {sent} из {total} подписанных.{rich}", TOPIC_MAIN)

async def gift_radar_scheduler():
    while True:
        try:
            await check_new_gifts()
        except Exception as e:
            logging.error(f"gift_radar: {e}")
        await asyncio.sleep(GIFT_RADAR_INTERVAL)

# --- проблемные заказы: оплачено, но звезды не выданы ---

def problems_btn(text: str) -> InlineKeyboardButton:
    """кнопка «проблемные заказы»: зеленая, если проблем нет, красная — если есть"""
    n = len(find_problem_orders())
    return InlineKeyboardButton(text=text, callback_data="admin_problems_0", style="danger" if n else "success",
                                icon_custom_emoji_id="5323780888750763308" if n else "5323615283401763691")

PROBLEM_GRACE_SEC = 600   # заказ, оплаченный меньше 10 минут назад, еще может выдаваться
PB_PER_PAGE = 5

def find_problem_orders(grace: float | None = None) -> list[dict]:
    """оплаченные заказы на звезды, которым не нашлось выдачи (transactions) и которые не закрыты вручную"""
    now = int(time.time())
    paid = db_query("SELECT id, user_id, amount_rub + COALESCE(balance_part, 0), stars, recipient, created_at, COALESCE(paid_at, created_at), COALESCE(delivery_status, ''), COALESCE(fail_reason, ''), COALESCE(resolved, 0), COALESCE(resolution, ''), payment_id, pay_type, COALESCE(bonus_stars, 0) "
                    "FROM orders WHERE pay_type IN ('stars', 'premium') AND status = 'paid' ORDER BY COALESCE(paid_at, created_at)", fetchall=True)
    txs = db_query("SELECT id, user_id, stars, created_at, COALESCE(premium_months, 0) FROM transactions ORDER BY created_at", fetchall=True)
    by_user: dict[int, list] = {}
    for t in txs:
        by_user.setdefault(t[1], []).append(t)   # сопоставляем только с продажами того же покупателя, а не со всей таблицей
    used: set[int] = set()
    out = []
    for oid, uid, amt, stars, recip, created, paid_at, dstatus, freason, resolved, resolution, pid, ptype, obonus in paid:
        prem = ptype == "premium"
        match = next((t for t in by_user.get(uid, ()) if t[0] not in used and ((t[4] == stars) if prem else (t[2] == stars and not t[4])) and paid_at - 5 <= t[3] <= paid_at + 12 * 3600), None)
        if match:
            used.add(match[0])
            continue
        if resolved:
            continue
        if dstatus == "failed" or now - paid_at > (PROBLEM_GRACE_SEC if grace is None else grace):
            out.append({"id": oid, "user_id": uid, "amount": amt, "stars": stars, "send": stars + (0 if prem else (obonus or 0)), "recipient": recip, "created": created, "paid_at": paid_at,
                        "status": dstatus, "reason": freason, "provider": "platega" if str(pid).startswith("platega:") else "cryptobot" if str(pid).startswith("cryptobot:") else "юkassa", "premium": prem})
    return out

def _problem_card_text(o: dict) -> str:
    u = get_user(o["user_id"])
    uname = html.escape(_uname(u[1] if u else None))
    why = o["reason"] or ("выдача не завершилась (бот перезапускался или не получил ответ)" if o["status"] != "failed" else "fragment отказал")
    item = f"telegram premium на {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
    return (f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>заказ #{o['id']}: оплачен, {'premium не активирован' if o.get('premium') else 'звезды не выданы'}</b>\n\n"
            f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> покупатель: {uname} (<code>{o['user_id']}</code>)\n"
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> {item} для {html.escape(str(o['recipient']))} · {o['amount']:.2f} руб. ({o['provider']})\n"
            f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> оплачен: {_fmt_dt(o['paid_at'])} ({humanize_sec(time.time() - o['paid_at'])} назад)\n"
            f"причина: {html.escape(str(why))}\n\n"
            "<i>перед повторной выдачей убедитесь, что звезды действительно не дошли (спросите получателя): иначе он получит их дважды.</i>")

@dp.callback_query(F.data.regexp(r"^admin_problems_\d+$"))
async def admin_problems(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    page = int(callback.data.rsplit("_", 1)[1])
    items = find_problem_orders()
    pages = max(1, -(-len(items) // PB_PER_PAGE))
    page = min(page, pages - 1)
    chunk = items[page * PB_PER_PAGE:(page + 1) * PB_PER_PAGE]
    rows = [[InlineKeyboardButton(text=f"#{o['id']} · {_uname((get_user(o['user_id']) or [0, None])[1])[:16]} · {('premium ' + str(o['stars']) + ' мес.') if o.get('premium') else str(o['stars']) + ' ⭐'} · {o['amount']:.0f} ₽", callback_data=f"pb_{o['id']}")] for o in chunk]
    nav = []
    if page > 0: nav.append(InlineKeyboardButton(text="назад", callback_data=f"admin_problems_{page - 1}", icon_custom_emoji_id="5323458882167676451"))
    if page < pages - 1: nav.append(InlineKeyboardButton(text="вперед", callback_data=f"admin_problems_{page + 1}", icon_custom_emoji_id="5323458882167676451"))
    if nav: rows.append(nav)
    rows.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    text = ("<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>проблемные заказы</b>\n"
            "<i>оплачены, но звезды не выданы</i>\n\n"
            + (f"всего: <b>{len(items)}</b>. нажмите на заказ, чтобы выдать звезды повторно, вернуть деньги на баланс или закрыть." if items else "таких заказов нет — все оплаченные заказы выданы."))
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))

def _find_problem(oid: int):
    return next((o for o in find_problem_orders() if o["id"] == oid), None)

@dp.callback_query(F.data.regexp(r"^pb_\d+$"))
async def pb_open(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[1])
    o = _find_problem(oid)
    if not o:
        await callback.answer("заказ уже обработан или выдан", show_alert=True)
        return await admin_problems_refresh(callback)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="выдать повторно", callback_data=f"pb_re_{oid}", style="success", icon_custom_emoji_id="5323425394307671313"),
         InlineKeyboardButton(text="вернуть на баланс", callback_data=f"pb_rf_{oid}", icon_custom_emoji_id="5323785381286554819")],
        [InlineKeyboardButton(text="пометить выполненным", callback_data=f"pb_ok_{oid}", icon_custom_emoji_id="5323615283401763691")],
        [InlineKeyboardButton(text="карточка покупателя", callback_data=f"ucard_{o['user_id']}", icon_custom_emoji_id="5323623654293023163")],
        [InlineKeyboardButton(text="к списку", callback_data="admin_problems_0", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, _problem_card_text(o), kb)

async def admin_problems_refresh(callback):
    items = find_problem_orders()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_problems_0", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"проблемных заказов: {len(items)}", kb)

def _confirm_kb(yes_cb: str, oid: int, yes_text: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=yes_text, callback_data=yes_cb, style="danger", icon_custom_emoji_id="5323780888750763308")],
        [InlineKeyboardButton(text="отмена", callback_data=f"pb_{oid}", icon_custom_emoji_id="5323458882167676451")]])

@dp.callback_query(F.data.regexp(r"^pb_re_\d+$"))
async def pb_redeliver_ask(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[2]); o = _find_problem(oid)
    if not o: return await callback.answer("заказ уже обработан", show_alert=True)
    what = f"premium на {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
    await render_screen(callback, f"<b>выдать повторно {what} на {html.escape(str(o['recipient']))}?</b>\n\nfragment спишет TON с кошелька. если заказ уже дошел, получатель получит его дважды.", _confirm_kb(f"pb_reyes_{oid}", oid, "да, выдать"))

async def _prior_payment(o: dict):
    """есть ли в кошельке оплата этого проблемного заказа (значит fragment уже выдал, повторная покупка была бы второй)"""
    t_from = float(o.get("paid_at") or 0) - 30
    return await (find_premium_payment(o["stars"], t_from) if o.get("premium") else find_stars_payment(o.get("send", o["stars"]), t_from))

async def _problem_delivered(callback, oid: int, o: dict, fctx: dict, how: str = "выдано повторно админом"):
    """заказ из партнерского бота — статистика в его таблицах, клиенту пишет его бот"""
    pbo = (db_query("SELECT pb_id FROM orders WHERE id = ?", (oid,), fetchone=True) or [None])[0]
    if pbo and pbo in _pb_bots and not CUR_PB.get():
        tok = CUR_PB.set(pbo)
        try:
            return await _problem_delivered_impl(callback, oid, o, fctx, how)
        finally:
            CUR_PB.reset(tok)
    return await _problem_delivered_impl(callback, oid, o, fctx, how)

async def _problem_delivered_impl(callback, oid: int, o: dict, fctx: dict, how: str = "выдано повторно админом"):
    """заказ из «проблемных» выдан (повторной покупкой или подтвержден по кошельку): статистика, транзакция, уведомление, лог"""
    back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_problems_0", icon_custom_emoji_id="5323458882167676451")]])
    ub = get_user(o["user_id"])
    was_first = bool(ub and ub[3] == 0)
    if o.get("premium"):
        ref_id, bonus = None, 0
        update_user_stats_premium(o["user_id"], o["amount"])
        db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient, tx_hash, paid_at, deliver_sec, premium_months) VALUES (?, ?, 0, ?, ?, ?, ?, ?, ?)",
                 (o["user_id"], o["amount"], int(time.time()), o["recipient"], fctx.get("tx_hash"), int(o["paid_at"]), None, o["stars"]), commit=True)
        tx_paid_from_balance(o["user_id"], order_balance_part(oid))
        await premium_sale_log(o["user_id"], o["amount"], o["stars"], o["recipient"], order_pay_label(oid), order_via(oid), was_first)
    else:
        ref_id, bonus = update_user_stats(o["user_id"], o["amount"], o["stars"])
        d_row = db_query("SELECT discount_pct, discount_src FROM orders WHERE id = ?", (oid,), fetchone=True) or (None, None)
        db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, recipient, tx_hash, paid_at, deliver_sec, discount_pct, discount_src) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                 (o["user_id"], o["amount"], o["stars"], int(time.time()), o["recipient"], fctx.get("tx_hash"), int(o["paid_at"]), None, d_row[0], d_row[1]), commit=True)
        tx_paid_from_balance(o["user_id"], order_balance_part(oid))
        await stars_sale_log(o["user_id"], o["amount"], o["stars"], o["recipient"], order_pay_label(oid), order_via(oid), d_row[0], d_row[1], was_first)
    db_query("UPDATE orders SET delivery_status = 'ok', resolved = 1, resolution = ? WHERE id = ?", (f"{how} {callback.from_user.id}" if callback else how, oid), commit=True)
    track(o["user_id"], "delivered", "повторно")
    asyncio.create_task(ask_review(o["user_id"], delay=5))
    try: await bot.send_message(o["user_id"], (f"<tg-emoji emoji-id='5323425394307671313'>✉️</tg-emoji> premium на {PREMIUM_NAMES.get(o['stars'], o['stars'])} активирован для {html.escape(str(o['recipient']))}! приносим извинения за задержку." if o.get("premium")
                                                   else f"<tg-emoji emoji-id='5323425394307671313'>✉️</tg-emoji> {o['stars']} звезд отправлены на аккаунт {html.escape(str(o['recipient']))}! приносим извинения за задержку."))
    except Exception: pass
    if bonus > 0:
        try: await bot.send_message(ref_id, f"<tg-emoji emoji-id='5323638386030850283'>❤️</tg-emoji> ваш реферал {referee_label(o['user_id'], (get_user(o['user_id']) or [None, None])[1])} купил звезды! вам начислено <b>{bonus:.2f} руб.</b> на баланс.")
        except Exception: pass
    if callback is None:   # автопроверка: лог пишет вызывающий
        return
    what = f"premium {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
    await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {callback.from_user.id} повторно выдал заказ #{oid}: {what} для {html.escape(str(o['recipient']))}", TOPIC_MAIN)
    await render_screen(callback, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> заказ #{oid} выдан: {what} для {html.escape(str(o['recipient']))}. покупатель уведомлен.", back)

PB_AUTO_INTERVAL = 300          # как часто бот сам проверяет проблемные заказы по кошельку
PB_AUTO_WINDOW = 1800           # отправка fragment по заказу ищется в первые 30 мин после оплаты
PB_AUTO_MAX_AGE = 3 * 86400     # старее — только вручную (в последних 100 транзакциях кошелька их может уже не быть)

async def problem_auto_check():
    """проблемные заказы: если в кошельке есть отправка fragment на сумму заказа сразу после оплаты — заказ на самом деле выдан.
    закрываем его как выданный и пишем в инфо; если отправки нет — один раз пишем, что нужна ручная выдача или возврат"""
    noted = set(json.loads(_setting("pb_auto_noted", "[]")))
    now = time.time()
    for o in find_problem_orders():
        oid = o["id"]
        if now - o["paid_at"] > PB_AUTO_MAX_AGE:
            continue
        lock = f"redeliver:{oid}"
        if lock in payment_locks:
            continue
        payment_locks.add(lock)
        try:
            t0 = float(o["paid_at"])
            find = find_premium_payment if o.get("premium") else find_stars_payment
            prior = await find(o.get("send", o["stars"]), t0 - 30, t_to=t0 + PB_AUTO_WINDOW, min_age=300, limit=100)
            what = f"premium {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
            buyer = html.escape(_uname((get_user(o["user_id"]) or [0, None])[1]))
            if prior:
                await _problem_delivered(None, oid, o, {"tx_hash": prior[2]}, "подтверждено по кошельку автоматически")
                res = SimpleNamespace(cost_ton=prior[1], transaction_hash=prior[2])
                await (record_premium_cost(o["stars"], res) if o.get("premium") else record_star_cost(o.get("send", o["stars"]), res))
                await log_to_group(
                    f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>автопроверка: заказ #{oid} на самом деле выдан</b>\n\n"
                    f"{what} для {html.escape(str(o['recipient']))}, покупатель {buyer} (<code>{o['user_id']}</code>)\n"
                    f"в кошельке отправка {prior[1]:.4f} TON через {humanize_sec(max(0, prior[0] - t0))} после оплаты — <a href=\"https://tonviewer.com/transaction/{prior[2]}\">транзакция</a>\n"
                    "заказ закрыт как выданный, продажа записана, покупатель уведомлен.", TOPIC_MAIN)
            elif now - t0 > PB_AUTO_WINDOW + 600 and oid not in noted:
                noted.add(oid)
                _set_setting("pb_auto_noted", json.dumps(sorted(noted)[-300:]))
                await log_to_group(
                    f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>автопроверка: заказ #{oid} не выдан</b>\n\n"
                    f"{what} для {html.escape(str(o['recipient']))}, покупатель {buyer} (<code>{o['user_id']}</code>), {o['amount']:.2f} руб.\n"
                    f"в кошельке нет отправки на сумму заказа за {PB_AUTO_WINDOW // 60} мин после оплаты — звезды не ушли. "
                    "нужна ручная выдача или возврат: админка → проблемные заказы. @cakewatch", TOPIC_MAIN)
        except Exception as e:
            logging.error(f"problem_auto_check #{oid}: {e}")
        finally:
            payment_locks.discard(lock)
        await asyncio.sleep(2)

INTERRUPT_WAIT = 240     # отправка по прерванной выдаче могла прийти в сеть позже (очередь fragment-api) — столько ждем после оплаты, прежде чем выдавать заново

async def recover_interrupted():
    """заказы, оплаченные до старта бота и не выданные (бот перезапустили посреди выдачи, 24.10.2026 заказ #437):
    в кошельке есть отправка — сразу закрываем как выданный (клиент получает «отправлено», продажа пишется);
    отправки нет — помечаем сбоем, и автоповтор выдает заново (он еще раз проверяет кошелек)"""
    done: set = set()
    for _ in range(40):   # ~10 минут после старта
        pend = [o for o in find_problem_orders(grace=0) if o["paid_at"] < BOOT_TS and BOOT_TS - o["paid_at"] < 6 * 3600 and o["status"] != "failed" and o["id"] not in done]
        if not pend:
            return
        for o in pend:
            oid = o["id"]
            lock = f"redeliver:{oid}"
            if lock in payment_locks:
                continue
            payment_locks.add(lock)
            try:
                t0 = float(o["paid_at"])
                find = find_premium_payment if o.get("premium") else find_stars_payment
                prior = await find(o.get("send", o["stars"]), t0 - 30, t_to=max(t0 + 60, BOOT_TS + 180), min_age=0, limit=60)
                what = f"premium {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
                if prior:
                    done.add(oid)
                    await _problem_delivered(None, oid, o, {"tx_hash": prior[2]}, "выдача прервана перезапуском — подтверждено по кошельку")
                    res = SimpleNamespace(cost_ton=prior[1], transaction_hash=prior[2])
                    await (record_premium_cost(o["stars"], res) if o.get("premium") else record_star_cost(o.get("send", o["stars"]), res))
                    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>заказ #{oid}: выдача прервана перезапуском бота</b>\n\n"
                                       f"{what} для {html.escape(str(o['recipient']))} — в кошельке есть отправка через {humanize_sec(max(0, prior[0] - t0))} после оплаты "
                                       f"(<a href=\"https://tonviewer.com/transaction/{prior[2]}\">транзакция</a>). продажа записана, клиент уведомлен.", TOPIC_MAIN)
                elif time.time() - t0 > INTERRUPT_WAIT and time.time() - BOOT_TS > 90:
                    done.add(oid)
                    db_query("UPDATE orders SET delivery_status = 'failed', fail_reason = ? WHERE id = ? AND delivery_status IS NULL",
                             ("бот перезапускался до выдачи — звезды не ушли (кошелек проверен)", oid), commit=True)
                    logging.warning(f"восстановление: заказ #{oid} прерван до отправки — отдаю автоповтору")
            except Exception as e:
                logging.error(f"recover_interrupted #{oid}: {e}")
            finally:
                payment_locks.discard(lock)
        await asyncio.sleep(15)

async def problem_auto_check_scheduler():
    await asyncio.sleep(60)
    while True:
        try:
            await problem_auto_check()
        except Exception as e:
            logging.error(f"problem_auto_check_scheduler: {e}")
        await asyncio.sleep(PB_AUTO_INTERVAL)

# --- автоповтор выдачи: заказ оплачен, fragment однозначно отказал → бот сам пробует еще раз, пока человек не успел написать в поддержку ---
PB_RETRY_INTERVAL = 60        # как часто смотрим список проблемных заказов
PB_RETRY_DELAY = 90           # не раньше, чем через столько секунд после оплаты (сбой мог быть коротким)
PB_RETRY_MAX_AGE = 6 * 3600   # старше — только вручную
PB_RETRY_TRIES = 1            # автоматических повторов на заказ
# временный сбой на стороне fragment (их сервер 5xx, «temporary connection problem») — пробуем чаще: через 1,5 / 5 / 15 / 30 мин после оплаты
PB_RETRY_TEMP_AT = [90, 300, 900, 1800]
_FRAG_TEMP_RX = re.compile(r"TEMPORARY_FRAGMENT|ключ api|http 5\d\d|нет связи с fragment|Internal Server Error", re.I)

def _fragment_requires_review(reason) -> bool:
    return "FRAGMENT_PRICE_CHANGED" in str(reason or "").upper()


def _frag_temp(reason) -> bool:
    return bool(reason) and bool(_FRAG_TEMP_RX.search(str(reason)))

def _json_list(key: str) -> list:
    try: return json.loads(_setting(key, "[]") or "[]")
    except Exception: return []

def mark_ambiguous(oid: int):
    """заказ с неопределенным исходом (таймаут fragment): покупка могла пройти, автоповтор для него запрещен"""
    lst = _json_list("pb_ambiguous")
    if oid not in lst:
        lst.append(oid)
        _set_setting("pb_ambiguous", json.dumps(lst[-300:]))

async def problem_auto_retry():
    if _setting("pb_autoretry", "1") != "1" or fragment_paused():
        return
    since = float(_setting("pb_retry_since", "0") or 0)
    if not since:   # включили только что: старые сбои (про которые не знаем, был ли таймаут) автоматически не трогаем
        _set_setting("pb_retry_since", str(int(time.time())))
        return
    tries: dict = json.loads(_setting("pb_retry_tries", "{}") or "{}")
    ambiguous = set(_json_list("pb_ambiguous"))
    now = time.time()
    for o in find_problem_orders():
        oid = o["id"]
        n = int(tries.get(str(oid), 0))
        temp = _frag_temp(o.get("reason"))
        plan = PB_RETRY_TEMP_AT if temp else [PB_RETRY_DELAY] * PB_RETRY_TRIES
        if o["status"] != "failed" or oid in ambiguous or n >= len(plan) or _fragment_requires_review(o.get("reason")):
            continue
        if o["paid_at"] < since or now - o["paid_at"] < plan[n] or now - o["paid_at"] > PB_RETRY_MAX_AGE:
            continue
        last_try = n + 1 >= len(plan)
        lock = f"redeliver:{oid}"
        if lock in payment_locks:
            continue
        payment_locks.add(lock)
        try:
            tries[str(oid)] = int(tries.get(str(oid), 0)) + 1
            _set_setting("pb_retry_tries", json.dumps(dict(list(tries.items())[-300:])))
            what = f"premium {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
            prior = await _prior_payment(o)   # оплата заказа уже есть в кошельке — повторная покупка была бы второй
            if prior:
                logging.warning(f"автоповтор #{oid}: в кошельке уже есть оплата — не покупаю, жду автопроверку")
                continue
            fctx: dict = {}
            okk = await (issue_premium_via_fragment if o.get("premium") else issue_stars_via_fragment)(o["recipient"], o.get("send", o["stars"]), fctx)
            if fctx.get("wallet_empty"):   # кошелёк опять пуст — попытку не тратим, повторим после следующего пополнения (продажи на паузе)
                tries[str(oid)] = max(0, int(tries.get(str(oid), 1)) - 1)
                _set_setting("pb_retry_tries", json.dumps(dict(list(tries.items())[-300:])))
                continue
            if okk:
                await _problem_delivered(None, oid, o, fctx, "выдано автоповтором")
                await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>автоповтор: заказ #{oid} выдан</b>\n\n{what} для {html.escape(str(o['recipient']))}, "
                                   f"первая попытка не удалась ({html.escape(str(o['reason'] or 'без причины')[:120])}). клиент уведомлен, продажа записана.", TOPIC_MAIN)
            else:
                if fctx.get("ambiguous") or _fragment_requires_review(fctx.get("err_text")): mark_ambiguous(oid)
                elif not last_try and _frag_temp(fctx.get("err_text")):
                    logging.warning(f"автоповтор #{oid}: fragment всё ещё сбоит ({str(fctx.get('err_text'))[:100]}) — попытка {n + 1} из {len(plan)}, повторю позже")
                    continue
                await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>автоповтор заказа #{oid} не помог</b>\n\n{what} для {html.escape(str(o['recipient']))}, {o['amount']:.2f} руб.\n"
                                   f"причина: {html.escape(str(fctx.get('err_text') or 'неизвестно')[:150])}"
                                   + ("\n<b>fragment не ответил вовремя — звезды могли уйти, сначала проверьте кошелек</b>" if fctx.get("ambiguous") else "")
                                   + "\nнужна ручная выдача или возврат: админка → проблемные заказы. @cakewatch", TOPIC_MAIN)
        except Exception as e:
            logging.error(f"problem_auto_retry #{oid}: {e}")
        finally:
            payment_locks.discard(lock)
        await asyncio.sleep(2)

async def problem_auto_retry_scheduler():
    await asyncio.sleep(90)
    while True:
        try:
            await problem_auto_retry()
        except Exception as e:
            logging.error(f"problem_auto_retry_scheduler: {e}")
        await asyncio.sleep(PB_RETRY_INTERVAL)

@dp.callback_query(F.data.regexp(r"^pb_reyes_\d+$"))
async def pb_redeliver_do(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[2]); o = _find_problem(oid)
    if not o: return await callback.answer("заказ уже обработан", show_alert=True)
    lock = f"redeliver:{oid}"
    if lock in payment_locks:
        return await callback.answer("уже выполняется", show_alert=True)
    payment_locks.add(lock)
    try:
        await callback.answer("проверяю кошелек…")
        fctx = {}
        prior = await _prior_payment(o)
        if prior:
            kb_p = InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text="уже выдан — зафиксировать", callback_data=f"pb_pfix_{oid}", style="success", icon_custom_emoji_id="5323615283401763691")],
                [InlineKeyboardButton(text="к заказу", callback_data=f"pb_{oid}", icon_custom_emoji_id="5323458882167676451")]])
            return await render_screen(callback, f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>повторно не выдаю: в кошельке уже есть оплата этого заказа</b>\n\n"
                                       f"{prior[1]:.2f} TON, <a href=\"https://tonviewer.com/transaction/{prior[2]}\">транзакция</a> после оплаты заказа #{oid}. fragment, скорее всего, уже выдал заказ — повторная покупка спишет TON второй раз.\n\n"
                                       "проверьте в fragment/у клиента, что premium или звезды дошли. если да — нажмите «зафиксировать»: заказ закроется как выданный, клиенту уйдет уведомление, оплата привяжется к продаже.", kb_p)
        ok = await (issue_premium_via_fragment if o.get("premium") else issue_stars_via_fragment)(o["recipient"], o.get("send", o["stars"]), fctx)
        back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_problems_0", icon_custom_emoji_id="5323458882167676451")]])
        if not ok:
            err = html.escape(str(fctx.get("err_text", "неизвестная ошибка"))[:200])
            return await render_screen(callback, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> fragment не выдал заказ: <code>{err}</code>\n\nзаказ остался в списке.", back)
        await _problem_delivered(callback, oid, o, fctx)
    finally:
        payment_locks.discard(lock)

@dp.callback_query(F.data.regexp(r"^pb_pfix_\d+$"))
async def pb_premium_fix(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[2]); o = _find_problem(oid)
    if not o: return await callback.answer("заказ уже обработан", show_alert=True)
    lock = f"redeliver:{oid}"
    if lock in payment_locks:
        return await callback.answer("уже выполняется", show_alert=True)
    payment_locks.add(lock)
    try:
        prior = await _prior_payment(o)
        if not prior:
            return await callback.answer("оплаты в кошельке не нашел — зафиксировать нечего", show_alert=True)
        await callback.answer()
        res = SimpleNamespace(cost_ton=prior[1], transaction_hash=prior[2])
        asyncio.create_task(record_premium_cost(o["stars"], res) if o.get("premium") else record_star_cost(o.get("send", o["stars"]), res))
        await _problem_delivered(callback, oid, o, {"tx_hash": prior[2]}, "подтверждено по кошельку админом")
    finally:
        payment_locks.discard(lock)

@dp.callback_query(F.data.regexp(r"^pb_rf_\d+$"))
async def pb_refund_ask(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[2]); o = _find_problem(oid)
    if not o: return await callback.answer("заказ уже обработан", show_alert=True)
    await render_screen(callback, f"<b>вернуть {o['amount']:.2f} руб. на баланс бота</b> пользователя <code>{o['user_id']}</code>?\n\nзаказ закроется, звезды выдаваться не будут. деньги пользователь потратит на любую покупку в боте.", _confirm_kb(f"pb_rfyes_{oid}", oid, "да, вернуть на баланс"))

@dp.callback_query(F.data.regexp(r"^pb_rfyes_\d+$"))
async def pb_refund_do(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[2]); o = _find_problem(oid)
    if not o: return await callback.answer("заказ уже обработан", show_alert=True)
    balance_change(o["user_id"], o["amount"], "refund", f"заказ #{oid}", callback.from_user.id)
    db_query("UPDATE orders SET resolved = 1, resolution = ? WHERE id = ?", (f"возврат на баланс админом {callback.from_user.id}", oid), commit=True)
    try: await bot.send_message(o["user_id"], f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> по заказу #{oid} звезды выдать не удалось — <b>{o['amount']:.2f} руб.</b> возвращены на ваш баланс в боте. приносим извинения!")
    except Exception: pass
    await log_to_group(f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> админ {callback.from_user.id} вернул {o['amount']:.2f} руб. на баланс пользователя {o['user_id']} по заказу #{oid}", TOPIC_MAIN)
    back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_problems_0", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> заказ #{oid} закрыт: {o['amount']:.2f} руб. возвращены на баланс, пользователь уведомлен.", back)

async def mark_problem_done(o: dict, admin_id: int, src: str = "") -> str:
    """«пометить решенным»: админ подтверждает, что заказ дошел. засчитывается как выполненный — продажа, лог в топик покупок,
    уведомление клиенту, себестоимость (по отправке из кошелька сразу после оплаты, если нашлась, иначе по текущей цене). возвращает текст для админа"""
    oid, t0 = o["id"], float(o["paid_at"])
    find = find_premium_payment if o.get("premium") else find_stars_payment
    prior = await find(o.get("send", o["stars"]), t0 - 30, t_to=t0 + PB_AUTO_WINDOW, min_age=300, limit=100)
    await _problem_delivered(None, oid, o, {"tx_hash": prior[2] if prior else None}, f"помечен выполненным админом {admin_id}{src}")
    res = SimpleNamespace(cost_ton=prior[1], transaction_hash=prior[2]) if prior else None
    await (record_premium_cost(o["stars"], res) if o.get("premium") else record_star_cost(o.get("send", o["stars"]), res))
    what = f"premium {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
    cost_note = (f"себестоимость по кошельку: {prior[1]:.4f} TON, <a href=\"https://tonviewer.com/transaction/{prior[2]}\">транзакция</a>" if prior
                 else "отправку в кошельке не нашел — себестоимость записана по текущей цене")
    await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {admin_id} пометил заказ #{oid} выполненным{src}: {what} для {html.escape(str(o['recipient']))}, "
                       f"{o['amount']:.2f} руб. продажа записана, покупатель уведомлен.\n{cost_note}", TOPIC_MAIN)
    return f"заказ #{oid} засчитан выполненным: {what} для {html.escape(str(o['recipient']))}. продажа и прибыль записаны, покупатель уведомлен.\n{cost_note}"

@dp.callback_query(F.data.regexp(r"^pb_ok_\d+$"))
async def pb_mark_ok_ask(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[2]); o = _find_problem(oid)
    if not o: return await callback.answer("заказ уже обработан", show_alert=True)
    what = f"premium на {PREMIUM_NAMES.get(o['stars'], o['stars'])}" if o.get("premium") else f"{o['stars']} ⭐"
    await render_screen(callback, f"<b>засчитать заказ #{oid} выполненным?</b>\n\n{what} для {html.escape(str(o['recipient']))} · {o['amount']:.2f} руб.\n\n"
                        "fragment ничего не покупает. заказ закроется как выданный: продажа уйдет в лог покупок и в прибыль, покупателю придет «отправлено». "
                        "нажимайте, только если получатель точно все получил.", _confirm_kb(f"pb_okyes_{oid}", oid, "да, выполнен"))

@dp.callback_query(F.data.regexp(r"^pb_okyes_\d+$"))
async def pb_mark_ok(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return await callback.answer("нет доступа", show_alert=True)
    oid = int(callback.data.split("_")[2]); o = _find_problem(oid)
    if not o: return await callback.answer("заказ уже обработан", show_alert=True)
    lock = f"redeliver:{oid}"
    if lock in payment_locks:
        return await callback.answer("уже выполняется", show_alert=True)
    payment_locks.add(lock)
    try:
        await callback.answer("засчитываю…")
        text = await mark_problem_done(o, callback.from_user.id)
    finally:
        payment_locks.discard(lock)
    back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_problems_0", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> {text}\n\nпроблемных заказов осталось: {len(find_problem_orders())}", back)

# --- скорость выдачи и доля неудач fragment ---

DELIVERY_PERIODS = {"24": ("24 часа", 86400), "7": ("7 дней", 7 * 86400), "30": ("30 дней", 30 * 86400)}

def _percentile(vals: list[float], p: float) -> float:
    if not vals: return 0.0
    vals = sorted(vals); k = min(len(vals) - 1, int(round((len(vals) - 1) * p)))
    return vals[k]

def delivery_stats_text(per: str) -> str:
    name, span = DELIVERY_PERIODS[per]
    since = int(time.time()) - span
    att = db_query("SELECT ok, kind, sec FROM fragment_attempts WHERE ts >= ?", (since,), fetchall=True)
    total = len(att); oks = sum(1 for a in att if a[0]); fails = total - oks
    kinds: dict[str, int] = {}
    for ok, kind, _ in att:
        if not ok: kinds[kind] = kinds.get(kind, 0) + 1
    fsecs = [a[2] for a in att if a[0] and a[2] is not None]
    dl = [r[0] for r in db_query("SELECT deliver_sec FROM transactions WHERE created_at >= ? AND deliver_sec IS NOT NULL", (since,), fetchall=True)]
    fast = sum(1 for d in dl if d <= 30); mid = sum(1 for d in dl if 30 < d <= 120); slow = sum(1 for d in dl if d > 120)
    lines = [f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>скорость выдачи — {name}</b>\n"]
    if dl:
        lines.append(f"от оплаты до выдачи ({len(dl)} заказов): среднее <b>{humanize_sec(sum(dl) / len(dl))}</b>, медиана {humanize_sec(_percentile(dl, 0.5))}, 95% быстрее {humanize_sec(_percentile(dl, 0.95))}, самая долгая {humanize_sec(max(dl))}")
        lines.append(f"до 30 сек: {fast} ({_pct(fast, len(dl))}) · 30 сек – 2 мин: {mid} ({_pct(mid, len(dl))}) · дольше 2 мин: {slow} ({_pct(slow, len(dl))})")
    else:
        lines.append("выдач с замером времени за период нет.")
    lines.append("")
    lines.append(f"<tg-emoji emoji-id='5321324858947184957'>❤️</tg-emoji> <b>fragment</b>: попыток {total}, успешно {oks} ({_pct(oks, total)}), неудач {fails} ({_pct(fails, total)})")
    if fsecs:
        lines.append(f"время ответа fragment: среднее {sum(fsecs) / len(fsecs):.1f} с, медиана {_percentile(fsecs, 0.5):.1f} с, 95% быстрее {_percentile(fsecs, 0.95):.1f} с")
    if kinds:
        lines.append("причины неудач: " + ", ".join(f"{k} — {n}" for k, n in sorted(kinds.items(), key=lambda x: -x[1])))
    prob = len(find_problem_orders())
    if prob:
        lines.append(f"\n<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> проблемных заказов сейчас: <b>{prob}</b>")
    return "\n".join(lines)

@dp.callback_query(F.data.regexp(r"^admin_delivery_(24|7|30)$"))
async def admin_delivery(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    per = callback.data.rsplit("_", 1)[1]
    row = [InlineKeyboardButton(text=("• " if per == k else "") + v[0], callback_data=f"admin_delivery_{k}") for k, v in DELIVERY_PERIODS.items()]
    kb = InlineKeyboardMarkup(inline_keyboard=[row, [problems_btn("проблемные заказы")],
                                               [InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, delivery_stats_text(per), kb)

# --- редактор настроек (значения хранятся в базе и применяются сразу, без пересборки) ---

# имя глобальной переменной: (название, тип, мин, макс, множитель ui→значение, единица, группа)
CFG_FIELDS = {
    "NEWBIE_MARKUP": ("наценка новичков (0 заказов)", float, 1, 60, 1, "%", "markup"),
    "OWNER_AT_COST": ("владельцы покупают по себестоимости (1 — да, 0 — как все)", int, 0, 1, 1, "", "markup"),
    "PB_OUR_MARKUP": ("наша наценка в партнерских ботах (к себестоимости, без надбавок)", float, 1, 60, 1, "%", "markup"),
    "SURGE_MIN_ORDERS": ("всплеск спроса: заказов за окно", int, 2, 200, 1, "шт", "markup"),
    "SURGE_WINDOW": ("всплеск спроса: размер окна", int, 5, 240, 60, "мин", "markup"),
    "SURGE_HOLD": ("всплеск спроса: сколько держится надбавка", int, 10, 720, 60, "мин", "markup"),
    "SURGE_PCT": ("всплеск спроса: размер надбавки", float, 0.5, 20, 1, "п.п.", "markup"),
    "REF_FIRST_PCT": ("реферал: % с первой покупки друга", float, 0, 50, 1, "%", "ref"),
    "REF_NEXT_PCT": ("реферал: % с остальных покупок", float, 0, 50, 1, "%", "ref"),
    "DISCOUNT_TTL_DAYS": ("срок жизни скидки из рулетки и серии", int, 1, 30, 1, "дн", "streak"),
    "STREAK_SPIN_DAYS": ("серия: дней подряд до бонусного спина", int, 2, 14, 1, "дн", "streak"),
    "STREAK_DISCOUNT_DAYS": ("серия: дней подряд до скидки", int, 3, 30, 1, "дн", "streak"),
    "STREAK_DISCOUNT_PCT": ("серия: размер скидки", int, 1, 50, 1, "%", "streak"),
    "MIN_STARS": ("минимум звезд в заказе", int, 50, 1000, 1, "⭐", "limits"),
    "MAX_STARS": ("максимум звезд в заказе", int, 100, 1000000, 1, "⭐", "limits"),
    "MIN_TOPUP": ("минимум пополнения баланса", int, 10, 100000, 1, "руб", "limits"),
    "MAX_TOPUP": ("максимум пополнения баланса", int, 100, 1000000, 1, "руб", "limits"),
    "LOW_STARS_LIMIT": ("алерт, если звезд на балансе бота меньше", int, 0, 10000, 1, "⭐", "limits"),
    "GIFT_AUTOTOPUP": ("автопополнение звезд для подарков (1 — вкл, 0 — выкл)", int, 0, 1, 1, "", "limits"),
    "GIFT_TOPUP_STARS": ("автопополнение: сколько звезд покупать за раз", int, 50, 500, 1, "⭐", "limits"),
    "RUNWAY_ALERT_DAYS": ("алерт, если запаса кошелька не больше", int, 1, 60, 1, "дн", "limits"),
    "LOW_WALLET_STARS": ("наценка 30%, если кошелька хватает меньше чем на", int, 50, 100000, 1, "⭐", "limits"),   # 5-е поле — множитель, не шаг (было 50: поле показывало 14 вместо 700)
    "PREMIUM_MARKUP": ("наценка на telegram premium", float, 0, 60, 1, "%", "markup"),
    "WEEKEND_ADD": ("надбавка к наценке в выходные (сб–вс мск, 0 — выкл)", float, 0, 30, 1, "п.п.", "markup"),
    "VOL_SMALL_MAX": ("мелкий заказ: до скольки звезд", int, 50, 1000, 1, "⭐", "markup"),
    "VOL_SMALL_ADJ": ("мелкий заказ: поправка к наценке", float, -10, 10, 1, "п.п.", "markup"),
    "VOL_BIG_MIN": ("крупный заказ: от скольки звезд", int, 100, 100000, 1, "⭐", "markup"),
    "VOL_BIG_ADJ": ("крупный заказ: поправка к наценке", float, -10, 10, 1, "п.п.", "markup"),
    "COMP_ADJ_ON": ("подстройка под конкурентов (1 — вкл, 0 — выкл)", int, 0, 1, 1, "", "markup"),
    "PRICE_BY_COST_RATE": ("цены клиентам по курсу закупки TON (1 — да, 0 — по рыночному курсу)", int, 0, 1, 1, "", "markup"),
    "COST_RATE_FLOAT": ("курс закупки плавает с рынком: рынок + средняя переплата обменнику (1 — да, 0 — фиксированный средний)", int, 0, 1, 1, "", "markup"),
    "USDT_PAY": ("оплата fragment в USDT: 0 — только TON, 1 — что дешевле по курсу закупки, 2 — сначала USDT", int, 0, 2, 1, "", "limits"),
    "COMP_UNDERCUT": ("быть дешевле самого дешевого конкурента на", float, 0, 0.5, 1, "₽", "markup"),
    "COMP_MAX_DOWN": ("подстройка: максимум вниз", float, 0, 10, 1, "п.п.", "markup"),
    "COMP_MIN_MARKUP": ("подстройка: ниже этой наценки не опускаем", float, 1, 50, 1, "%", "markup"),
    "AB_NEWBIE_ON": ("тест наценки новичков (1 — вкл, 0 — выкл)", int, 0, 1, 1, "", "markup"),
    "AB_NEWBIE_EXTRA": ("тест: добавка новичкам в тестовые сутки", float, 0, 3, 1, "п.п.", "markup"),
    "GOLDEN_PCT": ("золотой час: скидка", float, 1, 50, 1, "%", "events"),
    "GOLDEN_MIN": ("золотой час: длительность", int, 5, 120, 1, "мин", "events"),
    "GOLDEN_CHANCE": ("золотой час: шанс, что будет сегодня (0–1)", float, 0, 1, 1, "", "events"),
    "PUZZLE_PCT_SLIDE": ("головоломка: скидка за пятнашки 4×4", float, 1, 50, 1, "%", "events"),
    "PUZZLE_PCT_LIGHTS": ("головоломка: скидка за «погасите звёзды»", float, 1, 50, 1, "%", "events"),
    "PUZZLE_PCT_ROTATE": ("головоломка: скидка за поворот плиток", float, 1, 50, 1, "%", "events"),
    "PUZZLE_MIN": ("головоломка: сколько минут на сборку", int, 3, 60, 1, "мин", "events"),
    "PUZZLE_CHANCE": ("головоломка: шанс, что будет сегодня (0–1)", float, 0, 1, 1, "", "events"),
    "TTT_PCT": ("крестики-нолики: скидка победителю", float, 1, 50, 1, "%", "events"),
    "TTT_MIN": ("крестики-нолики: длительность турнира", int, 5, 60, 1, "мин", "events"),
    "TTT_CHANCE": ("крестики-нолики: шанс, что будет сегодня (0–1)", float, 0, 1, 1, "", "events"),
    "EVENTS_EVERY_DAYS": ("головоломка и турнир: цикл в днях (каждое событие раз в N дней, турнир через N/2 после головоломки; 1 — оба каждый день)", int, 1, 14, 1, "дн.", "events"),
    "TEAM_GOAL_STARS": ("цель недели: звезд на всех", int, 500, 1000000, 1, "⭐", "events"),
    "TEAM_GOAL_PCT": ("цель недели: скидка участникам", float, 1, 50, 1, "%", "events"),
    "PLUS_PRICE": ("grace plus: цена за 30 дней (для новых подписок)", float, 10, 5000, 1, "руб", "plus"),
    "PLUS_CASHBACK_PCT": ("grace plus: кэшбэк с покупок звезд на баланс", float, 0, 20, 1, "%", "plus"),
    "NOTIFY_CAP": ("рекламных уведомлений человеку в сутки (события, напоминания)", int, 1, 10, 1, "шт.", "events"),
    "EVENT_ACTIVE_DAYS": ("о событиях писать тем, кто заходил за", int, 3, 365, 1, "дн.", "events"),
    "TEAM_GOAL_STEP": ("цель недели: на сколько растет после каждой выполненной недели", int, 0, 50000, 1, "⭐", "events"),
    "PLUS_CODES_N": ("grace plus: промокодов другу в месяц", int, 0, 10, 1, "шт.", "plus"),
    "PLUS_CODES_PCT": ("grace plus: скидка по промокоду другу", float, 1, 15, 1, "%", "plus"),
    "PLUS_REF_FIRST_PCT": ("grace plus: реферал — % с первой покупки друга", float, 0, 50, 1, "%", "plus"),
    "PLUS_REF_NEXT_PCT": ("grace plus: реферал — % с остальных покупок", float, 0, 50, 1, "%", "plus"),
    "WORDLE_ON": ("5 букв: игра включена (1 — да, 0 — нет)", int, 0, 1, 1, "", "wordle"),
    "WORDLE_GAMES": ("5 букв: игр за 24 часа", int, 0, 10, 1, "шт.", "wordle"),
    "WORDLE_BUY_BONUS_MAX": ("5 букв: доп. игр за покупки звёзд за 24 ч (не больше)", int, 0, 10, 1, "шт.", "wordle"),
    "WORDLE_ATTEMPTS": ("5 букв: попыток в игре", int, 3, 10, 1, "шт.", "wordle"),
    "WORDLE_TOP_MAX": ("5 букв: лучший приз — если угадал не позже этой попытки", int, 1, 10, 1, "", "wordle"),
    "WORDLE_PCT_TOP": ("5 букв: лучший приз — скидка", float, 0, 50, 1, "%", "wordle"),
    "WORDLE_MID_MAX": ("5 букв: средний приз — не позже этой попытки", int, 1, 10, 1, "", "wordle"),
    "WORDLE_PCT_MID": ("5 букв: средний приз — скидка", float, 0, 50, 1, "%", "wordle"),
    "WORDLE_STARS": ("5 букв: за последние попытки — бонусных звёзд к покупке", int, 0, 100, 1, "⭐", "wordle"),
    "WORDLE_DISC_HOURS": ("5 букв: сколько действует скидка", float, 1, 168, 1, "ч", "wordle"),
    "WORDLE_BONUS_CAP": ("5 букв: не давать звёзды, если бонусных уже столько (0 — без предела)", int, 0, 1000, 1, "⭐", "wordle"),
}
CFG_GROUPS = {"markup": "наценка и всплеск спроса", "ref": "реферальная программа", "streak": "серия покупок и срок скидки", "limits": "лимиты и пороги", "plus": "grace plus", "events": "события: золотой час, головоломка, крестики-нолики, цель недели", "wordle": "5 букв"}

def _cfg_key(name: str) -> str:
    return "cfg_" + name

def cfg_apply_all():
    """читает сохраненные настройки и применяет их к глобальным переменным (на старте и после каждого изменения)"""
    for name, (_, kind, *_r) in CFG_FIELDS.items():
        raw = _setting(_cfg_key(name))
        if raw is not None:
            try: globals()[name] = kind(float(raw)) if kind is int else float(raw)
            except Exception: logging.error(f"cfg: не удалось применить {name}={raw}")
    raw = _setting(_cfg_key("HOUR_MARKUP_ADJ"))
    if raw:
        try:
            d = {int(k): int(v) for k, v in json.loads(raw).items()}
            HOUR_MARKUP_ADJ.clear(); HOUR_MARKUP_ADJ.update({h: v for h, v in d.items() if v != 0})
        except Exception: logging.error("cfg: не удалось применить HOUR_MARKUP_ADJ")
    raw = _setting(_cfg_key("ROULETTE_ODDS"))
    if raw:
        try: ROULETTE_ODDS[:] = [(t, float(v) if t == "discount" else int(v), float(c)) for t, v, c in json.loads(raw)]
        except Exception: logging.error("cfg: не удалось применить ROULETTE_ODDS")
    _unit_price_cache["ts"] = 0.0

def _fmtn(x) -> str:
    return str(int(x)) if float(x) == int(x) else f"{x:g}"

def cfg_ui_value(name: str):
    _, kind, lo, hi, scale, unit, _g = CFG_FIELDS[name]
    v = globals()[name] / scale
    return f"{v:g} {unit}"

def cfg_validate(name: str, text: str):
    """возвращает (значение для глобальной переменной, None) или (None, текст ошибки)"""
    title, kind, lo, hi, scale, unit, _g = CFG_FIELDS[name]
    try:
        v = float((text or "").replace(",", ".").strip())
    except ValueError:
        return None, "нужно число"
    if kind is int and v != int(v):
        return None, "нужно целое число"
    if not (lo <= v <= hi):
        return None, f"допустимо от {_fmtn(lo)} до {_fmtn(hi)} {unit}"
    val = int(round(v * scale)) if kind is int else v * scale
    # согласованность связанных значений
    cur = {n: globals()[n] for n in CFG_FIELDS}; cur[name] = val
    if cur["MAX_STARS"] <= cur["MIN_STARS"]: return None, "максимум звезд должен быть больше минимума"
    if cur["MAX_TOPUP"] <= cur["MIN_TOPUP"]: return None, "максимум пополнения должен быть больше минимума"
    if cur["STREAK_DISCOUNT_DAYS"] <= cur["STREAK_SPIN_DAYS"]: return None, "дней до скидки должно быть больше, чем до спина"
    if cur["VOL_BIG_MIN"] <= cur["VOL_SMALL_MAX"]: return None, "порог крупного заказа должен быть больше порога мелкого"
    return val, None

def cfg_save(name: str, val):
    _set_setting(_cfg_key(name), val)
    cfg_apply_all()

def hours_text() -> str:
    """расписание поправок наценки по часам (мск), склеенное в диапазоны"""
    rows, start = [], 0
    vals = [HOUR_MARKUP_ADJ.get(h, 0) for h in range(24)]
    for h in range(1, 25):
        if h == 24 or vals[h] != vals[start]:
            rows.append(f"{start:02d}:00–{h % 24:02d}:00 — {vals[start]:+d} п.п." if vals[start] else f"{start:02d}:00–{h % 24:02d}:00 — без поправки")
            start = h
    return "\n".join(rows)

def _cfg_back(cb: str = "admin_cfg") -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=cb, icon_custom_emoji_id="5323458882167676451")]])

@dp.callback_query(F.data == "admin_cfg")
async def admin_cfg(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    rows = [[InlineKeyboardButton(text=name, callback_data=f"admin_cfg_g_{g}", icon_custom_emoji_id="5323479888852727676")] for g, name in CFG_GROUPS.items()]
    rows.insert(1, [InlineKeyboardButton(text="расписание наценки по часам", callback_data="admin_cfg_hours", icon_custom_emoji_id="5323524165670578490")])
    rows.insert(3, [InlineKeyboardButton(text="шансы призов рулетки", callback_data="admin_cfg_roul", icon_custom_emoji_id="5323561935612980423")])
    rows.insert(0, [InlineKeyboardButton(text=f"базовая наценка ({get_base_markup():g}%)", callback_data="admin_change_markup", icon_custom_emoji_id="5323300187421059466")])
    rows.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    text = ("<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>настройки</b>\n\n"
            "здесь можно менять пороги, проценты и лимиты бота. изменения применяются сразу, перезапуск не нужен.\n"
            f"<i>базовая наценка — первая кнопка (сейчас {get_base_markup():g}%).</i>")
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^admin_cfg_g_(markup|ref|streak|limits)$"))
async def admin_cfg_group(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    g = callback.data.rsplit("_", 1)[1]
    names = [n for n, f in CFG_FIELDS.items() if f[6] == g]
    rows = [[InlineKeyboardButton(text=f"{CFG_FIELDS[n][0]}: {cfg_ui_value(n)}", callback_data=f"cfg_edit_{n}")] for n in names]
    rows.append([InlineKeyboardButton(text="назад", callback_data="admin_cfg", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(callback, f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>{CFG_GROUPS[g]}</b>\n\nнажмите на параметр, чтобы изменить его значение.", InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^cfg_edit_[A-Z_]+$"))
async def cfg_edit_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    name = callback.data[len("cfg_edit_"):]
    if name not in CFG_FIELDS:
        return await callback.answer("неизвестный параметр", show_alert=True)
    title, kind, lo, hi, scale, unit, g = CFG_FIELDS[name]
    await state.update_data(cfg_name=name)
    await state.set_state(AdminStates.cfg_value)
    await render_screen(callback, f"<b>{title}</b>\nсейчас: <b>{cfg_ui_value(name)}</b>\n\nвведите новое значение ({_fmtn(lo)}–{_fmtn(hi)} {unit}):", _cfg_back(f"admin_cfg_g_{g}"))

@dp.message(AdminStates.cfg_value)
async def cfg_edit_value(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    data = await state.get_data()
    name = data.get("cfg_name")
    g = CFG_FIELDS[name][6]
    val, err = cfg_validate(name, message.text)
    if err:
        return await render_screen(message, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> {err}. введите значение еще раз:", _cfg_back(f"admin_cfg_g_{g}"))
    old = cfg_ui_value(name)
    cfg_save(name, val)
    await state.clear()
    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {message.from_user.id} изменил настройку «{CFG_FIELDS[name][0]}»: {old} → {cfg_ui_value(name)}", TOPIC_MAIN)
    rows = [[InlineKeyboardButton(text=f"{CFG_FIELDS[n][0]}: {cfg_ui_value(n)}", callback_data=f"cfg_edit_{n}")] for n, f in CFG_FIELDS.items() if f[6] == g]
    rows.append([InlineKeyboardButton(text="назад", callback_data="admin_cfg", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(message, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> сохранено: {CFG_FIELDS[name][0]} = <b>{cfg_ui_value(name)}</b>", InlineKeyboardMarkup(inline_keyboard=rows))

# расписание наценки по часам
@dp.callback_query(F.data == "admin_cfg_hours")
async def admin_cfg_hours(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="изменить часы", callback_data="cfg_hours_edit", icon_custom_emoji_id="5323524165670578490")],
        [InlineKeyboardButton(text="сбросить к стандартному", callback_data="cfg_hours_reset", icon_custom_emoji_id="5323780888750763308")],
        [InlineKeyboardButton(text="назад", callback_data="admin_cfg", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, "<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>расписание наценки по часам (мск)</b>\n<i>поправка к базовой наценке; у новичков с 0 заказов не применяется</i>\n\n" + hours_text(), kb)

@dp.callback_query(F.data == "cfg_hours_edit")
async def cfg_hours_edit(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.set_state(AdminStates.cfg_hours)
    await render_screen(callback, "введите час (или диапазон) и поправку в п.п. (от −10 до 10), например:\n<code>20 2</code> — в 20:00 +2\n<code>18-23 2</code> — с 18:00 до 23:59 +2\n<code>0-6 -2</code> — ночью −2\n<code>12-17 0</code> — убрать поправку", _cfg_back("admin_cfg_hours"))

@dp.message(AdminStates.cfg_hours)
async def cfg_hours_value(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    m = re.fullmatch(r"\s*(\d{1,2})(?:\s*-\s*(\d{1,2}))?\s+(-?\d{1,2})\s*", message.text or "")
    if not m or int(m.group(1)) > 23 or (m.group(2) and int(m.group(2)) > 23) or abs(int(m.group(3))) > 10:
        return await render_screen(message, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> формат: «час поправка» или «час-час поправка», час 0–23, поправка от −10 до 10. еще раз:", _cfg_back("admin_cfg_hours"))
    a = int(m.group(1)); b = int(m.group(2)) if m.group(2) else a; v = int(m.group(3))
    hrs = range(a, b + 1) if a <= b else list(range(a, 24)) + list(range(0, b + 1))  # «22-3» — через полночь
    for h in hrs:
        if v: HOUR_MARKUP_ADJ[h] = v
        else: HOUR_MARKUP_ADJ.pop(h, None)
    _set_setting(_cfg_key("HOUR_MARKUP_ADJ"), json.dumps({str(h): x for h, x in HOUR_MARKUP_ADJ.items()}))
    _unit_price_cache["ts"] = 0.0
    await state.clear()
    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {message.from_user.id} изменил расписание наценки по часам", TOPIC_MAIN)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к расписанию", callback_data="admin_cfg_hours", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(message, "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> расписание обновлено:\n\n" + hours_text(), kb)

@dp.callback_query(F.data == "cfg_hours_reset")
async def cfg_hours_reset(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    HOUR_MARKUP_ADJ.clear(); HOUR_MARKUP_ADJ.update(HOUR_MARKUP_ADJ_DEFAULT)
    _set_setting(_cfg_key("HOUR_MARKUP_ADJ"), json.dumps({str(h): x for h, x in HOUR_MARKUP_ADJ.items()}))
    _unit_price_cache["ts"] = 0.0
    await callback.answer("сброшено к стандартному")
    await admin_cfg_hours(callback, state)

# шансы рулетки
def _odds_name(t, v) -> str:
    if t in VPN_TIERS: return f"подписка richvpn ({VPN_TIERS[t][1]}) — купонов: {vpn_stock(VPN_TIERS[t][0])}"
    if t == 'trust': return f"{prize_name(t, v)} — промокодов: {trust_stock()}"
    if t == 'stars' or t in ROULETTE_GIFTS: return prize_name(t, v) + " (после первой покупки)"
    return prize_name(t, v)

def roulette_cfg_text() -> str:
    total = sum(c for _, _, c in ROULETTE_ODDS)
    lines = [f"{i + 1}. {_odds_name(t, v)} — шанс <b>{c:g}%</b>" for i, (t, v, c) in enumerate(ROULETTE_ODDS)]
    return ("<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> <b>шансы призов рулетки</b>\n\n" + "\n".join(lines)
            + f"\n\nпустой сектор — <b>{max(0.0, 100 - total):g}%</b> (остаток). сумма шансов не должна превышать 100%.")

def roulette_cfg_kb() -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(text=f"{i + 1}. изменить шанс", callback_data=f"cfg_rl_{i}")] for i in range(len(ROULETTE_ODDS))]
    rows.append([InlineKeyboardButton(text="добавить скидку", callback_data="cfg_rl_add", icon_custom_emoji_id="5323615283401763691"),
                 InlineKeyboardButton(text="сбросить", callback_data="cfg_rl_reset", icon_custom_emoji_id="5323780888750763308")])
    rows.append([InlineKeyboardButton(text="назад", callback_data="admin_cfg", icon_custom_emoji_id="5323458882167676451")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

def _save_odds():
    _set_setting(_cfg_key("ROULETTE_ODDS"), json.dumps([[t, v, c] for t, v, c in ROULETTE_ODDS]))

@dp.callback_query(F.data == "admin_cfg_roul")
async def admin_cfg_roul(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    await render_screen(callback, roulette_cfg_text(), roulette_cfg_kb())

@dp.callback_query(F.data.regexp(r"^cfg_rl_\d+$"))
async def cfg_rl_edit(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    i = int(callback.data.rsplit("_", 1)[1])
    if i >= len(ROULETTE_ODDS): return await callback.answer("нет такого приза", show_alert=True)
    await state.update_data(rl_idx=i)
    await state.set_state(AdminStates.cfg_roul_chance)
    t, v, c = ROULETTE_ODDS[i]
    await render_screen(callback, f"приз {i + 1}: {_odds_name(t, v)}, сейчас шанс <b>{c:g}%</b>.\n\nвведите новый шанс в процентах (0 — убрать приз):", _cfg_back("admin_cfg_roul"))

@dp.message(AdminStates.cfg_roul_chance)
async def cfg_rl_chance(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    i = (await state.get_data()).get("rl_idx", 0)
    try: c = float((message.text or "").replace(",", "."))
    except ValueError: c = -1
    others = sum(x[2] for j, x in enumerate(ROULETTE_ODDS) if j != i)
    if c < 0 or c > 100 or others + c > 100.0001:
        return await render_screen(message, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> число от 0 до {max(0.0, 100 - others):g} (сумма всех шансов не больше 100%). еще раз:", _cfg_back("admin_cfg_roul"))
    t, v, _ = ROULETTE_ODDS[i]
    if c == 0 and t == "discount":
        ROULETTE_ODDS.pop(i)
    else:
        ROULETTE_ODDS[i] = (t, v, c)
    _save_odds(); await state.clear()
    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {message.from_user.id} изменил шансы рулетки", TOPIC_MAIN)
    await render_screen(message, roulette_cfg_text(), roulette_cfg_kb())

@dp.callback_query(F.data == "cfg_rl_add")
async def cfg_rl_add(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.set_state(AdminStates.cfg_roul_add)
    await render_screen(callback, "введите размер скидки и шанс через пробел, например <code>20 2</code> — скидка 20% с шансом 2%:", _cfg_back("admin_cfg_roul"))

@dp.message(AdminStates.cfg_roul_add)
async def cfg_rl_add_value(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    m = re.fullmatch(r"\s*(\d{1,2}(?:[.,]\d+)?)\s+(\d{1,3}(?:[.,]\d+)?)\s*", message.text or "")
    total = sum(x[2] for x in ROULETTE_ODDS)
    if not m: ok = False
    else:
        pct, ch = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
        ok = 0 < pct <= 90 and 0 < ch and total + ch <= 100.0001
    if not ok:
        return await render_screen(message, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> формат «скидка% шанс%», скидка 1–90, шанс до {max(0.0, 100 - total):g}. еще раз:", _cfg_back("admin_cfg_roul"))
    ROULETTE_ODDS.append(("discount", pct, ch)); ROULETTE_ODDS.sort(key=lambda x: (x[0] != "discount", x[1]))
    _save_odds(); await state.clear()
    await render_screen(message, roulette_cfg_text(), roulette_cfg_kb())

@dp.callback_query(F.data == "cfg_rl_reset")
async def cfg_rl_reset(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    ROULETTE_ODDS[:] = list(ROULETTE_ODDS_DEFAULT); _save_odds()
    await callback.answer("сброшено к стандартным")
    await render_screen(callback, roulette_cfg_text(), roulette_cfg_kb())

# --- акции (flash sale): админка ---

def flash_stats(sale: tuple) -> dict:
    sid, title, pct, seg, starts, ends, active = sale[:7]
    src = f"акция «{title}»"
    n, rev, cost = db_query("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0), COALESCE(SUM(amount_rub / (1 - discount_pct / 100.0) - amount_rub), 0) FROM transactions WHERE discount_src = ? AND created_at >= ? AND created_at <= ?",
                            (src, starts, ends + 3600), fetchone=True)
    return {"orders": n, "revenue": rev, "discount_given": cost}

def flash_card_text(sid: int) -> str:
    row = db_query("SELECT id, title, pct, segment, starts_at, ends_at, active, notified FROM flash_sales WHERE id = ?", (sid,), fetchone=True)
    if not row:
        return "акция не найдена"
    _, title, pct, seg, starts, ends, active, notified = row
    st = flash_stats(row)
    left = ends - time.time()
    state = (f"идет, осталось {humanize_sec(left)}" if active and left > 0 else "завершена")
    return (f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>акция «{html.escape(title)}»</b>\n\n"
            f"скидка: <b>{pct:g}%</b> · для: {FLASH_SEGMENTS.get(seg, seg)}\n"
            f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> с {_fmt_dt(starts)} до {_fmt_dt(ends)} мск — <b>{state}</b>\n"
            f"уведомлено пользователей: {notified}\n\n"
            f"<tg-emoji emoji-id='5323616932669203686'>📈</tg-emoji> заказов по акции: <b>{st['orders']}</b> · выручка: {st['revenue']:.2f} руб.\n"
            f"скидок отдано: {st['discount_given']:.2f} руб.")

@dp.callback_query(F.data == "admin_flash")
async def admin_flash(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    now = int(time.time())
    act = db_query("SELECT id, title, pct, ends_at FROM flash_sales WHERE active = 1 AND ends_at > ? ORDER BY ends_at", (now,), fetchall=True)
    old = db_query("SELECT id, title, pct FROM flash_sales WHERE NOT (active = 1 AND ends_at > ?) ORDER BY id DESC LIMIT 5", (now,), fetchall=True)
    rows = [[InlineKeyboardButton(text="создать акцию", callback_data="fl_new", style="success", icon_custom_emoji_id="5323617336396130060")]]
    rows += [[InlineKeyboardButton(text=f"идет: {t[:24]} · −{p:g}% · ещё {humanize_sec(e - now)}", callback_data=f"fl_{i}")] for i, t, p, e in act]
    rows += [[InlineKeyboardButton(text=f"завершена: {t[:24]} · −{p:g}%", callback_data=f"fl_{i}")] for i, t, p in old]
    rows.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    text = ("<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>акции</b>\n\n"
            "временная скидка для всех или для сегмента: действует автоматически, на главном экране показывается таймер. "
            "скидка по акции не сжигает личные скидки пользователей (берется большая из двух).\n\n"
            + (f"сейчас идет акций: <b>{len(act)}</b>" if act else "сейчас акций нет."))
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^fl_\d+$"))
async def fl_open(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    sid = int(callback.data[3:])
    row = db_query("SELECT active, ends_at FROM flash_sales WHERE id = ?", (sid,), fetchone=True)
    rows = []
    if row and row[0] and row[1] > time.time():
        rows.append([InlineKeyboardButton(text="завершить сейчас", callback_data=f"fl_end_{sid}", style="danger", icon_custom_emoji_id="5323780888750763308")])
    rows.append([InlineKeyboardButton(text="к акциям", callback_data="admin_flash", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(callback, flash_card_text(sid), InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^fl_end_\d+$"))
async def fl_end(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    sid = int(callback.data.rsplit("_", 1)[1])
    await close_flash_sale(sid, by=callback.from_user.id)
    await callback.answer("акция завершена")
    rows = [[InlineKeyboardButton(text="к акциям", callback_data="admin_flash", icon_custom_emoji_id="5323458882167676451")]]
    await render_screen(callback, flash_card_text(sid), InlineKeyboardMarkup(inline_keyboard=rows))

async def close_flash_sale(sid: int, by: int | None = None):
    row = db_query("SELECT id, title, pct, segment, starts_at, ends_at, active FROM flash_sales WHERE id = ?", (sid,), fetchone=True)
    if not row or not row[6]:
        return
    now = int(time.time())
    db_query("UPDATE flash_sales SET active = 0, closed_at = ?, ends_at = MIN(ends_at, ?) WHERE id = ?", (now, now, sid), commit=True)
    _unit_price_cache["ts"] = 0.0
    st = flash_stats(row[:6] + (0,))
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>акция «{html.escape(row[1])}» завершена</b>" + (f" (админом {by})" if by else "") +
                       f"\nзаказов по акции: {st['orders']}, выручка {st['revenue']:.2f} руб., скидок отдано {st['discount_given']:.2f} руб.", TOPIC_EVENTS if row[1] == "золотой час" else TOPIC_MAIN)

@dp.callback_query(F.data == "fl_new")
async def fl_new(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear(); await state.set_state(AdminStates.flash_title)
    await render_screen(callback, "<b>новая акция</b>\n\nвведите название акции (его увидят пользователи), например «ночная распродажа»:", _cfg_back("admin_flash"))

@dp.message(AdminStates.flash_title)
async def fl_title(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    title = (message.text or "").strip()
    if not (2 <= len(title) <= 40):
        return await render_screen(message, "название от 2 до 40 символов. еще раз:", _cfg_back("admin_flash"))
    if db_query("SELECT 1 FROM flash_sales WHERE title = ? AND active = 1 AND ends_at > ?", (title, int(time.time())), fetchone=True):
        return await render_screen(message, "акция с таким названием уже идет. введите другое:", _cfg_back("admin_flash"))
    await state.update_data(fl_title=title); await state.set_state(AdminStates.flash_pct)
    await render_screen(message, f"акция «{html.escape(title)}»\n\nразмер скидки в процентах (1–60):", _cfg_back("admin_flash"))

@dp.message(AdminStates.flash_pct)
async def fl_pct(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    try: pct = float((message.text or "").replace(",", "."))
    except ValueError: pct = 0
    if not (1 <= pct <= 60):
        return await render_screen(message, "скидка от 1 до 60%. еще раз:", _cfg_back("admin_flash"))
    await state.update_data(fl_pct=pct)
    rows = [[InlineKeyboardButton(text=name, callback_data=f"fl_seg_{k}")] for k, name in FLASH_SEGMENTS.items()]
    rows.append([InlineKeyboardButton(text="отмена", callback_data="admin_flash", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(message, f"скидка {pct:g}%. для кого действует?", InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^fl_seg_(all|new|buyers|lapsed)$"))
async def fl_seg(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    seg = callback.data.rsplit("_", 1)[1]
    await state.update_data(fl_seg=seg); await state.set_state(AdminStates.flash_hours)
    await render_screen(callback, f"для: {FLASH_SEGMENTS[seg]}\n\nсколько часов будет действовать акция (1–168; можно дробно, например 1.5)?", _cfg_back("admin_flash"))

@dp.message(AdminStates.flash_hours)
async def fl_hours(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    try: h = float((message.text or "").replace(",", "."))
    except ValueError: h = 0
    if not (0.1 <= h <= 168):
        return await render_screen(message, "от 0.1 до 168 часов. еще раз:", _cfg_back("admin_flash"))
    await state.update_data(fl_hours=h)
    d = await state.get_data()
    rows = [[InlineKeyboardButton(text="запустить и уведомить пользователей", callback_data="fl_go_1", style="success", icon_custom_emoji_id="5323617336396130060")],
            [InlineKeyboardButton(text="запустить без уведомления", callback_data="fl_go_0", icon_custom_emoji_id="5323615283401763691")],
            [InlineKeyboardButton(text="отмена", callback_data="admin_flash", icon_custom_emoji_id="5323458882167676451")]]
    n = sum(1 for (uid,) in db_query("SELECT user_id FROM users WHERE COALESCE(blocked, 0) = 0", fetchall=True) if user_in_segment(uid, d["fl_seg"]))
    await render_screen(message, (f"<b>проверьте акцию</b>\n\n«{html.escape(d['fl_title'])}» · скидка {d['fl_pct']:g}% · {FLASH_SEGMENTS[d['fl_seg']]} · {h:g} ч\n"
                                  f"под условия подходит пользователей: <b>{n}</b>\n\nуведомление уйдет только им, одним сообщением с кнопкой «купить звезды»."), InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^fl_go_(0|1)$"))
async def fl_go(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    d = await state.get_data()
    if not all(k in d for k in ("fl_title", "fl_pct", "fl_seg", "fl_hours")):
        return await callback.answer("сессия истекла, создайте акцию заново", show_alert=True)
    notify = callback.data.endswith("1")
    now = int(time.time()); ends = now + int(d["fl_hours"] * 3600)
    db_query("INSERT INTO flash_sales (title, pct, segment, starts_at, ends_at, active, created_by) VALUES (?, ?, ?, ?, ?, 1, ?)",
             (d["fl_title"], d["fl_pct"], d["fl_seg"], now, ends, callback.from_user.id), commit=True)
    sid = db_query("SELECT MAX(id) FROM flash_sales", fetchone=True)[0]
    _unit_price_cache["ts"] = 0.0
    await state.clear()
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>запущена акция «{html.escape(d['fl_title'])}»</b>: скидка {d['fl_pct']:g}% для «{FLASH_SEGMENTS[d['fl_seg']]}» до {_fmt_dt(ends)} мск (админ {callback.from_user.id})", TOPIC_MAIN)
    if notify:
        asyncio.create_task(broadcast_flash(sid))
    await callback.answer("акция запущена")
    rows = [[InlineKeyboardButton(text="к акциям", callback_data="admin_flash", icon_custom_emoji_id="5323458882167676451")]]
    await render_screen(callback, flash_card_text(sid) + ("\n\n<i>уведомления рассылаются…</i>" if notify else ""), InlineKeyboardMarkup(inline_keyboard=rows))

def flash_message(title: str, pct: float, ends: int) -> tuple[str, InlineKeyboardMarkup]:
    """уведомление об акции (в т.ч. золотой час) — и превью для владельца"""
    rows = [[InlineKeyboardButton(text="купить звезды", callback_data="buy_menu", style="success", icon_custom_emoji_id="5323490746530050167")]]
    if title == "золотой час":
        rows.append(ev_mute_row())   # золотой час — событие: можно отписаться. обычные акции админа — без этой кнопки
    kb = InlineKeyboardMarkup(inline_keyboard=rows)
    text = (f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>акция «{html.escape(title)}»: скидка {pct:g}%</b>\n\n"
            f"действует ещё <b>{left_text(ends)}</b>. скидка применится автоматически к любой покупке звезд — просто выберите количество.")
    return text, kb

async def broadcast_flash(sid: int):
    row = db_query("SELECT title, pct, segment, ends_at, starts_at FROM flash_sales WHERE id = ?", (sid,), fetchone=True)
    if not row:
        return
    title, pct, seg, ends, starts = row
    head = flash_plus_head(starts, ends)
    text, kb = flash_message(title, pct, ends)
    sent = 0
    muted = events_muted_ids() if title == "золотой час" else set()   # отписка — только от событий, не от акций админа
    people = [u for (u,) in db_query("SELECT user_id FROM users WHERE COALESCE(blocked, 0) = 0", fetchall=True) if u not in ADMIN_IDS and u not in muted and user_in_segment(u, seg)]
    covered = 0
    if title == "золотой час":   # случайная акция — только активным и в пределах дневного лимита (акции админа — как раньше)
        act = active_ids()
        people = [u for u in people if u in act]
        # и только тем, кому она что-то даёт: у кого уже есть своя скидка не меньше (без условия «от N ⭐»), золотой час ничего не меняет
        def _has_better(u):
            try:
                p, src = personal_discount_info(u)
                return bool(p) and p >= pct and not discount_min_of(src)
            except Exception:
                return False
        n0 = len(people)
        people = [u for u in people if not _has_better(u)]
        covered = n0 - len(people)
    gate = (lambda u: notify_slot(u)) if title == "золотой час" else (lambda u: True)
    plus_first = [u for u in people if is_plus(u)]
    others = [u for u in people if not is_plus(u)]
    # ранний доступ: grace plus получает акцию и уведомление сразу, остальные — через head секунд (скидка у них тоже включается с этого момента, см. flash_best)
    text_plus = text + ("\n\n<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> вы получили акцию раньше остальных — это ранний доступ grace plus." if head else "")
    for uid in plus_first:
        if not gate(uid):
            continue
        try:
            await bot.send_message(uid, text_plus, reply_markup=kb); sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    if others and head:
        await asyncio.sleep(head)
        if not db_query("SELECT 1 FROM flash_sales WHERE id = ? AND active = 1", (sid,), fetchone=True):
            others = []   # акцию успели закрыть — остальным не шлем
    if others:
        text, kb = flash_message(title, pct, ends)   # «действует ещё …» — пересчитываем после раннего доступа plus
    for uid in others:
        if not gate(uid):
            continue
        try:
            await bot.send_message(uid, text, reply_markup=kb); sent += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
    db_query("UPDATE flash_sales SET notified = ? WHERE id = ?", (sent, sid), commit=True)
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> акция «{html.escape(title)}»: уведомление доставлено {sent} пользователям"
                       + (f" · не слали {covered}: у них своя скидка {pct:g}% или больше" if covered else ""), TOPIC_EVENTS if title == "золотой час" else TOPIC_MAIN)

# --- золотой час (случайная акция для всех) и цель сообщества недели (22.10.2026) ---

GOLDEN_PCT = 7.0          # скидка золотого часа (22.10: 7% → 3%; 28.10 владелец вернул 7%)
GOLDEN_MIN = 15           # длительность, минут
GOLDEN_CHANCE = 0.5       # шанс, что в этот день будет золотой час
GOLDEN_WINDOW = (12, 21)  # между какими часами мск он случается
TEAM_GOAL_STARS = 10000   # цель недели: столько звезд покупаем все вместе
TEAM_GOAL_PCT = 3.0       # награда каждому, кто покупал на этой неделе
TEAM_GOAL_TTL_DAYS = 1

def golden_plan_today() -> dict:
    """план на сегодня: {day, at, done}; at = None — сегодня без золотого часа. время случайное в окне GOLDEN_WINDOW"""
    day = datetime.datetime.now(MSK).date().isoformat()
    try:
        plan = json.loads(_setting("golden_plan") or "null")
    except Exception:
        plan = None
    if not plan or plan.get("day") != day:
        at = None
        if random.random() < GOLDEN_CHANCE:
            a, b = GOLDEN_WINDOW
            start = datetime.datetime.combine(datetime.datetime.now(MSK).date(), datetime.time(0, 0), MSK)
            at = int((start + datetime.timedelta(minutes=random.randint(a * 60, b * 60 - GOLDEN_MIN))).timestamp())
        plan = {"day": day, "at": at, "done": False}
        _set_setting("golden_plan", json.dumps(plan))
    return plan

async def start_golden_hour(by: int | None = None) -> int | None:
    """запускает золотой час сейчас: обычная акция «золотой час» для всех на GOLDEN_MIN минут + уведомление (ранний доступ grace plus — как у акций)"""
    now = int(time.time())
    if fragment_paused() or db_query("SELECT 1 FROM flash_sales WHERE active = 1 AND title = 'золотой час' AND ends_at > ?", (now,), fetchone=True):
        return None
    ends = now + GOLDEN_MIN * 60
    db_query("INSERT INTO flash_sales (title, pct, segment, starts_at, ends_at, active, created_by) VALUES ('золотой час', ?, 'all', ?, ?, 1, ?)",
             (GOLDEN_PCT, now, ends, by or 0), commit=True)
    sid = db_query("SELECT MAX(id) FROM flash_sales", fetchone=True)[0]
    _unit_price_cache["ts"] = 0.0
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>золотой час</b>: скидка {GOLDEN_PCT:g}% всем до {_fmt_dt(ends)} мск"
                       + (f" (запустил {by})" if by else " (случайный запуск)"), TOPIC_EVENTS)
    asyncio.create_task(broadcast_flash(sid))
    return sid

def team_week_bounds(ts: float | None = None) -> tuple[int, int, str]:
    """неделя цели: с понедельника 00:00 мск до следующего понедельника"""
    d = datetime.datetime.fromtimestamp(ts or time.time(), MSK)
    start = (d - datetime.timedelta(days=d.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
    return int(start.timestamp()), int((start + datetime.timedelta(days=7)).timestamp()), start.date().isoformat()

def team_progress(ts: float | None = None, pb: int | None = None) -> int:
    """звезды недели: в grace — покупки в grace (без партнерских ботов), в партнерском боте — только его покупки"""
    a, b, _ = team_week_bounds(ts)
    cond = "pb_id = ?" if pb else "pb_id IS NULL"
    args = (a, b, pb) if pb else (a, b)
    return int(db_query(f"SELECT COALESCE(SUM(stars), 0) FROM transactions WHERE created_at >= ? AND created_at < ? AND {cond} AND user_id NOT IN " + NOT_ADMIN, args, fetchone=True)[0] or 0)

def team_conf(pb: int | None = None):
    """(цель в звездах, скидка %, дней) или None, если копилка выключена. у партнерского бота — своя цель и выключатель в его панели"""
    if pb:
        r = pb_row(pb)
        return (int(r["team_goal"] or 1000), TEAM_GOAL_PCT, TEAM_GOAL_TTL_DAYS) if r and r["team_on"] else None
    return team_goal_grace(), TEAM_GOAL_PCT, TEAM_GOAL_TTL_DAYS

TEAM_GOAL_STEP = 2500   # владелец 24.10.2026: после каждой выполненной недели цель следующих растет на 2500 ⭐

def team_goal_grace() -> int:
    """цель копилки grace на текущую неделю: базовая + TEAM_GOAL_STEP за каждую прошлую неделю, когда цель была выполнена"""
    _, _, week = team_week_bounds()
    done = db_query("SELECT COUNT(*) FROM settings WHERE key LIKE 'team_reached_%' AND key NOT LIKE '%:pb%' AND key < ?", ("team_reached_" + week,), fetchone=True)[0] or 0
    return int(TEAM_GOAL_STARS + TEAM_GOAL_STEP * done)

def team_status(uid: int | None = None, pb: int | None = None) -> dict | None:
    conf = team_conf(pb)
    if not conf:
        return None
    target, pct, ttl = conf
    a, b, week = team_week_bounds()
    prog = team_progress(pb=pb)
    out = {"target": target, "progress": prog, "pct": pct, "ends": b, "reached": prog >= target, "ttl_days": ttl}
    out["week_from"], out["week_to"] = a, b - 1   # календарная неделя пн–вс по мск (не «последние 7 дней» из админки)
    if uid:
        cond = "pb_id = ?" if pb else "pb_id IS NULL"
        mine = db_query(f"SELECT COALESCE(SUM(stars), 0) FROM transactions WHERE user_id = ? AND created_at >= ? AND created_at < ? AND stars > 0 AND {cond}",
                        (uid, a, b, pb) if pb else (uid, a, b), fetchone=True)[0] or 0
        out["mine"] = int(mine)
        out["joined"] = mine > 0
        out["rewarded"] = bool(db_query("SELECT 1 FROM team_rewards WHERE week = ? AND user_id = ?", (week + (f":pb{pb}" if pb else ""), uid), fetchone=True))
    return out

async def team_reward_pass():
    """цель недели достигнута — каждому, кто покупал звезды на этой неделе, скидка (один раз за неделю; кто купит позже в ту же неделю — тоже получит).
    отдельно копилка grace и копилки партнерских ботов (у кого включена)"""
    await _team_reward(None)
    for (pb,) in db_query("SELECT id FROM partner_bots WHERE status = 'active' AND COALESCE(team_on, 0) = 1", fetchall=True) or []:
        if pb in _pb_bots:
            tok = CUR_PB.set(pb)   # сообщения — от партнерского бота
            try:
                await _team_reward(pb)
            finally:
                CUR_PB.reset(tok)

async def _team_reward(pb: int | None):
    conf = team_conf(pb)
    if not conf:
        return
    target, pct, ttl = conf
    a, b, week = team_week_bounds()
    wk = week + (f":pb{pb}" if pb else "")
    prog = team_progress(pb=pb)
    if prog < target:
        return
    if not _setting("team_reached_" + wk):
        _set_setting("team_reached_" + wk, str(int(time.time())))
        where = f" в партнерском боте @{(pb_row(pb) or {}).get('username')}" if pb else ""
        await log_to_group(f"<tg-emoji emoji-id='5323616932669203686'>📈</tg-emoji> <b>цель недели достигнута{where}</b>: {prog:,} ⭐ из {target:,}".replace(",", " "), TOPIC_EVENTS)
    cond = "pb_id = ?" if pb else "pb_id IS NULL"
    people = [u for (u,) in db_query(f"SELECT DISTINCT user_id FROM transactions WHERE created_at >= ? AND created_at < ? AND stars > 0 AND {cond} AND user_id NOT IN " + NOT_ADMIN,
                                     (a, b, pb) if pb else (a, b), fetchall=True) or []]
    for uid in people:
        if db_query("SELECT 1 FROM team_rewards WHERE week = ? AND user_id = ?", (wk, uid), fetchone=True):
            continue
        db_query("INSERT OR IGNORE INTO team_rewards (week, user_id, at) VALUES (?, ?, ?)", (wk, uid, int(time.time())), commit=True)
        final, new = grant_discount(uid, pct, "цель сообщества", ttl=ttl * 86400)
        text = (f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>цель недели выполнена!</b>\n\nвместе мы купили {target:,} ⭐, и вы в этом участвовали. ".replace(",", " ")
                + (f"дарим скидку <b>{pct:g}%</b> на {'сутки' if ttl == 1 else f'{ttl} дн.'} — применится к следующей покупке автоматически." if new
                   else f"у вас уже действует скидка {final:g}% — она больше, оставляем её."))
        try:
            await bot.send_message(uid, text)
        except Exception:
            pass
        await asyncio.sleep(0.05)

# --- турнир «крестики-нолики» (22.10.2026): TTT_MIN минут, игроки сводятся случайно, победителю скидка TTT_PCT% на сутки.
# играют только покупавшие (иначе скидку легко «выиграть» со второго аккаунта), аккаунты с одного ip друг на друга не попадают.
# тестовое событие владельца (test_uid) видно только ему, соперник там — простой бот, скидка не начисляется
TTT_PCT = 5.0                # владелец 22.10: 5% за победу
TTT_MIN = 30
TTT_OVERTIME = 600   # после конца турнира начатые партии доигрываются, но не дольше 10 минут (потом — ничья)
TTT_CHANCE = 1.0             # шанс в «свой» день цикла (см. EVENTS_EVERY_DAYS)
EVENTS_EVERY_DAYS = 6        # владелец 27.10: «заебали, реже» → «ещё реже»: каждое раз в 6 дней, головоломка и турнир разнесены на 3 дня; никогда в один день


def event_day_ok(kind: str) -> bool:
    """сегодня день этого события по циклу EVENTS_EVERY_DAYS (1 — оба каждый день)"""
    n = max(1, int(EVENTS_EVERY_DAYS))
    if n == 1:
        return True
    d = datetime.datetime.now(MSK).date().toordinal() % n
    return d == (0 if kind == "puzzle" else n // 2)   # турнир — посередине цикла
TTT_WINDOW = (20, 21)        # прайм-тайм: в 20:00 мск активных клиентов ~120 против 50–70 в другие часы (данные за 30 дней, 22.10)
TTT_MOVE_SEC = 20            # на ход 20 секунд, не успел — поражение
TTT_QUEUE_ALIVE = 15         # ждущий соперника должен опрашивать сервер, иначе выпадает из очереди
TTT_MAX_DRAWS = 3            # ничья — переигровка той же парой (крестики меняются), после трех ничьих — ничья
TTT_BOT = 0                  # «игрок» бот в тестовом режиме
TTT_LINES = ((0, 1, 2), (3, 4, 5), (6, 7, 8), (0, 3, 6), (1, 4, 7), (2, 5, 8), (0, 4, 8), (2, 4, 6))
_ttt_queue: dict = {}        # событие -> [(uid, когда последний раз спрашивал)] — очередь ждущих соперника
_ttt_qstart: dict = {}       # (событие, uid) -> когда встал в очередь
TTT_BOT_WAIT = 20            # ждёт соперника дольше — играет с ботом (владелец, 23.10.2026); победа над ботом даёт приз как обычно

def ev_mute_row() -> list:
    return [InlineKeyboardButton(text="не уведомлять о событиях", callback_data="ev_mute", icon_custom_emoji_id="5323510593573923702")]

# --- меньше уведомлений (владелец 24.10.2026: «люди жалуются, что слишком много»): не больше NOTIFY_CAP рекламных сообщений
# человеку в сутки по мск (события, золотой час, «рулетка доступна», «скидка сгорит», «пора пополнить», напоминания воронки);
# о событиях пишем только тем, кто заходил за EVENT_ACTIVE_DAYS дней. заказы, выдача, оплата, оценка — без ограничений
NOTIFY_CAP = 3   # 25.10.2026 владелец: 3 события в день (золотой час, головоломка, турнир) должны доходить — было 2
EVENT_ACTIVE_DAYS = 14

def notify_slot(uid: int) -> bool:
    """можно ли сегодня написать человеку ещё одно рекламное сообщение; если да — занимает место. админам — всегда"""
    if uid in ADMIN_IDS:
        return True
    day = _msk_day(time.time())
    n = (db_query("SELECT n FROM notify_day WHERE user_id = ? AND day = ?", (uid, day), fetchone=True) or [0])[0]
    if n >= NOTIFY_CAP:
        return False
    db_query("INSERT INTO notify_day (user_id, day, n) VALUES (?, ?, 1) ON CONFLICT(user_id, day) DO UPDATE SET n = n + 1", (uid, day), commit=True)
    return True

def active_ids(days: int = None) -> set:
    """кто заходил за последние days дней: действия в боте/мини-аппе (воронка, у партнеров — их бот) или покупки"""
    since = int(time.time()) - (days or EVENT_ACTIVE_DAYS) * 86400
    pb = CUR_PB.get()
    if pb:
        ids = {u for (u,) in db_query("SELECT user_id FROM user_bots WHERE bot_id = ? AND last_at >= ?", (pb, since), fetchall=True) or []}
    else:
        ids = {u for (u,) in db_query("SELECT DISTINCT user_id FROM events WHERE ts >= ? AND step != 'start'", (since,), fetchall=True) or []}   # просто запустил бота — не считается
    ids |= {u for (u,) in db_query("SELECT DISTINCT user_id FROM transactions WHERE created_at >= ?", (since,), fetchall=True) or []}
    return ids

def events_muted_ids() -> set:
    return {u for (u,) in db_query("SELECT user_id FROM users WHERE COALESCE(events_muted, 0) = 1", fetchall=True) or []}

@dp.callback_query(F.data.in_({"ev_mute", "ev_unmute"}))
async def cb_events_mute(callback: types.CallbackQuery):
    """кнопка в уведомлении о событии: отключить (и включить обратно) такие уведомления"""
    mute = callback.data == "ev_mute"
    db_query("UPDATE users SET events_muted = ? WHERE user_id = ?", (1 if mute else 0, callback.from_user.id), commit=True)
    await callback.answer("уведомления о событиях отключены" if mute else "уведомления о событиях снова включены")
    try:
        rows = [r for r in (callback.message.reply_markup.inline_keyboard if callback.message.reply_markup else []) if not any(b.callback_data in ("ev_mute", "ev_unmute") for b in r)]
        rows.append([InlineKeyboardButton(text="включить уведомления о событиях", callback_data="ev_unmute", icon_custom_emoji_id="5323617336396130060")] if mute else ev_mute_row())
        await callback.message.edit_reply_markup(reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    except Exception:
        pass

def ttt_result(board: str) -> str | None:
    """'x' / 'o' — победа, 'draw' — поле заполнено, None — игра идет"""
    for a, b, c in TTT_LINES:
        if board[a] != "." and board[a] == board[b] == board[c]:
            return board[a]
    return "draw" if "." not in board else None

TTT_ADMINS = -1   # test_uid = -1 — турнир только для админов: играют друг с другом, без скидки и без рассылки клиентам

def ttt_active(uid: int | None = None):
    """действующий турнир, который человек видит: общий, турнир для админов (только сотрудникам) или свой личный тест — самый свежий из них.
    раньше личный тест был в приоритете, и 22.10 второй админ видел свою старую партию с ботом вместо турнира для админов"""
    now = int(time.time())
    staff = 1 if uid is not None and is_staff(uid) else 0
    return db_query("SELECT id, ends_at, pct, test_uid FROM ttt_events WHERE starts_at <= ? AND ends_at > ? "
                    "AND (test_uid IS NULL OR test_uid = ? OR (test_uid = -1 AND ? = 1)) ORDER BY id DESC LIMIT 1",   # видимый человеку — самый свежий
                    (now, now, uid if uid is not None else -2, staff), fetchone=True)

def ttt_overtime(uid: int):
    """турнир закончился, а партия человека еще идет (или закончилась уже после конца турнира — показать итог):
    (game_id, event_id, ends_at, pct, test_uid) или None"""
    now = int(time.time())
    return db_query("SELECT g.id, g.event_id, e.ends_at, e.pct, e.test_uid FROM ttt_games g JOIN ttt_events e ON e.id = g.event_id "
                    "WHERE (g.x_uid = ? OR g.o_uid = ?) AND e.ends_at <= ? AND e.ends_at > ? AND (g.status = 'play' OR g.ended_at >= e.ends_at) "
                    "ORDER BY g.id DESC LIMIT 1", (uid, uid, now, now - TTT_OVERTIME), fetchone=True)

def ttt_verified(uid: int) -> bool:
    r = db_query("SELECT orders_count FROM users WHERE user_id = ?", (uid,), fetchone=True)
    return bool(r and (r[0] or 0) > 0)

def ttt_same_person(a: int, b: int) -> bool:
    try:
        return bool(db_query("SELECT 1 FROM user_ips x JOIN user_ips y ON x.iph = y.iph WHERE x.user_id = ? AND y.user_id = ? LIMIT 1", (a, b), fetchone=True))
    except Exception:
        return False

def ttt_game_of(eid: int, uid: int):
    return db_query("SELECT id, x_uid, o_uid, board, turn, status, deadline, draws FROM ttt_games WHERE event_id = ? AND (x_uid = ? OR o_uid = ?) ORDER BY id DESC LIMIT 1",
                    (eid, uid, uid), fetchone=True)

def ttt_new_game(eid: int, a: int, b: int) -> int:
    x, o = (a, b) if random.random() < 0.5 else (b, a)
    return db_insert("INSERT INTO ttt_games (event_id, x_uid, o_uid, board, turn, status, deadline, created_at) VALUES (?, ?, ?, '.........', 'x', 'play', ?, ?)",
                     (eid, x, o, int(time.time()) + TTT_MOVE_SEC, int(time.time())))

def ttt_bot_move(board: str, me: str) -> int:
    """соперник в тесте: выигрывает, если может, мешает выиграть, иначе случайный ход"""
    them = "o" if me == "x" else "x"
    free = [i for i, c in enumerate(board) if c == "."]
    for who in (me, them):
        for i in free:
            if ttt_result(board[:i] + who + board[i + 1:]) == who:
                return i
    return 4 if 4 in free and random.random() < 0.6 else random.choice(free)

def user_tag(uid: int) -> str:
    """«id (@ник)» для логов; без ника — имя"""
    if uid == TTT_BOT:
        return "бот grace"
    r = db_query("SELECT username FROM users WHERE user_id = ?", (uid,), fetchone=True)
    n = str((r[0] if r else "") or "").strip()
    return f"{uid} ({html.escape(n)})" if n.startswith("@") else f"{uid} (без @{', ' + n if n else ''})"

def ttt_board_png(board: str) -> bytes:
    """картинка финального поля для лога: клетки, крестики/нолики, выигрышная линия подсвечена"""
    from PIL import Image, ImageDraw
    S, pad, gap = 600, 30, 18
    cell = (S - 2 * pad - 2 * gap) // 3
    im = Image.new("RGB", (S, S), (8, 7, 10))
    d = ImageDraw.Draw(im)
    line = next((L for L in TTT_LINES if board[L[0]] != "." and board[L[0]] == board[L[1]] == board[L[2]]), ())
    for i, ch in enumerate(board):
        r, c = divmod(i, 3)
        x0, y0 = pad + c * (cell + gap), pad + r * (cell + gap)
        hot = i in line
        d.rounded_rectangle((x0, y0, x0 + cell, y0 + cell), radius=28, fill=(18, 40, 22) if hot else (20, 18, 23), outline=(76, 224, 106) if hot else (60, 52, 44), width=4 if hot else 2)
        m = cell * 0.26
        if ch == "x":
            for a, b in (((x0 + m, y0 + m), (x0 + cell - m, y0 + cell - m)), ((x0 + cell - m, y0 + m), (x0 + m, y0 + cell - m))):
                d.line((a, b), fill=(255, 150, 40), width=20)
                for pt in (a, b):
                    d.ellipse((pt[0] - 10, pt[1] - 10, pt[0] + 10, pt[1] + 10), fill=(255, 150, 40))
        elif ch == "o":
            d.ellipse((x0 + m, y0 + m, x0 + cell - m, y0 + cell - m), outline=(231, 226, 233), width=18)
    buf = __import__("io").BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()

async def ttt_finish(gid: int, eid: int, x: int, o: int, result: str, draws: int, test: bool, reason: str = ""):
    """итог партии. ничья — переигровка той же парой (крестики меняются), пока ничьих меньше TTT_MAX_DRAWS"""
    now = int(time.time())
    if result == "draw" and draws + 1 < TTT_MAX_DRAWS:
        db_query("UPDATE ttt_games SET board = '.........', x_uid = ?, o_uid = ?, turn = 'x', deadline = ?, draws = draws + 1 WHERE id = ?",
                 (o, x, now + TTT_MOVE_SEC, gid), commit=True)
        return
    board = (db_query("SELECT board FROM ttt_games WHERE id = ?", (gid,), fetchone=True) or ["........."])[0]
    db_query("UPDATE ttt_games SET status = ?, ended_at = ? WHERE id = ?", (result, now, gid), commit=True)
    if result not in ("x", "o"):
        return
    win = x if result == "x" else o
    if win == TTT_BOT or db_query("SELECT 1 FROM ttt_prizes WHERE event_id = ? AND user_id = ?", (eid, win), fetchone=True):
        return
    pct = (db_query("SELECT pct FROM ttt_events WHERE id = ?", (eid,), fetchone=True) or [TTT_PCT])[0]
    new = False
    if not test:
        final, new = grant_discount(win, pct, "крестики-нолики", ttl=86400)
    db_query("INSERT OR IGNORE INTO ttt_prizes (event_id, user_id, at, granted) VALUES (?, ?, ?, ?)", (eid, win, now, int(new)), commit=True)
    if not test:
        lose = o if win == x else x
        mk = lambda u: "✕" if u == x else "○"
        text = (f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> <b>крестики-нолики: победа</b>\n\n"
                f"победил: {user_tag(win)} — {mk(win)}\nпроиграл: {user_tag(lose)} — {mk(lose)}\n"
                f"{reason or 'собрал линию'}" + (f" · после {draws} ничьих" if draws else "") + "\n"
                + (f"скидка: <b>{pct:g}%</b> на сутки" if new else "скидка: не выдана — у победителя уже была больше"))
        try:
            await bot.send_photo(LOG_GROUP_ID, BufferedInputFile(ttt_board_png(board), filename="ttt.png"), caption=text, message_thread_id=TOPIC_EVENTS)
        except Exception as e:
            logging.warning(f"ttt log photo: {e}")
            await log_to_group(text, TOPIC_EVENTS)

async def ttt_tick(gid: int):
    """таймаут хода (не успел за TTT_MOVE_SEC — поражение) и ход бота в тестовой партии"""
    g = db_query("SELECT g.id, g.event_id, g.x_uid, g.o_uid, g.board, g.turn, g.status, g.deadline, g.draws, e.test_uid FROM ttt_games g JOIN ttt_events e ON e.id = g.event_id WHERE g.id = ?",
                 (gid,), fetchone=True)
    if not g or g[6] != "play":
        return
    gid, eid, x, o, board, turn, status, deadline, draws, test_uid = g
    mover = x if turn == "x" else o
    if mover == TTT_BOT:
        if time.time() < deadline - TTT_MOVE_SEC + 1.2:   # «думает» секунду, как живой
            return
        i = ttt_bot_move(board, turn)
        await ttt_apply(gid, TTT_BOT, i)
        return
    if time.time() > deadline:
        await ttt_finish(gid, eid, x, o, "o" if turn == "x" else "x", draws, bool(test_uid), "соперник не успел сделать ход")

async def ttt_apply(gid: int, uid: int, cell) -> str | None:
    """ход игрока; None — принят, иначе текст ошибки"""
    g = db_query("SELECT g.event_id, g.x_uid, g.o_uid, g.board, g.turn, g.status, g.deadline, g.draws, e.test_uid FROM ttt_games g JOIN ttt_events e ON e.id = g.event_id WHERE g.id = ?",
                 (gid,), fetchone=True)
    if not g or g[5] != "play":
        return "партия уже закончилась"
    eid, x, o, board, turn, status, deadline, draws, test_uid = g
    if (x if turn == "x" else o) != uid:
        return "сейчас ход соперника"
    if not isinstance(cell, int) or isinstance(cell, bool) or not 0 <= cell <= 8 or board[cell] != ".":
        return "сюда нельзя"
    if uid != TTT_BOT and time.time() > deadline + 1:
        await ttt_tick(gid)
        return "время на ход вышло"
    board = board[:cell] + turn + board[cell + 1:]
    nxt = "o" if turn == "x" else "x"
    db_query("UPDATE ttt_games SET board = ?, turn = ?, deadline = ? WHERE id = ? AND status = 'play'", (board, nxt, int(time.time()) + TTT_MOVE_SEC, gid), commit=True)
    res = ttt_result(board)
    if res:
        await ttt_finish(gid, eid, x, o, res, draws, bool(test_uid))
    return None

async def ttt_join(uid: int) -> str | None:
    """встать в очередь или сразу сесть играть; None — ок, иначе причина отказа"""
    ev = ttt_active(uid)
    if not ev:
        return "турнир сейчас не идёт — ждите уведомления"
    eid, ends, pct, test_uid = ev
    # играть могут все (владелец, 22.10; раньше только покупатели). от игры «сам с собой» защищает проверка общего ip
    if db_query("SELECT 1 FROM ttt_prizes WHERE event_id = ? AND user_id = ?", (eid, uid), fetchone=True):
        return "вы уже выиграли в этом турнире — приз получен"
    g = ttt_game_of(eid, uid)
    if g and g[5] == "play":
        return None
    if test_uid and test_uid != TTT_ADMINS:   # личный тест владельца: соперник — бот
        ttt_new_game(eid, uid, TTT_BOT)
        return None
    now = time.time()
    q = [(u, t) for u, t in _ttt_queue.get(eid, []) if u != uid and now - t <= TTT_QUEUE_ALIVE]   # живые ждущие, кроме себя
    for u, t in q:
        g2 = ttt_game_of(eid, u)
        if (g2 and g2[5] == "play") or (test_uid != TTT_ADMINS and ttt_same_person(uid, u)):   # админов с одного ip сводим — это тест
            continue
        _ttt_queue[eid] = [(a, b) for a, b in q if a != u]
        _ttt_qstart.pop((eid, u), None); _ttt_qstart.pop((eid, uid), None)
        ttt_new_game(eid, uid, u)
        return None
    was = any(u == uid and now - t <= TTT_QUEUE_ALIVE for u, t in _ttt_queue.get(eid, []))
    _ttt_queue[eid] = q + [(uid, now)]
    if not was or (eid, uid) not in _ttt_qstart:   # новый вход в очередь — отсчёт 20 с заново
        _ttt_qstart[(eid, uid)] = now
    return None

def ttt_seen(eid: int, uid: int):
    """ждущий опрашивает сервер — продлеваем его место в очереди"""
    q = _ttt_queue.get(eid, [])
    _ttt_queue[eid] = [(u, time.time() if u == uid else t) for u, t in q]

def ttt_leave(uid: int):
    for eid in list(_ttt_queue):
        _ttt_queue[eid] = [(u, t) for u, t in _ttt_queue[eid] if u != uid]
        _ttt_qstart.pop((eid, uid), None)

def ttt_mask(uid: int) -> str:
    if uid == TTT_BOT:
        return "бот grace"
    r = db_query("SELECT username FROM users WHERE user_id = ?", (uid,), fetchone=True)
    n = str((r[0] if r else "") or "").lstrip("@")
    if not n or not all(c.isalnum() or c == "_" for c in n):
        return "соперник"
    return "@" + (n[0] + "***" + n[-1] if len(n) > 2 else n[0] + "***")

async def ttt_state(uid: int) -> dict:
    """всё для экрана: событие, можно ли играть, очередь или партия"""
    ev, over = ttt_active(uid), False
    if not ev:
        ot = ttt_overtime(uid)   # турнир кончился, но партия доигрывается
        if not ot:
            return {"active": False}
        ev, over = ot[1:], True
    eid, ends, pct, test_uid = ev
    out = {"active": True, "over": over, "ends": ends, "pct": pct, "test": bool(test_uid), "admins": test_uid == TTT_ADMINS, "move_sec": TTT_MOVE_SEC,
           "verified": True,
           "won": bool(db_query("SELECT 1 FROM ttt_prizes WHERE event_id = ? AND user_id = ?", (eid, uid), fetchone=True))}
    g = ttt_game_of(eid, uid)
    inq = not over and any(u == uid for u, _ in _ttt_queue.get(eid, []))
    if inq and not (g and g[5] == "play") and time.time() - _ttt_qstart.get((eid, uid), time.time()) >= TTT_BOT_WAIT:
        _ttt_queue[eid] = [(u, t) for u, t in _ttt_queue.get(eid, []) if u != uid]   # никто не пришёл — играет с ботом
        _ttt_qstart.pop((eid, uid), None)
        ttt_new_game(eid, uid, TTT_BOT)
        g = ttt_game_of(eid, uid)
    if g and g[5] == "play":
        await ttt_tick(g[0])
        g = ttt_game_of(eid, uid)
    if g:
        gid, x, o, board, turn, status, deadline, draws = g
        me = "x" if x == uid else "o"
        out["game"] = {"id": gid, "board": board, "me": me, "turn": turn, "status": status, "left": max(0, deadline - int(time.time())), "draws": draws,
                       "opp": ttt_mask(o if me == "x" else x), "result": None if status == "play" else ("draw" if status == "draw" else ("win" if status == me else "lose"))}
    out["queue"] = not over and any(u == uid for u, _ in _ttt_queue.get(eid, []))
    if out["queue"]:
        ttt_seen(eid, uid)
    return out

def ttt_drop_message(ends: int, pct: float) -> tuple[str, InlineKeyboardMarkup]:
    text = (f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> <b>турнир «крестики-нолики»!</b>\n\n"
            f"турнир идёт <b>{left_text(ends)}</b>: заходите — сведём вас со случайным соперником. победа — скидка <b>{pct:g}%</b> на сутки.")
    kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn("играть", "ttt", "start_menu", "5323561935612980423")], ev_mute_row()])
    return text, kb

async def event_broadcast(table: str, eid: int, ends: int, text: str, kb, what: str):
    """уведомление о событии: всем, кто не заблокирован и не отписался от событий, включая админов (владелец, 22.10.2026),
    grace plus — первыми. итог (дошло / заблокировали бота / ошибки) — в лог событий"""
    muted = events_muted_ids()
    act = active_ids()
    people = [u for (u,) in db_query("SELECT user_id FROM users WHERE COALESCE(blocked, 0) = 0", fetchall=True) if u not in muted and (u in act or u in ADMIN_IDS)]
    capped = 0
    for a in ADMIN_IDS:
        if a not in people and a not in muted:
            people.append(a)
    people.sort(key=lambda u: (u not in ADMIN_IDS, not is_plus(u)))   # админы и plus — первыми
    sent = gone = fail = 0
    errs = {}
    for uid in people:
        if time.time() > ends - 90:
            break
        if not notify_slot(uid):
            capped += 1
            continue
        try:
            await bot.send_message(uid, text, reply_markup=kb); sent += 1
        except TelegramForbiddenError:
            gone += 1   # заблокировал бота / удалил аккаунт
        except Exception as e:
            fail += 1
            k = str(e)[:60]
            errs[k] = errs.get(k, 0) + 1
        await asyncio.sleep(0.05)
    db_query(f"UPDATE {table} SET notified = ? WHERE id = ?", (sent, eid), commit=True)
    left = len(people) - sent - gone - fail - capped   # упёршиеся в лимит — не «не успели» (раньше считались дважды)
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> уведомление «{what}»: дошло <b>{sent}</b> из {len(people)}"
                       f"\nзаблокировали бота: {gone} · ошибки: {fail} · отписались от событий: {len(muted)} · лимит {NOTIFY_CAP} в день: {capped}"
                       + (f" · не успели до конца события: {left}" if left else "")
                       + ("".join(f"\n— {html.escape(k)}: {n}" for k, n in sorted(errs.items(), key=lambda x: -x[1])[:3])), TOPIC_EVENTS)

async def ttt_notify(eid: int, ends: int, pct: float):
    text, kb = ttt_drop_message(ends, pct)
    await event_broadcast("ttt_events", eid, ends, text, kb, "турнир крестики-нолики")

async def start_ttt(by: int | None = None, test_uid: int | None = None, admins: bool = False) -> int | None:
    now = int(time.time())
    if admins:   # турнир для админов: только сотрудникам, друг с другом, без скидки
        db_query("UPDATE ttt_events SET ends_at = ? WHERE test_uid IS NOT NULL AND test_uid != 0 AND ends_at > ?", (now, now), commit=True)   # закрываем и личные тесты с ботом
        eid = db_insert("INSERT INTO ttt_events (starts_at, ends_at, pct, test_uid, created_by) VALUES (?, ?, ?, ?, ?)", (now, now + TTT_MIN * 60, TTT_PCT, TTT_ADMINS, by or 0))
        text, kb = ttt_drop_message(now + TTT_MIN * 60, TTT_PCT)
        text = "<b>[тест для админов]</b> " + text + "\n\nвидят и играют только сотрудники, скидка не начисляется."
        staff = set(ADMIN_IDS) | {u for (u,) in db_query("SELECT user_id FROM staff", fetchall=True) or []}
        for u in staff:
            try:
                await bot.send_message(u, text, reply_markup=kb)
            except Exception:
                pass
        return eid
    if test_uid:   # тест владельца: только для него, соперник — бот, без рассылки и скидки
        db_query("UPDATE ttt_events SET ends_at = ? WHERE test_uid = ? AND ends_at > ?", (now, test_uid, now), commit=True)
        return db_insert("INSERT INTO ttt_events (starts_at, ends_at, pct, test_uid, created_by) VALUES (?, ?, ?, ?, ?)", (now, now + TTT_MIN * 60, TTT_PCT, test_uid, test_uid))
    if ttt_active() or fragment_paused():
        return None
    ends = now + TTT_MIN * 60
    eid = db_insert("INSERT INTO ttt_events (starts_at, ends_at, pct, created_by) VALUES (?, ?, ?, ?)", (now, ends, TTT_PCT, by or 0))
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>турнир крестики-нолики</b>: скидка {TTT_PCT:g}% победителям до {_fmt_dt(ends)} мск"
                       + (f" (запустил {by})" if by else " (случайный запуск)"), TOPIC_EVENTS)
    asyncio.create_task(ttt_notify(eid, ends, TTT_PCT))
    return eid

async def ttt_close_ended():
    """закончившиеся события: новых партий нет, начатые доигрываются (владелец, 22.10.2026) — таймауты ходов досчитываем здесь,
    если игроки закрыли экран; через TTT_OVERTIME после конца оставшиеся партии — ничья. итог в лог, когда доиграны все"""
    now = int(time.time())
    for eid, test_uid, ends in db_query("SELECT id, test_uid, ends_at FROM ttt_events WHERE ends_at <= ? AND COALESCE(closed, 0) = 0", (now,), fetchall=True) or []:
        _ttt_queue.pop(eid, None)
        for (gid,) in db_query("SELECT id FROM ttt_games WHERE event_id = ? AND status = 'play'", (eid,), fetchall=True) or []:
            await ttt_tick(gid)
        if now < ends + TTT_OVERTIME and db_query("SELECT 1 FROM ttt_games WHERE event_id = ? AND status = 'play' LIMIT 1", (eid,), fetchone=True):
            continue   # партии еще идут
        db_query("UPDATE ttt_games SET status = 'draw', ended_at = ? WHERE event_id = ? AND status = 'play'", (now, eid), commit=True)
        db_query("UPDATE ttt_events SET closed = 1 WHERE id = ?", (eid,), commit=True)
        if not test_uid:
            games = db_query("SELECT COUNT(*) FROM ttt_games WHERE event_id = ?", (eid,), fetchone=True)[0]
            wins = db_query("SELECT COUNT(*) FROM ttt_prizes WHERE event_id = ?", (eid,), fetchone=True)[0]
            await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> турнир крестики-нолики закончился: партий {games}, призов {wins}", TOPIC_EVENTS)

def ttt_plan_today() -> dict:
    day = datetime.datetime.now(MSK).date().isoformat()
    try:
        plan = json.loads(_setting("ttt_plan") or "null")
    except Exception:
        plan = None
    if not plan or plan.get("day") != day:
        at = None
        if event_day_ok("ttt") and random.random() < TTT_CHANCE:
            a, b = TTT_WINDOW
            start = datetime.datetime.combine(datetime.datetime.now(MSK).date(), datetime.time(0, 0), MSK)
            now_m = datetime.datetime.now(MSK).hour * 60 + datetime.datetime.now(MSK).minute + 5
            lo, hi = max(a * 60, now_m), b * 60 - TTT_MIN
            at = int((start + datetime.timedelta(minutes=random.randint(lo, hi))).timestamp()) if lo <= hi else None
        plan = {"day": day, "at": at, "done": False}
        _set_setting("ttt_plan", json.dumps(plan))
    return plan

@dp.message(Command("ttt"))
async def cmd_ttt(message: types.Message):
    """владелец: запустить турнир сейчас (рассылка покупателям)"""
    if message.from_user.id not in ADMIN_IDS:
        return
    eid = await start_ttt(by=message.from_user.id)
    pl = ttt_plan_today()
    when = datetime.datetime.fromtimestamp(pl["at"], MSK).strftime("%H:%M") if pl.get("at") else "сегодня не будет"
    await message.answer(("<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> турнир запущен на " + f"{TTT_MIN} мин., приз {TTT_PCT:g}%." if eid
                          else "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> турнир уже идет или продажи на паузе.") + f"\n\nслучайный по плану: {when}")

@dp.message(Command("ttt_admins"))
async def cmd_ttt_admins(message: types.Message):
    """владелец: турнир только для админов — играют друг с другом, клиентам ничего не приходит, скидки нет"""
    if message.from_user.id not in ADMIN_IDS:
        return
    await start_ttt(by=message.from_user.id, admins=True)
    await message.answer(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> турнир для админов запущен на {TTT_MIN} мин. — приглашение ушло всем сотрудникам. "
                         "заходите вдвоём, вас сведёт друг с другом.")

@dp.message(Command("ttt_test"))
async def cmd_ttt_test(message: types.Message):
    """владелец: тестовый турнир только для себя — соперник бот, без рассылки и скидки"""
    if message.from_user.id not in ADMIN_IDS:
        return
    await start_ttt(test_uid=message.from_user.id)
    kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn("играть с ботом", "ttt", "start_menu", "5323561935612980423")]])
    await message.answer(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> тестовый турнир на {TTT_MIN} мин. — только для вас, соперник бот, скидка не начисляется.", reply_markup=kb)

# --- срочная головоломка (22.10.2026): собрать картинку 3×3 из плиток за PUZZLE_MIN минут — скидка PUZZLE_PCT% на сутки ---
PUZZLE_PCT = 5.0            # запасное значение; скидка зависит от вида (владелец 22.10: «головоломки сложные»)
PUZZLE_PCT_SLIDE = 15.0     # пятнашки 4×4
PUZZLE_PCT_LIGHTS = 10.0    # погасите звёзды 5×5
PUZZLE_PCT_ROTATE = 5.0     # поворот плиток 4×4
PUZZLE_MIN = 10
PUZZLE_CHANCE = 1.0          # раз в день (владелец 22.10: «раз в день в рандомное время»)
PUZZLE_WINDOW = (11, 21)
PZ_KINDS = ("slide", "rotate", "lights")   # пятнашки 4×4, поворот плиток 4×4, «погасите звёзды» 5×5 — на каждое событие случайный вид

def pz_pct(kind: str) -> float:
    return float({"slide": PUZZLE_PCT_SLIDE, "lights": PUZZLE_PCT_LIGHTS, "rotate": PUZZLE_PCT_ROTATE}.get(kind, PUZZLE_PCT))
PZ_SIZE = {"slide": 4, "rotate": 4, "lights": 5}
PZ_IMAGES = ("puzzle.jpg", "puzzle2.jpg")
# поворот: крутятся только плитки с рисунком — однотонную плитку (фон, градиент, симметричная искра) не понять, как ставить.
# остальные стоят ровно и не нажимаются. для поворота — только детальная картинка
PZ_ROT_TILES = {"puzzle2.jpg": (0, 1, 2, 4, 5, 6, 7, 8, 9, 14, 15)}

def pz_near(i: int, n: int = 3) -> list:
    r, c = divmod(i, n)
    return [a * n + b for a, b in ((r - 1, c), (r + 1, c), (r, c - 1), (r, c + 1)) if 0 <= a < n and 0 <= b < n]

def pz_done(kind: str, n: int) -> list:
    if kind == "slide":
        return list(range(1, n * n)) + [0]   # 0 — пустая клетка
    return [0] * (n * n)                      # поворот: все плитки без поворота; звёзды: все погашены

def pz_apply(kind: str, n: int, b: list, m: int, allowed=None) -> bool:
    """один ход по клетке m; False — ход недопустим. allowed — какие плитки можно поворачивать"""
    if kind == "slide":
        hole = b.index(0)
        if m not in pz_near(hole, n):
            return False
        b[hole], b[m] = b[m], b[hole]
    elif kind == "rotate":
        if allowed is not None and m not in allowed:
            return False
        b[m] = (b[m] + 1) % 4                 # нажатие — поворот плитки на 90° по часовой
    else:
        for x in [m] + pz_near(m, n):         # нажатие переключает звезду и соседей крестом
            b[x] ^= 1
    return True

def pz_shuffle(kind: str = "slide", img: str = "puzzle2.jpg") -> list:
    """перемешиваем ходами от собранного состояния — головоломка всегда решаема"""
    n = PZ_SIZE.get(kind, 3)
    while True:
        b = pz_done(kind, n)
        if kind == "slide":
            hole, prev = n * n - 1, None
            for _ in range(160):
                nxt = random.choice([x for x in pz_near(hole, n) if x != prev])
                b[hole], b[nxt] = b[nxt], b[hole]
                prev, hole = hole, nxt
            if sum(1 for i, v in enumerate(b) if v and v != pz_done(kind, n)[i]) >= 11:
                return b
        elif kind == "rotate":
            tiles = PZ_ROT_TILES.get(img, tuple(range(n * n)))
            b = [random.randint(1, 3) if i in tiles and random.random() < 0.9 else 0 for i in range(n * n)]
            if sum(1 for v in b if v) >= min(8, len(tiles)):
                return b
        else:
            for m in random.sample(range(n * n), random.randint(9, 12)):
                pz_apply(kind, n, b, m)
            if sum(b) >= 9:
                return b

def pz_check(start, moves, kind: str = "slide", n: int = 3, allowed=None) -> bool:
    """клиент присылает номера нажатых клеток, сервер переигрывает. True — решено"""
    if not isinstance(moves, list) or len(moves) > 3000:
        return False
    b = list(start)
    for m in moves:
        if not isinstance(m, int) or isinstance(m, bool) or m < 0 or m >= len(b) or not pz_apply(kind, n, b, m, allowed):
            return False
    return b == pz_done(kind, n)

def pz_solve_lights(b: list, n: int = 5) -> list | None:
    """решение «погасите звёзды»: перебираем нажатия в первом ряду и «гоним огни» вниз; самое короткое из подходящих"""
    best = None
    for mask in range(1 << n):
        cur, moves = list(b), [c for c in range(n) if mask >> c & 1]
        for c in moves:
            pz_apply("lights", n, cur, c)
        for r in range(1, n):
            for c in range(n):
                if cur[(r - 1) * n + c]:
                    pz_apply("lights", n, cur, r * n + c)
                    moves.append(r * n + c)
        if not any(cur) and (best is None or len(moves) < len(best)):
            best = moves
    return best

PZ_DONE = pz_done("slide", 3)   # старый вид (3×3) — для запусков до 22.10

# --- мини-игра «ловец звёзд» (24.10.2026): 30 с ловишь падающие звёзды корзиной, за очки — призы.
# попытки восстанавливаются через 24 часа после траты (как спины plus); бонус +1 за каждую покупку звёзд за 24 ч (до CATCH_BUY_BONUS_MAX).
# защита: сервер выдает зерно раунда, клиент присылает положение корзины на каждом такте (50 мс), сервер сам переигрывает раунд
# (catch_simulate — та же физика, что в webapp/js/client.js: CatchSim) и считает очки. призы — один раз за 24 ч по лучшему порогу
CATCH_TRIES = 3
CATCH_TRIES_PLUS = 5
CATCH_BUY_BONUS_MAX = 3
CATCH_PRIZES = [(120, "disc", 3), (220, "disc", 5), (350, "disc", 7)]   # 350 очков: было +10 ⭐ к покупке, с 10.11.2026 — скидка 7% (бонусные звёзды из игр убраны)   # (очки, вид, размер): скидка % на сутки / +N ⭐ к покупке
CATCH_TICK = 0.05
CATCH_BASE_TICKS = 600
CATCH_MAX_TICKS = 900
_CM = 0xFFFFFFFF

def _catch_rng(seed: int):
    a = [seed & _CM]
    def imul(x, y):
        return ((x & _CM) * (y & _CM)) & _CM
    def nxt() -> float:   # mulberry32 — как в js
        a[0] = (a[0] + 0x6D2B79F5) & _CM
        t = a[0]
        t = imul(t ^ (t >> 15), t | 1)
        t = (t ^ ((t + imul(t ^ (t >> 7), t | 61)) & _CM)) & _CM
        return ((t ^ (t >> 14)) & _CM) / 4294967296
    return nxt

def catch_simulate(seed: int, path: list) -> dict:
    """переигрывает раунд по зерну и положениям корзины. возвращает очки, длину раунда в тактах и счетчики"""
    rng = _catch_rng(seed)
    end, i, bx, score, combo, magnet, stun, extra = CATCH_BASE_TICKS, 0, 0.5, 0, 0, 0, 0, 0
    objs = []
    stats = {"star": 0, "gold": 0, "gem": 0, "clock": 0, "bomb": 0, "meteor": 0, "best_combo": 0}
    base = {"star": 0.42, "gold": 0.62, "gem": 0.45, "clock": 0.40, "bomb": 0.48, "meteor": 0.95}
    while i < end:
        if i >= len(path):
            return {"ok": False, "score": score, "ticks": end, "stats": stats}
        want = min(0.94, max(0.06, float(path[i])))
        if stun > 0:
            stun -= 1
        else:
            bx += min(0.12, max(-0.12, want - bx))
        k = min(1.0, i / 600)
        if rng() < 0.10 + 0.10 * k:
            r = rng()
            p_gold, p_gem, p_clock = 0.07, 0.035, (0.03 if extra < 5 else 0.0)
            p_bomb, p_met = 0.10 + 0.08 * k, (0.06 if i >= 400 else 0.0)
            if r < p_gold: t = "gold"
            elif r < p_gold + p_gem: t = "gem"
            elif r < p_gold + p_gem + p_clock: t = "clock"
            elif r < p_gold + p_gem + p_clock + p_bomb: t = "bomb"
            elif r < p_gold + p_gem + p_clock + p_bomb + p_met: t = "meteor"
            else: t = "star"
            x = 0.08 + rng() * 0.84
            objs.append([t, x, -0.04, base[t] * (1 + i / 600)])
        keep = []
        for o in objs:
            py = o[2]
            o[2] = py + o[3] * CATCH_TICK
            if py < 0.86 <= o[2]:
                t = o[0]
                hit = abs(o[1] - bx) <= 0.12 or (magnet > 0 and t in ("star", "gold", "gem"))
                if hit:
                    stats[t] += 1
                    if t in ("bomb", "meteor"):
                        score = max(0, score - (5 if t == "bomb" else 3))
                        combo = 0
                        if t == "bomb":
                            stun = 20
                    else:
                        pts = {"star": 1, "gold": 5, "gem": 3, "clock": 3}[t]
                        combo += 1
                        stats["best_combo"] = max(stats["best_combo"], combo)
                        mult = 3 if combo >= 25 else 2 if combo >= 10 else 1
                        if i >= end - 100:
                            mult *= 2
                        score += pts * mult
                        if t == "gem":
                            magnet = 100
                        if t == "clock":
                            extra += 1
                            end = min(CATCH_MAX_TICKS, end + 60)
                    continue
                if o[0] in ("star", "gold"):
                    combo = 0
            if o[2] <= 1.05:
                keep.append(o)
        objs = keep
        if magnet > 0:
            magnet -= 1
        i += 1
    return {"ok": True, "score": score, "ticks": end, "stats": stats}

def _catch_cond():
    pb = CUR_PB.get()
    return ("pb_id = ?", (pb,)) if pb else ("pb_id IS NULL", ())

def catch_state(uid: int) -> dict:
    now = int(time.time())
    cond, ca = _catch_cond()
    rows = db_query(f"SELECT started_at FROM catch_rounds WHERE user_id = ? AND started_at > ? AND {cond} ORDER BY started_at", (uid, now - 86400, *ca), fetchall=True) or []
    bought = db_query(f"SELECT COUNT(*) FROM transactions WHERE user_id = ? AND stars > 0 AND created_at > ? AND {cond}", (uid, now - 86400, *ca), fetchone=True)[0] or 0
    base = CATCH_TRIES_PLUS if is_plus(uid) else CATCH_TRIES
    total = base + min(CATCH_BUY_BONUS_MAX, int(bought))
    left = max(0, total - len(rows))
    best = db_query(f"SELECT COALESCE(MAX(score), 0) FROM catch_rounds WHERE user_id = ? AND started_at > ? AND {cond}", (uid, now - 86400, *ca), fetchone=True)[0] or 0
    record = db_query(f"SELECT COALESCE(MAX(score), 0) FROM catch_rounds WHERE user_id = ? AND {cond}", (uid, *ca), fetchone=True)[0] or 0
    got = db_query(f"SELECT COALESCE(MAX(tier), -1) FROM catch_prizes WHERE user_id = ? AND at > ? AND {cond}", (uid, now - 86400, *ca), fetchone=True)[0]
    nxt = (rows[len(rows) - total][0] + 86400) if left == 0 and len(rows) >= total and total > 0 else None
    return {"left": left, "total": total, "bonus": min(CATCH_BUY_BONUS_MAX, int(bought)), "best24": best, "record": record, "next_at": nxt,
            "prizes": [{"score": sc, "kind": kd, "val": v, "got": i <= got} for i, (sc, kd, v) in enumerate(CATCH_PRIZES)],
            "plus": is_plus(uid), "tries": base}

def catch_start(uid: int) -> tuple:
    st = catch_state(uid)
    if st["left"] <= 0:
        return None, "попытки кончились — новая будет " + (f"через {left_text(st['next_at'])}" if st["next_at"] else "позже")
    seed = random.randint(1, 2**31 - 1)
    rid = db_insert("INSERT INTO catch_rounds (user_id, pb_id, seed, started_at) VALUES (?, ?, ?, ?)", (uid, CUR_PB.get(), seed, int(time.time())))
    return {"id": rid, "seed": seed}, None

def _catch_log(uid: int, rid: int, sim: dict, score: int | None, prize: str | None = None, st: dict | None = None, bad: str | None = None):
    """итог раунда — в лог событий (TOPIC_EVENTS): игрок, очки, что поймал, приз; незасчитанные — с причиной"""
    try:
        s = sim.get("stats") or {}
        pb = CUR_PB.get()
        pbn = ""
        if pb:
            r = db_query("SELECT username FROM partner_bots WHERE id = ?", (pb,), fetchone=True)
            pbn = f"\nчерез партнёрского бота @{html.escape(str((r or [pb])[0]))}"
        head = (f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>ловец звёзд: раунд #{rid} не засчитан</b>" if bad else
                f"<tg-emoji emoji-id='{'5323615283401763691' if prize else '5323561935612980423'}'>🎯</tg-emoji> <b>ловец звёзд: {score} очк.</b>")
        lines = [head, "", f"игрок: {user_tag(uid)}"]
        if bad:
            lines.append(f"причина: {html.escape(bad)}")
        else:
            lines.append(f"поймал: ⭐ {s.get('star', 0)} · золотых {s.get('gold', 0)} · кристаллов {s.get('gem', 0)} · часов {s.get('clock', 0)}")
            lines.append(f"попал под: бомб {s.get('bomb', 0)} · метеоров {s.get('meteor', 0)} · лучшее комбо {s.get('best_combo', 0)}")
            lines.append(f"длился {sim.get('ticks', 0) * CATCH_TICK:.0f} с")
            if st:
                lines.append(f"лучший за 24 ч: {st.get('best24', 0)} · рекорд: {st.get('record', 0)} · попыток осталось: {st.get('left', 0)}")
            lines.append(f"приз: {html.escape(prize)}" if prize else "приз: нет" + (" (уже получал за этот порог)" if score >= CATCH_PRIZES[0][0] else ""))
        asyncio.create_task(log_to_group("\n".join(lines) + pbn, TOPIC_EVENTS))
    except Exception as e:
        logging.error(f"catch log: {e}")

def catch_finish(uid: int, rid, path) -> tuple:
    try:
        rid = int(rid)
    except (TypeError, ValueError):
        return None, "раунд не найден"
    r = db_query("SELECT user_id, seed, started_at, finished_at FROM catch_rounds WHERE id = ?", (rid,), fetchone=True)
    if not r or r[0] != uid:
        return None, "раунд не найден"
    if r[3]:
        return None, "этот раунд уже засчитан"
    if not isinstance(path, list) or len(path) > CATCH_MAX_TICKS + 5 or not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in path):
        return None, "плохие данные раунда"
    sim = catch_simulate(r[1], path)
    now = time.time()
    if not sim["ok"] or now - r[2] < sim["ticks"] * CATCH_TICK * 0.8:   # раунд не доигран или прислан быстрее, чем шло время
        db_query("UPDATE catch_rounds SET finished_at = ?, score = 0, ticks = ? WHERE id = ?", (int(now), sim["ticks"], rid), commit=True)
        _catch_log(uid, rid, sim, None, bad="раунд не доигран" if not sim["ok"] else f"прислан слишком быстро ({now - r[2]:.0f} с вместо {sim['ticks'] * CATCH_TICK:.0f})")
        return None, "раунд не засчитан"
    score = int(sim["score"])
    db_query("UPDATE catch_rounds SET finished_at = ?, score = ?, ticks = ? WHERE id = ?", (int(now), score, sim["ticks"], rid), commit=True)
    cond, ca = _catch_cond()
    got = db_query(f"SELECT COALESCE(MAX(tier), -1) FROM catch_prizes WHERE user_id = ? AND at > ? AND {cond}", (uid, int(now) - 86400, *ca), fetchone=True)[0]
    tier = max([i for i, (sc, _, _) in enumerate(CATCH_PRIZES) if score >= sc], default=-1)
    prize = None
    if tier > got:
        sc, kind, val = CATCH_PRIZES[tier]
        if kind == "disc":
            final, new = grant_discount(uid, val, "ловец звёзд", ttl=86400)
            prize = f"скидка {val:g}% на сутки" if new else f"скидка {val:g}% — но у вас уже действует {final:g}%, оставили большую"
        else:
            give_bonus_stars(uid, val)
            prize = f"+{val} ⭐ к следующей покупке"
        db_query("INSERT INTO catch_prizes (user_id, pb_id, tier, at) VALUES (?, ?, ?, ?)", (uid, CUR_PB.get(), tier, int(now)), commit=True)
    st = catch_state(uid)
    _catch_log(uid, rid, sim, score, prize, st)
    return {"score": score, "stats": sim["stats"], "prize": prize, "state": st}, None

# ---------------------------------------------------------------- «5 букв» (02.11.2026, владелец; как в Тинькофф)
# у каждого своё слово, 6 попыток, подсветка букв: g — на месте, y — есть в слове, b — нет. слово знает только сервер.
# игр: WORDLE_GAMES за скользящие 24 ч + 1 за каждую покупку звёзд за 24 ч (не больше WORDLE_BUY_BONUS_MAX). приз по номеру попытки.
# словарь — таблица wordle_words (правится в админке: настройки → «5 букв» → слова), стартовый — wordle/*.txt
WORDLE_ON = 1
WORDLE_GAMES = 1
WORDLE_BUY_BONUS_MAX = 3
WORDLE_ATTEMPTS = 6
WORDLE_TOP_MAX = 3      # угадал с 1..3 попытки — WORDLE_PCT_TOP
WORDLE_PCT_TOP = 7.0
WORDLE_MID_MAX = 5      # с 4..5 — WORDLE_PCT_MID
WORDLE_PCT_MID = 5.0
WORDLE_STARS = 0        # с остальных (6-й) — +N ⭐ к следующей покупке
WORDLE_DISC_HOURS = 24
WORDLE_BONUS_CAP = 15   # бонусных звёзд у человека уже столько — звёзды за слово не начисляем (копилку забирают покупкой); 0 — без предела
WL_RE = re.compile(r"^[а-я]{5}$")

def wl_norm(w) -> str:
    return str(w or "").strip().lower().replace("ё", "е")

def wordle_seed():
    """стартовый словарь — один раз; дальше слова правятся только в админке"""
    if _setting("wordle_seeded"):
        return
    base = os.path.join(os.path.dirname(os.path.abspath(__file__)), "wordle")
    try:
        allowed = [wl_norm(w) for w in open(os.path.join(base, "allowed.txt"), encoding="utf-8")]
        answers = [wl_norm(w) for w in open(os.path.join(base, "answers.txt"), encoding="utf-8")]
    except OSError as e:
        logging.error(f"wordle_seed: {e}")
        return
    now = int(time.time())
    conn = sqlite3.connect("data/database.db")
    try:
        conn.executemany("INSERT OR IGNORE INTO wordle_words (word, answer, added_at) VALUES (?, 0, ?)", [(w, now) for w in allowed if WL_RE.match(w)])
        conn.executemany("INSERT INTO wordle_words (word, answer, added_at) VALUES (?, 1, ?) ON CONFLICT(word) DO UPDATE SET answer = 1", [(w, now) for w in answers if WL_RE.match(w)])
        conn.commit()
    finally:
        conn.close()
    _set_setting("wordle_seeded", 1)

def wordle_marks(secret: str, guess: str) -> str:
    """g — буква на месте, y — есть в слове в другом месте, b — нет (повторы считаются честно, как в оригинале)"""
    res, rest = ["b"] * 5, {}
    for i in range(5):
        if guess[i] == secret[i]:
            res[i] = "g"
        else:
            rest[secret[i]] = rest.get(secret[i], 0) + 1
    for i in range(5):
        if res[i] != "g" and rest.get(guess[i], 0) > 0:
            res[i] = "y"
            rest[guess[i]] -= 1
    return "".join(res)

def wordle_prize_for(n: int):
    """(вид, размер) за угадывание с n-й попытки: ('disc', %) / ('stars', N) / None"""
    if n <= WORDLE_TOP_MAX and WORDLE_PCT_TOP > 0:
        return ("disc", WORDLE_PCT_TOP)
    if n <= WORDLE_MID_MAX and WORDLE_PCT_MID > 0:
        return ("disc", WORDLE_PCT_MID)
    if n <= WORDLE_ATTEMPTS and WORDLE_STARS > 0:
        return ("stars", int(WORDLE_STARS))
    return None

def wordle_prize_text(kind: str, val) -> str:
    hrs = int(WORDLE_DISC_HOURS)
    return f"скидка {val:g}% на {'сутки' if hrs == 24 else str(hrs) + ' ч'}" if kind == "disc" else f"+{val} ⭐ к следующей покупке"

def wordle_prizes_table() -> list:
    out, lo = [], 1
    for hi, kind, val in ((WORDLE_TOP_MAX, "disc", WORDLE_PCT_TOP), (WORDLE_MID_MAX, "disc", WORDLE_PCT_MID), (WORDLE_ATTEMPTS, "stars", WORDLE_STARS)):
        hi = min(int(hi), int(WORDLE_ATTEMPTS))
        if hi >= lo and val > 0:
            out.append({"from": lo, "to": hi, "text": wordle_prize_text(kind, int(val) if kind == "stars" else val)})
        lo = max(lo, hi + 1)
    return out

_wl_cond = _catch_cond   # в партнерском боте — свои игры (pb_id), как у ловца

def _wl_game(row) -> dict | None:
    if not row:
        return None
    gid, word, started, finished, guesses, solved, prize, test = row
    rows = json.loads(guesses or "[]")
    done = bool(finished)
    return {"id": gid, "rows": [{"w": w, "m": wordle_marks(word, w)} for w in rows], "done": done, "solved": bool(solved),
            "prize": prize, "word": word if done else None, "test": bool(test), "n": len(rows), "started": started}

def wordle_state(uid: int) -> dict:
    now = int(time.time())
    cond, ca = _wl_cond()
    used = db_query(f"SELECT started_at FROM wordle_games WHERE user_id = ? AND started_at > ? AND COALESCE(test, 0) = 0 AND {cond} ORDER BY started_at",
                    (uid, now - 86400, *ca), fetchall=True) or []
    bought = db_query(f"SELECT COUNT(*) FROM transactions WHERE user_id = ? AND stars > 0 AND created_at > ? AND {cond}", (uid, now - 86400, *ca), fetchone=True)[0] or 0
    bonus = min(int(WORDLE_BUY_BONUS_MAX), int(bought))
    total = int(WORDLE_GAMES) + bonus
    left = max(0, total - len(used))
    nxt = (used[len(used) - total][0] + 86400) if left == 0 and len(used) >= total and total > 0 else None
    row = db_query(f"SELECT id, word, started_at, finished_at, guesses, solved, prize, test FROM wordle_games WHERE user_id = ? AND {cond} "
                   "AND (finished_at IS NULL OR started_at > ?) ORDER BY (finished_at IS NULL) DESC, id DESC LIMIT 1", (uid, *ca, now - 86400), fetchone=True)
    game = _wl_game(row)
    return {"on": bool(WORDLE_ON), "left": left, "total": total, "bonus": bonus, "next_at": nxt, "attempts": int(WORDLE_ATTEMPTS),
            "games": int(WORDLE_GAMES), "bonus_max": int(WORDLE_BUY_BONUS_MAX),
            "prizes": wordle_prizes_table(), "game": game, "active": bool(game and not game["done"])}

def wordle_banner(uid: int) -> dict:
    """для главной: показывать баннер «5 букв» (важнее ловца), пока можно начать игру или есть недоигранная"""
    st = wordle_state(uid)
    return {"show": st["on"] and (st["left"] > 0 or st["active"]), "left": st["left"], "active": st["active"], "attempts": st["attempts"]}

def _wl_pick(uid: int) -> str | None:
    """случайное загадываемое слово, которого у человека ещё не было"""
    row = db_query("SELECT word FROM wordle_words WHERE answer = 1 AND word NOT IN (SELECT word FROM wordle_games WHERE user_id = ?) ORDER BY RANDOM() LIMIT 1", (uid,), fetchone=True)
    if not row:
        row = db_query("SELECT word FROM wordle_words WHERE answer = 1 ORDER BY RANDOM() LIMIT 1", fetchone=True)
    return row[0] if row else None

def wordle_start(uid: int, test: bool = False, word: str | None = None) -> tuple:
    cond, ca = _wl_cond()
    if not test:
        if not WORDLE_ON:
            return None, "игра сейчас выключена"
        cur = db_query(f"SELECT id FROM wordle_games WHERE user_id = ? AND finished_at IS NULL AND COALESCE(test, 0) = 0 AND {cond} ORDER BY id DESC LIMIT 1", (uid, *ca), fetchone=True)
        if cur:
            return wordle_state(uid), None   # недоигранная — продолжаем её
        st = wordle_state(uid)
        if st["left"] <= 0:
            return None, "игры кончились — новая будет " + (f"через {left_text(st['next_at'])}" if st["next_at"] else "позже") + ". каждая покупка звёзд даёт +1 игру"
    w = wl_norm(word) if word else _wl_pick(uid)
    if not w or not WL_RE.match(w):
        return None, "в словаре нет загадываемых слов — добавьте их в настройках"
    if test:   # прошлые недоигранные тесты закрываем
        db_query("UPDATE wordle_games SET finished_at = ? WHERE user_id = ? AND test = 1 AND finished_at IS NULL", (int(time.time()), uid), commit=True)
    db_insert("INSERT INTO wordle_games (user_id, pb_id, word, started_at, guesses, test) VALUES (?, ?, ?, ?, '[]', ?)", (uid, CUR_PB.get(), w, int(time.time()), int(test)))
    return wordle_state(uid), None

def _wl_log(uid: int, word: str, rows: list, solved: bool, prize: str | None, st: dict):
    """итог игры — в лог событий (TOPIC_EVENTS): игрок, слово, его попытки по клеткам, приз"""
    try:
        sq = {"g": "🟩", "y": "🟨", "b": "⬛"}
        pb = CUR_PB.get()
        pbn = ""
        if pb:
            r = db_query("SELECT username FROM partner_bots WHERE id = ?", (pb,), fetchone=True)
            pbn = f"\nчерез партнёрского бота @{html.escape(str((r or [pb])[0]))}"
        head = (f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>5 букв: угадал с {len(rows)}-й попытки</b>" if solved else
                f"<tg-emoji emoji-id='5323766320221694221'>❤️</tg-emoji> <b>5 букв: не угадал</b>")
        lines = [head, "", f"игрок: {user_tag(uid)}", f"слово: <b>{html.escape(word)}</b>", ""]
        lines += [f"{''.join(sq[c] for c in wordle_marks(word, w))} {html.escape(w)}" for w in rows]
        lines += ["", f"приз: {html.escape(prize)}" if prize else "приз: нет", f"игр осталось: {st.get('left', 0)} из {st.get('total', 0)}"]
        asyncio.create_task(log_to_group("\n".join(lines) + pbn, TOPIC_EVENTS))
    except Exception as e:
        logging.error(f"wordle log: {e}")

def wordle_guess(uid: int, gid, word) -> tuple:
    """попытка: (состояние, None) или (None, текст ошибки). слово не из словаря и повтор попыткой не считаются"""
    try:
        gid = int(gid)
    except (TypeError, ValueError):
        return None, "игра не найдена"
    r = db_query("SELECT user_id, word, finished_at, guesses, COALESCE(test, 0) FROM wordle_games WHERE id = ?", (gid,), fetchone=True)
    if not r or r[0] != uid:
        return None, "игра не найдена"
    if r[2]:
        return None, "эта игра уже закончилась"
    secret, rows, test = r[1], json.loads(r[3] or "[]"), bool(r[4])
    w = wl_norm(word)
    if not WL_RE.match(w):
        return None, "нужно слово из 5 букв"
    if w in rows:
        return None, "это слово уже было"
    if w != secret and not db_query("SELECT 1 FROM wordle_words WHERE word = ?", (w,), fetchone=True):
        return None, "такого слова нет в словаре"
    rows.append(w)
    solved = w == secret
    done = solved or len(rows) >= int(WORDLE_ATTEMPTS)
    prize = None
    if done and solved:
        pz = wordle_prize_for(len(rows))
        if pz:
            kind, val = pz
            nice = wordle_prize_text(kind, val)
            if test:
                prize = f"тест — приз не начисляется (было бы: {nice})"
            elif kind == "disc":
                final, new = grant_discount(uid, val, "5 букв", ttl=int(WORDLE_DISC_HOURS * 3600))
                prize = nice if new else f"скидка {val:g}% — но у вас уже действует {final:g}%, оставили большую"
            else:
                have = int((db_query("SELECT COALESCE(bonus_stars, 0) FROM users WHERE user_id = ?", (uid,), fetchone=True) or [0])[0] or 0)
                if WORDLE_BONUS_CAP and have >= WORDLE_BONUS_CAP:
                    prize = f"+{val} ⭐ не начислены: у вас уже {have} бонусных ⭐ — заберите их с ближайшей покупкой"
                else:
                    give_bonus_stars(uid, val)
                    prize = nice
    db_query("UPDATE wordle_games SET guesses = ?, finished_at = ?, solved = ?, prize = ? WHERE id = ?",
             (json.dumps(rows, ensure_ascii=False), int(time.time()) if done else None, int(solved), prize, gid), commit=True)
    st = wordle_state(uid)
    if done and not test:
        _wl_log(uid, secret, rows, solved, prize, st)
    st["last"] = {"word": w, "m": wordle_marks(secret, w), "solved": solved, "done": done}
    return st, None

# --- слова и статистика для админки
def wordle_admin(q: str = "", f: str = "answer", page: int = 1, per: int = 60) -> dict:
    q = wl_norm(q)[:5]
    where, args = ["1 = 1"], []
    if f == "answer":
        where.append("answer = 1")
    elif f == "extra":
        where.append("answer = 0")
    if q:
        where.append("word LIKE ?"); args.append(q + "%")
    w = " AND ".join(where)
    found = db_query(f"SELECT COUNT(*) FROM wordle_words WHERE {w}", tuple(args), fetchone=True)[0]
    pages = max(1, (found + per - 1) // per)
    page = min(max(1, int(page or 1)), pages)
    rows = db_query(f"SELECT word, answer, added_at FROM wordle_words WHERE {w} ORDER BY word LIMIT ? OFFSET ?", (*args, per, (page - 1) * per), fetchall=True) or []
    t7 = int(time.time()) - 7 * 86400
    g = db_query("SELECT COUNT(*), COALESCE(SUM(solved), 0), COUNT(DISTINCT user_id) FROM wordle_games WHERE started_at > ? AND COALESCE(test, 0) = 0 AND finished_at IS NOT NULL", (t7,), fetchone=True)
    dist = {}
    for gs, in db_query("SELECT guesses FROM wordle_games WHERE started_at > ? AND COALESCE(test, 0) = 0 AND solved = 1", (t7,), fetchall=True) or []:
        n = len(json.loads(gs or "[]")); dist[n] = dist.get(n, 0) + 1
    return {"rows": [{"w": a, "answer": bool(b), "at": c} for a, b, c in rows], "found": found, "page": page, "pages": pages,
            "answers": db_query("SELECT COUNT(*) FROM wordle_words WHERE answer = 1", fetchone=True)[0],
            "total": db_query("SELECT COUNT(*) FROM wordle_words", fetchone=True)[0],
            "games7": g[0], "solved7": g[1], "players7": g[2], "dist": [{"n": n, "c": dist.get(n, 0)} for n in range(1, int(WORDLE_ATTEMPTS) + 1)]}

def wordle_admin_action(action: str, words, answer: bool = True, by: int | None = None) -> dict:
    """add — добавить слова (через пробел/запятую/строки; есть — переключить «загадывать»), del — удалить, answer — загадывать/не загадывать"""
    items = [wl_norm(x) for x in re.split(r"[\s,;]+", str(words or "")) if x.strip()]
    good = [w for w in dict.fromkeys(items) if WL_RE.match(w)]
    bad = [w for w in dict.fromkeys(items) if not WL_RE.match(w)]
    now, n = int(time.time()), 0
    for w in good:
        if action == "add":
            db_query("INSERT INTO wordle_words (word, answer, added_at, added_by) VALUES (?, ?, ?, ?) ON CONFLICT(word) DO UPDATE SET answer = excluded.answer",
                     (w, int(bool(answer)), now, by), commit=True); n += 1
        elif action == "del":
            n += db_query("DELETE FROM wordle_words WHERE word = ?", (w,), commit=True) or 0
        elif action == "answer":
            db_query("UPDATE wordle_words SET answer = ? WHERE word = ?", (int(bool(answer)), w), commit=True); n += 1
    return {"done": n, "bad": bad[:20]}

def puzzle_active(uid: int | None = None):
    """действующая головоломка. тестовая (test_uid) видна только владельцу, который ее запустил, и важнее общей для него"""
    now = int(time.time())
    return db_query("SELECT id, ends_at, pct, COALESCE(kind, 'slide'), COALESCE(img, 'puzzle.jpg'), test_uid FROM puzzle_events WHERE starts_at <= ? AND ends_at > ? "
                    "AND (test_uid IS NULL OR test_uid = ?) ORDER BY (test_uid IS NOT NULL) DESC, id DESC LIMIT 1", (now, now, uid or -1), fetchone=True)

def _pz_run(raw: str, kind: str) -> dict:
    """раскладка игрока: {k, n, b}; старый формат (список) — пятнашки 3×3"""
    v = json.loads(raw)
    return v if isinstance(v, dict) else {"k": "slide", "n": 3, "b": v}

def puzzle_state(uid: int) -> dict:
    ev = puzzle_active(uid)
    if not ev:
        return {"active": False}
    eid, ends, pct, kind, img, test_uid = ev
    run = db_query("SELECT start, solved_at FROM puzzle_runs WHERE event_id = ? AND user_id = ?", (eid, uid), fetchone=True)
    if not run:
        k = random.choice(PZ_KINDS) if kind == "mix" else kind   # «микс» — каждому свой случайный вид
        im = ("puzzle2.jpg" if k == "rotate" else random.choice(PZ_IMAGES)) if kind == "mix" else img
        st = {"k": k, "n": PZ_SIZE.get(k, 3), "b": pz_shuffle(k, im), "img": im}
        db_query("INSERT OR IGNORE INTO puzzle_runs (event_id, user_id, start, started_at) VALUES (?, ?, ?, ?)", (eid, uid, json.dumps(st), int(time.time())), commit=True)
        run = (json.dumps(st), None)
    st = _pz_run(run[0], kind)
    img = st.get("img") or img
    pct = pz_pct(st["k"]) if kind == "mix" else pct
    fixed = [i for i in range(st["n"] ** 2) if i not in PZ_ROT_TILES.get(img, range(st["n"] ** 2))] if st["k"] == "rotate" else []
    used = bool((db_query("SELECT hint FROM puzzle_runs WHERE event_id = ? AND user_id = ?", (eid, uid), fetchone=True) or [None])[0] is not None)
    return {"active": True, "ends": ends, "pct": pct, "kind": st["k"], "n": st["n"], "img": img, "board": st["b"], "fixed": fixed, "solved": bool(run[1]),
            "hint_ok": st["k"] in ("lights", "rotate"), "hint_used": used}

def puzzle_hint(uid: int, moves) -> tuple[int | None, str]:
    """подсказка — одна на головоломку: какую клетку нажать следующей. сервер переигрывает ходы игрока и сам считает решение"""
    ev = puzzle_active(uid)
    if not ev:
        return None, "головоломка уже закончилась"
    eid, ends, pct, kind, img, test_uid = ev
    run = db_query("SELECT start, solved_at, hint FROM puzzle_runs WHERE event_id = ? AND user_id = ?", (eid, uid), fetchone=True)
    if not run or run[1]:
        return None, "головоломка уже решена"
    if run[2] is not None:
        return None, "подсказка уже использована — она одна"
    st = _pz_run(run[0], kind)
    img = st.get("img") or img
    if st["k"] not in ("lights", "rotate"):
        return None, "в пятнашках подсказки нет"
    allowed = PZ_ROT_TILES.get(img) if st["k"] == "rotate" else None
    b = list(st["b"])
    if not isinstance(moves, list) or len(moves) > 3000:
        return None, "обновите экран"
    for m in moves:
        if not isinstance(m, int) or isinstance(m, bool) or not 0 <= m < len(b) or not pz_apply(st["k"], st["n"], b, m, allowed):
            return None, "обновите экран"
    if st["k"] == "lights":
        sol = pz_solve_lights(b, st["n"]) or []
        cell = sol[0] if sol else None
    else:
        cell = next((i for i, v in enumerate(b) if v), None)
    if cell is None:
        return None, "уже почти решено — посмотрите внимательнее"
    db_query("UPDATE puzzle_runs SET hint = ? WHERE event_id = ? AND user_id = ?", (cell, eid, uid), commit=True)
    return cell, ""

async def puzzle_solve(uid: int, moves) -> tuple[bool, str]:
    ev = puzzle_active(uid)
    if not ev:
        return False, "головоломка уже закончилась — ждите следующую"
    eid, ends, pct, kind, img, test_uid = ev
    run = db_query("SELECT start, solved_at FROM puzzle_runs WHERE event_id = ? AND user_id = ?", (eid, uid), fetchone=True)
    if not run:
        return False, "откройте головоломку заново"
    if run[1]:
        return False, "вы уже решили эту головоломку — награда получена"
    st = _pz_run(run[0], kind)
    img = st.get("img") or img
    pct = pz_pct(st["k"]) if kind == "mix" else pct
    if not pz_check(st["b"], moves, st["k"], st["n"], PZ_ROT_TILES.get(img) if st["k"] == "rotate" else None):
        return False, "пока не решено — попробуйте ещё"
    db_query("UPDATE puzzle_runs SET solved_at = ?, moves = ? WHERE event_id = ? AND user_id = ? AND solved_at IS NULL", (int(time.time()), len(moves), eid, uid), commit=True)
    if test_uid:   # тест владельца: скидку не начисляем
        return True, f"тест пройден за {len(moves)} ходов — в настоящей головоломке здесь была бы скидка {pct:g}% на сутки"
    final, new = grant_discount(uid, pct, "головоломка", ttl=86400)
    db_query("UPDATE puzzle_runs SET prize = ? WHERE event_id = ? AND user_id = ?", (int(new), eid, uid), commit=True)
    names = {"slide": "пятнашки 4×4", "rotate": "поворот плиток 4×4", "lights": "погасите звёзды 5×5", "mix": "?"}
    meta = db_query("SELECT started_at, hint FROM puzzle_runs WHERE event_id = ? AND user_id = ?", (eid, uid), fetchone=True) or (None, None)
    took = f"{(int(time.time()) - meta[0]) // 60} мин {(int(time.time()) - meta[0]) % 60} с" if meta[0] else "?"
    await log_to_group(f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> <b>головоломка решена</b>\n\n"
                       f"игрок: {user_tag(uid)}\nигра: {names.get(st['k'], st['k'])}\n"
                       f"ходов: {len(moves)} · время: {took}" + (" · с подсказкой" if meta[1] is not None else "") + "\n"
                       + (f"скидка: <b>{pct:g}%</b> на сутки" if new else f"скидка: не выдана — уже была {final:g}%"), TOPIC_EVENTS)
    return True, (f"скидка {pct:g}% на сутки — применится к следующей покупке автоматически" if new else f"у вас уже есть скидка {final:g}% — она больше, оставляем её")

async def start_puzzle(by: int | None = None) -> int | None:
    if puzzle_active() or fragment_paused():   # без uid — только общие события (тестовые не мешают)
        return None
    now = int(time.time())
    ends = now + PUZZLE_MIN * 60
    kind, img = "mix", None   # каждому игроку свой случайный вид (владелец, 22.10)
    pct = max(pz_pct(k) for k in PZ_KINDS)   # «до N%» — в уведомлении
    eid = db_insert("INSERT INTO puzzle_events (starts_at, ends_at, pct, created_by, kind, img) VALUES (?, ?, ?, ?, ?, ?)", (now, ends, pct, by or 0, kind, img))
    await log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>срочная головоломка</b> (каждому своя): скидка до {pct:g}% тем, кто решит до {_fmt_dt(ends)} мск"
                       + (f" (запустил {by})" if by else " (случайный запуск)"), TOPIC_EVENTS)
    asyncio.create_task(puzzle_notify(eid, ends, kind, pct))
    return eid

PZ_DROP_NAMES = {"slide": "пятнашки", "rotate": "поворот плиток", "lights": "погасите звёзды"}

def puzzle_drop_message(kind: str, ends: int, pct: float) -> tuple[str, InlineKeyboardMarkup]:
    """уведомление о дропе головоломки (и превью для владельца — тот же текст)"""
    if kind == "mix":
        text = (f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>срочная головоломка!</b>\n\n"
                f"у вас <b>{left_text(ends)}</b> — решите её и получите скидку <b>до {pct:g}%</b> на сутки. "
                "у каждого своя: пятнашки, поворот плиток или «погасите звёзды». времени мало!")
    else:
        text = (f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> <b>срочная головоломка: {PZ_DROP_NAMES.get(kind, 'головоломка')}!</b>\n\n"
                f"у вас <b>{left_text(ends)}</b> — решите её и получите скидку <b>{pct:g}%</b> на сутки. времени мало!")
    kb = InlineKeyboardMarkup(inline_keyboard=[[app_btn("решить головоломку", "puzzle", "start_menu", "5323479888852727676")], ev_mute_row()])
    return text, kb

async def puzzle_notify(eid: int, ends: int, kind: str = "slide", pct: float | None = None):
    text, kb = puzzle_drop_message(kind, ends, pct if pct is not None else pz_pct(kind))
    await event_broadcast("puzzle_events", eid, ends, text, kb, "головоломка")

def puzzle_plan_today() -> dict:
    day = datetime.datetime.now(MSK).date().isoformat()
    try:
        plan = json.loads(_setting("puzzle_plan") or "null")
    except Exception:
        plan = None
    if not plan or plan.get("day") != day:
        at = None
        if event_day_ok("puzzle") and random.random() < PUZZLE_CHANCE:
            a, b = PUZZLE_WINDOW
            start = datetime.datetime.combine(datetime.datetime.now(MSK).date(), datetime.time(0, 0), MSK)
            now_m = datetime.datetime.now(MSK).hour * 60 + datetime.datetime.now(MSK).minute + 5   # план считается днем — только оставшаяся часть окна
            lo, hi = max(a * 60, now_m), b * 60 - PUZZLE_MIN
            for _ in range(20):   # не ближе часа к золотому часу
                if lo > hi:
                    at = None; break
                at = int((start + datetime.timedelta(minutes=random.randint(lo, hi))).timestamp())
                g = (golden_plan_today() or {}).get("at")
                if not g or abs(at - g) >= 3600:
                    break
        plan = {"day": day, "at": at, "done": False}
        _set_setting("puzzle_plan", json.dumps(plan))
    return plan

async def golden_team_scheduler():
    """раз в минуту: золотой час по плану дня и награды за цель сообщества"""
    await asyncio.sleep(40)
    while True:
        # каждое событие — отдельно: раньше одна ошибка (например, в закрытии турнира) молча отменяла и головоломку дня
        async def _plan(kind: str, on_key: str, plan_fn, key: str, starter):
            if _setting(on_key, "1") != "0":
                pl = plan_fn()
                now = int(time.time())
                if pl["at"] and not pl["done"] and now >= pl["at"]:
                    pl["done"] = True
                    _set_setting(key, json.dumps(pl))
                    if now - pl["at"] > 600:   # после долгого простоя прошедшее не запускаем
                        await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> {kind} по плану на {_fmt_dt(pl['at'])} мск пропущен(а): бот был недоступен", TOPIC_EVENTS)
                    elif not await starter():
                        await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> {kind} по плану не запущен(а): " +
                                           ("продажи на паузе (fragment)" if fragment_paused() else "уже идёт такое же событие"), TOPIC_EVENTS)
        for kind, on_key, plan_fn, key, starter in (("золотой час", "golden_on", golden_plan_today, "golden_plan", start_golden_hour),
                                                    ("турнир крестики-нолики", "ttt_on", ttt_plan_today, "ttt_plan", start_ttt),
                                                    ("головоломка", "puzzle_on", puzzle_plan_today, "puzzle_plan", start_puzzle)):
            try:
                await _plan(kind, on_key, plan_fn, key, starter)
            except Exception as e:
                logging.error(f"golden_team_scheduler {kind}: {e}")
        for fn in (ttt_close_ended, team_reward_pass):
            try:
                await fn()
            except Exception as e:
                logging.error(f"golden_team_scheduler {fn.__name__}: {e}")
        await asyncio.sleep(60)

PLUS_HINT_AHEAD = 2 * 3600

def high_price_note(uid: int | None = None) -> dict | None:
    """баннер «цена сейчас завышена» на главной мини-аппа и в кассе сайта: включен режим низкого баланса кошелька
    (защитная наценка вместо обычной). pct — на сколько дороже обычного (обычная — сохраненная наценка)"""
    if not get_low_balance_mode() or (uid and at_cost(uid)):
        return None
    now, usual = get_base_markup(), get_saved_markup_percent()
    pct = round(((1 + now / 100) / (1 + usual / 100) - 1) * 100)
    if pct < 1:
        return None
    return {"pct": pct, "title": "цена сейчас завышена", "short": "лучше купить чуть позже",
            "text": "если не срочно, лучше купить чуть позже — когда цена вернется к обычной",
            "sub": bool(uid) and price_back_on(uid)}

# --- «сообщить, когда цена вернётся» (02.11.2026, владелец): кнопка на баннере «цена сейчас завышена» (мини-апп, сайт).
# одно сообщение, когда режим низкого баланса выключится; после отправки подписка удаляется. в партнерском боте — от его бота

def price_back_on(uid: int, pb: int | None = None) -> bool:
    pb = CUR_PB.get() if pb is None else pb
    return bool(db_query("SELECT 1 FROM price_back WHERE user_id = ? AND pb_id = ?", (uid, int(pb or 0)), fetchone=True))

def price_back_set(uid: int, on: bool, pb: int | None = None) -> bool:
    pb = int((CUR_PB.get() if pb is None else pb) or 0)
    if on:
        db_query("INSERT OR IGNORE INTO price_back (user_id, pb_id, created_at) VALUES (?, ?, ?)", (uid, pb, int(time.time())), commit=True)
    else:
        db_query("DELETE FROM price_back WHERE user_id = ? AND pb_id = ?", (uid, pb), commit=True)
    return on

_price_back_busy = False

async def notify_price_back():
    """режим 30% выключился — пишем всем подписавшимся «цена снова в норме». подписка удаляется до отправки (разово, без повторов)"""
    global _price_back_busy
    if _price_back_busy:
        return
    _price_back_busy = True
    try:
        await asyncio.sleep(3)   # сначала пересчитается цена (refresh_star_price)
        if get_low_balance_mode():
            return
        rows = db_query("SELECT user_id, pb_id FROM price_back ORDER BY created_at", fetchall=True) or []
        sent = blocked = failed = 0
        for uid, pb in rows:
            db_query("DELETE FROM price_back WHERE user_id = ? AND pb_id = ?", (uid, pb), commit=True)
            if block_reason(uid):
                continue
            tok = CUR_PB.set(pb or None)
            try:
                if pb and pb not in _pb_bots:
                    failed += 1
                    continue
                try:
                    price = await get_unit_price(uid)
                except Exception:
                    price = 0
                text = ("<tg-emoji emoji-id='5323795899661463954'>📉</tg-emoji> <b>цена на звезды снова в норме</b>\n\n"
                        + (f"<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> сейчас 1 ⭐ — <b>{price:.2f} руб.</b>\n" if price else "")
                        + "вы просили сообщить — можно покупать.")
                btn = (InlineKeyboardButton(text="купить звезды", web_app=WebAppInfo(url=f"{WEBAPP_URL}/"), style="success", icon_custom_emoji_id="5323490746530050167")
                       if WEBAPP_URL else InlineKeyboardButton(text="купить звезды", callback_data="buy_menu", style="success", icon_custom_emoji_id="5323490746530050167"))
                await bot.send_message(uid, text, reply_markup=InlineKeyboardMarkup(inline_keyboard=[[btn]]))
                sent += 1
            except TelegramForbiddenError:
                blocked += 1
            except Exception as e:
                failed += 1
                logging.warning(f"price_back {uid}: {e}")
            finally:
                CUR_PB.reset(tok)
            await asyncio.sleep(0.05)
        if rows:
            await log_to_group(f"<tg-emoji emoji-id='5323795899661463954'>📉</tg-emoji> цена вернулась в норму — «сообщить, когда цена вернётся»: "
                               f"отправлено {sent} из {len(rows)}" + (f" · заблокировали бота {blocked}" if blocked else "") + (f" · ошибки {failed}" if failed else ""), TOPIC_MAIN)
    except Exception as e:
        logging.error(f"notify_price_back: {e}")
    finally:
        _price_back_busy = False

def plus_best_time(uid: int) -> dict | None:
    """подсказка для grace plus: когда звезда дешевле. у plus действуют только понижения наценки по часам (вечерней надбавки нет)"""
    if not is_plus(uid):
        return None
    adj = {h: min(0, int(HOUR_MARKUP_ADJ.get(h, 0))) for h in range(24)}
    low = min(adj.values())
    h = datetime.datetime.now(MSK).hour
    if adj[h] < 0:
        end = next((((h + k) % 24) for k in range(1, 25) if adj[(h + k) % 24] != adj[h]), h)
        now = datetime.datetime.now(MSK)
        t_end = now.replace(minute=0, second=0, microsecond=0) + datetime.timedelta(hours=(end - h) % 24 or 24)
        return {"good": True, "text": f"сейчас звезда дешевле обычного примерно на {-adj[h]}% — ещё {left_text(t_end.timestamp())}"}
    if low >= 0:
        return None
    start = next(((h + k) % 24 for k in range(1, 25) if adj[(h + k) % 24] == low), None)
    end = next((((start + k) % 24) for k in range(1, 25) if adj[(start + k) % 24] != low), start)
    now = datetime.datetime.now(MSK)
    t_start = now.replace(minute=0, second=0, microsecond=0) + datetime.timedelta(hours=(start - h) % 24 or 24)
    if t_start.timestamp() - time.time() > PLUS_HINT_AHEAD:   # «через 17 часов» бесполезно (владелец, 23.10.2026) — предупреждаем только незадолго
        return None
    return {"good": False, "text": f"через {left_text(t_start.timestamp())} звезда станет дешевле примерно на {-low}% — ночная скидка"}

async def flash_sale_scheduler():
    """закрывает истекшие акции и сбрасывает кэш цен"""
    while True:
        await asyncio.sleep(30)
        try:
            for (sid,) in db_query("SELECT id FROM flash_sales WHERE active = 1 AND ends_at <= ?", (int(time.time()),), fetchall=True):
                await close_flash_sale(sid)
        except Exception as e:
            logging.error(f"flash_sale_scheduler error: {e}")

# --- админ панель ---

def panel_kb(uid: int) -> InlineKeyboardMarkup:
    """кнопки админ-панели по правам роли: у каждой кнопки свое право, лишние не показываем"""
    n_pb = len(find_problem_orders()) if can(uid, "orders_view") else 0
    B = InlineKeyboardButton
    rows = [
        [("orders_view", B(text="заказы", callback_data="admin_orders_0", icon_custom_emoji_id="5323539670502518495")),
         ("marketing", B(text="история рулетки", callback_data="admin_roulette_history_0", icon_custom_emoji_id="5323561935612980423"))],
        [("danger", B(text="пополнить баланс бота (⭐)", callback_data="admin_fund_bot", icon_custom_emoji_id="5323467815699655644"))],
        [("marketing", B(text="рассылка", callback_data="admin_broadcast", icon_custom_emoji_id="5323617336396130060")),
         ("marketing", B(text="промокоды", callback_data="admin_promos", icon_custom_emoji_id="5323439980016610880"))],
        [("stats", B(text="воронка продаж", callback_data="admin_funnel_7", icon_custom_emoji_id="5323616932669203686")),
         ("stats", B(text="скорость выдачи", callback_data="admin_delivery_24", icon_custom_emoji_id="5323524165670578490"))],
        [("orders_view", problems_btn(f"проблемные заказы ({n_pb})")),
         ("settings", B(text="настройки", callback_data="admin_cfg", icon_custom_emoji_id="5323479888852727676"))],
        [("marketing", B(text="акции", callback_data="admin_flash", icon_custom_emoji_id="5323617336396130060"))],
        [("stats", B(text="конкуренты", callback_data="admin_competitors", icon_custom_emoji_id="5323466703303126713")),
         ("risk", B(text="подозрительные", callback_data="admin_suspicious", icon_custom_emoji_id="5323495732987078635"))],
        [("clients_view", B(text="пользователи", callback_data="admin_users_n_0", icon_custom_emoji_id="5323439980016610880")),
         ("danger", B(text="сброс рулетки", callback_data="admin_reset_roulette", icon_custom_emoji_id="5323561935612980423"))],
        [("audit", B(text="журнал действий", callback_data="admin_audit_0", icon_custom_emoji_id="5323362898238551250")),
         ("roles", B(text="команда", callback_data="admin_team", icon_custom_emoji_id="5323623654293023163"))],
    ]
    out = []
    for row in rows:
        keep = [b for perm, b in row if can(uid, perm)]
        if keep: out.append(keep)
    out.append([B(text="выход", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")])
    return InlineKeyboardMarkup(inline_keyboard=out)

@dp.callback_query(F.data == "admin_panel")
async def process_admin_panel(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    if not can(callback.from_user.id, "stats"):   # у роли нет права на сводку: короткая панель без цифр по деньгам
        r = role_of(callback.from_user.id)
        return await render_screen(callback, f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>панель сотрудника</b>\n\nваша роль: <b>{ROLES[r][0]}</b>\n<i>{ROLES[r][1]}</i>", panel_kb(callback.from_user.id))
        
    users = db_query("SELECT COUNT(*), SUM(balance), SUM(stars_bought), SUM(orders_count), SUM(total_spent) FROM users", fetchone=True)
    total_users = users[0] or 0
    total_balance = users[1] or 0
    sold = db_query(f"SELECT COALESCE(SUM(stars), 0), COUNT(*), COALESCE(SUM(amount_rub), 0) FROM transactions WHERE {TX_REAL}", fetchone=True)
    total_stars, total_orders, total_spent = sold[0] or 0, sold[1] or 0, sold[2] or 0
    
    total_sub_checks = db_query("SELECT COUNT(*) FROM sub_checks", fetchone=True)[0] or 0
    passed_sub_checks = db_query("SELECT COUNT(*) FROM sub_checks WHERE status = 'passed'", fetchone=True)[0] or 0
    sub_conv_rate = (passed_sub_checks / total_sub_checks * 100) if total_sub_checks > 0 else 0.0
    
    current_price = await get_unit_price()  # та же цена, что видит клиент в таблице
    current_markup = get_markup_percent()
    current_star_cost_ton = get_star_cost_ton_db()
    
    wallet_balance = await get_ton_balance(WALLET_ADDRESS) if WALLET_ADDRESS else 0.0
    ton_rub_rate, usd_rub_rate = await get_rates()
    
    star_cost_rub = (ton_cost_rate() or ton_rub_rate) * current_star_cost_ton if ton_rub_rate > 0 else 0.0   # по курсу закупки TON
    base_ton = float(_setting('star_base_ton', current_star_cost_ton))
    comm_pct = float(_setting('star_commission_pct', 0))
    
    approx_stars = 0
    if current_star_cost_ton > 0 and ton_rub_rate > 0:
        safe_balance = max(0, wallet_equiv_ton(wallet_balance) - 0.05)   # TON + USDT
        approx_stars = int(safe_balance / current_star_cost_ton)
    
    day_start = int(datetime.datetime.now(MSK).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    _, _, profit_all = net_profit()
    _, _, profit_today = net_profit(day_start)
    fx_all, fx_today = fx_gain(), fx_gain(day_start)
    try:
        paper = (await wallet_paper())["paper"]
    except Exception:
        paper = 0.0
    
    text = (
        "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>админ-панель</b>\n\n"
        f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> всего пользователей: <b>{total_users}</b>\n"
        f"<tg-emoji emoji-id='5323751189051910600'>💍</tg-emoji> денег на балансах юзеров: <b>{total_balance:.2f} руб.</b>\n"
        f"<tg-emoji emoji-id='5323439980016610880'>🏆</tg-emoji> продано звезд: <b>{total_stars}</b>\n"
        f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> всего заказов: <b>{total_orders}</b>\n"
        f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> общий оборот: <b>{total_spent:.2f} руб.</b>\n"
        f"<tg-emoji emoji-id='5323616932669203686'>📈</tg-emoji> чистая прибыль: <b>{profit_all:.2f} руб.</b> (сегодня: {profit_today:.2f} руб.)\n"
        f"<tg-emoji emoji-id='5323266149805240687'>⚽️</tg-emoji> в т.ч. курс TON: <b>{fx_rub(fx_all)}</b> с 06.11 (сегодня {fx_rub(fx_today)}) · запас на кошельке по курсу сейчас: {fx_rub(paper)}\n"
        f"<tg-emoji emoji-id='5323575945796298626'>❤️</tg-emoji> конверсия подписки: <b>{sub_conv_rate:.1f}% ({passed_sub_checks} из {total_sub_checks})</b>\n\n"
        f"<tg-emoji emoji-id='5323266149805240687'>⚽️</tg-emoji> текущий курс продажи: <b>{current_price:.4f} руб. / 1 ⭐</b>\n"
        f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> текущая наценка: <b>{current_markup:g}%</b> (базовая {get_base_markup():g}%{(', выходные +' + format(base_markup_now() - get_base_markup(), 'g') + ' п.п.') if base_markup_now() != get_base_markup() else ''}, по времени суток {markup_adjust_now():+d} п.п.{(', всплеск спроса +' + str(surge_adjust_now()) + ' п.п.') if surge_adjust_now() else ''}{(', по конкурентам ' + format(comp_adjust_now(max(1.0, base_markup_now() + markup_adjust_now() + surge_adjust_now())), '+g') + ' п.п.') if comp_adjust_now(max(1.0, base_markup_now() + markup_adjust_now() + surge_adjust_now())) else ''}); у пользователей с 0 заказов всегда фиксированная {NEWBIE_MARKUP:g}%\n"
        f"<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> себестоимость 1 ⭐ (fragment): <b>{star_cost_rub:.4f} руб.</b>\n"
        f"<tg-emoji emoji-id='5323700903574808437'>🎹</tg-emoji> цена на fragment: <b>{fragment_price_text(base_ton, current_star_cost_ton, comm_pct)}</b>\n"
        f"<tg-emoji emoji-id='5323458882167676451'>🏳</tg-emoji> курс TON: <b>{ton_rub_rate:.2f} руб.</b>\n"
        f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> баланс кошелька: <b>{wallet_text(wallet_balance)}</b>\n"
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> хватит примерно на: <b>{approx_stars} ⭐️</b>\n"
        f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> прогноз запаса: <b>{runway_text(wallet_balance)}</b>\n\n"
        "<i>логи транзакций отправляются в подключенную группу.</i>"
    )
    
    kb = panel_kb(callback.from_user.id)
    await render_screen(callback, text, kb)

@dp.callback_query(F.data.startswith("admin_orders_"))
async def process_admin_orders(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id):
        return
        
    page = int(callback.data.split("_")[2])
    limit = 5
    offset = page * limit
    
    count_res = db_query("SELECT COUNT(*) FROM orders", fetchone=True)
    total_orders = count_res[0] if count_res else 0
    
    orders = db_query("SELECT id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, COALESCE(balance_part, 0) FROM orders ORDER BY created_at DESC LIMIT ? OFFSET ?", (limit, offset), fetchall=True)
    
    if not orders and page > 0:
        return await callback.answer("больше заказов нет.", show_alert=True)
        
    text = f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> <b>история всех заказов юкассы (стр. {page + 1})</b>\nвсего счетов: {total_orders}\n\n"
    
    for o in orders:
        oid, uid, amt, strs, recip, ptype, status, ts, bpart = o
        dt = datetime.datetime.fromtimestamp(ts, MSK).strftime('%d.%m %H:%M')
        
        st_icon = "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> оплачен" if status == "paid" else "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> ожидает"
        type_str = (f"покупка звезд ({strs} ⭐ для {html.escape(str(recip))})" if ptype == "stars"
                    else f"telegram premium ({PREMIUM_NAMES.get(strs, strs)} для {html.escape(str(recip))})" if ptype == "premium" else "пополнение баланса")
        
        text += (
            f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> <b>заказ #{oid}</b> | {dt}\n"
            f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> id пользователя: <code>{uid}</code>\n"
            f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> тип: {type_str}\n"
            f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> сумма: {amt + bpart:.2f} ₽" + (f" ({bpart:.2f} с баланса + {amt:.2f} по счёту)" if bpart else "") + "\n"
            f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> статус: {st_icon}\n\n"
        )
        
    kb_buttons = []
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="назад", callback_data=f"admin_orders_{page-1}", icon_custom_emoji_id="5323458882167676451"))
    if offset + limit < total_orders:
        nav_row.append(InlineKeyboardButton(text="вперед", callback_data=f"admin_orders_{page+1}", icon_custom_emoji_id="5323458882167676451"))
    
    if nav_row:
        kb_buttons.append(nav_row)
    kb_buttons.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    
    kb = InlineKeyboardMarkup(inline_keyboard=kb_buttons)
    await render_screen(callback, text, kb)

@dp.callback_query(F.data.startswith("admin_roulette_history_"))
async def process_admin_roulette_history(callback: types.CallbackQuery):
    if not is_staff(callback.from_user.id): return
    
    page = int(callback.data.split("_")[3])
    limit = 10
    offset = page * limit
    
    history = db_query("SELECT id, user_id, prize_type, prize_val, created_at FROM roulette_history ORDER BY created_at DESC LIMIT ? OFFSET ?", (limit, offset), fetchall=True)
    
    text = f"<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> <b>история рулетки (стр. {page + 1})</b>\n\n"
    for h in history: 
        dt = datetime.datetime.fromtimestamp(h[4], MSK).strftime('%d.%m %H:%M')
        win_text = f"<b>{prize_name(h[2], h[3] or 0)}</b>"
        text += f"▪ {dt} | id: <code>{h[1]}</code> | выиграл: {win_text}\n"
        
    kb_buttons = []
    nav_row = []
    if page > 0:
        nav_row.append(InlineKeyboardButton(text="назад", callback_data=f"admin_roulette_history_{page-1}", icon_custom_emoji_id="5323458882167676451"))
    if len(history) == limit:
        nav_row.append(InlineKeyboardButton(text="вперед", callback_data=f"admin_roulette_history_{page+1}", icon_custom_emoji_id="5323458882167676451"))
    
    if nav_row: kb_buttons.append(nav_row)
    kb_buttons.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=kb_buttons))

@dp.callback_query(F.data == "admin_send_gift")
async def admin_send_gift_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, "введите id пользователя, которому нужно отправить подарок <tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> :", kb)
    await state.set_state(AdminStates.gift_user_id)

@dp.message(AdminStates.gift_user_id)
async def admin_send_gift_user_id(message: types.Message, state: FSMContext):
    await message.delete()
    if not message.text.isdigit(): 
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "пожалуйста, введите корректный числовой id пользователя.", kb)
    
    await state.update_data(gift_user_id=int(message.text))
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(message, "введите текст, который будет прикреплен к подарку:", kb)
    await state.set_state(AdminStates.gift_text)

@dp.message(AdminStates.gift_text)
async def admin_send_gift_text(message: types.Message, state: FSMContext):
    await message.delete()
    data = await state.get_data()
    target_id = data['gift_user_id']
    gift_text = message.text
    
    status = await send_telegram_gift(target_id, GIFT_BEAR_ID, gift_text, reason="вручную")
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{target_id}", icon_custom_emoji_id="5323458882167676451")]])
    if status == "queued":
        await render_screen(message, f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> звезд на балансе бота мало — подарок пользователю <code>{target_id}</code> в очереди, отправится после пополнения.", kb)
    elif status == "sent":
        admin_uname = f"@{message.from_user.username}" if message.from_user.username else html.escape(message.from_user.first_name)
        target_u = get_user(target_id)
        target_uname = html.escape(str(target_u[1])) if target_u and target_u[1] else "без юзернейма"
        await render_screen(message, f"<tg-emoji emoji-id='5323350541617637482'>💍</tg-emoji> подарок успешно отправлен пользователю <code>{target_id}</code>!", kb)
        await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {message.from_user.id} ({admin_uname}) вручную отправил подарок пользователю {target_id} ({target_uname}). текст: {html.escape(gift_text)}", TOPIC_GIFT)
    else:
        await render_screen(message, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ошибка отправки подарка пользователю <code>{target_id}</code>. проверьте баланс звезд бота или id пользователя.", kb)
        
    await state.clear()

@dp.callback_query(F.data == "admin_add_balance")
async def admin_add_balance_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, "введите id пользователя или его @username для выдачи баланса:", kb)
    await state.set_state(AdminStates.add_balance_user)

@dp.message(AdminStates.add_balance_user)
async def admin_add_balance_user_step(message: types.Message, state: FSMContext):
    await message.delete()
    target = message.text.strip()
    
    if target.isdigit():
        user = get_user(int(target))
    else:
        uname = target if target.startswith('@') else f"@{target}"
        user = db_query("SELECT * FROM users WHERE username = ?", (uname,), fetchone=True)
        
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    
    if not user:
        return await render_screen(message, "пользователь не найден в базе данных. проверьте правильность id или @username.", kb)
        
    await state.update_data(add_balance_target=user[0])
    await render_screen(message, f"пользователь найден: {html.escape(str(user[1] or 'без юзернейма'))} (id: <code>{user[0]}</code>).\n\nвведите сумму для начисления в рублях (можно с минусом для списания):", kb)
    await state.set_state(AdminStates.add_balance_amount)

@dp.message(AdminStates.add_balance_amount)
async def admin_add_balance_amount_step(message: types.Message, state: FSMContext):
    await message.delete()
    try:
        amount = float(message.text.replace(',', '.'))
    except ValueError:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "пожалуйста, введите корректное число.", kb)
        
    data = await state.get_data()
    target_id = data['add_balance_target']
    
    balance_change(target_id, amount, "admin", "", message.from_user.id)
    
    user = get_user(target_id)
    new_balance = user[2]
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{target_id}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(message, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> успешно! баланс пользователя <code>{target_id}</code> изменен на {amount} руб.\n\nтекущий баланс: <b>{new_balance:.2f} руб.</b>", kb)
    
    admin_uname = f"@{message.from_user.username}" if message.from_user.username else html.escape(message.from_user.first_name)
    target_uname = html.escape(str(user[1])) if user[1] else "без юзернейма"
    
    await log_to_group(f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> админ {message.from_user.id} ({admin_uname}) начислил {amount} руб. пользователю {target_id} ({target_uname}). новый баланс: {new_balance:.2f} руб.", TOPIC_MAIN)
    
    if amount > 0:
        try:
            await bot.send_message(target_id, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> ваш баланс пополнен на <b>{amount} руб.</b> администратором!")
        except Exception:
            pass
            
    await state.clear()

@dp.callback_query(F.data == "admin_fund_bot")
async def admin_fund_bot_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="выставить счет себе", callback_data="fund_target_self", icon_custom_emoji_id="5323623654293023163")],
        [InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]
    ])
    await render_screen(callback, "кому отправить счет на пополнение баланса бота (⭐ для подарков)?\n\nвведите @username или id пользователя — он должен был хотя бы раз запустить бота. или выберите кнопку ниже:", kb)
    await state.set_state(AdminStates.fund_bot_target)

@dp.callback_query(F.data == "fund_target_self")
async def admin_fund_target_self(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    await state.update_data(fund_target=callback.from_user.id, fund_target_name="вам")
    await _ask_fund_amount(callback, state)

async def _ask_fund_amount(event, state: FSMContext):
    data = await state.get_data()
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(event, f"счет уйдет: <b>{html.escape(str(data.get('fund_target_name', '')))}</b>\n\nвведите количество ⭐ (от 1 до 10000):", kb)
    await state.set_state(AdminStates.fund_bot_amount)

@dp.message(AdminStates.fund_bot_target)
async def admin_fund_bot_target(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    raw = (message.text or "").strip()
    if raw.isascii() and raw.isdigit():
        user = get_user(int(raw))
        target_id, name = int(raw), (user[1] if user and user[1] else f"id {raw}")
    else:
        uname = raw if raw.startswith("@") else f"@{raw}"
        user = db_query("SELECT user_id, username FROM users WHERE lower(username) = lower(?)", (uname,), fetchone=True)
        if not user:
            return await render_screen(message, "такого пользователя нет в базе бота. счет можно отправить только тому, кто хотя бы раз нажал /start. введите другой @username или id:", kb)
        target_id, name = user[0], user[1]
    await state.update_data(fund_target=target_id, fund_target_name=str(name))
    await _ask_fund_amount(message, state)

@dp.message(AdminStates.fund_bot_amount)
async def admin_fund_bot_amount(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    amount = parse_int(message.text, 1, 10000)
    if amount is None:
        return await render_screen(message, "пожалуйста, введите число от 1 до 10000.", kb)
    data = await state.get_data()
    target_id, target_name = data.get("fund_target", message.from_user.id), data.get("fund_target_name", "вам")
    back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    try:
        await bot.send_invoice(
            chat_id=target_id,
            title="пополнение баланса бота",
            description=f"{amount} ⭐ на баланс бота grace (используются для подарков)",
            payload=f"fund_bot_stars:{message.from_user.id}",
            provider_token="",
            currency="XTR",
            prices=[LabeledPrice(label="звезды", amount=amount)]
        )
    except Exception as e:
        logging.error(f"не удалось отправить счет {target_id}: {e}")
        await state.clear()
        return await render_screen(message, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> не удалось отправить счет: {html.escape(str(e)[:150])}\n\nвозможно, пользователь заблокировал бота или не запускал его.", back)
    await state.clear()
    if target_id != message.from_user.id:
        await render_screen(message, f"<tg-emoji emoji-id='5323791918226781408'>❤️</tg-emoji> счет на <b>{amount} ⭐</b> отправлен: {html.escape(str(target_name))}. когда оплатит, вам придет уведомление.", back)
        await log_to_group(f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> админ {message.from_user.id} отправил счет на {amount} ⭐ ({html.escape(str(target_name))}) для пополнения баланса бота", TOPIC_GIFT)

@dp.pre_checkout_query(F.invoice_payload.startswith("fund_bot_stars"))
async def pre_checkout_fund_bot(pre_checkout_query: PreCheckoutQuery):
    await bot.answer_pre_checkout_query(pre_checkout_query.id, ok=True)

@dp.message(F.successful_payment)
async def successful_payment_handler(message: types.Message):
    payload = message.successful_payment.invoice_payload
    if not payload.startswith("fund_bot_stars"):
        return
    amount = message.successful_payment.total_amount
    payer_id = message.from_user.id
    payer = f"@{message.from_user.username}" if message.from_user.username else html.escape(message.from_user.first_name)
    requester = int(payload.split(":")[1]) if ":" in payload and payload.split(":")[1].isdigit() else payer_id
    if payer_id in ADMIN_IDS:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(message, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> баланс бота успешно пополнен на {amount} ⭐!", kb)
    else:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(message, "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> оплата получена, спасибо!", kb)
        if requester != payer_id:
            try: await bot.send_message(requester, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> {payer} оплатил счет: баланс бота пополнен на <b>{amount} ⭐</b>.")
            except Exception: pass
    now = int(time.time())
    marked = owner_funding_mark(payer_id, now) if payer_id in ADMIN_IDS else []
    fund = record_bot_funding(payer_id, payer, amount, now, message.successful_payment.telegram_payment_charge_id) if payer_id in ADMIN_IDS else None
    await log_to_group(f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> {payer} (id {payer_id}) пополнил баланс бота на {amount} ⭐ для подарков (счет выставил админ {requester})."
                       + (f"\nего покупка {', '.join(f'{n} ⭐' for n in marked)} за последние 5 минут — на подарки: себестоимость считается расходом на подарки, не продажей" if marked else "")
                       + (f"\nв ДДС: расход {fund[0]:.2f} ₽{' (оценка по себестоимости звезды)' if fund[1] == 'estimate' else ''}, задача концепту на перевод — в E&E tasks" if fund else ""), TOPIC_GIFT)
    asyncio.create_task(check_bot_star_balance())

@dp.callback_query(F.data == "admin_change_markup")
async def admin_change_markup_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_cfg", icon_custom_emoji_id="5323458882167676451")]])
    current_markup = get_base_markup()
    await render_screen(callback, f"текущая наценка: {current_markup}%\n\nвведите новый процент наценки (только число, например 25 или 15.5):", kb)
    await state.set_state(AdminStates.new_markup)

@dp.message(AdminStates.new_markup)
async def admin_change_markup_process(message: types.Message, state: FSMContext):
    await message.delete()
    try:
        new_markup = float(message.text.replace(',', '.'))
        if new_markup < 0:
            raise ValueError
            
        set_markup_percent(new_markup)
        set_saved_markup_percent(new_markup)
        
        ton_rub = await price_rate_rub()
        if ton_rub > 0:
            current_star_cost_ton = get_star_cost_ton_db()
            cost_rub = current_star_cost_ton * ton_rub
            new_price = round(cost_rub * (1 + (new_markup / 100.0)), 2)
            set_star_price(new_price)
            admin_uname = f"@{message.from_user.username}" if message.from_user.username else html.escape(message.from_user.first_name)
            await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {message.from_user.id} ({admin_uname}) изменил наценку на {new_markup}%. новая цена за звезду: {new_price:.2f} руб.", TOPIC_MAIN)
            
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад в настройки", callback_data="admin_cfg", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(message, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> наценка успешно изменена на {new_markup}%. цена звезд пересчитана.", kb)
        await state.clear()
    except ValueError:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_cfg", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(message, "пожалуйста, введите корректное число (например, 20).", kb)

@dp.callback_query(F.data == "admin_reset_roulette")
async def admin_reset_roulette_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, "введите id пользователя, которому нужно обнулить кулдаун рулетки:\n\n<i>(или отправьте 0, чтобы сбросить таймер абсолютно всем пользователям)</i>", kb)
    await state.set_state(AdminStates.reset_roulette_user)

@dp.message(AdminStates.reset_roulette_user)
async def admin_reset_roulette_process(message: types.Message, state: FSMContext):
    await message.delete()
    if not message.text.isdigit():
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "пожалуйста, введите корректный числовой id.", kb)
        
    target_id = int(message.text)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    
    if target_id == 0:
        db_query("UPDATE users SET last_roulette_spin = 0, roulette_day = 0, roulette_day_n = 0, roulette_slots = NULL", commit=True)
        await render_screen(message, "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> кулдаун рулетки успешно сброшен для всех пользователей!", kb)
    else:
        user = get_user(target_id)
        if not user:
            return await render_screen(message, "пользователь с таким id не найден в базе данных.", kb)
        
        db_query("UPDATE users SET last_roulette_spin = 0, roulette_day = 0, roulette_day_n = 0, roulette_slots = '[]' WHERE user_id = ?", (target_id,), commit=True)
        await render_screen(message, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> кулдаун рулетки успешно сброшен для пользователя с id: <code>{target_id}</code>!", kb)
    
    await state.clear()

# --- УПРАВЛЕНИЕ ПРОМОКОДАМИ ---

def promo_status(uses_left: int, expires_at: int | None, deactivated_at: int | None) -> str:
    if deactivated_at is not None:
        return "деактивирован"
    if expires_at and expires_at <= time.time():
        return "срок истёк"
    return "действует" if uses_left > 0 else "активации закончились"

def parse_promo_deadline(raw: str) -> int | None:
    raw = raw.strip()
    if raw in {"", "-"}:
        return None
    try:
        if not re.fullmatch(r"[0-9]{2}\.[0-9]{2}\.[0-9]{4}", raw):
            raise ValueError
        day = datetime.datetime.strptime(raw, "%d.%m.%Y").replace(tzinfo=MSK)
        expires_at = int((day + datetime.timedelta(days=1)).timestamp())
    except (ValueError, OverflowError):
        raise ValueError("неверная дата. используйте формат дд.мм.гггг.") from None
    if expires_at <= time.time():
        raise ValueError("эта дата уже прошла. введите сегодняшнюю дату по мск или позже.")
    return expires_at


def promo_deadline_text(expires_at: int | None) -> str:
    if not expires_at:
        return "без срока"
    last_day = datetime.datetime.fromtimestamp(expires_at - 1, MSK)
    return f"{last_day:%d.%m.%Y} включительно (мск)"


@dp.callback_query(F.data == "admin_promos")
async def admin_promos(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return
    await state.clear()
    
    promos = db_query("SELECT code, type, value, uses_left, expires_at, deactivated_at FROM promocodes "
                      "WHERE deleted_at IS NULL AND owner_id IS NULL AND pb_id IS NULL", fetchall=True)
    kb_buttons = [[InlineKeyboardButton(text="создать промокод", callback_data="promo_add", icon_custom_emoji_id="5323449209901326661"),
                   InlineKeyboardButton(text="статистика", callback_data="admin_promo_stats", icon_custom_emoji_id="5321210703011422112")]]
    
    row = []
    for code, ptype, val, uses_left, expires_at, deactivated_at in promos:
        type_icon = "₽" if ptype == 'balance' else ("%" if ptype == 'discount' else "⭐️")
        status = promo_status(uses_left, expires_at, deactivated_at)
        btn_text = f"{code} ({val:g}{type_icon} | ост: {uses_left})" if status == "действует" else f"{code} · {status}"
        row.append(InlineKeyboardButton(text=btn_text, callback_data=f"promo_info_{code}"))
        if len(row) == 2:
            kb_buttons.append(row)
            row = []
    if row:
        kb_buttons.append(row)
        
    kb_buttons.append([InlineKeyboardButton(text="назад", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    
    text = (
        "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>управление промокодами</b>\n\n"
        f"всего создано: <b>{len(promos)}</b>\n"
        "нажмите на промокод ниже для просмотра статистики и управления:"
    )
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=kb_buttons))

@dp.callback_query(F.data.startswith("promo_info_"))
async def promo_info_view(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    await state.clear()
    code = callback.data.removeprefix("promo_info_")
    await render_promo_details(callback, code)

async def render_promo_details(event, code: str):
    promo = db_query("SELECT code, type, value, uses_left, used_count, expires_at, deactivated_at FROM promocodes "
                     "WHERE code = ? AND deleted_at IS NULL AND owner_id IS NULL AND pb_id IS NULL", (code,), fetchone=True)
    if not promo:
        if isinstance(event, types.CallbackQuery):
            return await event.answer("промокод не найден.", show_alert=True)
        return
        
    code, ptype, val, uses_left, used_count, expires_at, deactivated_at = promo
    type_names = {'balance': 'рубли на баланс', 'discount': 'скидка (%)', 'stars': 'звезды'}
    link = f"https://t.me/{BOT_USERNAME}?start=promo_{code}"
    
    text = (
        f"<tg-emoji emoji-id='5323439980016610880'>🏆</tg-emoji> <b>информация о промокоде:</b> <code>{html.escape(code)}</code>\n\n"
        f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> <b>тип:</b> {type_names.get(ptype, ptype)}\n"
        f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> <b>номинал:</b> {val}\n"
        f"<b>статус:</b> {promo_status(uses_left, expires_at, deactivated_at)}\n"
        f"<b>срок активации:</b> {promo_deadline_text(expires_at)}\n"
        f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> <b>использовано раз:</b> {used_count}\n"
        f"<tg-emoji emoji-id='5321210703011422112'>📉</tg-emoji> <b>осталось активаций:</b> {uses_left}\n\n"
        f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>ссылка для активации:</b>\n<code>{link}</code>\n\n"
        f"<b>окупаемость:</b>\n{await promo_stats_text(code)}"
    )
    
    toggle = InlineKeyboardButton(text="включить промокод", callback_data=f"promo_on_{code}") if deactivated_at is not None else InlineKeyboardButton(
        text="деактивировать промокод", callback_data=f"promo_off_{code}")
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [toggle],
        [InlineKeyboardButton(text="добавить активации", callback_data=f"promo_adduse_{code}", icon_custom_emoji_id="5323615283401763691")],
        [InlineKeyboardButton(text="удалить промокод", callback_data=f"promo_del_{code}", icon_custom_emoji_id="5323780888750763308")],
        [InlineKeyboardButton(text="назад к списку", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]
    ])
    await render_screen(event, text, kb)

def set_admin_promo_active(code: str, turn_on: bool) -> bool:
    now = int(time.time())
    return bool(db_query("UPDATE promocodes SET deactivated_at = ? WHERE code = ? AND deleted_at IS NULL "
                     "AND owner_id IS NULL AND pb_id IS NULL AND (? = 0 OR expires_at IS NULL OR expires_at = 0 OR expires_at > ?) "
                     "RETURNING code", (None if turn_on else now, code, int(turn_on), now), fetchone=True, commit=True))

@dp.callback_query(F.data.startswith(("promo_off_", "promo_on_")))
async def promo_set_active(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    _, action, code = callback.data.split("_", 2)
    turn_on = action == "on"
    if not set_admin_promo_active(code, turn_on):
        return await callback.answer("промокод не найден или срок истёк.", show_alert=True)
    await state.clear()
    await callback.answer("промокод включён" if turn_on else "промокод деактивирован")
    await render_promo_details(callback, code)

@dp.callback_query(F.data.startswith("promo_del_"))
async def promo_delete_handler(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    code = callback.data.removeprefix("promo_del_")
    db_query("UPDATE promocodes SET deleted_at = ? WHERE code = ? AND deleted_at IS NULL AND owner_id IS NULL AND pb_id IS NULL",
             (int(time.time()), code), commit=True)
    await callback.answer(f"промокод {code} успешно удален!", show_alert=True)
    await admin_promos(callback, state)

@dp.callback_query(F.data.startswith("promo_adduse_"))
async def promo_add_uses_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    code = callback.data.removeprefix("promo_adduse_")
    await state.update_data(edit_promo_code=code)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"promo_info_{code}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"введите количество активаций, которое нужно добавить к промокоду <b>{html.escape(code)}</b> (можно с минусом, чтобы убавить):", kb)
    await state.set_state(PromoCreate.add_uses_amount)

@dp.message(PromoCreate.add_uses_amount)
async def promo_add_uses_process(message: types.Message, state: FSMContext):
    await message.delete()
    data = await state.get_data()
    code = data.get('edit_promo_code')
    
    raw = (message.text or "").strip()
    add_val = parse_int(raw[1:] if raw.startswith(("-", "+")) else raw, 0, 999_999_999)
    if add_val is None:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"promo_info_{code}", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "пожалуйста, введите целое число:", kb)

    db_query("UPDATE promocodes SET uses_left = MAX(0, uses_left + ?) WHERE code = ? AND deleted_at IS NULL "
             "AND owner_id IS NULL AND pb_id IS NULL", (-add_val if raw.startswith("-") else add_val, code), commit=True)
    await state.clear()
    await render_promo_details(message, code)

@dp.callback_query(F.data == "promo_add")
async def promo_add_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return
    await state.clear()
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="на баланс", callback_data="promo_type_balance", icon_custom_emoji_id="5323467815699655644")],
        [InlineKeyboardButton(text="на скидку (%)", callback_data="promo_type_discount", icon_custom_emoji_id="5323479888852727676")],
        [InlineKeyboardButton(text="на звезды", callback_data="promo_type_stars", icon_custom_emoji_id="5323490746530050167")],
        [InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]
    ])
    await render_screen(callback, "выберите тип промокода:", kb)

@dp.callback_query(F.data.startswith("promo_type_"))
async def promo_type_selected(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id): return
    ptype = callback.data.removeprefix("promo_type_")
    if ptype not in {"balance", "discount", "stars"}:
        return await callback.answer("неверный тип промокода", show_alert=True)
    await state.update_data(ptype=ptype)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, "введите значение (сумму в руб, % скидки или кол-во звезд):", kb)
    await state.set_state(PromoCreate.pval)

@dp.message(PromoCreate.pval)
async def promo_val_step(message: types.Message, state: FSMContext):
    await message.delete()
    try:
        val = float((message.text or "").replace(',', '.'))
        if not math.isfinite(val) or val <= 0:
            raise ValueError
            
        data = await state.get_data()
        if data['ptype'] == 'discount' and val > 99:
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]])
            return await render_screen(message, "скидка не может быть больше 99%. введите другое число:", kb)
            
        if data['ptype'] == 'stars' and (val < 50 or not val.is_integer()):
            kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]])
            return await render_screen(message, "введите целое количество звезд от 50:", kb)
            
        await state.update_data(pval=val)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(message, "введите количество активаций (сколько раз можно использовать):", kb)
        await state.set_state(PromoCreate.puses)
    except ValueError:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(message, "неверное число. попробуйте еще раз:", kb)

@dp.message(PromoCreate.puses)
async def promo_uses_step(message: types.Message, state: FSMContext):
    await message.delete()
    uses = parse_int(message.text, 1, 999_999_999)
    if uses is None:
        return await render_screen(message, "введите целое число от 1 до 999999999:", PROMO_CANCEL_KB)
    await state.update_data(puses=uses)
    await state.set_state(PromoCreate.deadline)
    await render_screen(message, PROMO_DEADLINE_PROMPT, PROMO_CANCEL_KB)


PROMO_CANCEL_KB = InlineKeyboardMarkup(inline_keyboard=[[
    InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")
]])
PROMO_DEADLINE_PROMPT = "введите последний день активации в формате дд.мм.гггг (до конца дня по мск) или «-» без срока."


@dp.message(PromoCreate.deadline)
async def promo_deadline_step(message: types.Message, state: FSMContext):
    await message.delete()
    if not (message.text or "").strip():
        return await render_screen(message, PROMO_DEADLINE_PROMPT, PROMO_CANCEL_KB)
    try:
        expires_at = parse_promo_deadline(message.text)
    except ValueError as e:
        return await render_screen(message, str(e), PROMO_CANCEL_KB)
    await state.update_data(expires_at=expires_at)
    await state.set_state(PromoCreate.code)
    await render_screen(message, "введите промокод: от 2 до 40 символов, латиница, цифры, дефис или подчёркивание.", PROMO_CANCEL_KB)

@dp.message(PromoCreate.code)
async def promo_code_step(message: types.Message, state: FSMContext):
    await message.delete()
    code = (message.text or "").strip().lower()
    if not PROMO_CODE_RE.fullmatch(code):
        return await render_screen(message, "код должен содержать от 2 до 40 символов: латиница, цифры, дефис или подчёркивание.", PROMO_CANCEL_KB)
    
    data = await state.get_data()
    expires_at = data.get('expires_at')
    if expires_at and expires_at <= time.time():
        await state.set_state(PromoCreate.deadline)
        return await render_screen(message, f"выбранная дата уже прошла. {PROMO_DEADLINE_PROMPT}", PROMO_CANCEL_KB)
    try:
        db_query("INSERT INTO promocodes (code, type, value, uses_left, used_count, expires_at, created_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
                 (code, data['ptype'], data['pval'], data['puses'], expires_at, int(time.time())), commit=True)
                 
        link = f"https://t.me/{BOT_USERNAME}?start=promo_{code}"
        kb = InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="к промокодам", callback_data="admin_promos", icon_custom_emoji_id="5323439980016610880")],
            [InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]
        ])
        
        type_names = {'balance': 'на баланс', 'discount': 'скидка', 'stars': 'звезды'}
        text = (
            f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> промокод успешно создан!\n\n"
            f"код: <b>{html.escape(code)}</b>\n"
            f"тип: {type_names[data['ptype']]}\n"
            f"значение: {data['pval']}\n"
            f"активаций: {data['puses']}\n"
            f"срок активации: {promo_deadline_text(expires_at)}\n\n"
            f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> ссылка для отправки пользователям:\n<code>{link}</code>"
        )
        await render_screen(message, text, kb)
        await state.clear()
    except sqlite3.IntegrityError:
        deleted = db_query("SELECT deleted_at FROM promocodes WHERE code = ?", (code,), fetchone=True)
        warn = "такой промокод был удалён, его статистика сохранена. придумайте другой:" if deleted and deleted[0] else "такой промокод уже существует! придумайте другой:"
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_promos", icon_custom_emoji_id="5323458882167676451")]])
        await render_screen(message, warn, kb)

# --- РАССЫЛКА С ФИЛЬТРАЦИЕЙ, КОНСТРУКТОРОМ КНОПОК И ПРЕДПРОСМОТРОМ ---

async def send_broadcast_post(chat_id: int, data: dict, reply_markup: InlineKeyboardMarkup = None):
    c_type = data.get('bc_content_type')
    text = data.get('bc_text', '')
    file_id = data.get('bc_file_id')
    
    if c_type == 'text':
        return await bot.send_message(chat_id=chat_id, text=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    elif c_type == 'photo':
        return await bot.send_photo(chat_id=chat_id, photo=file_id, caption=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    elif c_type == 'video':
        return await bot.send_video(chat_id=chat_id, video=file_id, caption=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    elif c_type == 'animation':
        return await bot.send_animation(chat_id=chat_id, animation=file_id, caption=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    elif c_type == 'document':
        return await bot.send_document(chat_id=chat_id, document=file_id, caption=text, reply_markup=reply_markup, parse_mode=ParseMode.HTML)
    else:
        return await bot.copy_message(chat_id=chat_id, from_chat_id=data['bc_chat_id'], message_id=data['bc_msg_id'], reply_markup=reply_markup)

@dp.callback_query(F.data == "admin_broadcast")
async def admin_broadcast_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, "отправьте сообщение для рассылки (можно с фото, видео и html разметкой):", kb)
    await state.set_state(AdminStates.broadcast_msg)

@dp.message(AdminStates.broadcast_msg)
async def admin_broadcast_msg_received(message: types.Message, state: FSMContext):
    raw_content = message.text or message.caption or ""
    if ("<" in raw_content and ">" in raw_content):
        extracted_text = raw_content
    else:
        extracted_text = message.html_text or ""
        
    content_type = "other"
    file_id = None
    if message.text:
        content_type = "text"
    elif message.photo:
        content_type = "photo"
        file_id = message.photo[-1].file_id
    elif message.video:
        content_type = "video"
        file_id = message.video.file_id
    elif message.animation:
        content_type = "animation"
        file_id = message.animation.file_id
    elif message.document:
        content_type = "document"
        file_id = message.document.file_id
        
    await state.update_data(
        bc_chat_id=message.chat.id, 
        bc_msg_id=message.message_id,
        bc_content_type=content_type,
        bc_text=extracted_text,
        bc_file_id=file_id
    )
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="всем пользователям", callback_data="bc_filter_all", icon_custom_emoji_id="5323449209901326661")],
        [InlineKeyboardButton(text="не покупал звезды (0 заказов)", callback_data="bc_filter_0", icon_custom_emoji_id="5323449209901326661")],
        [InlineKeyboardButton(text="покупал звезды 1 раз", callback_data="bc_filter_1", icon_custom_emoji_id="5323449209901326661")],
        [InlineKeyboardButton(text="покупал 2 и более раз", callback_data="bc_filter_2plus", icon_custom_emoji_id="5323449209901326661")],
        [InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]
    ])
    await message.answer("выберите аудиторию (фильтр) для рассылки:", reply_markup=kb)
    await state.set_state(AdminStates.bc_filter)

@dp.callback_query(AdminStates.bc_filter, F.data.startswith("bc_filter_"))
async def admin_broadcast_filter_selected(callback: types.CallbackQuery, state: FSMContext):
    bc_filter = callback.data.replace("bc_filter_", "")
    await state.update_data(bc_filter=bc_filter)
    
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="без кнопки (перейти к предпросмотру)", callback_data="bc_btn_none")],
        [InlineKeyboardButton(text="купить звезды", callback_data="bc_btn_buy", icon_custom_emoji_id="5323490746530050167"),
         InlineKeyboardButton(text="рулетка", callback_data="bc_btn_roulette", icon_custom_emoji_id="5323561935612980423")],
        [InlineKeyboardButton(text="профиль", callback_data="bc_btn_profile", icon_custom_emoji_id="5323623654293023163"),
         InlineKeyboardButton(text="рефералы", callback_data="bc_btn_ref", icon_custom_emoji_id="5323449209901326661")],
        [InlineKeyboardButton(text="открыть мини-апп", callback_data="bc_btn_app", icon_custom_emoji_id="5323408381942212983")],
        [InlineKeyboardButton(text="вкл/выкл быструю покупку", callback_data="bc_btn_fastbuy", icon_custom_emoji_id="5323615283401763691")],
        [InlineKeyboardButton(text="своя кнопка со ссылкой", callback_data="bc_btn_custom", icon_custom_emoji_id="5323539670502518495")],
        [InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]
    ])
    await callback.message.edit_text("выберите кнопку, которую нужно прикрепить к сообщению рассылки:", reply_markup=kb)
    await state.set_state(AdminStates.bc_btn_choice)

@dp.callback_query(AdminStates.bc_btn_choice, F.data.startswith("bc_btn_"))
async def admin_broadcast_btn_choice(callback: types.CallbackQuery, state: FSMContext):
    choice = callback.data.replace("bc_btn_", "")
    if choice == "none":
        await state.update_data(bc_has_btn=False)
        await callback.message.delete()
        return await show_broadcast_preview(callback.message.chat.id, state)
        
    if choice == "custom":
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
        await callback.message.edit_text("введите текст для вашей кнопки:", reply_markup=kb)
        await state.set_state(AdminStates.bc_custom_text)
    elif choice == "roulette":   # рулетка живет в мини-аппе — кнопка открывает ее сразу
        await state.update_data(bc_has_btn=True, btn_type="webapp", btn_text="рулетка", btn_target=WEBAPP_URL + "/?page=roulette", btn_icon="5323561935612980423")
        await ask_bc_button_style(callback.message, state, is_edit=True)
    elif choice == "app":   # кнопка открывает мини-апп грейса (web_app)
        await state.update_data(bc_has_btn=True, btn_type="webapp", btn_text="открыть мини-апп", btn_target=WEBAPP_URL + "/", btn_icon="5323408381942212983")
        await ask_bc_button_style(callback.message, state, is_edit=True)
    else:
        presets = {
            "buy": ("купить звезды", "buy_menu", "5323490746530050167"),
            "roulette": ("рулетка", "roulette_menu", "5323561935612980423"),
            "profile": ("профиль", "profile_menu", "5323623654293023163"),
            "ref": ("рефералы", "ref_menu", "5323449209901326661"),
            "fastbuy": ("быстрая покупка (вкл/выкл)", "bc_toggle_fast_buy", "5323615283401763691")
        }
        text, cb_data, icon = presets[choice]
        await state.update_data(bc_has_btn=True, btn_type="callback", btn_text=text, btn_target=cb_data, btn_icon=icon)
        await ask_bc_button_style(callback.message, state, is_edit=True)

@dp.message(AdminStates.bc_custom_text)
async def admin_bc_custom_text(message: types.Message, state: FSMContext):
    await state.update_data(bc_has_btn=True, btn_type="url", btn_text=message.text.strip(), btn_icon=None)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await message.answer("теперь отправьте ссылку для кнопки (должна начинаться с http:// или https://):", reply_markup=kb)
    await state.set_state(AdminStates.bc_custom_url)

@dp.message(AdminStates.bc_custom_url)
async def admin_bc_custom_url(message: types.Message, state: FSMContext):
    url = message.text.strip()
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("tg://")):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
        return await message.answer("ссылка должна начинаться с https:// или http://. попробуйте еще раз:", reply_markup=kb)
        
    await state.update_data(btn_target=url)
    await ask_bc_button_style(message, state, is_edit=False)

async def ask_bc_button_style(message: types.Message, state: FSMContext, is_edit: bool = False):
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="зеленая (success)", callback_data="bc_style_success", style="success")],
        [InlineKeyboardButton(text="синяя (primary)", callback_data="bc_style_primary", style="primary")],
        [InlineKeyboardButton(text="стандартная (default)", callback_data="bc_style_default")],
        [InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]
    ])
    text = "выберите цвет (стиль) для кнопки:"
    if is_edit:
        await message.edit_text(text, reply_markup=kb)
    else:
        await message.answer(text, reply_markup=kb)
    await state.set_state(AdminStates.bc_btn_style)

@dp.callback_query(AdminStates.bc_btn_style, F.data.startswith("bc_style_"))
async def admin_bc_style_selected(callback: types.CallbackQuery, state: FSMContext):
    style = callback.data.replace("bc_style_", "")
    await state.update_data(btn_style=style)
    await callback.message.delete()
    await show_broadcast_preview(callback.message.chat.id, state)

def build_bc_Generating_markup(data: dict) -> InlineKeyboardMarkup:
    if not data.get('bc_has_btn'):
        return None
    btn_kwargs = {"text": data['btn_text']}
    if data['btn_type'] == "url":
        btn_kwargs["url"] = data['btn_target']
    elif data['btn_type'] == "webapp":
        btn_kwargs["web_app"] = WebAppInfo(url=data['btn_target'])
    else:
        btn_kwargs["callback_data"] = data['btn_target']
        
    if data.get('btn_icon'):
        btn_kwargs["icon_custom_emoji_id"] = data['btn_icon']
        
    style = data.get('btn_style')
    if style in ["success", "primary"]:
        btn_kwargs["style"] = style
        
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(**btn_kwargs)]])

def get_filtered_users_for_broadcast(bc_filter: str):
    if bc_filter == "0":
        return db_query("SELECT user_id FROM users WHERE orders_count = 0 AND COALESCE(blocked, 0) = 0", fetchall=True)
    elif bc_filter == "1":
        return db_query("SELECT user_id FROM users WHERE orders_count = 1 AND COALESCE(blocked, 0) = 0", fetchall=True)
    elif bc_filter == "2plus":
        return db_query("SELECT user_id FROM users WHERE orders_count >= 2 AND COALESCE(blocked, 0) = 0", fetchall=True)
    else:
        return db_query("SELECT user_id FROM users WHERE COALESCE(blocked, 0) = 0", fetchall=True)

async def show_broadcast_preview(chat_id: int, state: FSMContext):
    data = await state.get_data()
    reply_markup = build_bc_Generating_markup(data)
    
    try:
        await send_broadcast_post(chat_id, data, reply_markup)
    except Exception as e:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в админ-панель", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
        await bot.send_message(chat_id, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>ошибка в HTML-разметке сообщения:</b>\n<code>{html.escape(str(e))}</code>\n\nпроверьте правильность закрытия всех тегов и попробуйте заново.", reply_markup=kb)
        await state.clear()
        return

    bc_filter = data.get('bc_filter', 'all')
    filter_names = {
        'all': 'всем пользователям',
        '0': 'не покупали звезды (0 заказов)',
        '1': 'покупали звезды 1 раз',
        '2plus': 'покупали звезды 2 и более раз'
    }
    target_users = get_filtered_users_for_broadcast(bc_filter)
    
    confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"отправить ({len(target_users)} чел.)", callback_data="bc_confirm_send", style="success", icon_custom_emoji_id="5323615283401763691")],
        [InlineKeyboardButton(text="отмена", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]
    ])
    await bot.send_message(
        chat_id, 
        f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>предпросмотр рассылки (сообщение выше).</b>\n"
        f"<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> <b>фильтр:</b> {filter_names.get(bc_filter, 'все')}\n"
        f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>получателей:</b> {len(target_users)} чел.\n\n"
        f"все отображается корректно? отправляем?", 
        reply_markup=confirm_kb
    )
    await state.set_state(AdminStates.bc_confirm)

@dp.callback_query(AdminStates.bc_confirm, F.data == "bc_confirm_send")
async def execute_broadcast(callback: types.CallbackQuery, state: FSMContext):
    data = await state.get_data()
    bc_chat_id = data['bc_chat_id']
    bc_filter = data.get('bc_filter', 'all')
    reply_markup = build_bc_Generating_markup(data)
    await state.clear()
    
    await callback.message.delete()
    
    kb_back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    status_msg = await bot.send_message(bc_chat_id, "<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> рассылка запущена, это может занять некоторое время...")
    
    users = get_filtered_users_for_broadcast(bc_filter)
    success_count = 0
    
    for u in users:
        try:
            await send_broadcast_post(u[0], data, reply_markup)
            success_count += 1
        except Exception:
            pass
        await asyncio.sleep(0.05)
        
    failed_count = len(users) - success_count
    
    text = (
        f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>рассылка завершена!</b>\n\n"
        f"всего выбрано по фильтру: <b>{len(users)}</b>\n"
        f"успешно доставлено: <b>{success_count}</b>\n"
        f"заблокировали бота (или недоступны): <b>{failed_count}</b>"
    )
    
    try: await status_msg.delete()
    except: pass
    await bot.send_message(bc_chat_id, text, reply_markup=kb_back)

# --- пользователи: список, поиск, карточка ---

USERS_PER_PAGE = 8

def _uname(u_name) -> str:
    return html.unescape(str(u_name)) if u_name else "без юзернейма"

def _user_button_text(row) -> str:
    uid, name, orders, stars, blocked = row
    nm = _uname(name)[:22]
    return f"{'бан · ' if blocked else ''}{nm} · {orders} зак. · {stars} ⭐"

def _users_nav_rows(sort: str, page: int, pages: int) -> list:
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(text="назад", callback_data=f"admin_users_{sort}_{page - 1}", icon_custom_emoji_id="5323458882167676451"))
    if page < pages - 1:
        nav.append(InlineKeyboardButton(text="вперед", callback_data=f"admin_users_{sort}_{page + 1}", icon_custom_emoji_id="5323458882167676451"))
    return [nav] if nav else []

@dp.callback_query(F.data.regexp(r"^admin_users_[nt]_\d+$"))
async def admin_users_list(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    _, _, sort, page = callback.data.split("_")
    await _render_users_list(callback, sort, int(page))

async def _render_users_list(callback, sort: str, page: int):
    total = db_query("SELECT COUNT(*) FROM users", fetchone=True)[0]
    pages = max(1, -(-total // USERS_PER_PAGE))
    page = min(page, pages - 1)
    order = "created_at DESC" if sort == "n" else "stars_bought DESC, total_spent DESC, created_at DESC"
    rows = db_query(f"SELECT user_id, username, orders_count, stars_bought, COALESCE(blocked, 0) FROM users ORDER BY {order} LIMIT ? OFFSET ?",
                    (USERS_PER_PAGE, page * USERS_PER_PAGE), fetchall=True)
    blocked_n = db_query("SELECT COUNT(*) FROM users WHERE COALESCE(blocked, 0) = 1", fetchone=True)[0]
    kb_rows = [[InlineKeyboardButton(text=_user_button_text(r), callback_data=f"ucard_{r[0]}")] for r in rows]
    kb_rows += _users_nav_rows(sort, page, pages)
    other = "t" if sort == "n" else "n"
    kb_rows.append([InlineKeyboardButton(text="сортировка: " + ("новые" if sort == "n" else "по покупкам") + " → " + ("по покупкам" if sort == "n" else "новые"),
                                         callback_data=f"admin_users_{other}_0", icon_custom_emoji_id="5321210703011422112")])
    kb_rows.append([InlineKeyboardButton(text="поиск", callback_data="admin_user_search", icon_custom_emoji_id="5323812585609407161"),
                    InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    text = (f"<tg-emoji emoji-id='5323794959063625636'>❤️</tg-emoji> <b>пользователи</b> (стр. {page + 1} из {pages})\n"
            f"всего запускали бота: <b>{total}</b>" + (f" · заблокировано: {blocked_n}" if blocked_n else "") + "\n"
            f"порядок: {'сначала новые' if sort == 'n' else 'по купленным звездам'}\n\nнажмите на пользователя, чтобы открыть карточку.")
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=kb_rows))

@dp.callback_query(F.data == "admin_top_users")
async def admin_top_users_alias(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    await _render_users_list(callback, "t", 0)

@dp.callback_query(F.data == "admin_user_search")
async def admin_user_search_start(callback: types.CallbackQuery, state: FSMContext):
    if not is_staff(callback.from_user.id):
        return await callback.answer("нет доступа", show_alert=True)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data="admin_users_n_0", icon_custom_emoji_id="5323458882167676451")]])
    await state.set_state(AdminStates.user_search)
    await render_screen(callback, "<tg-emoji emoji-id='5323812585609407161'>✉️</tg-emoji> введите id, @username или часть имени пользователя:", kb)

@dp.message(AdminStates.user_search)
async def admin_user_search(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    q = (message.text or "").strip()
    kb_back = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_users_n_0", icon_custom_emoji_id="5323458882167676451")]])
    if not q:
        return await render_screen(message, "введите id, @username или часть имени:", kb_back)
    found = []
    if q.isascii() and q.isdigit():
        found = db_query("SELECT user_id, username, orders_count, stars_bought, COALESCE(blocked, 0) FROM users WHERE user_id = ?", (int(q),), fetchall=True)
    if not found:
        like = "%" + q.lstrip("@").lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        found = db_query("SELECT user_id, username, orders_count, stars_bought, COALESCE(blocked, 0) FROM users WHERE lower(username) LIKE ? ESCAPE '\\' ORDER BY stars_bought DESC LIMIT 12", (like,), fetchall=True)
    await state.clear()
    if not found:
        return await render_screen(message, f"по запросу «{html.escape(q)}» никого не найдено. попробуйте другой запрос:", InlineKeyboardMarkup(inline_keyboard=[
            [InlineKeyboardButton(text="искать еще", callback_data="admin_user_search", icon_custom_emoji_id="5323479888852727676")],
            [InlineKeyboardButton(text="к списку", callback_data="admin_users_n_0", icon_custom_emoji_id="5323458882167676451")]]))
    if len(found) == 1:
        return await render_user_card(message, found[0][0])
    rows = [[InlineKeyboardButton(text=_user_button_text(r), callback_data=f"ucard_{r[0]}")] for r in found]
    rows.append([InlineKeyboardButton(text="искать еще", callback_data="admin_user_search", icon_custom_emoji_id="5323479888852727676"),
                 InlineKeyboardButton(text="к списку", callback_data="admin_users_n_0", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(message, f"найдено: {len(found)}. выберите пользователя:", InlineKeyboardMarkup(inline_keyboard=rows))

def _referral_income_estimate(ref_uid: int) -> float:
    """сколько реферер реально получил с покупок этого реферала — по начислениям в referral_bonuses.
    раньше была оценка «15% с первой покупки, 5% с остальных» по всем покупкам: она считала и premium (с него бонуса нет), и придержанные бонусы"""
    return float(db_query("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referee_id = ?", (ref_uid,), fetchone=True)[0] or 0)

@dp.callback_query(F.data.regexp(r"^ucard_role_\d+$"))
async def ucard_role_menu(callback: types.CallbackQuery):
    if not can(callback.from_user.id, "roles"): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.rsplit("_", 1)[1])
    if uid in ADMIN_IDS or uid == callback.from_user.id:
        return await callback.answer("роль владельца и свою менять нельзя", show_alert=True)
    cur = role_of(uid)
    lines = [f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>роль в сервисе для {html.escape(_uname((get_user(uid) or [0, None])[1]))}</b> (<code>{uid}</code>)\n",
             f"сейчас: <b>{ROLES[cur][0] if cur else 'нет'}</b>\n"]
    for r in ASSIGNABLE_ROLES:
        lines.append(f"<b>{ROLES[r][0]}</b> — {ROLES[r][1]}")
    rows = [[InlineKeyboardButton(text=("✓ " if cur == r else "") + ROLES[r][0], callback_data=f"ucard_setrole_{uid}_{r}")] for r in ASSIGNABLE_ROLES]
    if cur: rows.append([InlineKeyboardButton(text="снять роль", callback_data=f"ucard_setrole_{uid}_none", icon_custom_emoji_id="5323780888750763308")])
    rows.append([InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(callback, "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^ucard_setrole_\d+_(admin|support|marketer|viewer|none)$"))
async def ucard_set_role(callback: types.CallbackQuery):
    if not can(callback.from_user.id, "roles"): return await callback.answer("нет доступа", show_alert=True)
    _, _, uid_s, role = callback.data.split("_")
    uid = int(uid_s)
    if uid in ADMIN_IDS or uid == callback.from_user.id:
        return await callback.answer("роль владельца и свою менять нельзя", show_alert=True)
    if not get_user(uid):
        return await callback.answer("пользователь не запускал бота", show_alert=True)
    new = None if role == "none" else role
    if new is not None and new not in ASSIGNABLE_ROLES:
        return await callback.answer("такую роль выдать нельзя", show_alert=True)
    err = apply_role(uid, new, callback.from_user.id)
    await callback.answer("роль снята" if new is None else f"выдана роль: {ROLES[new][0]}")
    await render_user_card(callback, uid)

def apply_role(uid: int, new: str | None, by: int):
    """выдача и снятие роли (бот, мини-апп, десктоп): запись, уведомление сотруднику, завершение веб-сессий при снятии"""
    old = role_of(uid)
    set_role(uid, new, by)
    if new is None:
        db_query("DELETE FROM web_sessions WHERE user_id = ?", (uid,), commit=True)
    text = (f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> вам выдана роль <b>{ROLES[new][0]}</b>: {ROLES[new][1]}.\nоткройте админ-панель в главном меню бота или в мини-аппе (вкладка «админка»)." if new
            else "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ваша роль сотрудника снята, доступ к админке закрыт.")
    if old != new:
        asyncio.create_task(_notify_user(uid, text))

async def _notify_user(uid: int, text: str):
    try: await bot.send_message(uid, text)
    except Exception: pass

@dp.callback_query(F.data == "admin_team")
async def admin_team_screen(callback: types.CallbackQuery):
    if not can(callback.from_user.id, "roles"): return await callback.answer("нет доступа", show_alert=True)
    rows_db = db_query("SELECT user_id, role FROM staff ORDER BY granted_at", fetchall=True) or []
    lines = ["<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>команда</b>\n"]
    btns = []
    for uid in ADMIN_IDS:
        lines.append(f"{html.escape(_uname((get_user(uid) or [0, None])[1]))} — <b>владелец</b>")
    for uid, r in rows_db:
        nm = _uname((get_user(uid) or [0, None])[1])
        lines.append(f"{html.escape(nm)} — <b>{ROLES.get(r, (r,))[0]}</b>")
        btns.append([InlineKeyboardButton(text=f"{nm[:20]} · {ROLES.get(r, (r,))[0]}", callback_data=f"ucard_{uid}")])
    lines.append("\n<i>роль выдается в карточке пользователя: «пользователи» → найти человека → «роль в сервисе». человек должен хотя бы раз запустить бота.</i>")
    lines.append("\n" + "\n".join(f"<b>{ROLES[r][0]}</b>: {ROLES[r][1]}" for r in ASSIGNABLE_ROLES))
    btns.append([InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")])
    await render_long_screen(callback, "\n".join(lines), InlineKeyboardMarkup(inline_keyboard=btns))

AUDIT_PER_PAGE = 8

@dp.callback_query(F.data.regexp(r"^admin_audit_\d+$"))
async def admin_audit_screen(callback: types.CallbackQuery):
    if not can(callback.from_user.id, "audit"): return await callback.answer("нет доступа", show_alert=True)
    page = int(callback.data.rsplit("_", 1)[1])
    total, rows = audit_rows(AUDIT_PER_PAGE, page * AUDIT_PER_PAGE)
    pages = max(1, -(-total // AUDIT_PER_PAGE))
    lines = [f"<tg-emoji emoji-id='5323362898238551250'>🧐</tg-emoji> <b>журнал действий</b> · стр. {page + 1} из {pages} · всего {total}\n"]
    for _id, ts, actor, name, role, action, target, details, src, result in rows:
        who = html.escape(_uname(name)) if name else str(actor)
        rl = f" ({ROLES[role][0]})" if role in ROLES else ""
        t = datetime.datetime.fromtimestamp(ts, MSK).strftime("%d.%m %H:%M")
        extra = (" · " + html.escape(str(details)[:60])) if details else ""
        bad = " <b>[отказ]</b>" if result != "ok" else ""
        lines.append(f"<code>{t}</code> {who}{rl} · {src}\n{html.escape(action)}{(' · ' + html.escape(str(target))) if target else ''}{extra}{bad}\n")
    if not rows: lines.append("записей пока нет")
    nav = []
    if page > 0: nav.append(InlineKeyboardButton(text="новее", callback_data=f"admin_audit_{page - 1}", icon_custom_emoji_id="5323458882167676451"))
    if page < pages - 1: nav.append(InlineKeyboardButton(text="старее", callback_data=f"admin_audit_{page + 1}", icon_custom_emoji_id="5323458882167676451"))
    kb = InlineKeyboardMarkup(inline_keyboard=([nav] if nav else []) + [[InlineKeyboardButton(text="назад в пу", callback_data="admin_panel", icon_custom_emoji_id="5323458882167676451")]])
    await render_long_screen(callback, "\n".join(lines), kb)

# ---------------------------------------------------------------- предупреждения (варны)
WARN_LIMIT = 2   # столько действующих предупреждений — автоматическая блокировка

def warns_of(uid: int, all_: bool = False) -> list[dict]:
    rows = db_query("SELECT id, reason, admin_id, created_at, revoked_at, revoked_by FROM user_warns WHERE user_id = ?" + ("" if all_ else " AND revoked_at IS NULL") + " ORDER BY id",
                    (uid,), fetchall=True) or []
    return [{"id": r[0], "reason": r[1], "by": r[2], "by_name": _uname((get_user(r[2]) or [0, None])[1]) if r[2] else "бот", "ts": r[3], "revoked": r[4], "revoked_by": r[5]} for r in rows]

def warn_count(uid: int) -> int:
    return (db_query("SELECT COUNT(*) FROM user_warns WHERE user_id = ? AND revoked_at IS NULL", (uid,), fetchone=True) or [0])[0]

async def warn_user(uid: int, reason: str, admin_id: int, src: str = "бот") -> dict:
    """выдает предупреждение. на WARN_LIMIT-м действующем — блокировка. клиенту — сообщение с причиной, в инфо — лог"""
    reason = (reason or "").strip()[:300]
    if not reason:
        return {"error": "укажите причину"}
    if uid in ADMIN_IDS or not get_user(uid):
        return {"error": "пользователь не найден" if not get_user(uid) else "владельцу предупреждение не выдать"}
    now = int(time.time())
    db_query("INSERT INTO user_warns (user_id, reason, admin_id, created_at) VALUES (?, ?, ?, ?)", (uid, reason, admin_id, now), commit=True)
    n = warn_count(uid)
    blocked = (db_query("SELECT COALESCE(blocked, 0) FROM users WHERE user_id = ?", (uid,), fetchone=True) or [0])[0]
    banned = n >= WARN_LIMIT and not blocked
    if banned:
        why = f"{n} предупреждения: " + "; ".join(w["reason"] for w in warns_of(uid))
        db_query("UPDATE users SET blocked = 1, block_reason = ?, blocked_at = ? WHERE user_id = ?", (why[:300], now, uid), commit=True)
        live_home.pop(uid, None)
        txt = (f"<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> <b>ваш аккаунт заблокирован</b>\n\n"
               f"это {n}-е предупреждение. причина: {html.escape(reason)}\n\nесли это ошибка — напишите в поддержку.")
    else:
        left = WARN_LIMIT - n
        txt = (f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>вам вынесено предупреждение</b> ({n} из {WARN_LIMIT})\n\n"
               f"причина: {html.escape(reason)}\n\n"
               + ("следующее предупреждение — блокировка аккаунта." if left == 1 else f"после ещё {left} предупреждений аккаунт будет заблокирован." if left > 1 else "аккаунт уже заблокирован."))
    sent = True
    try: await bot.send_message(uid, txt)
    except Exception: sent = False
    head = "<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> <b>блокировка за предупреждения</b>" if banned else "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>предупреждение</b>"
    await log_to_group(f"{head}\n\nадмин {admin_id} ({src}) → пользователь {uid}\nпредупреждение {n} из {WARN_LIMIT}\nпричина: {html.escape(reason)}"
                       + ("" if sent else "\n\nсообщение клиенту не дошло (бот заблокирован или не запущен)"), TOPIC_MAIN)
    return {"count": n, "banned": banned, "sent": sent}

async def unwarn(warn_id: int, admin_id: int, uid: int | None = None, src: str = "бот") -> dict:
    """снимает предупреждение. блокировку не снимает — это отдельная кнопка"""
    w = db_query("SELECT user_id, reason, revoked_at FROM user_warns WHERE id = ?", (warn_id,), fetchone=True)
    if not w or (uid is not None and w[0] != uid):
        return {"error": "предупреждение не найдено"}
    if w[2]:
        return {"error": "уже снято"}
    db_query("UPDATE user_warns SET revoked_at = ?, revoked_by = ? WHERE id = ?", (int(time.time()), admin_id, warn_id), commit=True)
    n = warn_count(w[0])
    try: await bot.send_message(w[0], f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> с вас снято предупреждение. сейчас: {n} из {WARN_LIMIT}.")
    except Exception: pass
    await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {admin_id} ({src}) снял предупреждение #{warn_id} с пользователя {w[0]} "
                       f"(было: {html.escape(w[1])}). осталось {n} из {WARN_LIMIT}", TOPIC_MAIN)
    return {"count": n, "uid": w[0]}

async def render_user_card(event, uid: int):
    u = db_query("SELECT user_id, username, balance, orders_count, stars_bought, referrer_id, referrals_count, total_spent, discount, created_at, last_roulette_spin, fast_buy, streak_count, bonus_spins, COALESCE(blocked, 0), block_reason, blocked_at FROM users WHERE user_id = ?", (uid,), fetchone=True)
    if not u:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_users_n_0", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(event, "пользователь не найден (возможно, аккаунт удален).", kb)
    (_, name, balance, orders_cnt, stars_bought, ref_id, refs_cnt, total_spent, discount, created, last_spin, fast_buy, streak, bonus, blocked, breason, bat) = u
    sold = db_query("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0), COALESCE(SUM(stars), 0), MAX(created_at) FROM transactions WHERE user_id = ?", (uid,), fetchone=True)
    topups = db_query("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM orders WHERE user_id = ? AND pay_type = 'topup' AND status = 'paid'", (uid,), fetchone=True)
    spins = db_query("SELECT COUNT(*) FROM roulette_history WHERE user_id = ?", (uid,), fetchone=True)[0]
    promos = [r[0] for r in db_query("SELECT code FROM promo_uses WHERE user_id = ?", (uid,), fetchall=True)]
    alert = get_price_alert(uid)
    ref_line = "нет"
    if ref_id:
        ru = get_user(ref_id)
        ref_line = f"{html.escape(_uname(ru[1] if ru else None))} (<code>{ref_id}</code>)"
    refs_income = sum(_referral_income_estimate(r[0]) for r in db_query("SELECT user_id FROM users WHERE referrer_id = ?", (uid,), fetchall=True))
    disc_txt = f"{discount:g}%{discount_until_text(uid)}" if discount else "нет"
    warns = warns_of(uid)
    lines = [
        f"<tg-emoji emoji-id='5323623654293023163'>🎭</tg-emoji> <b>{html.escape(_uname(name))}</b>  <code>{uid}</code>",
        f"<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> <b>заблокирован</b> {_fmt_dt(bat) if bat else ''}\nпричина: {html.escape(str(breason or 'не указана'))}" if blocked else None,
        (f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>предупреждения: {len(warns)} из {WARN_LIMIT}</b>\n" + "\n".join(f"· {_fmt_dt(w['ts'])} — {html.escape(w['reason'])} ({html.escape(w['by_name'])})" for w in warns)) if warns else None,
        (f"<tg-emoji emoji-id='5323495732987078635'>🎭</tg-emoji> роль в сервисе: <b>{ROLES[role_of(uid)][0]}</b>" if role_of(uid) else None),
        f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> запустил бота: {_fmt_dt(created) if created else '—'}",
        f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> баланс: <b>{balance:.2f} руб.</b>",
        f"<tg-emoji emoji-id='5323490746530050167'>❤️</tg-emoji> покупок звезд: <b>{sold[0]}</b> · {sold[2]} ⭐ на {sold[1]:.2f} руб." + (f" · последняя {_fmt_dt(sold[3])}" if sold[3] else ""),
        f"пополнений: {topups[0]} на {topups[1]:.2f} руб.",
        f"скидка: {disc_txt} · серия покупок: {streak or 0} дн. · бонусных спинов: {bonus or 0}",
        f"рулетка: спинов {spins}" + (f" · последний {_fmt_dt(last_spin)}" if last_spin else "") + f" · промокоды: {', '.join(html.escape(c) for c in promos) if promos else 'нет'}",
        f"быстрая покупка: {'вкл' if fast_buy else 'выкл'}" + (f" · оповещение о цене: ниже {alert[0]:.2f} руб." if alert else ""),
        "",
        f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> пришел по реферальной ссылке от: {ref_line}",
        f"привел друзей: <b>{refs_cnt or 0}</b>" + (f" · реф. доход: {refs_income:.2f} руб." if refs_cnt else ""),
    ]
    text = "\n".join(l for l in lines if l is not None)
    is_adm = uid in ADMIN_IDS
    viewer = getattr(getattr(event, "from_user", None), "id", None)
    rows = [[InlineKeyboardButton(text="заказы", callback_data=f"ucard_orders_{uid}_0", icon_custom_emoji_id="5323539670502518495"),
             InlineKeyboardButton(text=f"рефералы ({refs_cnt or 0})", callback_data=f"ucard_refs_{uid}", icon_custom_emoji_id="5323449209901326661")]]
    if can(viewer, "clients_manage"):
        rows += [[InlineKeyboardButton(text="выдать баланс", callback_data=f"ucard_bal_{uid}", icon_custom_emoji_id="5323467815699655644"),
                  InlineKeyboardButton(text="отправить подарок", callback_data=f"ucard_gift_{uid}", icon_custom_emoji_id="5323350541617637482")],
                 [InlineKeyboardButton(text="отправить сообщение", callback_data=f"ucard_msg_{uid}", icon_custom_emoji_id="5323305508885539743")]]
    if can(viewer, "roles") and not is_adm and uid != viewer:
        r_now = role_of(uid)
        rows.append([InlineKeyboardButton(text=f"роль в сервисе: {ROLES[r_now][0] if r_now else 'нет'}", callback_data=f"ucard_role_{uid}", icon_custom_emoji_id="5323623654293023163")])
    if not is_adm and can(viewer, "clients_manage") and (not role_of(uid) or can(viewer, "roles")):
        rows.append([InlineKeyboardButton(text=f"предупреждение ({len(warns)}/{WARN_LIMIT})", callback_data=f"ucard_warn_{uid}", icon_custom_emoji_id="5323479888852727676"),
                     *([InlineKeyboardButton(text="снять предупреждение", callback_data=f"ucard_warns_{uid}", icon_custom_emoji_id="5323615283401763691")] if warns else [])])
    if not is_adm and can(viewer, "clients_manage"):
        rows.append([InlineKeyboardButton(text="разблокировать" if blocked else "заблокировать", callback_data=f"ucard_{'unblock' if blocked else 'block'}_{uid}", icon_custom_emoji_id="5323780888750763308"),
                     *([InlineKeyboardButton(text="удалить аккаунт", callback_data=f"ucard_del_{uid}", icon_custom_emoji_id="5323780888750763308")] if can(viewer, "danger") else [])])
    if ref_id:
        rows.append([InlineKeyboardButton(text="карточка реферера", callback_data=f"ucard_{ref_id}", icon_custom_emoji_id="5323449209901326661")])
    rows.append([InlineKeyboardButton(text="к списку", callback_data="admin_users_n_0", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(event, text, InlineKeyboardMarkup(inline_keyboard=rows))

def _adm(callback) -> bool:
    return is_staff(callback.from_user.id)

@dp.callback_query(F.data.regexp(r"^ucard_\d+$"))
async def ucard_open(callback: types.CallbackQuery, state: FSMContext):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    await state.clear()
    await render_user_card(callback, int(callback.data.split("_")[1]))

@dp.callback_query(F.data.regexp(r"^ucard_orders_\d+_\d+$"))
async def ucard_orders(callback: types.CallbackQuery):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    _, _, uid, page = callback.data.split("_")
    uid, page = int(uid), int(page)
    items = build_order_history(uid)
    pages = max(1, -(-len(items) // ORDERS_PER_PAGE))
    page = min(page, pages - 1)
    chunk = items[page * ORDERS_PER_PAGE:(page + 1) * ORDERS_PER_PAGE]
    u = get_user(uid)
    head = (f"<tg-emoji emoji-id='5323539670502518495'>✉</tg-emoji> <b>заказы: {html.escape(_uname(u[1] if u else None))}</b> (<code>{uid}</code>), стр. {page + 1} из {pages}\n"
            f"всего: {len(items)}\n\n")
    body = "\n\n".join(_order_text(i) for i in chunk) if chunk else "заказов нет."
    nav = []
    if page > 0: nav.append(InlineKeyboardButton(text="назад", callback_data=f"ucard_orders_{uid}_{page - 1}", icon_custom_emoji_id="5323458882167676451"))
    if page < pages - 1: nav.append(InlineKeyboardButton(text="вперед", callback_data=f"ucard_orders_{uid}_{page + 1}", icon_custom_emoji_id="5323458882167676451"))
    rows = ([nav] if nav else []) + [[InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]]
    await render_screen(callback, head + body, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^ucard_refs_\d+$"))
async def ucard_refs(callback: types.CallbackQuery):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    refs = db_query("SELECT user_id, username, orders_count, stars_bought, created_at FROM users WHERE referrer_id = ? ORDER BY created_at DESC LIMIT 30", (uid,), fetchall=True)
    total = db_query("SELECT COUNT(*) FROM users WHERE referrer_id = ?", (uid,), fetchone=True)[0]
    lines, income = [], 0.0
    for r_uid, r_name, r_orders, r_stars, r_created in refs:
        inc = _referral_income_estimate(r_uid)
        income += inc
        lines.append(f"{html.escape(_uname(r_name))} (<code>{r_uid}</code>) · с {_fmt_dt(r_created)[:10] if r_created else '—'} · {r_orders} зак., {r_stars} ⭐ · бонус {inc:.2f} руб.")
    u = get_user(uid)
    text = (f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>рефералы: {html.escape(_uname(u[1] if u else None))}</b> (<code>{uid}</code>)\n"
            f"всего привел: {total}" + (f" (показаны последние 30) · бонус ≈ {income:.2f} руб." if total else "") + "\n\n"
            + ("\n".join(lines) if lines else "рефералов нет.")
            + f"\n\n<i>бонус — оценка: {ref_pcts(uid)[0]:g}% с первой покупки реферала и {ref_pcts(uid)[1]:g}% с остальных.</i>")
    rows = [[InlineKeyboardButton(text=f"{_uname(r[1])[:24]}", callback_data=f"ucard_{r[0]}")] for r in refs[:8]]
    rows.append([InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(callback, text, InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^ucard_bal_\d+$"))
async def ucard_balance(callback: types.CallbackQuery, state: FSMContext):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    await state.update_data(add_balance_target=uid)
    await state.set_state(AdminStates.add_balance_amount)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"введите сумму для начисления пользователю <code>{uid}</code> в рублях (можно с минусом для списания):", kb)

@dp.callback_query(F.data.regexp(r"^ucard_gift_\d+$"))
async def ucard_gift(callback: types.CallbackQuery, state: FSMContext):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    await state.update_data(gift_user_id=uid)
    await state.set_state(AdminStates.gift_text)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"введите текст, который будет прикреплен к подарку для <code>{uid}</code>:", kb)

@dp.callback_query(F.data.regexp(r"^ucard_msg_\d+$"))
async def ucard_message(callback: types.CallbackQuery, state: FSMContext):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    await state.update_data(msg_target=uid)
    await state.set_state(AdminStates.user_msg)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"отправьте сообщение для <code>{uid}</code> — текст, фото, видео или файл, оно уйдет пользователю как есть:", kb)

@dp.message(AdminStates.user_msg)
async def ucard_message_send(message: types.Message, state: FSMContext):
    data = await state.get_data()
    uid = data.get("msg_target")
    await state.clear()
    try:
        await bot.copy_message(chat_id=uid, from_chat_id=message.chat.id, message_id=message.message_id)
        await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {message.from_user.id} отправил сообщение пользователю {uid}", TOPIC_MAIN)
        note = "<tg-emoji emoji-id='5323791918226781408'>❤️</tg-emoji> сообщение отправлено."
    except Exception as e:
        note = f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> не удалось отправить: {html.escape(str(e)[:150])}"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(message, note, kb)

@dp.callback_query(F.data.regexp(r"^ucard_block_\d+$"))
async def ucard_block(callback: types.CallbackQuery, state: FSMContext):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    if uid in ADMIN_IDS:
        return await callback.answer("админа заблокировать нельзя", show_alert=True)
    await state.update_data(block_target=uid)
    await state.set_state(AdminStates.user_block_reason)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"введите причину блокировки <code>{uid}</code> — она будет показана пользователю:", kb)

@dp.message(AdminStates.user_block_reason)
async def ucard_block_reason(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    data = await state.get_data()
    uid = data.get("block_target")
    reason = (message.text or "").strip()[:200]
    if not reason:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "причина не может быть пустой, введите текстом:", kb)
    await state.clear()
    db_query("UPDATE users SET blocked = 1, block_reason = ?, blocked_at = ? WHERE user_id = ?", (reason, int(time.time()), uid), commit=True)
    live_home.pop(uid, None)
    try: await bot.send_message(uid, f"<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> ваш аккаунт заблокирован.\nпричина: {html.escape(reason)}\n\nесли это ошибка — напишите в поддержку.")
    except Exception: pass
    await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> админ {message.from_user.id} заблокировал пользователя {uid}. причина: {html.escape(reason)}", TOPIC_MAIN)
    await render_user_card(message, uid)

@dp.callback_query(F.data.regexp(r"^ucard_warn_\d+$"))
async def ucard_warn(callback: types.CallbackQuery, state: FSMContext):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    if uid in ADMIN_IDS or (role_of(uid) and not can(callback.from_user.id, "roles")):
        return await callback.answer("сотруднику предупреждение может выдать только владелец", show_alert=True)
    n = warn_count(uid)
    await state.update_data(warn_target=uid)
    await state.set_state(AdminStates.user_warn_reason)
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    tail = "<b>это будет последнее — аккаунт сразу заблокируется.</b>" if n + 1 >= WARN_LIMIT else f"после {WARN_LIMIT} предупреждений аккаунт блокируется автоматически."
    await render_screen(callback, f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> предупреждение <code>{uid}</code> — сейчас {n} из {WARN_LIMIT}.\n{tail}\n\nвведите причину — её увидит пользователь:", kb)

@dp.message(AdminStates.user_warn_reason)
async def ucard_warn_reason(message: types.Message, state: FSMContext):
    try: await message.delete()
    except Exception: pass
    uid = (await state.get_data()).get("warn_target")
    reason = (message.text or "").strip()
    if not reason:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "причина не может быть пустой, введите текстом:", kb)
    await state.clear()
    r = await warn_user(uid, reason, message.from_user.id, "бот")
    if r.get("error"):
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> {html.escape(r['error'])}", kb)
    await render_user_card(message, uid)

@dp.callback_query(F.data.regexp(r"^ucard_warns_\d+$"))
async def ucard_warns(callback: types.CallbackQuery):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    ws = warns_of(uid)
    if not ws:
        return await render_user_card(callback, uid)
    rows = [[InlineKeyboardButton(text=f"снять: {datetime.datetime.fromtimestamp(w['ts'], MSK).strftime('%d.%m')} · {w['reason'][:30]}", callback_data=f"ucard_unwarn_{w['id']}", icon_custom_emoji_id="5323615283401763691")] for w in ws]
    rows.append([InlineKeyboardButton(text="к пользователю", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")])
    await render_screen(callback, f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> какое предупреждение снять? блокировка, если она есть, останется — снимите её отдельно.", InlineKeyboardMarkup(inline_keyboard=rows))

@dp.callback_query(F.data.regexp(r"^ucard_unwarn_\d+$"))
async def ucard_unwarn(callback: types.CallbackQuery):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    r = await unwarn(int(callback.data.split("_")[2]), callback.from_user.id)
    if r.get("error"):
        return await callback.answer(r["error"], show_alert=True)
    await callback.answer("предупреждение снято")
    await render_user_card(callback, r["uid"])

@dp.callback_query(F.data.regexp(r"^ucard_unblock_\d+$"))
async def ucard_unblock(callback: types.CallbackQuery):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    db_query("UPDATE users SET blocked = 0, block_reason = NULL, blocked_at = NULL WHERE user_id = ?", (uid,), commit=True)
    try: await bot.send_message(uid, "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> доступ к боту восстановлен. нажмите /start.")
    except Exception: pass
    await log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {callback.from_user.id} разблокировал пользователя {uid}", TOPIC_MAIN)
    await callback.answer("разблокирован")
    await render_user_card(callback, uid)

@dp.callback_query(F.data.regexp(r"^ucard_del_\d+$"))
async def ucard_delete_ask(callback: types.CallbackQuery):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    if uid in ADMIN_IDS:
        return await callback.answer("админа удалить нельзя", show_alert=True)
    u = get_user(uid)
    if not u:
        return await render_user_card(callback, uid)
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="да, удалить", callback_data=f"ucard_delyes_{uid}", style="danger", icon_custom_emoji_id="5323780888750763308")],
        [InlineKeyboardButton(text="отмена", callback_data=f"ucard_{uid}", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback,
        f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> <b>удалить аккаунт {html.escape(_uname(u[1]))}</b> (<code>{uid}</code>)?\n\n"
        f"будут стерты: профиль, баланс (<b>{u[2]:.2f} руб.</b> пропадут), скидка, серия, бонусные спины, оповещение о цене.\n"
        "история заказов и выдач остается в базе для учета и прибыли. рефералы пользователя останутся, но потеряют привязку к нему.\n"
        "<i>после удаления он сможет запустить бота заново как новый пользователь. чтобы не пускать — используйте блокировку.</i>", kb)

@dp.callback_query(F.data.regexp(r"^ucard_delyes_\d+$"))
async def ucard_delete_do(callback: types.CallbackQuery):
    if not _adm(callback): return await callback.answer("нет доступа", show_alert=True)
    uid = int(callback.data.split("_")[2])
    if uid in ADMIN_IDS:
        return await callback.answer("админа удалить нельзя", show_alert=True)
    u = get_user(uid)
    db_query("UPDATE users SET referrer_id = NULL WHERE referrer_id = ?", (uid,), commit=True)
    for tbl in ("users", "price_alerts", "reminders", "suspicious_seen", "live_home"):
        col = "chat_id" if tbl == "live_home" else "user_id"
        db_query(f"DELETE FROM {tbl} WHERE {col} = ?", (uid,), commit=True)
    live_home.pop(uid, None)
    await log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> админ {callback.from_user.id} удалил аккаунт пользователя {uid} ({html.escape(_uname(u[1] if u else None))}, баланс {u[2] if u else 0:.2f} руб.)", TOPIC_MAIN)
    await callback.answer("аккаунт удален")
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="к списку", callback_data="admin_users_n_0", icon_custom_emoji_id="5323458882167676451")]])
    await render_screen(callback, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> аккаунт <code>{uid}</code> удален.", kb)

async def ticket_chat_open(message: types.Message, state: FSMContext) -> bool:
    if message.from_user is None or message.from_user.id in ADMIN_IDS:
        return False
    if await state.get_state() is not None:
        return False
    return db_query("SELECT 1 FROM tickets WHERE user_id = ? AND status = 'open'", (message.from_user.id,), fetchone=True) is not None

@dp.message(ticket_chat_open, F.text, ~F.text.startswith("/"))
async def ticket_chat_text(message: types.Message):
    text = message.text.strip()
    if not text:
        return
    if len(text) > 1000:
        return await message.answer("<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> сообщение длиннее 1000 символов — разбейте на несколько.")
    try:
        await ticket_send_user(message.from_user.id, text)
    except TicketError as e:
        await message.answer(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> {html.escape(str(e))}")

# --- БЫСТРАЯ ПОКУПКА (число в чат → счёт СБП; админам всегда) ---

# ---------------------------------------------------------------- курс закупки TON (26.10.2026)
# владелец покупает TON за рубли дороже рыночного курса (рынок ≈ 98 ₽, обменники 104–107 ₽). после каждого пополнения кошелька бот спрашивает,
# по какому курсу куплено, и ведёт средний курс по остатку (скользящее среднее: пополнение пересчитывает, выдачи не меняют).
# по нему считается ТОЛЬКО себестоимость и прибыль (star_costs, API-партнёры); цены для клиентов — по рыночному курсу, как раньше (решение владельца).

COST_RATE_FLOAT = 1   # 06.11.2026, владелец: курс закупки плавает вместе с рынком — рынок сейчас × (1 + средняя переплата обменнику). 0 — фиксированный средний, как раньше

def cost_prem(asset: str = "TON") -> float | None:
    """средняя переплата обменнику по остатку на кошельке (доля: 0.034 = +3,4% к рынку на момент покупки) или None — не считалась"""
    v = _setting(("usdt" if asset == "USDT" else "ton") + "_cost_prem")
    try:
        return max(-0.3, min(0.5, float(v))) if v not in (None, "") else None
    except ValueError:
        return None

def _float_rate(asset: str, market: float | None) -> float | None:
    if not COST_RATE_FLOAT:
        return None
    p = cost_prem(asset)
    m = market or float(_setting("last_usdt_rub" if asset == "USDT" else "last_ton_rub", 0) or 0)
    return m * (1 + p) if p is not None and m > 0 else None

def ton_cost_rate(market: float | None = None) -> float | None:
    """курс закупки TON (₽ за 1 TON) или None — ещё не указан (тогда по рыночному курсу).
    с 06.11.2026 — рыночный курс сейчас + средняя переплата обменнику (cost_prem): TON дешевеет — дешевеет и закупка.
    фиксированный средний (рубли / TON по остатку) остался в settings.ton_cost_rate — для COST_RATE_FLOAT = 0"""
    f = _float_rate("TON", market)
    if f:
        return f
    try:
        v = float(_setting("ton_cost_rate") or 0)
    except ValueError:
        v = 0.0
    return v if v > 0 else None

def asset_cost_rate(asset: str) -> float | None:
    """средний курс закупки TON или USDT (пополнения кошелька в USDT — с 02.11.2026, ведутся в ton_lots с asset = 'USDT')"""
    return usdt_cost_rate() if asset == "USDT" else ton_cost_rate()

async def asset_market(asset: str) -> float:
    return await usdt_rub_market() if asset == "USDT" else await get_ton_rub()

async def cost_rate_rub() -> float:
    """курс TON «как в цене»: рынок + средняя переплата обменнику (плавающий), иначе фиксированный средний, иначе рынок.
    по нему — цены клиентам, вывод реф. бонуса и себестоимость «как в цене» (cost_mkt_rub). прибыль — по hist_rate (11.11.2026)"""
    m = await get_ton_rub()
    return ton_cost_rate(m) or m

# ---------------------------------------------------------------- прибыль по курсу закупки и курсовая разница (11.11.2026)
# владелец: «купил TON по 95, он вырос до 101 — я же заработал?». да: цена клиенту идёт за рынком, а TON на кошельке куплен дешевле.
# себестоимость выдачи (star_costs.cost_rub → вся чистая прибыль) теперь по курсу, по которому реально куплено то, что лежит на кошельке
# (средний по остатку: settings.ton_cost_rate / usdt_cost_rate), а «как в цене» (рынок + переплата) пишется рядом в cost_mkt_rub.
# разница — курсовая: TON подорожал после покупки → плюс к прибыли, подешевел → минус. до FX_FROM «как в цене» не записывалось.
# запас на кошельке (ещё не потрачен) в прибыль не входит — показывается рядом «по курсу сейчас» (wallet_paper).

FX_FROM = 1793964567   # 06.11.2026 14:29 мск: с этого момента себестоимость писалась по плавающему курсу; fx_backfill пересчитал её по курсу закупки

def hist_rate(asset: str = "TON") -> float | None:
    """курс, по которому РЕАЛЬНО куплено то, что лежит на кошельке (средний по остатку: пополнение пересчитывает, выдачи не меняют).
    по нему — себестоимость и прибыль. None — курс ещё ни разу не указан"""
    try:
        v = float(_setting("usdt_cost_rate" if asset == "USDT" else "ton_cost_rate") or 0)
    except ValueError:
        v = 0.0
    return v if v > 0 else None

async def hist_rate_rub(asset: str = "TON") -> float:
    """курс закупки для себестоимости; не указан — рыночный"""
    return hist_rate(asset) or await asset_market(asset)

async def cost_parts(ton: float = 0.0, usdt: float = 0.0) -> dict:
    """себестоимость выдачи: cost — по курсу закупки (идёт в прибыль), mkt — по курсу «как в цене» (рынок + переплата, так считается цена клиенту).
    mkt − cost — курсовая разница этой выдачи. ton — TON (с комиссией сети; у оплаты в USDT — газ), usdt — USDT"""
    tr, tm = await hist_rate_rub("TON"), await cost_rate_rub()
    ur = um = 0.0
    if usdt:
        ur, um = await hist_rate_rub("USDT"), await usdt_rate_rub()
    return {"ton": ton, "usdt": usdt or None, "rate": tr, "usdt_rate": ur or None, "ton_market": tm, "usdt_market": um,
            "cost": ton * tr + usdt * ur, "mkt": ton * tm + usdt * um}

def insert_star_cost(stars: int, c: dict, free: bool = False) -> int:
    return db_insert("INSERT INTO star_costs (stars, cost_rub, created_at, free, usdt, ton, rate, usdt_rate, cost_mkt_rub) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (stars, c["cost"], int(time.time()), int(free), c["usdt"], c["ton"], c["rate"], c["usdt_rate"], c["mkt"]))

def fx_gain(since: int = 0, until: int | None = None) -> float:
    """курсовая разница, вошедшая в чистую прибыль за период: выдачи (и подарки бота) из TON/USDT, купленного дешевле (+) или дороже (−),
    чем он стоил «как в цене» в момент выдачи. до FX_FROM не считается — там «как в цене» не записывалось"""
    until = until if until is not None else 1 << 40
    a = db_query("SELECT COALESCE(SUM(cost_mkt_rub - cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0 "
                 "AND cost_mkt_rub IS NOT NULL", (since, until), fetchone=True)[0] or 0.0
    g = 0.0
    if gifts_in_profit():
        g = db_query("SELECT COALESCE(SUM(cost_mkt_rub - cost_rub), 0) FROM gift_costs WHERE created_at >= ? AND created_at < ? AND cost_mkt_rub IS NOT NULL",
                     (since, until), fetchone=True)[0] or 0.0
    return float(a) + float(g)

async def wallet_paper() -> dict:
    """запас на кошельке: по чём куплен и сколько стоит по курсу «как в цене» сейчас. paper — переоценка в рублях;
    в прибыль не входит, пока не потрачен (TON может и откатиться)"""
    try:
        ton = max(0.0, float(_setting("last_wallet_ton", 0) or 0))
        usdt = max(0.0, float(_setting("last_wallet_usdt", 0) or 0))
        th, uh = hist_rate("TON"), hist_rate("USDT")
        tm = await cost_rate_rub()
        um = await usdt_rate_rub() if usdt > 0 else 0.0
        paper = (ton * (tm - th) if th and tm else 0.0) + (usdt * (um - uh) if uh and um and usdt > 0 else 0.0)
        return {"ton": round(ton, 4), "usdt": round(usdt, 2), "ton_hist": th, "ton_now": tm, "usdt_hist": uh, "usdt_now": um, "paper": round(paper, 2)}
    except Exception as e:
        logging.warning(f"wallet_paper: {e}")
        return {"ton": 0, "usdt": 0, "ton_hist": None, "ton_now": None, "usdt_hist": None, "usdt_now": None, "paper": 0.0}

def recost_after_lot(lot: dict) -> int:
    """пополнение получило курс позже, чем прошли продажи (владелец ответил не сразу): выдачи от этого пополнения до следующего учтённого
    пересчитываем по новому среднему — они тратили уже смешанный остаток. возвращает число пересчитанных строк"""
    asset = lot["asset"]
    new = hist_rate(asset)
    if not new:
        return 0
    nxt = db_query("SELECT MIN(ts) FROM ton_lots WHERE COALESCE(asset, 'TON') = ? AND status = 'set' AND ts > ?", (asset, lot["ts"]), fetchone=True)
    end = nxt[0] if nxt and nxt[0] else 1 << 40
    col, rcol = ("usdt", "usdt_rate") if asset == "USDT" else ("ton", "rate")
    n = db_query(f"SELECT COUNT(*) FROM star_costs WHERE created_at >= ? AND created_at < ? AND {col} IS NOT NULL AND {rcol} IS NOT NULL AND ABS({rcol} - ?) > 0.0001",
                 (lot["ts"], end, new), fetchone=True)[0]
    if n:
        db_query(f"UPDATE star_costs SET cost_rub = cost_rub + {col} * (? - {rcol}), {rcol} = ? WHERE created_at >= ? AND created_at < ? "
                 f"AND {col} IS NOT NULL AND {rcol} IS NOT NULL", (new, new, lot["ts"], end), commit=True)
        logging.info(f"recost_after_lot: пополнение #{lot['id']} ({asset}) — {n} выдач пересчитаны по курсу закупки {new:.2f} ₽")
    return n

def _lot_rate_at(asset: str, t: int) -> float | None:
    """средний курс закупки после последнего учтённого пополнения до момента t"""
    r = db_query("SELECT avg_after FROM ton_lots WHERE COALESCE(asset, 'TON') = ? AND status = 'set' AND avg_after > 0 AND ts <= ? ORDER BY ts DESC LIMIT 1",
                 (asset, t), fetchone=True)
    return float(r[0]) if r else None

async def _wallet_out_msgs(since: int) -> list | None:
    """исходящие сообщения кошелька не старше since (toncenter, постранично): [(utime, out_msg)]; None — сеть не ответила"""
    out, lt, hsh = [], None, None
    headers = {"X-API-Key": TONCENTER_API_KEY} if TONCENTER_API_KEY else {}
    try:
        async with aiohttp.ClientSession() as session:
            for _ in range(60):
                params = {"address": WALLET_ADDRESS, "limit": 100, "archival": "true"}
                if lt:
                    params.update(lt=lt, hash=hsh)
                await tc_pace()
                async with session.get("https://toncenter.com/api/v2/getTransactions", params=params, headers=headers, timeout=aiohttp.ClientTimeout(total=20)) as resp:
                    data = await resp.json()
                if not data.get("ok"):
                    return None
                res = data.get("result") or []
                if lt and res:
                    res = res[1:]   # с lt/hash toncenter отдаёт и саму эту транзакцию
                if not res:
                    break
                for t in res:
                    out += [(int(t["utime"]), m) for m in t.get("out_msgs") or []]
                lt, hsh = res[-1]["transaction_id"]["lt"], res[-1]["transaction_id"]["hash"]
                if int(res[-1]["utime"]) < since:
                    break
    except Exception as e:
        logging.warning(f"_wallet_out_msgs: {e}")
        return None
    return out

async def fx_backfill():
    """один раз (11.11.2026): выдачи с FX_FROM (06.11 14:29 мск), записанные по плавающему курсу, пересчитываем по курсу закупки на тот момент.
    TON — по переводу в сети (точно, без оценок), старая сумма остаётся в cost_mkt_rub. подарки — тем же отношением курсов, что у ближайшей выдачи"""
    if _setting("fx_backfilled") or not WALLET_ADDRESS:
        return
    rows = db_query("SELECT id, stars, cost_rub, created_at, usdt, COALESCE(free, 0) FROM star_costs WHERE created_at >= ? AND cost_mkt_rub IS NULL ORDER BY created_at", (FX_FROM,), fetchall=True) or []
    grows = db_query("SELECT id, cost_rub, created_at FROM gift_costs WHERE created_at >= ? AND cost_mkt_rub IS NULL", (FX_FROM,), fetchall=True) or []
    chain = await _wallet_out_msgs(min(r[3] for r in rows) - 900) if rows else []
    if chain is None:
        return   # toncenter не ответил — попробуем при следующем запуске
    fee = await get_network_fee_ton()
    used, ok, miss, delta, implied = set(), 0, 0, 0.0, []
    for rid, n, old, t, usdt, free in rows:
        tr = _lot_rate_at("TON", t)
        if usdt is not None:
            ur = _lot_rate_at("USDT", t)
            if tr and ur:
                new = usdt * ur + USDT_GAS_EST_TON * tr
                db_query("UPDATE star_costs SET cost_mkt_rub = cost_rub, cost_rub = ?, ton = ?, rate = ?, usdt_rate = ? WHERE id = ?", (new, USDT_GAS_EST_TON, tr, ur, rid), commit=True)
                ok += 1; delta += 0 if free else new - old   # пополнения звёзд бота владельцем (free) в прибыль не входят
            else:
                db_query("UPDATE star_costs SET cost_mkt_rub = cost_rub WHERE id = ?", (rid,), commit=True); miss += 1
            continue
        key = f"{int(n)} Telegram Stars" if n else "Telegram Premium"
        cands = [(abs(t - u), i) for i, (u, m) in enumerate(chain) if i not in used and t - 900 <= u <= t + 60 and str(m.get("message") or "").startswith(key)]
        if not cands or not tr:
            db_query("UPDATE star_costs SET cost_mkt_rub = cost_rub WHERE id = ?", (rid,), commit=True); miss += 1
            continue
        i = min(cands)[1]
        used.add(i)
        ton = int(chain[i][1].get("value") or 0) / 1e9 + fee
        new = ton * tr
        implied.append((t, old / ton if ton > 0 else 0))
        db_query("UPDATE star_costs SET cost_mkt_rub = cost_rub, cost_rub = ?, ton = ?, rate = ? WHERE id = ?", (new, ton, tr, rid), commit=True)
        ok += 1; delta += 0 if free else new - old
    gd = 0.0
    for gid, old, t in grows:
        tr = _lot_rate_at("TON", t)
        near = min(implied, key=lambda x: abs(x[0] - t)) if implied else None
        if tr and near and near[1] > 0:
            new = round(old * tr / near[1], 4)
            db_query("UPDATE gift_costs SET cost_mkt_rub = cost_rub, cost_rub = ? WHERE id = ?", (new, gid), commit=True)
            gd += new - old
        else:
            db_query("UPDATE gift_costs SET cost_mkt_rub = cost_rub WHERE id = ?", (gid,), commit=True)
    _set_setting("fx_backfilled", "1")
    msg = (f"себестоимость выдач с 06.11 (14:29 мск) пересчитана по курсу, по которому куплен TON/USDT: {ok} выдач, без пары в сети — {miss}; "
           f"себестоимость {delta:+.2f} ₽, подарки {gd:+.2f} ₽ → чистая прибыль за это время {-(delta + gd):+.2f} ₽")
    logging.info("fx_backfill: " + msg)
    if ok or grows:
        await log_to_group(f"<tg-emoji emoji-id='5323266149805240687'>⚽️</tg-emoji> {msg}", TOPIC_MAIN)

def fx_rub(v: float) -> str:
    """курсовая разница для текста: «+12 ₽» / «−7 ₽»"""
    return ("+" if v >= 0 else "−") + f"{abs(v):,.0f}".replace(",", " ") + " ₽"

def _ton_lot(lot_id: int):
    r = db_query("SELECT id, ts, ton, bal_before, market, rate, status, msg_id, kind, COALESCE(asset, 'TON') FROM ton_lots WHERE id = ?", (lot_id,), fetchone=True)
    return dict(zip(("id", "ts", "ton", "bal_before", "market", "rate", "status", "msg_id", "kind", "asset"), r)) if r else None

def ton_lot_apply(lot_id: int, rate: float | None) -> float | None:
    """записать курс пополнения и пересчитать средний. rate=None — «не учитывать» (средний не меняется). возвращает новый средний"""
    lot = _ton_lot(lot_id)
    if not lot:
        return ton_cost_rate()
    asset = lot["asset"]
    key = "usdt_cost_rate" if asset == "USDT" else "ton_cost_rate"
    if lot["status"] != "pending":
        return asset_cost_rate(asset)
    old = asset_cost_rate(asset) or lot["market"]
    try:
        old = float(_setting(key) or 0) or old   # фиксированный средний (не плавающий)
    except ValueError:
        pass
    if rate is None:
        db_query("UPDATE ton_lots SET status = 'skipped', answered_at = ? WHERE id = ?", (int(time.time()), lot_id), commit=True)
        if lot["kind"] == "initial" and not asset_cost_rate(asset):
            _set_setting(key, round(old, 4))
            _set_setting(("usdt" if asset == "USDT" else "ton") + "_cost_prem", 0)
        return asset_cost_rate(asset)
    before = max(0.0, float(lot["bal_before"] or 0))
    avg = (before * old + lot["ton"] * rate) / (before + lot["ton"]) if before + lot["ton"] > 0 else rate
    # переплата обменнику этого пополнения к рынку на момент покупки → средняя по остатку (так же взвешенно, как курс)
    lp = rate / lot["market"] - 1 if lot["market"] else 0.0
    op = cost_prem(asset)
    prem = lp if op is None or before + lot["ton"] <= 0 else (before * op + lot["ton"] * lp) / (before + lot["ton"])
    db_query("UPDATE ton_lots SET status = 'set', rate = ?, avg_after = ?, answered_at = ? WHERE id = ?", (rate, avg, int(time.time()), lot_id), commit=True)
    _set_setting(key, round(avg, 4))
    _set_setting(("usdt" if asset == "USDT" else "ton") + "_cost_prem", round(prem, 6))
    try:
        recost_after_lot(lot)   # выдачи, прошедшие до ответа, — по новому курсу закупки (11.11.2026)
    except Exception as e:
        logging.error(f"recost_after_lot: {e}")
    return asset_cost_rate(asset) or avg

def cost_prem_init():
    """один раз (06.11.2026): средняя переплата обменнику по истории пополнений — тем же взвешиванием, что средний курс"""
    for asset in ("TON", "USDT"):
        key = ("usdt" if asset == "USDT" else "ton") + "_cost_prem"
        if _setting(key) not in (None, ""):
            continue
        prem = None
        for ton, bb, mk, rate, kind in db_query("SELECT ton, bal_before, market, rate, kind FROM ton_lots WHERE COALESCE(asset, 'TON') = ? AND status = 'set' "
                                                "AND rate > 0 AND market > 0 ORDER BY id", (asset,), fetchall=True) or []:
            lp, bb = rate / mk - 1, max(0.0, float(bb or 0))
            prem = lp if prem is None or bb + ton <= 0 else (bb * prem + ton * lp) / (bb + ton)
        if prem is not None:
            _set_setting(key, round(prem, 6))
            logging.info(f"cost_prem_init: {asset} переплата обменнику {prem * 100:+.2f}%")

async def ask_ton_rate(ton: float, bal_before: float, kind: str = "topup", asset: str = "TON"):
    """спросить владельца в личке, почём куплен TON (или USDT — asset). ответ — числом в ответ на сообщение или кнопкой"""
    if not ADMIN_IDS:
        return
    market = await asset_market(asset)
    lot_id = db_insert("INSERT INTO ton_lots (ts, ton, bal_before, market, status, kind, asset) VALUES (?, ?, ?, ?, 'pending', ?, ?)",
                       (int(time.time()), ton, bal_before, market, kind, asset))
    avg = hist_rate(asset)
    head = (f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> <b>кошелёк пополнен на {ton:.2f} {asset}</b>" if kind == "topup" else
            f"<tg-emoji emoji-id='5323266149805240687'>⚽️</tg-emoji> <b>сейчас на кошельке {ton:.2f} {asset}</b>")
    ask = (f"сколько рублей потратил на эти {ton:.2f} {asset}?" if kind == "topup" else f"сколько рублей стоили эти {ton:.2f} {asset}?")
    text = (head + f"\n\n{ask} <b>ответь на это сообщение суммой в рублях</b> (например <code>{math.ceil(ton * market * 1.05 / 10) * 10:.0f}</code>) — курс посчитаю сам.\n"
            f"по рынку это было бы ≈ {ton * market:,.0f} ₽ ({market:.2f} ₽ за {asset})".replace(",", " ") + (f" · средний курс закупки сейчас: {avg:.2f} ₽" if avg else "") +
            ("\n\n<i>по этому курсу считается себестоимость звёзд, оплаченных fragment в USDT, и расход в ДДС.</i>" if asset == "USDT" else
             "\n\n<i>по нему считается прибыль: TON подорожает после покупки — заработаешь и на курсе. цены клиентам — по рынку + твоя средняя переплата обменнику.</i>"))
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f"по рынку · {market:.2f} ₽", callback_data=f"admin_tonr_m_{lot_id}", icon_custom_emoji_id="5323300187421059466")],
        [InlineKeyboardButton(text="не учитывать (это не покупка)", callback_data=f"admin_tonr_s_{lot_id}", icon_custom_emoji_id="5323458882167676451")]])
    try:
        m = await _main_bot.send_message(ADMIN_IDS[0], text, reply_markup=kb)
        db_query("UPDATE ton_lots SET msg_id = ?, chat_id = ? WHERE id = ?", (m.message_id, ADMIN_IDS[0], lot_id), commit=True)
    except Exception as e:
        logging.error(f"ask_ton_rate: {e}")

def _ton_lot_by_msg(chat_id: int, msg_id: int):
    r = db_query("SELECT id FROM ton_lots WHERE chat_id = ? AND msg_id = ? AND status = 'pending'", (chat_id, msg_id), fetchone=True)
    return r[0] if r else None

async def _ton_rate_done(lot_id: int, rate: float | None, by: int, rub: float | None = None) -> str:
    lot = _ton_lot(lot_id)
    avg = ton_lot_apply(lot_id, rate)
    if rate is not None:
        rub = rub if rub is not None else rate * lot["ton"]
        db_query("UPDATE ton_lots SET rub = ?, answered_by = ? WHERE id = ?", (round(rub, 2), by, lot_id), commit=True)
    a = lot["asset"]
    what = ("не учитывается (не покупка)" if rate is None else
            f"за {rub:,.2f}".replace(",", " ").replace(".", ",") + f" ₽ → курс {rate:.2f}".replace(".", ",") + " ₽")
    hist = hist_rate(a) or avg
    in_price = (f" · в цене {avg:.2f} ₽ (рынок {lot['market']:.2f} ₽, переплата {cost_prem(a) * 100:+.1f}%)" if COST_RATE_FLOAT and cost_prem(a) is not None else f" (рынок {lot['market']:.2f} ₽)")
    await log_to_group(f"<tg-emoji emoji-id='5323300187421059466'>❤️</tg-emoji> курс закупки {a}: пополнение {lot['ton']:.2f} {a} {what} · "
                       f"на кошельке теперь в среднем по <b>{hist:.2f} ₽</b>{in_price} · указал {user_tag(by)}", TOPIC_MAIN)
    return (f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> записал: {lot['ton']:.2f} {a} {what}.\n"
            f"{a} на кошельке куплен в среднем по <b>{hist:.2f} ₽</b> — по нему считается прибыль{in_price}."
            + ("\nцена клиентам идёт за рынком: TON подорожает — продашь дороже, чем купил, и это пойдёт в прибыль (подешевеет — наоборот)." if COST_RATE_FLOAT and a == "TON" else ""))

@dp.callback_query(F.data.regexp(r"^admin_tonr_(m|s)_\d+$"))
async def admin_ton_rate_btn(callback: types.CallbackQuery):
    if callback.from_user.id not in ADMIN_IDS:
        return await callback.answer("нет доступа", show_alert=True)
    _, _, mode, lid = callback.data.split("_")
    lot = _ton_lot(int(lid))
    if not lot or lot["status"] != "pending":
        return await callback.answer("уже записано", show_alert=True)
    text = await _ton_rate_done(int(lid), lot["market"] if mode == "m" else None, callback.from_user.id)
    try:
        await callback.message.edit_text(text)
    except Exception:
        await callback.message.answer(text)
    await callback.answer()

@dp.message(lambda m: bool(m.text and m.reply_to_message and m.from_user and m.from_user.id in ADMIN_IDS and _ton_lot_by_msg(m.chat.id, m.reply_to_message.message_id)))
async def admin_ton_rate_reply(message: types.Message):
    lid = _ton_lot_by_msg(message.chat.id, message.reply_to_message.message_id)
    try:
        v = float(message.text.strip().replace(" ", "").replace("\u00a0", "").replace(",", ".").replace("₽", "").replace("руб", "").replace("р", ""))
    except ValueError:
        return await message.answer("<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> нужно число — сколько рублей потрачено, например <code>1500</code>. ответь на сообщение ещё раз.")
    lot = _ton_lot(lid)
    a = lot["asset"]
    lo, hi = lot["market"] * 0.7, lot["market"] * 1.5   # курс дальше этого от рынка — почти наверняка опечатка
    if v > 0 and lot["ton"] > 0 and lo <= v / lot["ton"] <= hi:
        rate, rub = v / lot["ton"], v                       # прислали сумму в рублях — курс считаем сами
    elif lo <= v <= hi and not (lo <= v / max(lot["ton"], 1e-9) <= hi):
        rate, rub = v, v * lot["ton"]                       # по старой привычке прислали курс за 1 TON
    else:
        return await message.answer(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> {v:g} ₽ за {lot['ton']:.2f} {a} — это {v / max(lot['ton'], 1e-9):.2f} ₽ за {a}, "
                                    f"слишком далеко от рынка ({lot['market']:.2f} ₽). проверь сумму и ответь ещё раз.")
    await message.answer(await _ton_rate_done(lid, rate, message.from_user.id, rub))

async def ton_rate_initial():
    """один раз: курс TON, который уже лежит на кошельке (стартовый средний). до ответа себестоимость — по рынку"""
    if ton_cost_rate() or db_query("SELECT 1 FROM ton_lots WHERE kind = 'initial' AND COALESCE(asset, 'TON') = 'TON'", fetchone=True) or not WALLET_ADDRESS:
        return
    bal = await get_ton_balance_raw(WALLET_ADDRESS)
    if bal and bal > 0.05:
        await ask_ton_rate(bal, 0.0, "initial")


@dp.message(F.text.isdigit())
async def handle_quick_number_input(message: types.Message, state: FSMContext):
    current_state = await state.get_state()
    if current_state is not None:
        return
        
    amount = parse_int(message.text, MIN_STARS, MAX_STARS)
    if amount is None:
        return
        
    user_id = message.from_user.id
    username = message.from_user.username
    
    # 1. админ (владелец из .env) — сразу счёт СБП на себя, без проверки «быстрой покупки» (раньше была бесплатная выдача)
    if user_id in ADMIN_IDS:
        if not username:
            return await message.answer("<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> для счёта на себя нужен @username в настройках Telegram.")
        return await start_fast_order(message, state, user_id, amount, f"@{username}")

    # 2. Если пишет обычный пользователь — проверяем, включена ли "Быстрая покупка"
    user = get_user(user_id)
    if not user:
        return
        
    fast_buy = user[11] if len(user) > 11 and user[11] else 0
    if not fast_buy:
        return
        
    if not username:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="в меню", callback_data="start_menu", icon_custom_emoji_id="5323458882167676451")]])
        return await render_screen(message, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> для использования быстрой покупки у вас должен быть установлен @username в настройках Telegram.", kb)

    await start_fast_order(message, state, user_id, amount, f"@{username}")

# --- история цен конкурентов ---

REACT_WINDOW = 6 * 3600  # за сколько после нашего изменения ищем реакцию конкурента (парсер раз в 3 ч)

def record_competitor_points():
    now = int(time.time())
    autos = load_auto_prices()
    for h in COMPETITORS:
        a = autos.get(h) or {}
        if not a.get("price"):
            continue
        last = db_query("SELECT price FROM price_points WHERE handle = ? ORDER BY ts DESC LIMIT 1", (h,), fetchone=True)
        if last is None or abs(last[0] - float(a["price"])) > 1e-6:
            db_query("INSERT OR REPLACE INTO price_points (handle, ts, price) VALUES (?, ?, ?)", (h, int(a.get("ts") or now), float(a["price"])), commit=True)

def _price_series(table: str, key, since: int) -> list:
    cond, args = ("handle = ?", (key,)) if key else ("1 = 1", ())
    prev = db_query(f"SELECT ts, price FROM {table} WHERE {cond} AND ts < ? ORDER BY ts DESC LIMIT 1", args + (since,), fetchone=True)
    rows = db_query(f"SELECT ts, price FROM {table} WHERE {cond} AND ts >= ? ORDER BY ts", args + (since,), fetchall=True) or []
    out = [{"ts": since, "price": prev[1]}] if prev else []
    return out + [{"ts": t, "price": p} for t, p in rows]

def price_history(days: int) -> dict:
    now = int(time.time())
    days = max(1, min(days, 365))
    since = now - days * 86400
    ours = _price_series("our_price_points", None, since)
    our_changes = [p["ts"] for p in ours if p["ts"] > since]
    bots = []
    for h in COMPETITORS:
        pts = _price_series("price_points", h, since)
        comp_changes = [p["ts"] for p in pts if p["ts"] > since]
        lags = []
        for t in our_changes:
            nxt = next((c for c in comp_changes if t < c <= t + REACT_WINDOW), None)
            if nxt is not None:
                lags.append(nxt - t)
        bots.append({"handle": h, "points": pts, "last": pts[-1]["price"] if pts else None, "changes": len(comp_changes),
                     "reacted": len(lags), "avg_lag": int(sum(lags) / len(lags)) if lags else None})
    return {"days": days, "since": since, "now": now, "ours": ours, "our_changes": len(our_changes),
            "window_h": REACT_WINDOW // 3600, "bots": bots}

# --- панель здоровья интеграций ---

API_LABELS = (("fragment", "fragment"), ("toncenter", "toncenter · кошелек"), ("yookassa", "ЮKassa"), ("platega", "Platega"))

def _api_item(key: str, label: str, now: int) -> dict:
    h = API_HEALTH.get(key)
    if not h:
        return {"key": key, "label": label, "state": "none", "text": "с последнего запуска проверок не было"}
    if h["ok"] is False:
        return {"key": key, "label": label, "state": "fail", "text": f"{h['err'] or 'ошибка'} · {_ago(now - h['ts'])} назад"}
    if now - h["ts"] > 1800:
        return {"key": key, "label": label, "state": "warn", "text": f"запросов не было {_ago(now - h['ts'])}"}
    return {"key": key, "label": label, "state": "ok", "text": f"ответ {_ago(now - h['ts'])} назад"}

def _parser_item(now: int) -> dict:
    autos = load_auto_prices()
    fresh = failing = last = 0
    for h in COMPETITORS:
        a = autos.get(h) or {}
        ts = a.get("ts") or 0
        if a.get("price") and now - ts < COMP_AUTO_FRESH_SEC:
            fresh += 1
        if (a.get("err_ts") or 0) > ts:
            failing += 1
        last = max(last, ts)
    n = len(COMPETITORS)
    state = "fail" if fresh == 0 else ("ok" if fresh == n and not failing else "warn")
    text = f"свежих цен {fresh} из {n}"
    if failing:
        text += f", сбой у {failing}"
    if last:
        text += f" · обновление {_ago(now - last)} назад"
    return {"key": "parser", "label": "парсер конкурентов", "state": state, "text": text}

def recent_errors(limit: int = 5) -> list:
    return [{"ts": int(t), "src": src, "text": txt} for t, src, txt in list(ERR_RING)[-limit:][::-1]]

def health_report(limit: int = 5) -> dict:
    now = int(time.time())
    items = [_api_item(k, lbl, now) for k, lbl in API_LABELS]
    if fragment_paused():
        for it in items:
            if it["key"] == "fragment":
                it["state"], it["text"] = "fail", "покупка звезд на паузе · " + it["text"]
    items.append(_parser_item(now))
    return {"items": items, "errors": recent_errors(limit),
            "errors_24h": sum(1 for e in ERR_RING if now - e[0] <= 86400), "ts": now}

# --- аномалии ---

ANOMALY_COOLDOWN = 6 * 3600
ANOMALY_TITLES = {"unpaid": "растут неоплаченные счета", "conv": "упала конверсия в оплату",
                  "errors": "много ошибок в боте", "delivery": "сбои выдачи звезд"}

def _unpaid_stats(t0: int, t1: int):
    row = db_query("SELECT COUNT(*), COALESCE(SUM(status = 'pending'), 0) FROM orders WHERE created_at >= ? AND created_at < ? AND user_id NOT IN " + NOT_ADMIN, (t0, t1), fetchone=True)
    return row[0] or 0, row[1] or 0

def _check_unpaid(now: int):
    rt, ru = _unpaid_stats(now - 7200, now - 1800)
    bt, bu = _unpaid_stats(now - 7 * 86400, now - 7200)
    if rt < 10 or bt < 30:
        return None
    rate, base = ru / rt, bu / bt
    if rate - base >= 0.25:
        return f"неоплаченных счетов за последние 2 ч: {ru} из {rt} ({rate:.0%}), обычно {base:.0%}"
    return None

def _conv_stats(t0: int, t1: int):
    buy = db_query("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = 'buy_open' AND ts >= ? AND ts < ? AND user_id NOT IN " + NOT_ADMIN, (t0, t1), fetchone=True)[0] or 0
    paid = db_query("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = 'paid' AND ts >= ? AND ts < ? AND user_id NOT IN " + NOT_ADMIN, (t0, t1), fetchone=True)[0] or 0
    return buy, paid

def _check_conv(now: int):
    rb, rp = _conv_stats(now - 86400, now)
    bb, bp = _conv_stats(now - 8 * 86400, now - 86400)
    if rb < 30 or bb < 100 or bp == 0:
        return None
    rate, base = rp / rb, bp / bb
    if rate < base * 0.5:
        return f"«открыл покупку → оплатил» за сутки: {rate:.0%} ({rp} из {rb}), обычно {base:.0%}"
    return None

def _check_errors(now: int):
    rows = [e for e in ERR_RING if now - e[0] <= 3600]
    if not rows:
        return None
    counts = {}
    for _, _, txt in rows:
        counts[txt[:120]] = counts.get(txt[:120], 0) + 1
    top, n = max(counts.items(), key=lambda kv: kv[1])
    if n >= 5:
        return f"одна и та же ошибка {n} раз за час: {top}"
    if len(rows) >= 15:
        return f"ошибок за час: {len(rows)}, последняя: {rows[-1][2]}"
    return None

def _check_delivery(now: int):
    n = db_query("SELECT COUNT(*) FROM fragment_attempts WHERE ok = 0 AND ts >= ?", (now - 3600,), fetchone=True)[0] or 0
    if n >= 3:
        return f"неудачных попыток выдачи fragment за час: {n}"
    return None

def _anomaly_fired(kind: str) -> bool:
    row = db_query("SELECT ts FROM anomaly_log WHERE kind = ? ORDER BY ts DESC LIMIT 1", (kind,), fetchone=True)
    return row is not None and time.time() - row[0] < ANOMALY_COOLDOWN

async def anomaly_scheduler():
    await asyncio.sleep(180)
    while True:
        try:
            now = int(time.time())
            checks = (("unpaid", _check_unpaid(now)),
                      ("errors", _check_errors(now)), ("delivery", _check_delivery(now)))
            for kind, text in checks:
                if text and not _anomaly_fired(kind):
                    db_query("INSERT INTO anomaly_log (kind, ts, text) VALUES (?, ?, ?)", (kind, now, text), commit=True)
                    await log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch <b>аномалия: {ANOMALY_TITLES[kind]}</b>\n{html.escape(text)}", TOPIC_MAIN)
        except Exception as e:
            logging.error(f"anomaly_scheduler error: {e}")
        await asyncio.sleep(600)

# --- тикеты поддержки: каждое обращение — отдельный топик в группе логов ---

class TicketError(Exception):
    pass

TICKET_MAX_PER_MIN = 5
TICKET_ICON = "5323305508885539743"

def _ticket_label(uid: int) -> str:
    row = db_query("SELECT username FROM users WHERE user_id = ?", (uid,), fetchone=True)
    name = (row[0] or "").lstrip("@") if row else ""
    base = f"@{name}" if re.fullmatch(r"[A-Za-z0-9_]{4,}", name) else f"id {uid}"
    return f"★ {base}" if is_plus(uid) else base   # ★ — клиент grace plus: приоритет в поддержке (видно в теме обращения и в списке)

def ticket_latest(uid: int):
    return db_query("SELECT id, thread_id, status FROM tickets WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid,), fetchone=True)

def _topic_gone(e: Exception) -> bool:
    s = str(e).lower()
    return "thread not found" in s or "topic_id_invalid" in s or "topic not found" in s

def _ticket_uname(uid: int) -> str:
    r = db_query("SELECT username FROM users WHERE user_id = ?", (uid,), fetchone=True)
    return r[0] if r and r[0] and str(r[0]).startswith("@") else ""

def _topic_name(label: str) -> str:
    return f"обращение · {label}"[:128]

TICKET_FIRST_REPLY = "агент поддержки уже увидел ваше сообщение и скоро ответит"
TICKET_CLOSED_TEXT = "обращение закрыто. если вопрос остался — напишите в поддержку ещё раз, откроем новое."

def _ticket_close(tid: int):
    db_query("UPDATE tickets SET status = 'closed', last_at = ? WHERE id = ?", (int(time.time()), tid), commit=True)

async def _ticket_open(uid: int, label: str, now: int):
    try:
        topic = await bot.create_forum_topic(LOG_GROUP_ID, _topic_name(label))
    except Exception as e:
        logging.error(f"ticket topic error: {e}")
        raise TicketError("не получилось открыть обращение, попробуйте позже")
    thread_id = topic.message_thread_id
    tid = db_insert("INSERT INTO tickets (user_id, thread_id, status, created_at, last_at) VALUES (?, ?, 'open', ?, ?)", (uid, thread_id, now, now))
    try:
        await bot.send_message(LOG_GROUP_ID, f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch новое обращение в поддержку{' — клиент grace plus, приоритет' if is_plus(uid) else ''}\n\n"
                               f"клиент: <a href=\"tg://user?id={uid}\">{html.escape(label)}</a>, id {uid}" + (f" ({_ticket_uname(uid)})" if _ticket_uname(uid) and _ticket_uname(uid).lower() != str(label).lower() else ""), message_thread_id=thread_id)
    except Exception as e:
        logging.error(f"ticket announce error: {e}")
    return tid, thread_id

async def ticket_send_user(uid: int, text: str):
    if not LOG_GROUP_ID:
        raise TicketError("поддержка временно недоступна")
    now = int(time.time())
    recent = db_query("SELECT COUNT(*) FROM ticket_msgs WHERE side = 'user' AND ts >= ? AND ticket_id IN (SELECT id FROM tickets WHERE user_id = ?)", (now - 60, uid), fetchone=True)[0]
    if recent >= TICKET_MAX_PER_MIN:
        raise TicketError("слишком часто, подождите минуту")
    row = db_query("SELECT id, thread_id FROM tickets WHERE user_id = ? AND status = 'open' ORDER BY id DESC LIMIT 1", (uid,), fetchone=True)
    label = _ticket_label(uid)
    line = f"<b>{html.escape(label)}</b>:\n{html.escape(text)}"
    if row is not None:
        tid, thread_id = row
        try:
            await bot.send_message(LOG_GROUP_ID, line, message_thread_id=thread_id)
        except Exception as e:
            if not _topic_gone(e):
                logging.error(f"ticket send error: {e}")
                raise TicketError("не получилось отправить, попробуйте позже")
            logging.info(f"ticket {tid}: топик удалён в группе, обращение закрыто")
            _ticket_close(tid)
            row = None
    first = row is None
    if first:
        tid, thread_id = await _ticket_open(uid, label, now)
        try:
            await bot.send_message(LOG_GROUP_ID, line, message_thread_id=thread_id)
        except Exception as e:
            logging.error(f"ticket send error: {e}")
            _ticket_close(tid)
            raise TicketError("не получилось отправить, попробуйте позже")
    db_query("INSERT INTO ticket_msgs (ticket_id, side, text, ts) VALUES (?, 'user', ?, ?)", (tid, text, now), commit=True)
    db_query("UPDATE tickets SET last_at = ? WHERE id = ?", (now, tid), commit=True)
    if first:
        db_query("INSERT INTO ticket_msgs (ticket_id, side, text, ts) VALUES (?, 'support', ?, ?)", (tid, TICKET_FIRST_REPLY, now), commit=True)
        try:
            await bot.send_message(uid, f"<tg-emoji emoji-id='{TICKET_ICON}'>🌬</tg-emoji> {TICKET_FIRST_REPLY}" + (" — у вас grace plus, обращение в приоритете" if is_plus(uid) else ""))
        except Exception as e:
            logging.error(f"ticket first reply error: {e}")

@dp.message(F.message_thread_id.is_not(None))
async def ticket_admin_reply(message: types.Message):
    if not LOG_GROUP_ID or str(message.chat.id) != str(LOG_GROUP_ID):
        return
    if message.from_user is None or not can(message.from_user.id, "support"):
        return
    row = db_query("SELECT id, user_id FROM tickets WHERE thread_id = ? AND status = 'open'", (message.message_thread_id,), fetchone=True)
    text = (message.text or "").strip()
    if row is None or not text:
        return
    tid, uid = row
    now = int(time.time())
    if text.lower() == "/закрыть":
        _ticket_close(tid)
        await bot.send_message(LOG_GROUP_ID, "обращение закрыто, клиент может открыть новое", message_thread_id=message.message_thread_id)
        try:
            await bot.send_message(uid, f"<tg-emoji emoji-id='{TICKET_ICON}'>🌬</tg-emoji> {TICKET_CLOSED_TEXT}")
        except Exception as e:
            logging.error(f"ticket close notify error: {e}")
        return
    db_query("INSERT INTO ticket_msgs (ticket_id, side, text, ts) VALUES (?, 'support', ?, ?)", (tid, text, now), commit=True)
    db_query("UPDATE tickets SET last_at = ? WHERE id = ?", (now, tid), commit=True)
    try:
        await bot.send_message(uid, f"<tg-emoji emoji-id='{TICKET_ICON}'>🌬</tg-emoji> поддержка:\n{html.escape(text)}")
    except Exception as e:
        logging.error(f"ticket deliver error: {e}")
        await bot.send_message(LOG_GROUP_ID, "не доставлено: клиент не получил сообщение (возможно, заблокировал бота)", message_thread_id=message.message_thread_id)

async def ticket_close_admin(tid: int):
    row = db_query("SELECT user_id, thread_id, status FROM tickets WHERE id = ?", (tid,), fetchone=True)
    if row is None:
        raise TicketError("обращение не найдено")
    uid, thread_id, status = row
    if status != 'open':
        return
    if thread_id and LOG_GROUP_ID:
        try:
            await bot.delete_forum_topic(LOG_GROUP_ID, thread_id)
        except Exception as e:
            if not _topic_gone(e):
                logging.error(f"ticket delete topic error: {e}")
                raise TicketError("не получилось удалить топик в группе, проверьте права бота")
    _ticket_close(tid)
    try:
        await bot.send_message(uid, f"<tg-emoji emoji-id='{TICKET_ICON}'>🌬</tg-emoji> {TICKET_CLOSED_TEXT}")
    except Exception as e:
        logging.error(f"ticket close notify error: {e}")

async def ticket_reply_admin(tid: int, text: str):
    row = db_query("SELECT user_id, thread_id, status FROM tickets WHERE id = ?", (tid,), fetchone=True)
    if row is None:
        raise TicketError("обращение не найдено")
    uid, thread_id, status = row
    if status != 'open':
        raise TicketError("обращение закрыто, клиент может открыть новое")
    now = int(time.time())
    db_query("INSERT INTO ticket_msgs (ticket_id, side, text, ts) VALUES (?, 'support', ?, ?)", (tid, text, now), commit=True)
    db_query("UPDATE tickets SET last_at = ? WHERE id = ?", (now, tid), commit=True)
    if thread_id and LOG_GROUP_ID:
        try:
            await bot.send_message(LOG_GROUP_ID, f"ответ из десктопа:\n{html.escape(text)}", message_thread_id=thread_id)
        except Exception as e:
            logging.error(f"ticket desk mirror error: {e}")
    try:
        await bot.send_message(uid, f"<tg-emoji emoji-id='{TICKET_ICON}'>🌬</tg-emoji> поддержка:\n{html.escape(text)}")
    except Exception as e:
        logging.error(f"ticket deliver error: {e}")
        raise TicketError("сохранено, но клиент не получил сообщение (возможно, заблокировал бота)")

async def ticket_watch_scheduler():
    await asyncio.sleep(120)
    while True:
        try:
            if LOG_GROUP_ID:
                for tid, uid, thread_id in db_query("SELECT id, user_id, thread_id FROM tickets WHERE status = 'open' AND thread_id IS NOT NULL", fetchall=True) or []:
                    try:
                        await bot.send_chat_action(LOG_GROUP_ID, "typing", message_thread_id=thread_id)
                    except Exception as e:
                        if _topic_gone(e):
                            logging.info(f"ticket {tid}: топик удалён в группе, обращение закрыто")
                            _ticket_close(tid)
                    await asyncio.sleep(1)
        except Exception as e:
            logging.error(f"ticket_watch_scheduler error: {e}")
        await asyncio.sleep(600)

async def main():
    init_db()
    logging.basicConfig(level=logging.INFO)
    logging.getLogger().addHandler(_ErrRing(level=logging.ERROR))
    await bot.delete_webhook(drop_pending_updates=False)
    await get_home_photo_id()
    if fragment_pause_kind() == 'auth':
        db_query("INSERT OR REPLACE INTO settings (key, value) VALUES ('fragment_paused', '0')", commit=True)
    await refresh_fragment_price()
    await backfill_star_costs()
    cfg_apply_all()
    roulette_migrate_v2()
    roulette_add_trust()
    roulette_drop_bonus_stars()
    discount_src_backfill()
    wordle_seed()   # стартовый словарь «5 букв» (один раз)
    asyncio.create_task(owner_funding_backfill())
    own_fund_backfill()
    backfill_events()
    backfill_referral_bonuses()
    backfill_balance_rub()
    asyncio.create_task(fragment_health_scheduler())
    asyncio.create_task(purchase_reminder_scheduler())
    asyncio.create_task(wallet_watcher_scheduler())
    asyncio.create_task(flash_sale_scheduler())
    asyncio.create_task(competitor_watch_scheduler())
    asyncio.create_task(roulette_ready_scheduler())
    asyncio.create_task(discount_expiry_scheduler())
    asyncio.create_task(plus_payments_scheduler())
    asyncio.create_task(plus_renew_scheduler())
    asyncio.create_task(scheduled_posts_scheduler())
    if not _setting("gift_costs_since"):
        _set_setting("gift_costs_since", str(int(time.time())))   # с этого момента подарки пишутся вживую, всё что раньше — из истории звезд бота
    asyncio.create_task(backfill_gift_costs())
    asyncio.create_task(ticket_watch_scheduler())
    asyncio.create_task(sub_gate_watcher())
    asyncio.create_task(tx_hash_backfill_scheduler())
    asyncio.create_task(problem_auto_check_scheduler())
    asyncio.create_task(recover_interrupted())
    try:
        cost_prem_init()
    except Exception as e:
        logging.error(f"cost_prem_init: {e}")
    asyncio.create_task(ton_rate_initial())
    asyncio.create_task(fx_backfill())   # разово: выдачи с 06.11 — по курсу закупки (11.11.2026)
    asyncio.create_task(api_partners.worker())
    asyncio.create_task(api_partners.hooks_scheduler())
    asyncio.create_task(api_partners.deposits_scheduler())
    asyncio.create_task(problem_auto_retry_scheduler())
    asyncio.create_task(gift_radar_scheduler())
    asyncio.create_task(gift_queue_scheduler())
    try:
        await webapp_api.start(sys.modules[__name__])
    except Exception as e:
        logging.error(f"мини-апп api не запустился: {e}")
    partners.setup(sys.modules[__name__])
    try:
        await partners.start_all()   # партнерские боты: вебхуки на наш домен (сервер мини-аппа уже слушает)
    except Exception as e:
        logging.error(f"партнерские боты не запустились: {e}")
    asyncio.create_task(partners.scheduler())
    asyncio.create_task(funnel_nudge_scheduler())
    asyncio.create_task(price_alert_scheduler())
    balance_log_start()
    asyncio.create_task(risk_scheduler())
    asyncio.create_task(abandoned_invoice_reminder_scheduler())
    asyncio.create_task(daily_stats_scheduler())
    asyncio.create_task(price_update_scheduler())
    asyncio.create_task(anomaly_scheduler())
    asyncio.create_task(golden_team_scheduler())
    asyncio.create_task(unpaid_orders_scheduler())
    asyncio.create_task(auto_payment_watcher_scheduler())
    asyncio.create_task(api_probe_scheduler())
    live_home.load()
    asyncio.create_task(live_home_scheduler())
    try:
        await dp.start_polling(_main_bot)
    finally:
        await wait_inflight()
        if _http_session and not _http_session.closed:
            await _http_session.close()

api_partners.setup(sys.modules[__name__])
partners.setup(sys.modules[__name__])   # модуль партнерских ботов знает про бота сразу (тесты импортируют bot без main())

if __name__ == "__main__":
    asyncio.run(main())
