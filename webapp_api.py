"""api для telegram mini app (grace.richvpn.fun).

работает в том же процессе и event loop, что и бот: все данные и действия берутся из модуля бота (B),
поэтому мини-апп и бот считают цены, скидки и выдают заказы одинаково.
авторизация: в мини-аппе — initData (hmac по токену бота), в браузере — вход через бота (/start wl_<nonce>) и токен сессии.
"""
import asyncio
import base64
import datetime
import hashlib
import hmac
import html
import json
import logging
import math
import os
import re
import secrets
import time
import urllib.parse

from aiohttp import web

B = None                     # модуль бота, задается в start()
import partners
import api_partners as AP
WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "webapp")
PORT = int(os.getenv("WEBAPP_PORT", "8095"))
WEBAPP_URL = os.getenv("WEBAPP_URL", "https://grace.richvpn.fun")
SITE_URL = os.getenv("SITE_URL", "https://grace.eande.dev").rstrip("/")
SITE_HOST = SITE_URL.split("://", 1)[-1]
SITE_SESSION_TTL = 90 * 86400
INIT_DATA_TTL = 7 * 86400
SESSION_TTL = 30 * 86400
PACKS = [50, 100, 250, 500, 1000, 2500]

jobs: dict[str, dict] = {}   # покупки с баланса: id -> статус выдачи


# ---------------------------------------------------------------- база и утилиты

def q1(sql, args=()):
    return B.db_query(sql, args, fetchone=True)

def qa(sql, args=()):
    return B.db_query(sql, args, fetchall=True) or []

def qc(sql, args=()):
    B.db_query(sql, args, commit=True)

def init_tables():
    qc("CREATE TABLE IF NOT EXISTS web_sessions (token TEXT PRIMARY KEY, user_id INTEGER, created_at INTEGER, expires_at INTEGER)")
    qc("CREATE TABLE IF NOT EXISTS user_achievements (user_id INTEGER, key TEXT, claimed_at INTEGER, PRIMARY KEY (user_id, key))")
    qc("CREATE TABLE IF NOT EXISTS web_logins (nonce TEXT PRIMARY KEY, created_at INTEGER, user_id INTEGER, token TEXT)")
    # клиенты сайта (SITE_URL): вход через бота, своя таблица — сессия сайта не дает прав админки, даже если вошел сотрудник
    qc("CREATE TABLE IF NOT EXISTS site_sessions (token TEXT PRIMARY KEY, user_id INTEGER, created_at INTEGER, expires_at INTEGER, last_at INTEGER, ua TEXT)")
    qc("CREATE INDEX IF NOT EXISTS idx_site_sessions_user ON site_sessions (user_id)")
    qc("CREATE TABLE IF NOT EXISTS site_logins (nonce TEXT PRIMARY KEY, created_at INTEGER, ip TEXT, ua TEXT, user_id INTEGER, token TEXT, status TEXT)")
    # с каких устройств и откуда заходят клиенты (статистика в воронке и сводке): строка на пару «устройство + откуда»
    qc("CREATE TABLE IF NOT EXISTS user_devices (user_id INTEGER, device TEXT, app TEXT, first_at INTEGER, last_at INTEGER, PRIMARY KEY (user_id, device, app))")
    qc("CREATE INDEX IF NOT EXISTS idx_user_devices_last ON user_devices (last_at)")
    cols = [r[1] for r in B.db_query("PRAGMA table_info(web_logins)", fetchall=True)]
    for c in ("ip", "ua"):
        if c not in cols:
            qc(f"ALTER TABLE web_logins ADD COLUMN {c} TEXT")

def uname_of(u_name, uid=None) -> str:
    if u_name and str(u_name).startswith("@"):
        return str(u_name)
    return str(u_name) if u_name else f"ID:{uid}"

def err(msg, status=400, **extra):
    return web.json_response({"error": msg, **extra}, status=status)

def ok(**data):
    return web.json_response(data)

async def body(request) -> dict:
    try:
        return await request.json()
    except Exception:
        return {}


# ---------------------------------------------------------------- авторизация

# открытый ключ telegram для проверки initData «третьей стороной» (Bot API 8.0): подпись ставит сам telegram, токен бота для нее не нужен
_sig_probe = {"n": 0, "ok": 0, "bad": 0, "none": 0}
TG_PUBKEY = "e7bf03a2fa4602af4580703d88dda5bb59f32ed8b02a56c187fe7d34caed242d"

def tg_signature_ok(init_data: str, bot_id: int) -> bool:
    """подпись telegram (ed25519) в initData. партнерский бот проверяется ТОЛЬКО так: его владелец знает токен и мог бы
    сам подписать initData от имени любого человека (и потратить чужой баланс grace), а подпись telegram подделать нельзя"""
    try:
        from nacl.signing import VerifyKey
        parsed = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
        sig = parsed.pop("signature", None)
        parsed.pop("hash", None)
        if not sig:
            return False
        dcs = f"{bot_id}:WebAppData\n" + "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
        VerifyKey(bytes.fromhex(TG_PUBKEY)).verify(dcs.encode(), base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)))
        return True
    except Exception:
        return False

def channel_url() -> str:
    """канал для подписки: у партнерского бота — его канал"""
    r = B.pb_row()
    if r is not None:
        return f"https://t.me/{r['channel'].lstrip('@')}" if r["channel"] else ""
    return B.CHANNEL_URL

def check_init_data(init_data: str, token: str | None = None):
    """проверка подписи telegram webapp initData; возвращает dict пользователя или None"""
    try:
        parsed = dict(urllib.parse.parse_qsl(init_data, keep_blank_values=True, strict_parsing=True))
    except ValueError:
        return None
    h = parsed.pop("hash", None)
    if not h:
        return None
    dcs = "\n".join(f"{k}={v}" for k, v in sorted(parsed.items()))
    secret = hmac.new(b"WebAppData", (token or B.BOT_TOKEN).encode(), hashlib.sha256).digest()
    calc = hmac.new(secret, dcs.encode(), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(calc, h):
        return None
    if time.time() - int(parsed.get("auth_date", "0") or 0) > INIT_DATA_TTL:
        return None
    try:
        return json.loads(parsed.get("user", "{}"))
    except ValueError:
        return None

def auth(request):
    """(user dict, is_admin) или (None, False)"""
    init = request.headers.get("X-Init-Data", "")
    pbh = request.headers.get("X-Pb", "")
    if init and pbh:   # мини-апп партнерского бота: подпись токеном этого бота + подпись telegram, без прав админки
        if not pbh.isdigit() or int(pbh) not in B._pb_bots:
            return None, False
        bid = int(pbh)
        u = check_init_data(init, B._pb_bots[bid].token)   # токен уже расшифрован при запуске бота
        if u and u.get("id") and tg_signature_ok(init, bid):
            request["pb"] = bid
            return u, False
        return None, False
    if init:
        u = check_init_data(init)
        if u and u.get("id"):
            if _sig_probe["n"] < 30:   # проверка открытого ключа telegram на настоящих входах в grace (для партнерских ботов)
                _sig_probe["n"] += 1
                _sig_probe["ok" if tg_signature_ok(init, B._main_bot.id) else ("bad" if "signature=" in init else "none")] += 1
                if _sig_probe["n"] in (5, 30):
                    logging.info(f"подпись telegram в initData: {_sig_probe}")
            return u, B.is_staff(int(u["id"]))
        return None, False
    stok = request.headers.get("X-Site", "")
    if stok:   # сайт: обычный клиент, без прав админки
        row = q1("SELECT user_id, expires_at, last_at FROM site_sessions WHERE token = ?", (stok,))
        if row and row[1] > time.time():
            if time.time() - (row[2] or 0) > 600:
                qc("UPDATE site_sessions SET last_at = ? WHERE token = ?", (int(time.time()), stok))
            u = B.get_user(row[0])
            name = (u[1] if u else None) or ""
            return {"id": row[0], "username": name[1:] if name.startswith("@") else None, "first_name": name.lstrip("@") or "клиент"}, False
        return None, False
    tok = request.headers.get("X-Session", "")
    if tok:
        row = q1("SELECT user_id, expires_at FROM web_sessions WHERE token = ?", (tok,))
        if row and row[1] > time.time() and B.is_staff(row[0]):
            u = B.get_user(row[0])
            name = u[1] if u else None
            return {"id": row[0], "username": (name or "").lstrip("@") or None, "first_name": name or "админ"}, True
    return None, False

# ---------------------------------------------------------------- устройства

DEVICE_LABELS = {"iphone": "iPhone", "ipad": "iPad", "android": "Android", "windows": "Windows",
                 "macos": "macOS", "linux": "Linux", "other": "другое"}
APP_LABELS = {"tg_mobile": "Telegram на телефоне", "tg_desktop": "Telegram на компьютере", "tg_web": "Telegram Web", "site": "сайт"}
TG_MOBILE = {"ios", "android", "android_x"}
TG_DESKTOP = {"tdesktop", "macos", "unigram"}
TG_WEB = {"weba", "webk", "web"}
_dev_seen: dict = {}   # (uid, устройство, откуда) -> когда записали; пишем в базу не чаще раза в 10 минут


def detect_device(platform: str, ua: str) -> tuple[str, str]:
    """(устройство, откуда) по платформе Telegram (для сайта — «site») и User-Agent"""
    ua = (ua or "").lower()
    if "ipad" in ua:
        dev = "ipad"
    elif "iphone" in ua or "ipod" in ua:
        dev = "iphone"
    elif "android" in ua:
        dev = "android"
    elif "windows" in ua:
        dev = "windows"
    elif "macintosh" in ua or "mac os x" in ua:
        dev = "macos"
    elif "linux" in ua or "x11" in ua or "cros" in ua:
        dev = "linux"
    else:
        dev = "other"
    # платформа telegram точнее user-agent: ipad в режиме «как на компьютере» представляется macintosh
    if platform == "ios" and dev not in ("iphone", "ipad"):
        dev = "ipad" if dev == "macos" else "iphone"
    elif platform in ("android", "android_x"):
        dev = "android"
    elif platform == "macos":
        dev = "macos"
    elif platform == "unigram":
        dev = "windows"
    if platform == "site":
        app = "site"
    elif platform in TG_MOBILE:
        app = "tg_mobile"
    elif platform in TG_DESKTOP:
        app = "tg_desktop"
    elif platform in TG_WEB:
        app = "tg_web"
    else:
        app = "tg_mobile" if dev in ("iphone", "ipad", "android") else "tg_desktop"
    return dev, app


def note_device(request, uid: int):
    """мини-апп шлет платформу telegram в X-Tg-Platform, сайт — свой токен X-Site; веб-админку (X-Session) не считаем"""
    if request.headers.get("X-Init-Data"):
        platform = request.headers.get("X-Tg-Platform", "").strip().lower()[:16]
        if not platform.replace("_", "").isalnum():
            platform = ""
    elif request.headers.get("X-Site"):
        platform = "site"
    else:
        return
    dev, app = detect_device(platform, request.headers.get("User-Agent", ""))
    key, now = (uid, dev, app), int(time.time())
    if now - _dev_seen.get(key, 0) < 600:
        return
    if len(_dev_seen) > 50000:
        _dev_seen.clear()
    _dev_seen[key] = now
    qc("INSERT INTO user_devices (user_id, device, app, first_at, last_at) VALUES (?, ?, ?, ?, ?) "
       "ON CONFLICT(user_id, device, app) DO UPDATE SET last_at = excluded.last_at", (uid, dev, app, now, now))


def device_stats(since: int = 0, until: int | None = None) -> dict:
    """сколько разных клиентов (без админов) заходило с каждого устройства и откуда за период (по последнему заходу)"""
    cond, args = "last_at >= ? AND user_id NOT IN " + B.NOT_ADMIN, [since]
    if until:
        cond += " AND last_at < ?"
        args.append(until)

    def part(col, labels):
        got = dict(qa(f"SELECT {col}, COUNT(DISTINCT user_id) FROM user_devices WHERE {cond} GROUP BY {col}", tuple(args)))
        rows = [{"key": k, "label": lbl, "users": got[k]} for k, lbl in labels.items() if got.get(k)]
        return sorted(rows, key=lambda r: r["users"], reverse=True)

    seen = q1(f"SELECT COUNT(DISTINCT user_id) FROM user_devices WHERE {cond}", tuple(args))[0] or 0
    return {"seen": seen, "devices": part("device", DEVICE_LABELS), "apps": part("app", APP_LABELS)}


def need_user(handler):
    async def wrap(request):
        u, adm = auth(request)
        if not u:
            return err("unauthorized", 401)
        request["user"], request["admin"] = u, adm
        request["via"] = "site" if request.headers.get("X-Site") else "miniapp"   # канал: заказы и воронка с сайта помечаются отдельно
        uid = int(u["id"])
        B.note_user_ip(uid, client_ip(request))   # для связи аккаунтов в «подозрительных» (хранится хэш, не сам ip)
        try:
            note_device(request, uid)   # статистика устройств — не должна ломать запрос
        except Exception:
            logging.exception("note_device")
        if B.block_reason(uid) is not None:   # блокировка grace действует везде
            return err("blocked", 403)
        pb = request.get("pb")
        # партнерский бот: всё дальше — в его контексте (свои таблицы людей, цена с наценкой, подписка на его канал, сообщения от его бота)
        tok = B.CUR_PB.set(pb) if pb else None
        try:
            B.sync_username(uid, u.get("username"), u.get("first_name"))
            # первый заход в мини-апп без /start — заводим пользователя так же, как бот
            if not B.get_user(uid):
                name = f"@{u['username']}" if u.get("username") else html.escape(u.get("first_name") or "")
                B.register_user(uid, name, None)
                src = f"партнер @{(B.pb_row(pb) or {}).get('username')}" if pb else "мини-апп"
                B.db_query("UPDATE users SET source = ?, reg_pb = ? WHERE user_id = ?", (src, pb, uid), commit=True)
                B.track(uid, "start", src, via="miniapp")
            if pb:
                partners.touch_user(uid, pb)
            return await handler(request)
        finally:
            if tok is not None:
                B.CUR_PB.reset(tok)
    return wrap

_live_cache: dict = {}   # короткий кэш тяжелых ответов админки: десктоп обновляется раз в 5 с, несколько вкладок не должны умножать нагрузку на бота

def live_cache(ttl: float = 3.0):
    def deco(fn):
        async def wrap(request):
            key = (fn.__name__, tuple(sorted(dict(request.query).items())))
            c = _live_cache.get(key)
            if c and time.time() - c[0] < ttl:
                return web.Response(text=c[1], content_type="application/json")
            r = await fn(request)
            if getattr(r, "status", 200) == 200:
                if len(_live_cache) > 300:   # поиск по разным строкам плодит ключи — не даем кэшу расти бесконечно
                    _live_cache.clear()
                _live_cache[key] = (time.time(), r.text)
            return r
        wrap.__name__ = fn.__name__
        return wrap
    return deco

def _audit_details(request, d: dict) -> str:
    """что передали в запросе — коротко и без длинных текстов (рассылки, ответы клиентам режем)"""
    parts = []
    for k, v in (d or {}).items():
        if isinstance(v, (str, int, float, bool)) or v is None:
            parts.append(f"{k}={str(v)[:60]}")
    return ", ".join(parts)[:300]

def need_admin(handler, perm: str | None = None, label=None):
    """доступ к админскому маршруту: нужен сотрудник с правом perm (владелец может все). изменения (не GET) пишутся в журнал действий:
    label — текст или функция (request, тело) → текст"""
    async def wrap(request):
        u, adm = auth(request)
        if not u or not adm:
            return err("forbidden", 403)
        uid = int(u["id"])
        request["user"], request["admin"], request["role"] = u, adm, B.role_of(uid)
        src = "браузер" if request.headers.get("X-Session") else "мини-апп"
        if perm and not B.can(uid, perm):
            if request.method != "GET":
                B.audit(uid, "отказано: нет права «" + perm + "»", request.path, "", src, "отказ")
            return err("у вашей роли нет доступа: " + B.PERMS.get(perm, perm), 403)
        if request.method != "GET":
            _live_cache.clear()   # админ что-то изменил — следующий запрос должен увидеть свежие данные
            try: d = await request.json()
            except Exception: d = {}
            resp = await handler(request)
            status = getattr(resp, "status", 200)
            try:
                text = label(request, d) if callable(label) else (label or f"{request.method} {request.path}")
                B.audit(uid, text, "", _audit_details(request, d if isinstance(d, dict) else {}), src, "ok" if status < 400 else f"ошибка {status}")
            except Exception as e:
                logging.error(f"audit: {e}")
            return resp
        return await handler(request)
    return wrap

def uid_of(request) -> int:
    return int(request["user"]["id"])


# ---------------------------------------------------------------- вход в браузере через бота

async def weblogin_start(request):
    nonce = secrets.token_urlsafe(12).replace("-", "").replace("_", "")[:16]
    qc("DELETE FROM web_logins WHERE created_at < ?", (int(time.time()) - 900,))
    if (q1("SELECT COUNT(*) FROM web_logins")[0] or 0) > 300:
        return err("слишком много запросов входа — попробуйте через несколько минут", 429)
    ip = request.headers.get("X-Real-IP") or request.remote or "?"
    ua = (request.headers.get("User-Agent") or "?")[:200]
    qc("INSERT INTO web_logins (nonce, created_at, ip, ua) VALUES (?, ?, ?, ?)", (nonce, int(time.time()), ip, ua))
    return ok(nonce=nonce, link=f"https://t.me/{B.BOT_USERNAME}?start=wl_{nonce}")

async def weblogin_poll(request):
    nonce = request.match_info["nonce"]
    row = q1("SELECT user_id, token, created_at FROM web_logins WHERE nonce = ?", (nonce,))
    if not row or time.time() - row[2] > 900:
        return err("expired", 410)
    if not row[0]:
        return ok(status="wait")
    if not B.is_staff(row[0]):
        return ok(status="denied")
    qc("DELETE FROM web_logins WHERE nonce = ?", (nonce,))
    return ok(status="ok", token=row[1])

def _browser(ua: str) -> str:
    ua = ua or ""
    br = next((n for k, n in (("Edg/", "edge"), ("OPR/", "opera"), ("YaBrowser", "яндекс браузер"), ("Firefox/", "firefox"), ("Chrome/", "chrome"), ("Safari/", "safari")) if k in ua), "браузер")
    os_ = next((n for k, n in (("Windows", "windows"), ("Android", "android"), ("iPhone", "iphone"), ("iPad", "ipad"), ("Mac OS", "macos"), ("Linux", "linux")) if k in ua), "")
    return f"{br}{', ' + os_ if os_ else ''}"

async def approve_web_login(message, nonce: str):
    """вызывается из /start wl_<nonce> в боте: админу показываем, откуда вход, и просим подтвердить кнопкой
    (ссылку мог сгенерировать кто угодно и подсунуть админу — без подтверждения он отдал бы сессию чужому браузеру)"""
    uid = message.from_user.id
    row = q1("SELECT created_at, ip, ua FROM web_logins WHERE nonce = ?", (nonce,))
    if not row or time.time() - row[0] > 900:
        return await B.bot.send_message(uid, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ссылка для входа устарела. обновите страницу и попробуйте еще раз.")
    if not B.is_staff(uid):
        qc("UPDATE web_logins SET user_id = ? WHERE nonce = ?", (uid, nonce))
        return await B.bot.send_message(uid, "<tg-emoji emoji-id='5323469821449382474'>👍</tg-emoji> вход в админку доступен только администраторам.")
    kb = B.InlineKeyboardMarkup(inline_keyboard=[[
        B.InlineKeyboardButton(text="подтвердить вход", callback_data=f"admin_wl_ok:{nonce}", icon_custom_emoji_id="5323615283401763691"),
        B.InlineKeyboardButton(text="отклонить", callback_data=f"admin_wl_no:{nonce}", icon_custom_emoji_id="5323510593573923702"),
    ]])
    await B.bot.send_message(uid,
        "<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> <b>запрос входа в веб-админку</b>\n\n"
        f"ip: <code>{html.escape(row[1] or '?')}</code>\nбраузер: {html.escape(_browser(row[2]))}\n\n"
        "подтверждайте, только если вы сами только что нажали «войти через Telegram» в веб-админке (grace.richvpn.fun или grace.eande.dev/admin). "
        "если ссылку прислал кто-то другой — нажмите «отклонить».",
        reply_markup=kb)

async def confirm_web_login(callback, nonce: str, yes: bool):
    uid = callback.from_user.id
    row = q1("SELECT created_at, token FROM web_logins WHERE nonce = ?", (nonce,))
    if not B.is_staff(uid):
        return await callback.answer("нет доступа", show_alert=True)
    if not row or time.time() - row[0] > 900 or row[1]:
        await callback.answer("запрос устарел", show_alert=True)
        return await callback.message.edit_reply_markup(reply_markup=None)
    if not yes:
        qc("DELETE FROM web_logins WHERE nonce = ?", (nonce,))
        await callback.answer()
        return await callback.message.edit_text("<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> вход отклонен.")
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    qc("INSERT INTO web_sessions (token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)", (token, uid, now, now + SESSION_TTL))
    qc("UPDATE web_logins SET user_id = ?, token = ? WHERE nonce = ?", (uid, token, nonce))
    await callback.answer()
    await callback.message.edit_text("<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> вход в админку подтвержден — вернитесь в браузер, страница откроется сама.")
    await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> вход в веб-админку: админ {uid}", B.TOPIC_MAIN)

async def logout(request):
    tok = request.headers.get("X-Session", "")
    if tok:
        qc("DELETE FROM web_sessions WHERE token = ?", (tok,))
    return ok()


# ---------------------------------------------------------------- аватарки пользователей

AV_DIR = os.path.join("data", "avatars")
AV_TTL, AV_NONE_TTL = 7 * 86400, 86400          # фото обновляем раз в неделю, «нет фото» перепроверяем раз в сутки
_AV_PX = bytes.fromhex("89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4890000000d49444154789c6360000002000001e221bc330000000049454e44ae426082")  # прозрачный 1x1: у кого фото нет, под ним видна буква
_av_sem = None

def _av_key() -> bytes:
    return hashlib.sha256(b"avatar:" + B.BOT_TOKEN.encode()).digest()

def avatar_url(uid) -> str:
    """подписанная ссылка на аватарку: <img> не умеет слать заголовки авторизации, подпись выдается только тем, кто имеет право видеть список"""
    sig = hmac.new(_av_key(), str(int(uid)).encode(), hashlib.sha256).hexdigest()[:20]
    return f"/avatar/{int(uid)}?s={sig}"

async def _av_load(uid: int) -> bytes | None:
    """JPEG 160×160 из фото профиля (Bot API getUserProfilePhotos), с дисковым кэшем; None — фото нет/скрыто"""
    os.makedirs(AV_DIR, exist_ok=True)
    jp, none = os.path.join(AV_DIR, f"{uid}.jpg"), os.path.join(AV_DIR, f"{uid}.none")
    now = time.time()
    if os.path.exists(jp) and now - os.path.getmtime(jp) < AV_TTL:
        return open(jp, "rb").read()
    if os.path.exists(none) and now - os.path.getmtime(none) < AV_NONE_TTL:
        return None
    global _av_sem
    if _av_sem is None:
        _av_sem = asyncio.Semaphore(4)
    async with _av_sem:
        try:
            res, e = await B.tg_api("getUserProfilePhotos", {"user_id": uid, "limit": 1})
            photos = (res or {}).get("photos") or []
            if e or not photos:
                open(none, "w").close()
                if os.path.exists(jp) and not e:
                    os.remove(jp)
                return open(jp, "rb").read() if os.path.exists(jp) else None
            fid = sorted(photos[0], key=lambda x: x.get("width", 0))[-1]["file_id"]
            f = await B.bot.get_file(fid)
            buf = await B.bot.download_file(f.file_path)
            from PIL import Image
            import io
            im = Image.open(io.BytesIO(buf.read())).convert("RGB")
            w, h = im.size; m = min(w, h)
            im = im.crop(((w - m) // 2, (h - m) // 2, (w - m) // 2 + m, (h - m) // 2 + m)).resize((160, 160))
            out = io.BytesIO(); im.save(out, "JPEG", quality=82)
            open(jp, "wb").write(out.getvalue())
            if os.path.exists(none): os.remove(none)
            return out.getvalue()
        except Exception as ex:
            logging.warning(f"avatar {uid}: {ex}")
            if os.path.exists(jp):
                return open(jp, "rb").read()
            return None

async def avatar_handler(request):
    try:
        uid = int(request.match_info["uid"])
    except ValueError:
        return web.Response(status=404)
    sig = request.query.get("s", "")
    good = hmac.new(_av_key(), str(uid).encode(), hashlib.sha256).hexdigest()[:20]
    if not hmac.compare_digest(sig, good):
        return web.Response(status=403)
    data = await _av_load(uid)
    if data:
        return web.Response(body=data, content_type="image/jpeg", headers={"Cache-Control": "private, max-age=43200"})
    return web.Response(body=_AV_PX, content_type="image/png", headers={"Cache-Control": "private, max-age=3600"})


# ---------------------------------------------------------------- клиент: магазин

def pricing_params(uid: int) -> dict:
    """параметры для расчета цены N звезд на клиенте (как volume_factor в боте); сервер все равно пересчитывает при оплате"""
    m = B.get_markup_percent(uid)
    fixed = B.has_fixed_markup(uid) or B.get_low_balance_mode() or B.at_cost(uid) or B.in_pb()   # владельцу поправки за объем не действуют
    return {"m": m, "vol": not fixed, "small_max": B.VOL_SMALL_MAX, "small_adj": B.VOL_SMALL_ADJ, "big_min": B.VOL_BIG_MIN, "big_adj": B.VOL_BIG_ADJ}

async def stars_price(uid: int, amount: int):
    """цена N звезд для пользователя — та же формула, что в choose_payment_method"""
    cost_ton = B.get_star_cost_ton_db()
    ton_rub = await B.price_rate_rub()   # курс закупки TON (если включено), иначе рынок
    if ton_rub > 0:
        price = amount * cost_ton * ton_rub * (1 + B.get_markup_percent(uid) / 100.0)
    else:
        price = amount * await B.get_dynamic_star_price()
    price *= B.volume_factor(amount, uid)
    d, src = B.current_discount_info(uid, amount)   # скидка с условием на объем действует только от нужного количества
    if d > 0:
        price *= (1 - d / 100.0)
    return price * B.pb_mult(), d, src   # pb_mult — наценка партнерского бота (вне его — 1)

def _brand(request):
    r = B.pb_row(request.get("pb")) if request.get("pb") else None
    return {"pb": r["id"], "name": r["name"] or r["username"], "bot": r["username"], "roulette": bool(r["roulette_on"])} if r else None

async def me(request):
    u, adm = request["user"], request["admin"]
    row = B.get_user(uid_of(request))
    role = B.role_of(uid_of(request)) if adm else None
    return ok(id=u["id"], first_name=u.get("first_name"), username=u.get("username"), is_admin=adm, role=role, role_name=B.ROLES[role][0] if role else None,
              perms=list(B.ROLES[role][2]) if role else [], balance=round(row[2], 2) if row else 0, bot_username=B.BOT_USERNAME,
              site_url=SITE_URL, theme=B.user_theme(uid_of(request)) if not request.get("pb") else ((B.pb_row(request["pb"]) or {}).get("theme") or "classic"), plus=B.is_plus(uid_of(request)),
              brand=_brand(request), apip=_apip_brief(request))

def _apip_brief(request):
    """API-партнёр: баланс депозита и примерно сколько звёзд хватит (мини-апп показывает карточку в профиле, сайт — раздел «API»)"""
    if request.get("pb"):
        return None
    b = AP.brief(uid_of(request))
    if not b:
        return None
    b.pop("_p", None)
    return b

_hit_cache = {"ts": 0.0, "n": 500}

def hit_pack() -> int:
    """«хит» — пакет из PACKS, который реально покупают чаще всего (разные покупатели за 90 дней, без админов), кэш 10 мин"""
    if time.time() - _hit_cache["ts"] < 600:
        return _hit_cache["n"]
    adm = ",".join(str(int(a)) for a in B.ADMIN_IDS) or "0"
    for days in (90, 3650):
        rows = qa(f"SELECT stars, COUNT(DISTINCT user_id), COUNT(*) FROM transactions WHERE stars IN ({','.join(map(str, PACKS))}) "
                  f"AND user_id NOT IN ({adm}) AND created_at > ? GROUP BY stars", (int(time.time()) - days * 86400,))
        if rows:
            _hit_cache["n"] = max(rows, key=lambda r: (r[1], r[2], -r[0]))[0]
            break
    _hit_cache["ts"] = time.time()
    return _hit_cache["n"]

def _hit_buyers() -> int:
    """сколько разных покупателей взяли хитовый пакет за 90 дней (для карточки «хит» на сводке десктопа)"""
    adm = ",".join(str(int(a)) for a in B.ADMIN_IDS) or "0"
    r = q1(f"SELECT COUNT(DISTINCT user_id) FROM transactions WHERE stars = ? AND user_id NOT IN ({adm}) AND created_at > ?", (hit_pack(), int(time.time()) - 90 * 86400))
    return int(r[0]) if r else 0

AGAIN_MIN_REPEATS = 3   # «как обычно»: сколько раз одно и то же должно повториться среди последних 8 покупок

async def _again_and_recents(uid: int, username):
    """«как обычно» — самая частая покупка одним тапом (только если человек реально берет одно и то же) и недавние получатели-друзья"""
    own = ("@" + username).lower() if username else None
    # «как обычно» показываем, только если человек реально берет одно и то же: среди последних 8 покупок один и тот же набор
    # (звёзды: количество + получатель, premium: срок + получатель) встречается не меньше 3 раз и это не меньше половины покупок.
    # берем самый частый набор (а не просто последнюю покупку), получателя — как он писал в последний раз
    hist = qa("SELECT stars, COALESCE(premium_months, 0), recipient FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 8", (uid,))
    again = None
    if hist:
        def key(h):
            return (h[1], 0 if h[1] else int(h[0] or 0), str(h[2] or "").lower() if str(h[2] or "").lower() != own else "")
        cnt = {}
        for h in hist:
            cnt[key(h)] = cnt.get(key(h), 0) + 1
        top, n_top = max(cnt.items(), key=lambda kv: (kv[1], -min(i for i, h in enumerate(hist) if key(h) == kv[0])))
        if n_top >= AGAIN_MIN_REPEATS and n_top / len(hist) >= 0.5:
            stars, pm, recip = next(h for h in hist if key(h) == top)   # самая свежая покупка этого набора
            other = bool(recip) and str(recip).lower() != own
            to = str(recip).lstrip("@") if other else "self"
            if pm:
                price = await B.premium_price_rub(pm, uid)
                if price:
                    again = {"kind": "premium", "months": pm, "to": to, "price": round(price, 2), "item": f"premium {pm} мес"}
            elif B.MIN_STARS <= (stars or 0) <= B.MAX_STARS:
                price, _, _ = await stars_price(uid, int(stars))
                again = {"kind": "stars", "amount": int(stars), "to": to, "price": round(price, 2), "item": f"{int(stars):,} ★".replace(",", " ")}
            if again:
                again["who"] = ("в подарок @" + to) if other else "себе"
                again["times"] = n_top
    rows = qa("SELECT recipient FROM transactions WHERE user_id = ? AND recipient IS NOT NULL AND recipient != '' GROUP BY LOWER(recipient) ORDER BY MAX(id) DESC LIMIT 12", (uid,))
    recents = [str(r[0]).lstrip("@") for r in rows if str(r[0]).lower() != own][:5]
    return again, recents

async def saved_with_grace(uid: int) -> dict:
    """сколько клиент сэкономил у нас: скидки (точно, по записям продаж) + разница с конкурентами (оценка: сегодняшние цены конкурентов к нашей базовой цене на 500 ★, применённая к его покупкам звёзд по цене без скидки)"""
    rows = qa("SELECT amount_rub, COALESCE(discount_pct, 0), COALESCE(premium_months, 0), stars FROM transactions WHERE user_id = ?", (uid,))
    disc = sum(a / (1 - d / 100.0) - a for a, d, pm, st in rows if 0 < d < 100)
    list_rev = sum((a / (1 - d / 100.0) if 0 < d < 100 else a) for a, d, pm, st in rows if not pm and (st or 0) > 0)
    now = time.time()
    comp = sorted(float(a["price"]) for h, a in B.load_auto_prices().items() if h in B.COMPETITORS and h not in B.COMP_PAUSED and a.get("price") and now - a.get("ts", 0) < B.COMP_AUTO_FRESH_SEC)
    market = 0.0
    if comp and list_rev:
        med = comp[len(comp) // 2]
        ours = await B.get_unit_price() * B.volume_factor(500)
        if ours > 0 and med > ours:
            market = list_rev * (med / ours - 1)
    return {"disc": round(disc, 2), "market": round(market, 2), "total": round(disc + market, 2), "n": len(rows)}

async def shop(request):
    uid = uid_of(request)
    # главный экран мини-аппа = «купить»: открытие пишем в воронку не чаще раза в 30 мин на человека
    via = request.get("via", "miniapp")
    if request.query.get("open") and not q1("SELECT 1 FROM events WHERE user_id = ? AND step = 'buy_open' AND via = ? AND ts > ?", (uid, via, int(time.time()) - 1800)):
        B.track(uid, "buy_open", "сайт" if via == "site" else "мини-апп", via=via)
    unit = await B.get_unit_price(uid)
    d, src = B.current_discount_info(uid)
    unit_eff = unit * (1 - d / 100.0)
    pp = pricing_params(uid)
    packs = []
    for n in PACKS:
        price, pd, _ = await stars_price(uid, n)
        # old — цена пакета без скидки (для зачёркнутой цены в плитке); скидка «от N ⭐» действует только на подходящие пакеты
        packs.append({"n": n, "price": round(price, 2), "disc": pd, "old": round(price / (1 - pd / 100.0), 2) if 0 < pd < 100 else None})
    prem = []
    for m in B.PREMIUM_MONTHS:
        p = await B.premium_price_rub(m, uid)
        prem.append({"m": m, "price": p})
    fl = B.flash_best(uid)
    row = B.get_user(uid)
    ppct, psrc = B.personal_discount_info(uid)
    cond = {"pct": ppct, "min": B.discount_min_of(psrc), "until": B.discount_expires_at(uid)} if ppct and B.discount_min_of(psrc) else None
    again, recents = await _again_and_recents(uid, request["user"].get("username"))
    cst = B.catch_state(uid)
    return ok(wordle=B.wordle_banner(uid), catch={"left": cst["left"], "total": cst["total"], "best24": cst["best24"], "top": max(v for _, k, v in B.CATCH_PRIZES if k == "disc")}, roulette=not _roulette_off(request), plus=B.is_plus(uid) and not request.get("pb"), best_time=None if request.get("pb") else B.plus_best_time(uid), high_price=B.high_price_note(uid), again=again, recents=recents, unit=unit_eff, pricing=pp, discount=d, discount_src=src, packs=packs, premium=prem, hit=hit_pack(), cond_discount=cond, bonus_stars=B.bonus_stars_of(uid),
              min=B.MIN_STARS, max=B.MAX_STARS, balance=round(row[2], 2) if row else 0,
              flash={"pct": fl[0], "title": fl[1], "ends": fl[2]} if fl else None,
              paused=B.fragment_paused())

async def custom_price(request):
    uid = uid_of(request)
    n = B.parse_int(str(request.query.get("n", "")), B.MIN_STARS, B.MAX_STARS)
    if n is None:
        return err(f"от {B.MIN_STARS} до {B.MAX_STARS}")
    price, _, _ = await stars_price(uid, n)
    return ok(n=n, price=round(price, 2))

METHOD_INFO = {
    "internal": ("balance", "С баланса", "Баланс", "списание с баланса"),
    "sbp": ("sbp", "СБП", "СБП", "оплата через ЮKassa"),
    "bank_card": ("card", "Карта РФ", "Карта РФ", "оплата через ЮKassa"),
    "platega_crypto": ("crypto", "Криптовалюта", "Крипта", "оплата через Platega"),
    "platega_card": ("card", "Иностранная карта", "Иностр. карта", "оплата через Platega"),
    "cryptobot": ("crypto", "CryptoBot", "CryptoBot", "оплата через CryptoBot"),
}

def method_list(uid: int, balance: float, price: float) -> list:
    ids = []
    if balance >= price:
        ids.append("internal")
    ids += ["sbp", "bank_card"]
    if B.PLATEGA_ENABLED:
        ids.append("platega_crypto")
        if B.PLATEGA_CARD_ENABLED:
            ids.append("platega_card")
    if B.CRYPTOBOT_ENABLED:
        ids.append("cryptobot")
    row = q1("SELECT last_pay_method FROM users WHERE user_id = ?", (uid,))
    last = row[0] if row and row[0] else None
    fav = last if last in ids else "sbp"
    ids.sort(key=lambda m: m != fav)
    subs = {"internal": f"на балансе {balance:.2f} ₽", "sbp": "ЮKassa · через приложение банка", "bank_card": "ЮKassa · Мир, Visa, Mastercard",
            "platega_crypto": "Platega", "platega_card": "Platega", "cryptobot": "TON в @CryptoBot"}
    return [{"id": m, "kind": METHOD_INFO[m][0], "title": METHOD_INFO[m][1], "name": METHOD_INFO[m][2], "provider": METHOD_INFO[m][3],
             "sub": subs[m], "last": m == last} for m in ids]

def mix_of(balance: float, price: float):
    """баланса не хватает на весь заказ — сколько спишется и сколько доплатить (как кнопка «баланс + доплатить» в боте)"""
    sp = B.balance_split(balance, price)
    return {"part": sp[0], "rest": sp[1]} if sp else None

async def resolve_recipient(request, data):
    to = (data.get("to") or "self").strip()
    if to == "self":
        un = request["user"].get("username")
        if not un:
            return None, "у вас не установлен @username в Telegram — выберите «В подарок» и укажите получателя"
        return f"@{un}", None
    name = to if to.startswith("@") else f"@{to}"
    if not B.USERNAME_RE.match(name):
        return None, "введите корректный @username (5–32 символа: латиница, цифры, _)"
    return name, None

async def checkout(request):
    """проверка заказа перед оплатой: цена, способы оплаты"""
    uid = uid_of(request)
    data = await body(request)
    if B.fragment_paused():
        return err("продажи временно приостановлены — fragment недоступен. попробуйте чуть позже")
    recipient, e = await resolve_recipient(request, data)
    if e:
        return err(e)
    row = B.get_user(uid)
    balance = row[2] if row else 0
    if data.get("kind") == "premium":
        months = int(data.get("months") or 0)
        if months not in B.PREMIUM_MONTHS:
            return err("неверный срок")
        okk, reason = await B.premium_eligible(recipient)
        if not okk:
            low = reason.lower()
            if "not found" in low:
                return err(f"аккаунт {recipient} не найден в Telegram — проверьте @username")
            if "already" in low:
                return err(f"у {recipient} уже есть активный Telegram Premium")
            return err(f"premium сейчас нельзя подключить на {recipient}")
        price = await B.premium_price_rub(months, uid)
        if not price:
            return err("цена premium обновляется, попробуйте через минуту")
        B.track(uid, "premium_open", via=request.get("via", "miniapp"))
        return ok(kind="premium", months=months, recipient=recipient, price=price, methods=method_list(uid, balance, price), balance=balance, mix=mix_of(balance, price))
    amount = B.parse_int(str(data.get("amount", "")), B.MIN_STARS, B.MAX_STARS)
    if amount is None:
        return err(f"количество звезд — от {B.MIN_STARS} до {B.MAX_STARS}")
    price, d, src = await stars_price(uid, amount)
    B.track(uid, "amount", str(amount), via=request.get("via", "miniapp")); B.track(uid, "recipient", "сайт" if request.get("via") == "site" else "мини-апп", via=request.get("via", "miniapp"))
    # промокод уже применен (его скидка действует в этой цене) — поле на странице оплаты показывает «промокод X применен»
    promo = {"code": str(src)[9:].upper(), "pct": d} if d and src and str(src).startswith("промокод ") else None
    return ok(kind="stars", amount=amount, recipient=recipient, price=round(price, 2), unit=round(price / amount, 4),
              discount=d, discount_src=src, promo=promo, methods=method_list(uid, balance, price), balance=balance, mix=mix_of(balance, price))

async def pay(request):
    """создание счета (или списание с баланса) — та же логика, что у кнопок оплаты в боте"""
    uid = uid_of(request)
    data = await body(request)
    method = data.get("method") or "sbp"
    if method != "internal" and not B.pay_method_ok(method):
        return err("этот способ оплаты недоступен")
    if B.fragment_paused():
        return err("продажи временно приостановлены — fragment недоступен")
    recipient, e = await resolve_recipient(request, data)
    if e:
        return err(e)
    kind = "premium" if data.get("kind") == "premium" else "stars"
    if kind == "premium":
        months = int(data.get("months") or 0)
        if months not in B.PREMIUM_MONTHS:
            return err("неверный срок")
        price = await B.premium_price_rub(months, uid)
        if not price:
            return err("цена premium обновляется, попробуйте через минуту")
        amount = months
    else:
        amount = B.parse_int(str(data.get("amount", "")), B.MIN_STARS, B.MAX_STARS)
        if amount is None:
            return err("неверное количество")
        price, d_pct, d_src = await stars_price(uid, amount)
    # подписка на канал — как в боте
    if not await B.check_subscription(uid):
        B.create_sub_check(uid, amount, price, recipient, kind)
        return ok(need_sub=True, channel_url=channel_url())
    B.pass_sub_check(uid)
    B.track(uid, "pay_method", method, via=request.get("via", "miniapp"))

    if method == "internal":
        user = B.get_user(uid)
        if not user or user[2] < price:
            return err("недостаточно средств на балансе")
        jid = secrets.token_hex(8)
        jobs[jid] = {"uid": uid, "status": "delivering", "kind": kind, "amount": amount, "recipient": recipient, "price": price, "ts": time.time(),
                     "pb": request.get("pb"), "pb_cut": partners.cut_of(price, request.get("pb"), B.pb_promo_pct(uid, amount) if kind != "premium" else 0) if request.get("pb") else 0}
        if kind == "premium":
            B.track(uid, "premium_paid", "balance", via=request.get("via", "miniapp"))
            B.remember_pay_method(uid, "internal")
            B.balance_change(uid, -price, "purchase", f"premium {amount} мес. для {recipient} ({'сайт' if request.get('via') == 'site' else 'мини-апп'})")
            asyncio.create_task(_job_premium(jid, uid, {"prem_months": amount, "prem_recipient": recipient}, price))
        else:
            prev_discount = user[8] if len(user) > 8 and user[8] else 0
            prev_exp = B.discount_expires_at(uid)
            eff_pct, eff_src = B.current_discount_info(uid, amount)
            flash_wins = bool(eff_src and str(eff_src).startswith("акция"))
            B.track(uid, "invoice", "balance", via=request.get("via", "miniapp")); B.track(uid, "paid", "balance", via=request.get("via", "miniapp"))
            B.remember_pay_method(uid, "internal")
            if flash_wins:
                B.balance_change(uid, -price, "purchase", f"{amount} ⭐ для {recipient} ({'сайт' if request.get('via') == 'site' else 'мини-апп'})")
            else:
                B.balance_change(uid, -price, "purchase", f"{amount} ⭐ для {recipient} ({'сайт' if request.get('via') == 'site' else 'мини-апп'})")
                if eff_pct:   # сгорает только примененная скидка
                    qc("UPDATE users SET discount = 0 WHERE user_id = ?", (uid,))
            asyncio.create_task(_job_stars(jid, uid, {"amount": amount, "recipient": recipient}, price, prev_discount, prev_exp, eff_pct, eff_src))
        return ok(order=f"j{jid}", method=method)

    split = B.balance_split((B.get_user(uid) or [0, 0, 0])[2], price) if data.get("use_balance") else None
    bp, invoice_rub = split if split else (0.0, price)
    try:
        site = request.get("via") == "site"
        payment = await B.create_yookassa_payment(invoice_rub, "", method, user_id=uid, qr=site and method == "sbp" and bool(data.get("qr")),
                                                  return_url=f"{SITE_URL}/?paid=1" if site else None)
    except Exception as ex:
        logging.error(f"webapp: не удалось создать счет ({method}): {ex}")
        return err("не удалось создать счет — попробуйте другой способ оплаты")
    if kind == "premium":
        qc("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id, pay_method, balance_part) VALUES (?, ?, ?, ?, ?, 'premium', 'pending', ?, 0, ?, 0, ?, ?)",
           (payment.id, uid, invoice_rub, amount, recipient, int(time.time()), uid, method, bp))
        B.order_stamp_price(payment.id, uid, amount, premium=True)
        B.track(uid, "premium_invoice", method, via=request.get("via", "miniapp"))
    else:
        qc("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id, discount_pct, discount_src, pay_method, balance_part) VALUES (?, ?, ?, ?, ?, 'stars', 'pending', ?, 0, ?, 0, ?, ?, ?, ?)",
           (payment.id, uid, invoice_rub, amount, recipient, int(time.time()), uid, d_pct or None, d_src, method, bp))
        B.order_stamp_price(payment.id, uid, amount)
        B.track(uid, "invoice", method, via=request.get("via", "miniapp"))
    oid = q1("SELECT id FROM orders WHERE payment_id = ?", (payment.id,))[0]
    qc("UPDATE orders SET via = ? WHERE id = ?", (request.get("via", "miniapp"), oid))
    if request.get("pb"):   # заказ из партнерского бота: его доля = надбавка в цене (полная цена = счет + часть с баланса)
        qc("UPDATE orders SET pb_id = ?, pb_cut = ? WHERE id = ?", (request["pb"], partners.cut_of(price, request["pb"], B.pb_promo_pct(uid, amount) if kind != "premium" else 0), oid))
    conf = getattr(payment, "confirmation", None)
    return ok(order=f"o{oid}", pay_url=getattr(conf, "confirmation_url", None), qr=getattr(conf, "confirmation_data", None), method=method,
              crypto=getattr(payment, "crypto_label", None), balance_part=bp, to_pay=invoice_rub)

async def _job_stars(jid, uid, data, price, prev_discount, prev_exp, eff_pct, eff_src):
    t0 = time.time()
    try:
        okk = await B.execute_star_delivery(None, data, uid, price, refund_discount=prev_discount, refund_discount_exp=prev_exp,
                                            discount_src=eff_src, paid_ts=t0, applied_pct=eff_pct, applied_src=eff_src)
    except Exception as ex:
        logging.error(f"webapp job {jid}: {ex}")
        okk = False
    j = jobs.get(jid, {})
    j["status"] = "done" if okk else "failed"
    if okk and j.get("pb"):
        partners.credit(j["pb"], uid, j.get("pb_cut") or 0, f"j{jid}", "оплата с баланса")
    if okk:
        tx = q1("SELECT tx_hash, deliver_sec FROM transactions WHERE user_id = ? ORDER BY id DESC LIMIT 1", (uid,))
        j["tx"], j["sec"] = (tx[0], tx[1]) if tx else (None, time.time() - t0)
    else:
        j["error"] = "звезды не отправлены — деньги вернулись на баланс (если списались). попробуйте позже или напишите в поддержку"

async def _job_premium(jid, uid, data, price):
    t0 = time.time()
    try:
        await B.execute_premium_delivery(None, data, uid, price, t0)
        last = q1("SELECT tx_hash, deliver_sec, created_at FROM transactions WHERE user_id = ? AND premium_months IS NOT NULL ORDER BY id DESC LIMIT 1", (uid,))
        okk = bool(last and last[2] >= t0 - 5)
    except Exception as ex:
        logging.error(f"webapp job {jid}: {ex}")
        okk, last = False, None
    j = jobs.get(jid, {})
    j["status"] = "done" if okk else "failed"
    if okk and j.get("pb"):
        partners.credit(j["pb"], uid, j.get("pb_cut") or 0, f"j{jid}", "premium с баланса")
    if okk:
        j["tx"], j["sec"] = last[0], last[1]
    else:
        j["error"] = "premium не активирован — деньги вернулись на баланс. попробуйте позже или напишите в поддержку"

def _order_state(uid, oid):
    o = q1("SELECT id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, COALESCE(delivery_status, ''), COALESCE(paid_at, 0), payment_id, COALESCE(fail_reason, '') FROM orders WHERE id = ?", (oid,))
    if not o or o[1] != uid:
        return None
    st = "waiting"
    tx = None
    if o[6] == "paid":
        st = {"ok": "done", "failed": "failed"}.get(o[8], "delivering")
        if st == "done":
            col = "premium_months" if o[5] == "premium" else "stars"
            r = q1(f"SELECT tx_hash, deliver_sec, amount_rub FROM transactions WHERE user_id = ? AND {col} = ? AND created_at >= ? ORDER BY id DESC LIMIT 1", (uid, o[3], o[9] - 5))
            tx = r
    elif time.time() - o[7] > 3600:
        st = "expired"
    return {"status": st, "kind": o[5], "amount": o[3], "recipient": o[4], "price": o[2], "id": o[0],
            "tx": tx[0] if tx else None, "sec": tx[1] if tx else None,
            "saved": B.receipt_savings(o[3], tx[2], uid) if tx and o[5] != "premium" else None,   # чек: «у конкурентов было бы ≈ N ₽»
            "paused": B.fragment_paused() and o[6] == "pending",
            "error": o[11] if st == "failed" and o[11].startswith("на балансе не хватило") else None}

async def order_status(request):
    uid = uid_of(request)
    ref = request.match_info["ref"]
    if ref.startswith("j"):
        j = jobs.get(ref[1:])
        if not j or j["uid"] != uid:
            return err("не найдено", 404)
        return ok(status=j["status"], kind=j["kind"], amount=j["amount"], recipient=j["recipient"], price=j["price"],
                  tx=j.get("tx"), sec=j.get("sec"), error=j.get("error"),
                  saved=B.receipt_savings(j["amount"], j["price"], uid) if j["status"] == "done" and j["kind"] != "premium" else None)
    if ref.startswith("o") and ref[1:].isdigit():
        s = _order_state(uid, int(ref[1:]))
        return ok(**s) if s else err("не найдено", 404)
    return err("не найдено", 404)

async def promo_apply(request):
    """поле «промокод» на странице оплаты: та же активация, что ссылка promo_ в боте; после нее страница заново считает цену"""
    uid = uid_of(request)
    code = str((await body(request)).get("code") or "").strip()
    if not code:
        return err("введите промокод")
    okp, text = await B.apply_promo_code(uid, request["user"].get("username"), code, where="сайт" if request.get("via") == "site" else "мини-апп")
    if not okp:
        return err(text)
    p = q1("SELECT type, value FROM promocodes WHERE code = ?", (B.promo_resolve(code),))
    effect = (f"−{p[1]:g}%" if p[0] == "discount" else f"+{p[1]:g} ₽ на баланс" if p[0] == "balance" else f"+{int(p[1])} ⭐") if p else ""
    return ok(msg=text, code=code.strip().upper(), effect=effect)

async def catch_get(request):
    return ok(**B.catch_state(uid_of(request)))

async def catch_start(request):
    r, e = B.catch_start(uid_of(request))
    return err(e) if e else ok(**r)

async def catch_finish(request):
    d = await body(request)
    r, e = B.catch_finish(uid_of(request), d.get("id"), d.get("path"))
    return err(e) if e else ok(**r)

async def wordle_get(request):
    return ok(**B.wordle_state(uid_of(request)))

async def wordle_start(request):
    r, e = B.wordle_start(uid_of(request))
    return err(e) if e else ok(**r)

async def wordle_guess(request):
    d = await body(request)
    r, e = B.wordle_guess(uid_of(request), d.get("id"), d.get("word"))
    return err(e) if e else ok(**r)

async def admin_wordle(request):
    q = request.query
    return ok(**B.wordle_admin(q.get("q", ""), q.get("f", "answer"), int(q.get("page", 1) or 1)))

async def admin_wordle_action(request):
    d = await body(request)
    if d.get("action") not in ("add", "del", "answer"):
        return err("неизвестное действие")
    return ok(**B.wordle_admin_action(d["action"], d.get("words"), bool(d.get("answer", True)), uid_of(request)))

async def puzzle_get(request):
    return ok(**B.puzzle_state(uid_of(request)))

async def puzzle_hint(request):
    cell, e = B.puzzle_hint(uid_of(request), (await body(request)).get("moves"))
    return err(e) if cell is None else ok(cell=cell)

async def puzzle_solve(request):
    moves = (await body(request)).get("moves")
    okp, text = await B.puzzle_solve(uid_of(request), moves)
    return ok(msg=text) if okp else err(text)

async def ttt_get(request):
    return ok(**await B.ttt_state(uid_of(request)))

async def ttt_join(request):
    e = await B.ttt_join(uid_of(request))
    return err(e) if e else ok(**await B.ttt_state(uid_of(request)))

async def ttt_leave(request):
    B.ttt_leave(uid_of(request))
    return ok()

async def ttt_move(request):
    uid = uid_of(request)
    st = await B.ttt_state(uid)
    g = st.get("game")
    if not g or g["status"] != "play":
        return err("партия не идёт")
    e = await B.ttt_apply(g["id"], uid, (await body(request)).get("cell"))
    return err(e) if e else ok(**await B.ttt_state(uid))

async def review_offer_api(request):
    return ok(tx=B.review_offer(uid_of(request)))

async def review_rate_api(request):
    data = await body(request)
    try:
        tx, n = int(data.get("tx")), int(data.get("rating"))
    except (TypeError, ValueError):
        return err("некорректные данные")
    e = await B.rate_tx(uid_of(request), tx, n)
    return err(e) if e else ok(rating=n)

async def review_text_api(request):
    data = await body(request)
    try:
        tx = int(data.get("tx"))
    except (TypeError, ValueError):
        return err("некорректные данные")
    e = await B.review_text_set(uid_of(request), tx, str(data.get("text") or ""))
    return err(e) if e else ok()

async def order_check(request):
    """«я оплатил — проверить»: спрашиваем платежку сразу"""
    uid = uid_of(request)
    ref = request.match_info["ref"]
    if not ref.startswith("o") or not ref[1:].isdigit():
        return err("не найдено", 404)
    o = q1("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, chat_id, msg_id, status FROM orders WHERE id = ?", (int(ref[1:]),))
    if not o or o[2] != uid:
        return err("не найдено", 404)
    if o[9] == "pending":
        try:
            p = await B.check_yookassa_payment(o[1])
            if p.status == "succeeded":
                asyncio.create_task(B.process_successful_order(o[:9], B.payment_paid_ts(p)))
                return ok(paid=True)
        except Exception as ex:
            logging.warning(f"webapp check {ref}: {ex}")
        return ok(paid=False)
    return ok(paid=True)


# ---------------------------------------------------------------- сайт (SITE_URL): витрина без входа, вход через бота

SITE_PACKS = [50, 100, 250, 500, 1000, 2500, 5000]
_site_rv = {"ts": 0.0, "rows": []}

async def guest_price(n: int) -> float:
    """цена N звезд до входа: обычная наценка (база + время + спрос + конкуренты) и поправка за объем, без личных скидок.
    после входа сайт берет цены из /api/shop — со скидками, ценой новичка и grace plus"""
    cost_ton = B.get_star_cost_ton_db()
    ton_rub = await B.price_rate_rub()
    if ton_rub > 0:
        price = n * cost_ton * ton_rub * (1 + B.get_markup_percent(None) / 100.0)
    else:
        price = n * await B.get_dynamic_star_price()
    return price * B.volume_factor(n, None)

def _mask_name(name) -> str:
    n = str(name or "").lstrip("@")
    if not n or not re.match(r"^[A-Za-z0-9_]+$", n):
        return "клиент"
    return "@" + (n[0] + "***" + n[-1] if len(n) > 2 else n[0] + "***")

_RV_BAD = re.compile(r"(х[уy][йияеё]|п[иi]зд|еб[аaуил]|ёб|бля|сук[аи]|жоп|пис[яюье]|сиськ|член|говн|муд[аи]|хер|нах|дерьм|гандон|шлюх|яйц|яич|залуп|секс|порн|http|t\.me|@)", re.I)

def _review_ok(t: str) -> bool:
    """на публичную витрину — только приличные отзывы: без мата и пошлятины, ссылок и упоминаний людей по имени
    (слово с заглавной буквы не в начале фразы — скорее всего имя: «у Егора …»)"""
    t = t.strip()
    if len(t) < 8 or _RV_BAD.search(t):
        return False
    words = re.findall(r"[А-ЯЁA-Zа-яёa-z]+", t)
    return not any(w[0].isupper() and len(w) > 2 and i > 0 for i, w in enumerate(words))

def site_reviews() -> list:
    """последние отзывы с текстом и оценкой 4–5 для витрины (ник скрыт), кэш 10 мин"""
    if time.time() - _site_rv["ts"] < 600:
        return _site_rv["rows"]
    rows = qa("SELECT r.rating, r.text, u.username, t.stars, COALESCE(t.premium_months, 0) FROM reviews r LEFT JOIN users u ON u.user_id = r.user_id "
              "LEFT JOIN transactions t ON t.id = r.tx_id WHERE r.rating >= 4 AND r.text IS NOT NULL AND LENGTH(TRIM(r.text)) >= 8 AND r.user_id NOT IN " + B.NOT_ADMIN +
              " ORDER BY r.rated_at DESC LIMIT 60")
    out = [{"rating": int(r[0]), "text": str(r[1]).strip()[:220], "who": _mask_name(r[2]),
            "item": f"premium {r[4]} мес" if r[4] else (f"{int(r[3]):,} ★".replace(",", " ") if r[3] else "")} for r in rows if _review_ok(str(r[1]))][:6]
    _site_rv.update(ts=time.time(), rows=out)
    return out

async def site_shop(request):
    packs = [{"n": n, "price": round(await guest_price(n), 2)} for n in SITE_PACKS]
    prem = [{"m": m, "price": await B.premium_price_rub(m)} for m in B.PREMIUM_MONTHS]
    avg, cnt = B.reviews_summary()
    dlv = B.delivery_avg_sec()
    return ok(packs=packs, premium=prem, unit=round(await guest_price(250) / 250, 4), hit=hit_pack(), high_price=B.high_price_note(), min=B.MIN_STARS, max=B.MAX_STARS,
              rating=f"{avg:.1f}" if cnt >= B.REVIEWS_MIN_SHOW else None, reviews_n=cnt, delivery=round(dlv, 1) if dlv else None,
              reviews=site_reviews(), paused=B.fragment_paused(), bot=B.BOT_USERNAME, offer=B.OFFER_URL, policy=B.POLICY_URL, channel=B.CHANNEL_URL)

async def site_price(request):
    n = B.parse_int(str(request.query.get("n", "")), B.MIN_STARS, B.MAX_STARS)
    if n is None:
        return err(f"от {B.MIN_STARS} до {B.MAX_STARS}")
    return ok(n=n, price=round(await guest_price(n), 2))

async def site_recipient(request):
    """кто получит звезды: имя и фото по @нику (fragment). state: ok / not_found / not_user / unknown"""
    u = str(request.query.get("u", "")).strip().lstrip("@")
    if not B.USERNAME_RE.match("@" + u):
        return ok(state="bad")
    r = await B.recipient_lookup(u)
    if r is None:
        return ok(state="unknown")
    if not r["ok"]:
        return ok(state=r["reason"])
    photo = r.get("photo") if r.get("photo") and re.match(r"^https://cdn\d*\.telesco\.pe/", r["photo"]) else None
    return ok(state="ok", name=r.get("name") or "", photo=photo)

async def site_login_start(request):
    nonce = secrets.token_urlsafe(18)
    qc("DELETE FROM site_logins WHERE created_at < ?", (int(time.time()) - 900,))
    if (q1("SELECT COUNT(*) FROM site_logins")[0] or 0) > 500:
        return err("слишком много запросов входа — попробуйте через пару минут", 429)
    qc("INSERT INTO site_logins (nonce, created_at, ip, ua) VALUES (?, ?, ?, ?)",
       (nonce, int(time.time()), client_ip(request), (request.headers.get("User-Agent") or "?")[:200]))
    return ok(nonce=nonce, link=f"https://t.me/{B.BOT_USERNAME}?start=sl_{nonce}", tg=f"tg://resolve?domain={B.BOT_USERNAME}&start=sl_{nonce}")

async def site_login_poll(request):
    nonce = request.match_info["nonce"]
    row = q1("SELECT created_at, status, token FROM site_logins WHERE nonce = ?", (nonce,))
    if not row or time.time() - row[0] > 900:
        return err("expired", 410)
    if row[1] == "no":
        qc("DELETE FROM site_logins WHERE nonce = ?", (nonce,))
        return ok(status="denied")
    if row[1] != "ok":
        return ok(status="wait")
    qc("DELETE FROM site_logins WHERE nonce = ?", (nonce,))   # токен отдаем один раз
    return ok(status="ok", token=row[2])

async def site_logout(request):
    tok = request.headers.get("X-Site", "")
    if tok:
        qc("DELETE FROM site_sessions WHERE token = ?", (tok,))
    return ok()

async def approve_site_login(message, nonce: str):
    """/start sl_<nonce>: клиент подтверждает вход на сайте кнопкой. без подтверждения чужая ссылка, подсунутая человеку,
    отдала бы злоумышленнику вход в его аккаунт (баланс, скидки)"""
    uid = message.from_user.id
    row = q1("SELECT created_at, ip, ua, status FROM site_logins WHERE nonce = ?", (nonce,))
    if not B.get_user(uid):
        name = f"@{message.from_user.username}" if message.from_user.username else html.escape(message.from_user.first_name or "")
        B.register_user(uid, name, None)
        qc("UPDATE users SET source = ? WHERE user_id = ?", ("сайт", uid))
        B.track(uid, "start", "сайт", via="site")
    if not row or time.time() - row[0] > 900 or row[3]:
        return await B.bot.send_message(uid, "<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> ссылка для входа устарела. обновите страницу сайта и нажмите «войти» еще раз.")
    kb = B.InlineKeyboardMarkup(inline_keyboard=[[
        B.InlineKeyboardButton(text="да, это я", callback_data=f"site_ok:{nonce}", style="success", icon_custom_emoji_id="5323615283401763691"),
        B.InlineKeyboardButton(text="это не я", callback_data=f"site_no:{nonce}", icon_custom_emoji_id="5323510593573923702"),
    ]])
    await B.bot.send_message(uid,
        f"<tg-emoji emoji-id='5323700903574808437'>🎹</tg-emoji> <b>вход на сайт {html.escape(SITE_HOST)}</b>\n\n"
        f"браузер: {html.escape(_browser(row[2]))}\nip: <code>{html.escape(row[1] or '?')}</code>\n\n"
        "подтвердите, если это вы только что нажали «войти» на сайте. если ссылку прислал кто-то другой — нажмите «это не я»: "
        "иначе он сможет покупать с вашего баланса.",
        reply_markup=kb)

async def confirm_site_login(callback, nonce: str, yes: bool):
    uid = callback.from_user.id
    row = q1("SELECT created_at, status, ua FROM site_logins WHERE nonce = ?", (nonce,))
    if not row or time.time() - row[0] > 900 or row[1]:
        await callback.answer("запрос устарел — нажмите «войти» на сайте еще раз", show_alert=True)
        try:
            await callback.message.edit_reply_markup(reply_markup=None)
        except Exception:
            pass
        return
    await callback.answer()
    if not yes:
        qc("UPDATE site_logins SET status = 'no', user_id = ? WHERE nonce = ?", (uid, nonce))
        return await callback.message.edit_text("<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> вход отклонен. если это были не вы — просто не переходите по чужим ссылкам для входа.")
    token = secrets.token_urlsafe(32)
    now = int(time.time())
    qc("INSERT INTO site_sessions (token, user_id, created_at, expires_at, last_at, ua) VALUES (?, ?, ?, ?, ?, ?)", (token, uid, now, now + SITE_SESSION_TTL, now, row[2]))
    qc("UPDATE site_logins SET status = 'ok', user_id = ?, token = ? WHERE nonce = ?", (uid, token, nonce))
    await callback.message.edit_text("<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> вход подтвержден — вернитесь в браузер, сайт откроется сам.")

async def site_order_tg(request):
    """«прислать счет в telegram»: ссылка на оплату неоплаченного заказа с сайта приходит в чат с ботом — платить с телефона"""
    uid = uid_of(request)
    ref = request.match_info["ref"]
    if not ref.startswith("o") or not ref[1:].isdigit():
        return err("не найдено", 404)
    o = q1("SELECT id, payment_id, user_id, amount_rub, stars, recipient, pay_type, status FROM orders WHERE id = ?", (int(ref[1:]),))
    if not o or o[2] != uid:
        return err("не найдено", 404)
    if o[7] != "pending":
        return err("счет уже оплачен")
    try:
        p = await B.check_yookassa_payment(o[1])
        conf = getattr(p, "confirmation", None)
        link = getattr(conf, "confirmation_url", None) or getattr(conf, "confirmation_data", None)
    except Exception as ex:
        logging.warning(f"site tg {ref}: {ex}")
        link = None
    if not link:
        return err("не удалось получить ссылку на оплату — оплатите на сайте")
    what = (f"telegram premium на {o[4]} мес." if o[6] == "premium" else f"{o[4]} ⭐") + f" для {html.escape(str(o[5]))}"
    kb = B.InlineKeyboardMarkup(inline_keyboard=[[B.InlineKeyboardButton(text=f"оплатить {o[3]:.2f} руб.", url=link, style="success", icon_custom_emoji_id="5323467815699655644")]])
    try:
        await B.bot.send_message(uid, f"<tg-emoji emoji-id='5323791918226781408'>❤️</tg-emoji> <b>счет с сайта</b>\n\n{what}\nк оплате: <b>{o[3]:.2f} руб.</b>\n\n"
                                      "нажмите кнопку — откроется банк. после оплаты звезды придут сами, а сайт покажет статус.", reply_markup=kb)
    except Exception as ex:
        return err("не удалось написать вам в telegram — запустите бота и попробуйте еще раз")
    return ok()


# ---------------------------------------------------------------- клиент: профиль, рефералы

def _when(ts) -> str:
    if not ts:
        return "—"
    d = datetime.datetime.fromtimestamp(ts, B.MSK).date()
    today = datetime.datetime.now(B.MSK).date()
    if d == today:
        return "сегодня"
    if (today - d).days == 1:
        return "вчера"
    months = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"]
    return f"{d.day} {months[d.month - 1]}"

# достижения: ключ, название (одно слово), иконка, цель, метрика, награда, описание
ACHIEVEMENTS = [
    {"key": "buyer", "title": "Покупатель", "icon": "bag", "goal": 15, "unit": "заказов", "metric": "orders", "reward": ("balance", 30),
     "desc": "Сделайте 15 заказов — звёзд или Premium."},
    {"key": "stars", "title": "Звёздный", "icon": "star", "goal": 1500, "unit": "звёзд", "metric": "stars", "reward": ("discount", 5),
     "desc": "Купите суммарно 1 500 звёзд."},
    {"key": "friends", "title": "Друзья", "icon": "people", "goal": 7, "unit": "друзей", "metric": "friends", "reward": ("balance", 50),
     "desc": "Пригласите 7 друзей по своей реферальной ссылке."},
    {"key": "lucky", "title": "Везунчик", "icon": "dice", "goal": 15, "unit": "спинов", "metric": "spins", "reward": ("discount", 3),
     "desc": "Прокрутите ежедневную рулетку 15 раз."},
    {"key": "veteran", "title": "Ветеран", "icon": "shield", "goal": 45, "unit": "дней", "metric": "days", "reward": ("discount", 3),
     "desc": "Будьте с нами 45 дней."},
    {"key": "premium", "title": "Премиум", "icon": "crown", "goal": 2, "unit": "покупки", "metric": "premium", "reward": ("balance", 50),
     "desc": "Купите Telegram Premium дважды."},
    {"key": "generous", "title": "Щедрый", "icon": "gift", "goal": 5, "unit": "подарков", "metric": "gifts", "reward": ("discount", 5),
     "desc": "Купите звёзды или Premium другим людям — 5 раз."},
    {"key": "critic", "title": "Критик", "icon": "chat", "goal": 5, "unit": "оценок", "metric": "ratings", "reward": ("balance", 10),
     "desc": "Оцените 5 покупок — это помогает нам становиться лучше."},
    {"key": "rich", "title": "Богач", "icon": "coin", "goal": 7500, "unit": "₽", "metric": "spent", "reward": ("balance", 150),
     "desc": "Потратьте у нас суммарно 7 500 ₽."},
]

def _reward_text(kind, val) -> str:
    if kind == "spin":
        return f"{val} бонусный спин рулетки" if val == 1 else f"{val} бонусных спина рулетки"
    if kind == "balance":
        return f"+{val} ₽ на баланс"
    return f"скидка {val}% на {B.DISCOUNT_TTL_DAYS} {'день' if B.DISCOUNT_TTL_DAYS == 1 else 'дня' if B.DISCOUNT_TTL_DAYS < 5 else 'дней'}"

def achievements_for(uid: int) -> list:
    u = q1("SELECT orders_count, stars_bought, referrals_count, created_at, total_spent, username FROM users WHERE user_id = ?", (uid,)) or (0, 0, 0, None, 0, None)
    spins = q1("SELECT COUNT(*) FROM roulette_history WHERE user_id = ?", (uid,))[0]
    days = int((time.time() - u[3]) / 86400) if u[3] else 0
    txs = qa("SELECT created_at, recipient, COALESCE(premium_months, 0) FROM transactions WHERE user_id = ?", (uid,))
    own = str(u[5] or "").lstrip("@").lower()
    gifts = sum(1 for _, rc, _ in txs if own and str(rc or "").lstrip("@").lower() not in ("", own))
    cur = {"orders": u[0] or 0, "stars": u[1] or 0, "friends": u[2] or 0, "spins": spins, "days": days,
           "premium": sum(1 for _, _, pm in txs if pm), "gifts": gifts, "spent": int(u[4] or 0),
           "ratings": q1("SELECT COUNT(*) FROM reviews WHERE user_id = ? AND rating IS NOT NULL", (uid,))[0]}
    claimed = {r[0] for r in qa("SELECT key FROM user_achievements WHERE user_id = ?", (uid,))}
    out = []
    for a in ACHIEVEMENTS:
        c = min(a["goal"], int(cur[a["metric"]]))
        out.append({"key": a["key"], "title": a["title"], "icon": a["icon"], "goal": a["goal"], "cur": c, "unit": a["unit"], "desc": a["desc"],
                    "prize": _reward_text(*a["reward"]), "done": c >= a["goal"], "claimed": a["key"] in claimed})
    return out

async def achievement_claim(request):
    uid = uid_of(request)
    data = await body(request)
    a = next((x for x in ACHIEVEMENTS if x["key"] == data.get("key")), None)
    if not a:
        return err("достижение не найдено")
    cur = next(x for x in achievements_for(uid) if x["key"] == a["key"])
    if not cur["done"]:
        return err("достижение ещё не выполнено")
    if q1("SELECT 1 FROM user_achievements WHERE user_id = ? AND key = ?", (uid, a["key"])):
        return err("награда уже получена")
    qc("INSERT OR IGNORE INTO user_achievements (user_id, key, claimed_at) VALUES (?, ?, ?)", (uid, a["key"], int(time.time())))
    kind, val = a["reward"]
    note = ""
    if kind == "spin":
        qc("UPDATE users SET bonus_spins = bonus_spins + ? WHERE user_id = ?", (val, uid))
    elif kind == "balance":
        B.balance_change(uid, val, "reward", a["title"].lower())
    else:
        total, new = B.grant_discount(uid, val, f"достижение «{a['title'].lower()}»")
        if not new:   # награда не потрачена — оставляем ее на потом
            qc("DELETE FROM user_achievements WHERE user_id = ? AND key = ?", (uid, a["key"]))
            return err(f"сейчас уже действует скидка {total:g}% — заберите награду, когда она закончится")
    try:
        await B.log_to_group(f"<tg-emoji emoji-id='5323722958231874072'>❤️</tg-emoji> достижение «{a['title'].lower()}»: пользователь {uid} получил награду — {_reward_text(kind, val)}", B.TOPIC_ACH)
    except Exception:
        pass
    return ok(achievements=achievements_for(uid), prize=_reward_text(kind, val), note=note)

async def profile(request):
    uid = uid_of(request)
    u = request["user"]
    row = q1("SELECT stars_bought, total_spent, balance FROM users WHERE user_id = ?", (uid,))
    pb = request.get("pb")
    if pb and row:   # баланс — кошелек этого партнерского бота
        row = (row[0], row[1], B.pb_balance(uid, pb))
    if pb:   # профиль в партнерском боте — только его покупки (владелец, 24.10.2026)
        spent = q1("SELECT COALESCE(SUM(amount_rub), 0), COALESCE(SUM(stars), 0) FROM transactions WHERE user_id = ? AND pb_id = ?", (uid, pb))
        ok_o = {r[0] for r in qa("SELECT id FROM orders WHERE user_id = ? AND pb_id = ?", (uid, pb))}
        ok_t = {r[0] for r in qa("SELECT id FROM transactions WHERE user_id = ? AND pb_id = ?", (uid, pb))}
    else:
        spent = q1("SELECT COALESCE(SUM(amount_rub), 0), COALESCE(SUM(stars), 0) FROM transactions WHERE user_id = ? AND pb_id IS NULL", (uid,))
    own = f"@{u['username']}".lower() if u.get("username") else None
    items = []
    hist = B.build_order_history(uid)
    if pb:
        hist = [it for it in hist if it["kind"] not in ("plus", "topup") and ((it.get("id") and it["id"] in ok_o) or (it.get("tid") and it["tid"] in ok_t))]
    for it in hist[:20]:
        if it["kind"] == "topup":
            if it["status"].startswith("оплачено"):
                items.append({"title": f"+{it['amount']:.0f} ₽ на баланс", "id": f"#{it['id']}", "sum": it["amount"], "when": _when(it["ts"]), "st": "done", "kind": "topup"})
            continue
        if it["kind"] == "plus":   # grace plus показываем как покупку: «Grace Plus · 30 дней»
            items.append({"title": f"Grace Plus · {it['stars']} дн.", "id": f"#P{it.get('pid')}", "sum": it["amount"], "when": _when(it["ts"]), "st": "done", "kind": "plus", "tx": None})
            continue
        recip = str(it.get("recipient") or "")
        to = "себе" if own and recip.lower() == own else recip
        what = f"Premium {it['stars']} мес" if it["kind"] == "premium" else f"{it['stars']} ★"
        s = it["status"]
        if s.startswith("выдано"):
            st = "done"
        elif s.startswith("ожидает"):
            st = "wait"
        elif s.startswith("не оплачен"):
            st = "unpaid"
        elif time.time() - it["ts"] < 900:
            st = "going"
        else:
            st = "delay"
        items.append({"title": f"{what} → {to}", "id": f"#{it['id']}" if it.get("id") else f"#T{it.get('tid')}", "sum": it["amount"],
                      "when": _when(it["ts"]), "st": st, "kind": it["kind"], "tx": it.get("tx")})
    streak = B.current_streak(uid)
    ub = B.get_user(uid)
    al = B.get_price_alert(uid)
    return ok(team=B.team_status(uid, pb), plus={"active": B.is_plus(uid) and not pb, "until": B.plus_until(uid)}, saved=None if pb else await saved_with_grace(uid), fast_buy=bool(ub and len(ub) > 11 and ub[11]), alert=al[0] if al else None, price_now=round(await B.effective_user_price(uid), 2),
              min_topup=B.MIN_TOPUP, max_topup=B.MAX_TOPUP, first_name=u.get("first_name") or "", username=u.get("username"), stars=int(spent[1] or 0), spent=float(spent[0] or 0),
              achievements=achievements_for(uid), balance=round(row[2], 2) if row else 0, streak=streak, spin_days=B.STREAK_SPIN_DAYS, disc_days=B.STREAK_DISCOUNT_DAYS,
              disc_pct=B.STREAK_DISCOUNT_PCT, orders=items, offer_url=B.OFFER_URL, policy_url=B.POLICY_URL)

async def profile_fast_buy(request):
    """переключатель «быстрая покупка» (как кнопка в профиле бота): включено — бот принимает число звезд сообщением и сразу выставляет счет"""
    uid = uid_of(request)
    ub = B.get_user(uid)
    if not ub:
        return err("нажмите /start в боте")
    new = 0 if (len(ub) > 11 and ub[11]) else 1
    qc("UPDATE users SET fast_buy = ? WHERE user_id = ?", (new, uid))
    return ok(fast_buy=bool(new))

async def price_back(request):
    """«сообщить, когда цена вернётся» с баннера «цена сейчас завышена»: {on: true|false} → {sub}"""
    uid = uid_of(request)
    on = bool((await body(request)).get("on", True))
    if on and not B.get_low_balance_mode():
        return err("цена уже в норме — можно покупать")
    return ok(sub=B.price_back_set(uid, on, request.get("pb")))

async def profile_alert(request):
    """оповещение о цене: тот же порог и те же проверки, что в боте. price пустой/0 — выключить"""
    uid = uid_of(request)
    data = await body(request)
    raw = data.get("price")
    if raw in (None, "", 0, "0"):
        qc("DELETE FROM price_alerts WHERE user_id = ?", (uid,))
        return ok(alert=None)
    try:
        thr = round(float(str(raw).replace(",", ".")), 2)
    except ValueError:
        return err("введите число, например 1,35")
    cur = await B.effective_user_price(uid)
    if thr <= 0.5:
        return err("слишком низкая цена — такой цены не будет")
    if thr >= cur:
        return err(f"сейчас цена уже {cur:.2f} ₽ — введите значение ниже текущей, например {cur * 0.97:.2f}")
    qc("INSERT OR REPLACE INTO price_alerts (user_id, threshold, armed, last_sent) VALUES (?, ?, 1, 0)", (uid, thr))
    return ok(alert=thr)

async def topup(request):
    """пополнение баланса картой РФ (ЮKassa) — как «пополнить баланс» в профиле бота; зачисление делает общий опрос оплат"""
    uid = uid_of(request)
    data = await body(request)
    amount = B.parse_int(str(data.get("amount", "")), B.MIN_TOPUP, B.MAX_TOPUP)
    if amount is None:
        return err(f"сумма должна быть от {B.MIN_TOPUP} до {B.MAX_TOPUP} ₽")
    if not await B.check_subscription(uid):
        B.create_sub_check(uid, 0, amount, "", "topup")
        return ok(need_sub=True, channel_url=channel_url())
    B.pass_sub_check(uid)
    try:
        payment = await B.create_yookassa_payment(amount, "", "bank_card", user_id=uid)
    except Exception as ex:
        logging.error(f"webapp: не удалось создать счет на пополнение: {ex}")
        return err("не удалось создать счет — попробуйте позже")
    qc("INSERT INTO orders (payment_id, user_id, amount_rub, stars, recipient, pay_type, status, created_at, unpaid_logged, chat_id, msg_id, pay_method, via) VALUES (?, ?, ?, 0, '', 'topup', 'pending', ?, 0, ?, 0, 'bank_card', 'miniapp')",
       (payment.id, uid, amount, int(time.time()), uid))
    if request.get("pb"):   # пополнение в партнерском боте — в его кошелек (зачисление идет в контексте бота заказа), доли партнера нет
        qc("UPDATE orders SET pb_id = ?, pb_cut = 0 WHERE payment_id = ?", (request["pb"], payment.id))
    return ok(pay_url=payment.confirmation.confirmation_url, amount=amount)

# ---------------------------------------------------------------- grace plus

async def plus_get(request):
    uid = uid_of(request)
    i = B.plus_info(uid)
    now = int(time.time())
    pending = bool(q1("SELECT 1 FROM plus_payments WHERE user_id = ? AND status = 'pending' AND created_at > ?", (uid, now - 1200)))
    return ok(price=B.PLUS_PRICE, days=B.PLUS_DAYS, cashback_pct=B.PLUS_CASHBACK_PCT, spins_per_day=B.PLUS_SPINS_PER_DAY, active=i["active"], until=i["until"], auto=i["auto"],
              card=i["card"], has_pm=i["has_pm"], ever=i["ever"], renew_price=i["price"], renewals=i["renewals"], fails=i["fails"], started_at=i["started_at"],
              cashback_total=round(B.plus_cashback_total(uid), 2), ref_first=max(B.REF_FIRST_PCT, B.PLUS_REF_FIRST_PCT), ref_next=max(B.REF_NEXT_PCT, B.PLUS_REF_NEXT_PCT), pending=pending, offer_url=getattr(B, "OFFER_URL", "") or "",
              ref_first_base=B.REF_FIRST_PCT, ref_next_base=B.REF_NEXT_PCT, small_adj=B.VOL_SMALL_ADJ, small_max=B.VOL_SMALL_MAX,
              evening_max=max([v for v in B.HOUR_MARKUP_ADJ.values()] + [0]), retry_max=B.PLUS_RETRY_MAX, catch_plus=B.CATCH_TRIES_PLUS, catch_base=B.CATCH_TRIES,
              codes=B.plus_month_codes(uid) if i["active"] else [], codes_n=B.PLUS_CODES_N, codes_pct=B.PLUS_CODES_PCT,
              theme=B.user_theme(uid), themes=[{"id": k, "name": v} for k, v in B.PLUS_THEMES.items()])

async def plus_theme(request):
    uid = uid_of(request)
    e = B.set_user_theme(uid, str((await body(request)).get("theme") or ""))
    return err(e) if e else ok(theme=B.user_theme(uid))

async def plus_subscribe(request):
    """создает счет на оплату (карта РФ с привязкой для автопродления); активирует подписку общий опрос plus_payments_scheduler"""
    uid = uid_of(request)
    d = await body(request)
    try:
        url = await B.plus_start_payment(uid, auto=bool(d.get("auto", True)))
    except Exception as ex:
        logging.error(f"webapp: не удалось создать счет grace plus: {ex}")
        return err("не удалось создать счет — попробуйте позже")
    return ok(pay_url=url)

async def plus_auto(request):
    uid = uid_of(request)
    d = await body(request)
    e = B.plus_set_auto(uid, bool(d.get("on")))
    if e:
        return err(e)
    return ok(auto=bool(d.get("on")))

async def support_get(request):
    uid = uid_of(request)
    row = B.ticket_latest(uid)
    msgs = []
    if row:
        msgs = qa("SELECT side, text, ts FROM ticket_msgs WHERE ticket_id = ? ORDER BY id DESC LIMIT 100", (row[0],))[::-1]
    return ok(status=row[2] if row else None, messages=[{"side": s, "text": t, "ts": ts} for s, t, ts in msgs])

async def support_send(request):
    uid = uid_of(request)
    text = str((await body(request)).get("text") or "").strip()
    if not 1 <= len(text) <= 1000:
        return err("напишите вопрос (до 1000 символов)")
    try:
        await B.ticket_send_user(uid, text)
    except B.TicketError as e:
        return err(str(e), 429 if "слишком" in str(e) else 503)
    return ok()

async def referrals(request):
    uid = uid_of(request)
    refs = qa("SELECT user_id, username, orders_count, stars_bought FROM users WHERE referrer_id = ? ORDER BY created_at DESC LIMIT 30", (uid,))
    total = q1("SELECT COUNT(*) FROM users WHERE referrer_id = ?", (uid,))[0]
    fp, np_ = B.ref_pcts(uid)
    earned = q1("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referrer_id = ?", (uid,))[0] or 0
    buyers = q1("SELECT COUNT(*) FROM users WHERE referrer_id = ? AND orders_count > 0", (uid,))[0] or 0
    avail = B.ref_bonus_available(uid)
    one = await B.ref_star_cost(1000)   # цена звезды по себестоимости (на 1000 — чтобы комиссия сети почти не влияла)
    pbr = B.pb_row(request.get("pb")) if request.get("pb") else None
    if pbr:   # партнерский бот: своя ссылка на его бота, grace plus и своих имен в ссылке нет
        pb = pbr["id"]   # рефералы — только те, кто пришел через этот бот
        refs = qa("SELECT user_id, username, orders_count, stars_bought FROM users WHERE referrer_id = ? AND reg_pb = ? ORDER BY created_at DESC LIMIT 30", (uid, pb))
        total = q1("SELECT COUNT(*) FROM users WHERE referrer_id = ? AND reg_pb = ?", (uid, pb))[0]
        buyers = q1("SELECT COUNT(*) FROM users WHERE referrer_id = ? AND reg_pb = ? AND orders_count > 0", (uid, pb))[0] or 0
        earned = q1("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referrer_id = ? AND referee_id IN (SELECT user_id FROM users WHERE reg_pb = ?)", (uid, pb))[0] or 0
        return ok(link=f"https://t.me/{pbr['username']}?start=ref_{uid}", slug=None, plus=False, slug_prefix="", pb=True,
                  wd_avail=avail, wd_unit=round(one / 1000, 4) if one else None, wd_min=B.REF_WD_MIN, wd_busy=uid in B._ref_wd_busy,
                  has_username=bool(request["user"].get("username")), username=request["user"].get("username"),
                  base_first=B.REF_FIRST_PCT, base_next=B.REF_NEXT_PCT, plus_first=B.REF_FIRST_PCT, plus_next=B.REF_NEXT_PCT,
                  first_pct=fp, next_pct=np_, ref_custom=B.ref_custom_pcts(uid) is not None, plus_boost=False, total=total, earned=round(float(earned), 2), buyers=buyers,
                  unit=round(await B.get_unit_price() * B.pb_mult(), 4),
                  refs=[{"name": uname_of(r[1], r[0]), "stars": r[3] or 0, "bought": bool(r[2]), "av": avatar_url(r[0])} for r in refs])
    return ok(link=B.ref_link(uid), slug=B.ref_slug_of(uid), plus=B.is_plus(uid), slug_prefix=f"t.me/{B.BOT_USERNAME}?start=",
              wd_avail=avail, wd_unit=round(one / 1000, 4) if one else None, wd_min=B.REF_WD_MIN, wd_busy=uid in B._ref_wd_busy,
              has_username=bool(request["user"].get("username")), username=request["user"].get("username"),
              base_first=B.REF_FIRST_PCT, base_next=B.REF_NEXT_PCT, plus_first=max(B.REF_FIRST_PCT, B.PLUS_REF_FIRST_PCT), plus_next=max(B.REF_NEXT_PCT, B.PLUS_REF_NEXT_PCT), first_pct=fp, next_pct=np_, ref_custom=B.ref_custom_pcts(uid) is not None, plus_boost=B.ref_custom_pcts(uid) is None and B.is_plus(uid) and (fp > B.REF_FIRST_PCT or np_ > B.REF_NEXT_PCT), total=total,
              earned=round(float(earned), 2), buyers=buyers, unit=round(await B.get_unit_price(), 4),
              refs=[{"name": uname_of(r[1], r[0]), "stars": r[3] or 0, "bought": bool(r[2]), "av": avatar_url(r[0])} for r in refs])


async def partner_webhook(request):
    """обновления партнерских ботов (вебхук). секрет в адресе и в заголовке telegram; без них — 404"""
    bid = request.match_info["bid"]
    if not bid.isdigit():
        return web.Response(status=404)
    try:
        data = await request.json()
    except Exception:
        return web.Response(status=400)
    okk = await partners.handle_update(int(bid), request.match_info["secret"], request.headers.get("X-Telegram-Bot-Api-Secret-Token", ""), data)
    return web.Response(status=200 if okk else 404)

async def referrals_slug(request):
    uid = uid_of(request)
    e = B.ref_slug_set(uid, str((await body(request)).get("slug") or ""))
    return err(e) if e else await referrals(request)

async def referrals_withdraw(request):
    uid = uid_of(request)
    n = B.parse_int(str((await body(request)).get("stars", "")), B.REF_WD_MIN, B.MAX_STARS)
    e = await B.ref_withdraw_stars(uid, request["user"].get("username"), n if n is not None else -1)
    return err(e) if e else await referrals(request)


# ---------------------------------------------------------------- клиент: рулетка

def _web_label(t, v) -> str:
    if t == "discount": return f"{v:g}%"
    if t == "stars": return f"{v}★"
    if t == "spin": return "спин"
    if t == "vpn_std": return "VPN"
    if t == "vpn_bypass": return "VPN LTE"
    if t == "discount_fast": return f"{v:g}%·{B.DISC_FAST_HOURS}ч"
    if t == "discount_min": return f"{v:g}%·{B.DISC_MIN_STARS}"
    if t == "bonus_stars": return f"+{v:g}★"
    if t == "friend": return "другу"
    if t == "gift_bear": return "мишка"
    if t == "gift_heart": return "сердце"
    if t == "trust": return "trust"   # плашка 50 px и ячейка барабана 70 px — «trust −5%» не влезает; скидка — в названии приза
    return "пусто"

def _roulette_state(uid):
    last, day, n, bonus = B.roulette_row(uid)
    return B.roulette_left_seconds(uid, last, day, n), bonus   # grace plus: два спина, каждый восстанавливается через 24 ч; остальные — раз в 24 часа

async def roulette(request):
    uid = uid_of(request)
    left, bonus = _roulette_state(uid)
    odds = [{"type": t, "val": v, "chance": c, "label": _web_label(t, v)} for t, v, c in B.ROULETTE_ODDS]
    total = sum(c for _, _, c in B.ROULETTE_ODDS)
    return ok(sub=await B.check_subscription(uid), channel_url=channel_url(), has_username=bool(request["user"].get("username")),
              plus=B.is_plus(uid), plus_left=(B.roulette_plus_left(uid) if B.is_plus(uid) else None), lock=B.roulette_discount_lock(uid), free=left == 0, free_in=left, bonus=bonus, odds=odds, empty=max(0, 100 - total),
              ttl_days=B.DISCOUNT_TTL_DAYS)

_spinning: set = set()   # кто крутит прямо сейчас: параллельный запрос бонусного спина проскакивал мимо блока «пока действует скидка»

def _roulette_off(request) -> bool:
    r = B.pb_row(request.get("pb")) if request.get("pb") else None
    return bool(r and not r["roulette_on"])

async def roulette_spin(request):
    uid = uid_of(request)
    if _roulette_off(request):
        return err("рулетка в этом боте выключена")
    if uid in _spinning:
        return err("рулетка уже крутится — подождите пару секунд")
    _spinning.add(uid)
    try:
        return await _roulette_spin(request, uid)
    finally:
        _spinning.discard(uid)

async def _roulette_spin(request, uid):
    username = request["user"].get("username")
    if not username:
        return err("для призов нужен @username в настройках Telegram")
    if not await B.check_subscription(uid):
        return ok(need_sub=True, channel_url=channel_url())
    lock = B.roulette_discount_lock(uid)
    if lock:
        return err(lock)
    left, bonus = _roulette_state(uid)
    if left > 0 and bonus <= 0:
        return err("вы уже крутили рулетку сегодня")
    if left > 0:
        qc("UPDATE users SET bonus_spins = bonus_spins - 1 WHERE user_id = ?", (uid,))
    else:
        B.roulette_free_spin_used(uid)
    u_row = B.get_user(uid)
    ptype, pval = B.roll_roulette_prize(bool(u_row and u_row[3] and u_row[3] > 0))
    qc("INSERT INTO roulette_history (user_id, prize_type, prize_val, created_at) VALUES (?, ?, ?, ?)", (uid, ptype, pval, int(time.time())))
    plog = B.prize_name(ptype, pval)
    await B.log_to_group(f"<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> пользователь {uid} (@{username}) выиграл в рулетке ({'сайт' if request.get('via') == 'site' else 'мини-апп'}): {plog}", B.TOPIC_ROULETTE)
    title, text, link, link_text = "Пусто", "Не повезло — попробуйте завтра", None, None
    if ptype == "spin":
        qc("UPDATE users SET bonus_spins = bonus_spins + 1 WHERE user_id = ?", (uid,))
        title, text = "Бонусный спин", "Крутите ещё раз прямо сейчас"
    elif ptype == "discount":
        final_pct, granted = B.grant_discount(uid, pval)
        title = f"Скидка {pval:g}%"
        text = (f"Применится к следующей покупке, действует {B.DISCOUNT_TTL_DAYS} дн." if granted
                else f"У вас уже есть скидка {final_pct:g}% — она больше, оставляем её")
    elif ptype == "discount_fast":
        final_pct, granted = B.grant_discount(uid, pval, f"рулетка · {B.DISC_FAST_HOURS} ч", ttl=B.DISC_FAST_HOURS * 3600)
        title = f"Скидка {pval:g}% на {B.DISC_FAST_HOURS} часа"
        text = (f"Действует только {B.DISC_FAST_HOURS} часа — успейте купить, потом сгорит" if granted
                else f"У вас уже есть скидка {final_pct:g}% — она больше, оставляем её")
    elif ptype == "discount_min":
        cur = (B.get_user(uid) or [0] * 9)[8] or 0
        title = f"Скидка {pval:g}% от {B.DISC_MIN_STARS} звёзд"
        if cur:   # действующую скидку без условия не меняем на условную
            text = f"У вас уже есть скидка {cur:g}% — оставляем её"
        else:
            B.grant_discount(uid, pval, f"рулетка · от {B.DISC_MIN_STARS} ⭐")
            text = f"Сработает на заказ от {B.DISC_MIN_STARS} звёзд, действует {B.DISCOUNT_TTL_DAYS} дн."
    elif ptype == "bonus_stars":
        B.give_bonus_stars(uid, int(pval))
        total = B.bonus_stars_of(uid)
        title = f"+{pval:g} звёзд к покупке"
        text = "Придут вместе со следующей покупкой звёзд" + (f" · всего накоплено {total}" if total > pval else "")
    elif ptype == "friend":
        code, plink = B.make_friend_promo(uid, pval)
        title = f"Скидка {pval:g}% для друга"
        text = "Отправьте ссылку тому, кто ещё не покупал, — скидка на его первую покупку. Ссылка также в чате с ботом"
        link = "https://t.me/share/url?url=" + urllib.parse.quote(plink, safe="") + "&text=" + urllib.parse.quote(f"дарю скидку {pval:g}% на первую покупку telegram stars")
        link_text = "Отправить другу"
        try:
            await B.bot.send_message(uid, f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>скидка {pval:g}% для друга</b>\n\nперешлите эту ссылку тому, кто еще не покупал у нас, — скидка сработает на его первую покупку (один раз):\n{plink}")
        except Exception as ex:
            logging.info(f"friend promo message {uid}: {ex}")
    elif ptype in B.ROULETTE_GIFTS:
        gid, gname = B.ROULETTE_GIFTS[ptype]
        res = await B.send_telegram_gift(uid, gid, "", reason="рулетка")   # подарок без подписи
        if res == "failed":   # telegram отказал — без приза не оставляем
            qc("UPDATE users SET bonus_spins = bonus_spins + 1 WHERE user_id = ?", (uid,))
            qc("UPDATE roulette_history SET prize_type = 'spin', prize_val = 1 WHERE id = (SELECT MAX(id) FROM roulette_history WHERE user_id = ?)", (uid,))
            ptype, pval, title, text = "spin", 1, "Бонусный спин", "Подарок не отправился — крутите ещё раз"
        else:
            title = f"Подарок: {gname}"
            text = "Уже в вашем профиле Telegram" if res == "sent" else "Отправим чуть позже — подарок в очереди"
    elif ptype in B.VPN_TIERS:
        tier, tier_name = B.VPN_TIERS[ptype]
        got = B.take_vpn_coupon(tier, uid)
        if not got:
            qc("UPDATE users SET bonus_spins = bonus_spins + 1 WHERE user_id = ?", (uid,))
            # в истории должен остаться приз, который человек реально получил
            qc("UPDATE roulette_history SET prize_type = 'spin', prize_val = 1 WHERE id = (SELECT MAX(id) FROM roulette_history WHERE user_id = ?)", (uid,))
            ptype, pval, title, text = "spin", 1, "Бонусный спин", "Крутите ещё раз прямо сейчас"
        else:
            code, link = got
            try:
                await B.bot.send_message(uid, f"<tg-emoji emoji-id='5443000311780255693'>🎲</tg-emoji> <b>ваш купон на подписку richvpn</b> ({tier_name} на месяц):\n\n<a href=\"{link}\">активировать подписку</a>\n\nнажмите на ссылку — откроется бот richvpn и подписка активируется. купон одноразовый.", disable_web_page_preview=True)
                in_chat = True
            except Exception as ex:
                # человек не запускал бота или заблокировал его — купон уже его, отдаем ссылку прямо в мини-аппе
                in_chat = False
                logging.error(f"webapp vpn coupon {uid}: {ex}")
                await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch купон richvpn ({tier_name}) для {uid} (@{username}) не дошел в чат: <code>{html.escape(str(ex)[:120])}</code>\n\nссылка показана ему в мини-аппе, купон: <code>{code}</code>", B.TOPIC_MAIN)
            title = "VPN LTE на месяц" if ptype == "vpn_bypass" else "VPN на месяц"
            text = f"Подписка richvpn, {tier_name} — " + ("купон пришёл в чат" if in_chat else "нажмите, чтобы активировать")
            left_c = B.vpn_stock(tier)
            if left_c in (10, 5, 0):
                await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch купоны richvpn ({tier_name}): осталось <b>{left_c}</b>", B.TOPIC_MAIN)
    elif ptype == "trust":
        code = B.take_trust_coupon(uid)
        if not code:   # промокоды кончились между розыгрышем и выдачей — без приза не оставляем
            qc("UPDATE users SET bonus_spins = bonus_spins + 1 WHERE user_id = ?", (uid,))
            qc("UPDATE roulette_history SET prize_type = 'spin', prize_val = 1 WHERE id = (SELECT MAX(id) FROM roulette_history WHERE user_id = ?)", (uid,))
            ptype, pval, title, text = "spin", 1, "Бонусный спин", "Крутите ещё раз прямо сейчас"
        else:
            in_chat = True
            try:
                await B.bot.send_message(uid, f"<tg-emoji emoji-id='5323350541617637482'>💍</tg-emoji> <b>скидка {pval:g}% в trust market</b>\n\n"
                                              f"ваш промокод: <code>{code}</code>\n\nвведите его при покупке в <a href=\"{B.TRUST_BOT_URL}\">боте trust market</a> или на сайте "
                                              f"<a href=\"{B.TRUST_SITE_URL}\">{B.TRUST_SITE_URL.split('://')[-1]}</a>. промокод одноразовый.", disable_web_page_preview=True)
            except Exception as ex:
                in_chat = False
                logging.error(f"webapp trust coupon {uid}: {ex}")
            title = f"Скидка {pval:g}% в Trust Market"
            text = f"Промокод {code} — " + ("он же пришёл в чат с ботом" if in_chat else "сохраните его") + ". Введите при покупке в Trust Market"
            link, link_text = B.TRUST_BOT_URL, "Открыть Trust Market"
            left_c = B.trust_stock()
            if left_c in (20, 10, 5, 0):
                await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> @cakewatch промокоды trust market для рулетки: осталось <b>{left_c}</b>", B.TOPIC_MAIN)
    elif ptype == "stars":
        fctx = {}
        okk = await B.issue_stars_via_fragment(f"@{username}", pval, fctx)
        if not okk:
            hint = ("fragment не ответил вовремя — звезды могли уйти, <b>сначала проверьте кошелек</b>" if fctx.get("ambiguous")
                    else f"причина: <code>{html.escape(str(fctx.get('err_text') or 'неизвестно')[:150])}</code>")
            await B.log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> @cakewatch приз рулетки <b>{pval} звезд</b> для {uid} (@{username}) не выдан\n\n{hint}", B.TOPIC_MAIN)
        if okk:
            title, text = f"{pval} звёзд!", f"Уже зачислены на @{username}"
            asyncio.create_task(B.check_wallet_and_adjust_markup())
        else:
            title, text = f"{pval} звёзд", "Ошибка отправки — напишите в поддержку, мы выдадим вручную"
    left, bonus = _roulette_state(uid)
    return ok(type=ptype, val=pval, label=_web_label(ptype, pval), title=title, text=text, link=link, link_text=link_text, free=left == 0, free_in=left, bonus=bonus,
              lock=B.roulette_discount_lock(uid))


# ---------------------------------------------------------------- админка: сводка

def _bounds(p: str):
    """период сводки: (начало, точек графика, шаг, подписи оси, конец, начало и конец периода для сравнения). все границы — по МСК"""
    now = datetime.datetime.now(B.MSK)
    now_ts = int(time.time())
    day0 = now.replace(hour=0, minute=0, second=0, microsecond=0)
    hours = [f"{h:02d}" for h in range(0, 24, 4)]
    if p == "t":
        st = int(day0.timestamp())
        return st, 12, 7200, hours, now_ts, st - (now_ts - st), st
    if p == "y":   # вчера: полные сутки, сравнение — с позавчера
        st = int((day0 - datetime.timedelta(days=1)).timestamp())
        return st, 12, 7200, hours, st + 86400, st - 86400, st
    if p == "7":
        start = (now - datetime.timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        days = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
        st = int(start.timestamp())
        return st, 7, 86400, [days[(start + datetime.timedelta(days=i)).weekday()] for i in range(7)], now_ts, st - (now_ts - st), st
    if p == "m":   # этот месяц: с 1-го числа, точка на день; сравнение — с теми же днями прошлого месяца
        start = day0.replace(day=1)
        st, n = int(start.timestamp()), now.day
        idx = sorted({round(i * (n - 1) / 4) for i in range(5)}) if n > 1 else [0]
        lbl = [(start + datetime.timedelta(days=i)).strftime("%d.%m") for i in idx]
        prev = (start - datetime.timedelta(days=1)).replace(day=1)
        pst = int(prev.timestamp())
        return st, n, 86400, lbl, now_ts, pst, min(st, pst + (now_ts - st))
    if p == "30":
        start = (now - datetime.timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        lbl = [(start + datetime.timedelta(days=i)).strftime("%d.%m") for i in range(0, 30, 6)]
        st = int(start.timestamp())
        return st, 15, 2 * 86400, lbl, now_ts, st - (now_ts - st), st
    first = q1("SELECT MIN(created_at) FROM transactions")[0] or int(time.time()) - 86400
    span = max(86400, int(time.time()) - first)
    n = 10
    lbl = [datetime.datetime.fromtimestamp(first + span * i / 4, B.MSK).strftime("%d.%m") for i in range(5)]
    return first, n, span / n, lbl, now_ts, first - span, first

@live_cache(3.0)
async def admin_summary(request):
    p = request.query.get("p", "7")
    users = q1("SELECT COUNT(*), COALESCE(SUM(balance), 0), COALESCE(SUM(stars_bought), 0), COALESCE(SUM(orders_count), 0), COALESCE(SUM(total_spent), 0) FROM users")
    # итоги «за всё время» — по таблице продаж, а не по счетчикам в профилях: счетчики расходятся с продажами и пропадают при удалении аккаунта
    sold_all = q1(f"SELECT COALESCE(SUM(stars), 0), COUNT(*), COALESCE(SUM(amount_rub), 0) FROM transactions WHERE {B.OWN_OUT} AND {B.TX_REAL}")
    sub_total = q1("SELECT COUNT(*) FROM sub_checks")[0] or 0
    sub_passed = q1("SELECT COUNT(*) FROM sub_checks WHERE status = 'passed'")[0] or 0
    price = await B.get_unit_price()
    base = B.get_base_markup(); weekend = round(B.base_markup_now() - base, 2); hour = B.markup_adjust_now(); surge = B.surge_adjust_now()
    normal = max(1.0, base + weekend + hour + surge)
    comp = B.comp_adjust_now(normal)
    cost_ton = B.get_star_cost_ton_db()
    ton_rub = (await B.get_rates())[0] or float(B._setting("last_ton_rub", 0) or 0)   # живой курс (кэш 30 с), сохраненный — запасной
    wallet = float(B._setting("last_wallet_ton", 0) or 0)
    wallet_usdt = float(B._setting("last_wallet_usdt", 0) or 0)   # USDT на кошельке (оплата fragment в USDT, 02.11.2026)
    approx = int(max(0, B.wallet_equiv_ton(wallet, wallet_usdt) - 0.05) / cost_ton) if cost_ton > 0 else 0
    run_days, rate = B.wallet_runway(wallet)
    day_start = int(datetime.datetime.now(B.MSK).replace(hour=0, minute=0, second=0, microsecond=0).timestamp())
    _, _, profit_all = B.net_profit()
    _, _, profit_today = B.net_profit(day_start)
    problems = B.find_problem_orders()
    since7 = B.period_start("7")
    fc = B.funnel_counts(since7)
    dl24 = [r[0] for r in qa("SELECT deliver_sec FROM transactions WHERE created_at >= ? AND deliver_sec IS NOT NULL", (int(time.time()) - 86400,))]
    # период
    st, n, step, xl, en, prev_st, prev_en = _bounds(p)
    now = min(time.time(), en)
    rev, prof, pl, pords, pstars = [], [], [], [], []
    for i in range(n):
        a, b = st + i * step, st + (i + 1) * step
        r, oc, sc = q1(f"SELECT COALESCE(SUM(amount_rub), 0), COUNT(*), COALESCE(SUM(stars), 0) FROM transactions WHERE created_at >= ? AND created_at < ? AND {B.OWN_OUT} AND {B.TX_REAL}", (a, b))
        c = q1("SELECT COALESCE(SUM(cost_rub), 0) FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", (a, b))[0]
        pr = B.plus_income(int(a), int(b))[1]   # подписки grace plus: в выручку и прибыль без себестоимости
        ar, ac, _ = AP.api_profit_rub(int(a), int(b))   # API-партнёры: в прибыль — наш доход с выдач
        rev.append(round(r + pr)); prof.append(round(r + pr - c - sum(B.bonus_expense(int(a), int(b))) + ar - ac)); pords.append(oc); pstars.append(sc)
        da, db = datetime.datetime.fromtimestamp(a, B.MSK), datetime.datetime.fromtimestamp(min(b, now), B.MSK)
        pl.append(f"{da:%d.%m %H:%M}–{db:%H:%M}" if step < 86400 else f"{da:%d.%m.%Y}")
    _, _, p_profit = B.net_profit(int(st), en)
    _, _, prev_profit = B.net_profit(int(prev_st), int(prev_en))
    turn = q1(f"SELECT COALESCE(SUM(amount_rub), 0), COALESCE(SUM(stars), 0), COUNT(*) FROM transactions WHERE created_at >= ? AND created_at < ? AND {B.OWN_OUT} AND {B.TX_REAL}", (st, en))
    topups = q1("SELECT COALESCE(SUM(amount_rub), 0) FROM orders WHERE pay_type = 'topup' AND status = 'paid' AND COALESCE(paid_at, created_at) >= ? AND COALESCE(paid_at, created_at) < ?", (st, en))[0]
    new_users = q1("SELECT COUNT(*) FROM users WHERE created_at >= ? AND created_at < ?", (0 if p not in ("t", "y", "7", "m", "30") else st, en))[0]
    sg = q1("SELECT COUNT(*), COALESCE(SUM(status = 'passed'), 0) FROM sub_checks WHERE created_at >= ? AND created_at < ?", (st, en))
    pfc = B.funnel_counts(int(st), None, en)
    recent = _orders_rows(limit=6)
    # оборот по дням за последние 7 дней (МСК, сегодня — первым), по полной цене заказов
    d0 = datetime.datetime.now(B.MSK).replace(hour=0, minute=0, second=0, microsecond=0)
    wd = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
    days7 = []
    for i in range(7):
        ds = d0 - datetime.timedelta(days=i)
        a = int(ds.timestamp())
        r, oc = q1(f"SELECT COALESCE(SUM(amount_rub), 0), COUNT(*) FROM transactions WHERE created_at >= ? AND created_at < ? AND {B.OWN_OUT} AND {B.TX_REAL}", (a, a + 86400))
        days7.append({"wd": wd[ds.weekday()], "dm": ds.strftime("%d.%m"), "rev": round(r), "orders": oc, "today": i == 0})
    return ok(
        profit_today=profit_today, profit_all=profit_all, users=users[0], balances=users[1], stars_total=sold_all[0], orders_total=sold_all[1],
        plus_active=(q1("SELECT COUNT(*) FROM plus_subs WHERE until > ?", (int(time.time()),)) or [0])[0], plus_all=B.plus_income()[1],
        hit=hit_pack(), hit_buyers=_hit_buyers(), turnover=sold_all[2] + B.plus_income()[1], sub_pct=(sub_passed / sub_total * 100) if sub_total else 0, sub_passed=sub_passed, sub_total=sub_total,
        price=price, markup=B.get_markup_percent(), base=base, weekend=weekend, hour=hour, surge=surge, comp=comp, newbie=B.NEWBIE_MARKUP,
        cost=cost_ton * (B.ton_cost_rate() or ton_rub), frag_base=float(B._setting("star_base_ton", cost_ton)), frag_total=cost_ton, frag_comm=float(B._setting("star_commission_pct", 0)),
        ton_rub=ton_rub, cost_rate=B.ton_cost_rate(), cost_prem=(B.cost_prem() if B.COST_RATE_FLOAT else None), wallet=wallet, wallet_usdt=round(wallet_usdt, 2), usdt_cost_rate=B.usdt_cost_rate(), approx=approx, runway=run_days, rate=rate,
        cost_avg=B.hist_rate("TON"), usdt_avg=B.hist_rate("USDT"), paper=(await B.wallet_paper())["paper"], fx_all=round(B.fx_gain(), 2), fx_from=B.FX_FROM,
        bot_stars=await bot_star_balance(), stars_low=B.LOW_STARS_LIMIT,
        problems=[{"id": o["id"], "item": (f"Premium {o['stars']} мес" if o.get("premium") else f"{o['stars']} ★"), "to": o["recipient"], "sum": o["amount"],
                   "reason": o["reason"] or ("выдача не завершилась" if o["status"] != "failed" else "fragment отказал"), "ago": B.humanize_sec(time.time() - o["paid_at"])} for o in problems],
        funnel7=(fc["paid"] / fc["start"] * 100) if fc.get("start") else 0,
        ab_test=ab_test_payload(),
        median24=B._percentile(dl24, 0.5) if dl24 else None,
        paused=B.fragment_paused(),
        period={"rev": rev, "prof": prof, "xl": xl, "pl": pl, "pords": pords, "pstars": pstars, "profit": p_profit, "prev_profit": prev_profit, "turnover": turn[0] + topups + B.plus_income(int(st), int(en))[1], "stars": turn[1],
                "orders": turn[2], "new_users": new_users, "sub_total": sg[0], "sub_passed": sg[1], "funnel": [pfc[s] for s, _ in B.FUNNEL_STEPS], "fx": round(B.fx_gain(int(st), en), 2),
                "devices": device_stats(int(st), int(en))},
        recent=recent, health=B.health_report(limit=5), days7=days7)


async def admin_health(request):
    return ok(**B.health_report(limit=50))

async def admin_tickets(request):
    rows = qa("""SELECT t.id, t.user_id, t.status, t.created_at, t.last_at,
        (SELECT COUNT(*) FROM ticket_msgs m WHERE m.ticket_id = t.id),
        (SELECT text FROM ticket_msgs m WHERE m.ticket_id = t.id ORDER BY m.id DESC LIMIT 1),
        (SELECT side FROM ticket_msgs m WHERE m.ticket_id = t.id ORDER BY m.id DESC LIMIT 1)
        FROM tickets t ORDER BY (t.status = 'open') DESC, COALESCE((SELECT until FROM plus_subs s WHERE s.user_id = t.user_id), 0) > strftime('%s', 'now') DESC, t.last_at DESC LIMIT 100""")
    return ok(rows=[{"id": tid, "uid": uid, "label": B._ticket_label(uid), "status": st, "created": c, "last": la,
                     "count": n, "last_text": lt or "", "last_side": ls or ""} for tid, uid, st, c, la, n, lt, ls in rows])

async def admin_ticket(request):
    tid = int(request.match_info["tid"])
    row = qa("SELECT id, user_id, status, created_at, last_at FROM tickets WHERE id = ?", (tid,))
    if not row:
        return err("обращение не найдено", 404)
    tid, uid, st, c, la = row[0]
    msgs = qa("SELECT side, text, ts FROM ticket_msgs WHERE ticket_id = ? ORDER BY id DESC LIMIT 200", (tid,))[::-1]
    return ok(id=tid, uid=uid, label=B._ticket_label(uid), status=st, created=c, last=la,
              messages=[{"side": side, "text": text, "ts": ts} for side, text, ts in msgs])

async def admin_ticket_close(request):
    tid = int(request.match_info["tid"])
    try:
        await B.ticket_close_admin(tid)
    except B.TicketError as e:
        return err(str(e))
    return ok(done=True)

async def admin_ticket_reply(request):
    tid = int(request.match_info["tid"])
    text = str((await body(request)).get("text") or "").strip()
    if not 1 <= len(text) <= 2000:
        return err("напишите ответ (до 2000 символов)")
    try:
        await B.ticket_reply_admin(tid, text)
    except B.TicketError as e:
        return err(str(e))
    return ok(done=True)

async def admin_tickets_state(request):
    open_n = qa("SELECT COUNT(*) FROM tickets WHERE status = 'open'")[0][0]
    max_id = qa("SELECT COALESCE(MAX(id), 0) FROM tickets")[0][0]
    latest = None
    if max_id:
        tid, uid = qa("SELECT id, user_id FROM tickets WHERE id = ?", (max_id,))[0]
        first = qa("SELECT text FROM ticket_msgs WHERE ticket_id = ? AND side = 'user' ORDER BY id LIMIT 1", (tid,))
        latest = {"id": tid, "label": B._ticket_label(uid), "text": (first[0][0] if first else "")[:160]}
    return ok(open=open_n, max_id=max_id, latest=latest)

async def admin_competitors(request):
    try:
        days = int(request.query.get("days", "30"))
    except ValueError:
        days = 30
    return ok(**B.price_history(days))


# ---------------------------------------------------------------- админка: воронка, выдача

_bs_cache = {"ts": 0.0, "n": None}

async def bot_star_balance():
    """звезды самого бота (для подарков-мишек), кэш 60 с; None — не удалось получить"""
    if time.time() - _bs_cache["ts"] < 60:
        return _bs_cache["n"]
    res, err = await B.tg_api("getMyStarBalance", {})
    if res is not None and not err:
        _bs_cache.update(ts=time.time(), n=int(res.get("amount", 0)))
    return _bs_cache["n"]

async def admin_funnel(request):
    p = request.query.get("p", "7")
    if p not in B.PERIOD_NAMES:
        p = "7"
    since = B.period_start(p)
    via = request.query.get("v", "all")
    if via not in B.FUNNEL_VIA:
        via = "all"
    c = B.funnel_counts(since, via)
    na = B.NOT_ADMIN
    repeat = q1("SELECT COUNT(*) FROM (SELECT user_id FROM transactions WHERE user_id NOT IN " + na + " GROUP BY user_id HAVING COUNT(*) >= 2 AND MAX(created_at) >= ?)", (since,))[0]
    sg = q1("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = 'sub_gate' AND ts >= ? AND user_id NOT IN " + na, (since,))[0]
    sp = q1("SELECT COUNT(DISTINCT user_id) FROM events WHERE step = 'sub_pass' AND ts >= ? AND user_id NOT IN " + na, (since,))[0]
    ns = B.nudge_stats(since)
    src = []
    for s, n in qa("SELECT COALESCE(source, 'не определен'), COUNT(*) FROM users WHERE COALESCE(created_at, 0) >= ? AND user_id NOT IN " + na + " GROUP BY 1 ORDER BY 2 DESC LIMIT 12", (since,)):
        cond, args = ("u.source IS NULL", (since,)) if s == "не определен" else ("u.source = ?", (s, since))
        b, r = q1(f"SELECT COUNT(DISTINCT t.user_id), COALESCE(SUM(t.amount_rub), 0) FROM users u JOIN transactions t ON t.user_id = u.user_id WHERE {cond} AND COALESCE(u.created_at, 0) >= ? AND u.user_id NOT IN {na}", args)
        src.append({"src": s, "came": n, "bought": b, "rev": r})
    since_ev = int(B._setting("events_since", 0) or 0)
    return ok(counts=[c[s] for s, _ in B.FUNNEL_STEPS], via=via, mid_missing=since < since_ev, repeat=repeat, sub_gate=sg, sub_pass=sp,
              nudges=[ns["cart"], ns["invoice"], ns["idle"]], sources=src, nudges_on=B._setting("funnel_nudges", "1") == "1",
              ab_test=ab_test_payload(), devices=device_stats(since))

def ab_test_payload() -> dict:
    ab = B.newbie_test_stats(7)
    return {"on": bool(B.AB_NEWBIE_ON), "extra": B.AB_NEWBIE_EXTRA, "base": B.newbie_markup(),
            "a": ab["A"], "b": ab["B"]}

async def admin_heatmap(request):
    try:
        days = min(90, max(7, int(request.query.get("days", "30"))))
    except ValueError:
        days = 30
    since = int(time.time()) - days * 86400
    grid = [[0] * 24 for _ in range(7)]
    for (ts,) in qa("SELECT created_at FROM transactions WHERE created_at >= ? AND user_id NOT IN " + B.NOT_ADMIN, (since,)):
        d = datetime.datetime.fromtimestamp(ts, B.MSK)
        grid[d.weekday()][d.hour] += 1
    return ok(days=days, grid=grid, total=sum(map(sum, grid)))

async def admin_hours_suggest(request):
    """предложение расписания наценки по часам из реальных покупок за 30 дней (расчёт — B.hours_suggest_calc, тот же, что в ночной автонастройке). применяет админ сам"""
    return ok(auto=B.hours_auto_on(), **B.hours_suggest_calc())

PLUS_FILTERS = ("active", "auto", "manual", "ended", "all")

def plus_stats():
    """сводка grace plus (подписчики, доход, оттоки, кэшбэк) + сырой список подписок и оплат — для фильтра «Grace Plus» в клиентах"""
    now = int(time.time())
    day = 86400
    subs = qa("SELECT s.user_id, u.username, s.until, s.auto, s.pm_id, s.card, s.price, s.started_at, s.renewals, s.fails, s.cancelled_at FROM plus_subs s LEFT JOIN users u ON u.user_id = s.user_id")
    paid = {r[0]: (r[1], r[2]) for r in qa("SELECT user_id, COUNT(*), COALESCE(SUM(amount), 0) FROM plus_payments WHERE status = 'paid' GROUP BY user_id")}
    def is_act(r): return (r[2] or 0) > now
    def is_auto(r): return bool(r[3] and r[4])
    act = [r for r in subs if is_act(r)]
    act_auto = [r for r in act if is_auto(r)]
    ended = [r for r in subs if (r[2] or 0) > 0 and not is_act(r)]
    users_total = (q1("SELECT COUNT(*) FROM users") or [0])[0]
    buyers = (q1("SELECT COUNT(DISTINCT user_id) FROM transactions") or [0])[0]
    n_all, sum_all = B.plus_income()
    n30, sum30 = B.plus_income(now - 30 * day)
    n7, sum7 = B.plus_income(now - 7 * day)
    n_day, sum_day = B.plus_income(now - day)
    first_paid = lambda since: (q1("SELECT COUNT(DISTINCT user_id) FROM plus_payments WHERE status = 'paid' AND kind = 'first' AND COALESCE(paid_at, created_at) >= ?", (since,)) or [0])[0]
    renew_ok = (q1("SELECT COUNT(*) FROM plus_payments WHERE kind = 'renew' AND status = 'paid'") or [0])[0]
    renew_bad = (q1("SELECT COUNT(*) FROM plus_payments WHERE kind = 'renew' AND status = 'canceled'") or [0])[0]
    cb_all = float((q1("SELECT COALESCE(SUM(delta), 0) FROM balance_log WHERE reason = 'cashback'") or [0])[0] or 0)
    cb30 = float((q1("SELECT COALESCE(SUM(delta), 0) FROM balance_log WHERE reason = 'cashback' AND ts >= ?", (now - 30 * day,)) or [0])[0] or 0)
    churn30 = sum(1 for r in ended if (r[2] or 0) >= now - 30 * day)
    act_ids = [r[0] for r in act]
    # покупки звезд активных подписчиков за 30 дней (чтобы видеть, окупается ли кэшбэк и скидки)
    buy30 = q1(f"SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM transactions WHERE created_at >= ? AND user_id IN ({','.join(map(str, act_ids)) or '0'})", (now - 30 * day,))
    days14 = []
    d0 = datetime.datetime.now(B.MSK).replace(hour=0, minute=0, second=0, microsecond=0)
    for i in range(14):
        a = int((d0 - datetime.timedelta(days=i)).timestamp())
        n, sm = B.plus_income(a, a + day)
        days14.append({"dm": (d0 - datetime.timedelta(days=i)).strftime("%d.%m"), "n": n, "sum": round(sm, 2), "today": i == 0})
    stats = {
        "active": len(act), "active_auto": len(act_auto), "active_manual": len(act) - len(act_auto), "ended": len(ended), "ever": len(subs),
        "price": B.PLUS_PRICE, "mrr_auto": round(sum((r[6] or B.PLUS_PRICE) for r in act_auto), 2), "mrr_all": round(sum((r[6] or B.PLUS_PRICE) for r in act), 2),
        "rev_all": round(sum_all, 2), "rev_30": round(sum30, 2), "rev_7": round(sum7, 2), "rev_day": round(sum_day, 2), "pay_all": n_all, "pay_30": n30,
        "new_7": first_paid(now - 7 * day), "new_30": first_paid(now - 30 * day), "churn_30": churn30,
        "renew_ok": renew_ok, "renew_bad": renew_bad,
        "expiring_3d": sum(1 for r in act if (r[2] or 0) <= now + 3 * day), "due_auto_3d": sum(1 for r in act_auto if (r[2] or 0) <= now + 3 * day),
        "share_users": round(len(act) / users_total * 100, 2) if users_total else 0, "share_buyers": round(len(act) / buyers * 100, 2) if buyers else 0,
        "cashback_all": round(cb_all, 2), "cashback_30": round(cb30, 2), "buy30_n": buy30[0], "buy30_sum": round(buy30[1], 2),
        "avg_paid": round(sum_all / len(subs), 2) if subs else 0,
        "ref_first": B.PLUS_REF_FIRST_PCT, "ref_next": B.PLUS_REF_NEXT_PCT, "cashback_pct": B.PLUS_CASHBACK_PCT, "days14": days14}
    return stats, subs, paid

async def admin_plus(request):
    """grace plus для админа (старый экран; теперь это фильтр «Grace Plus» в клиентах): сводка и список подписчиков"""
    f = request.query.get("f", "active")
    f = f if f in PLUS_FILTERS else "active"
    qtext = (request.query.get("q") or "").strip().lower().lstrip("@")
    page, per = _page_args(request)
    now = int(time.time())
    day = 86400
    stats, subs, paid = plus_stats()
    def row(r):
        uid, un, until, auto, pm, card, price, started, renewals, fails, cancelled = r
        pn, ps = paid.get(uid, (0, 0))
        return {"id": uid, "name": uname_of(un, uid), "av": avatar_url(uid), "until": until or 0, "active": (until or 0) > now, "auto": bool(auto and pm), "has_pm": bool(pm), "card": card or "",
                "price": price or B.PLUS_PRICE, "started": started or 0, "renewals": renewals or 0, "fails": fails or 0, "paid_n": pn, "paid_sum": round(ps, 2),
                "days_left": round(((until or 0) - now) / day, 1)}
    rows = [row(r) for r in subs]
    if qtext:
        rows = [x for x in rows if qtext in (x["name"] + " " + str(x["id"])).lower()]
    counts = {"active": sum(1 for x in rows if x["active"]), "auto": sum(1 for x in rows if x["active"] and x["auto"]), "manual": sum(1 for x in rows if x["active"] and not x["auto"]),
              "ended": sum(1 for x in rows if not x["active"]), "all": len(rows)}
    if f == "active": rows = [x for x in rows if x["active"]]
    elif f == "auto": rows = [x for x in rows if x["active"] and x["auto"]]
    elif f == "manual": rows = [x for x in rows if x["active"] and not x["auto"]]
    elif f == "ended": rows = [x for x in rows if not x["active"]]
    rows.sort(key=lambda x: (0 if x["active"] else 1, x["until"] if x["active"] else -x["until"]))   # активные — по ближайшему концу, истекшие — недавние первыми
    found = len(rows)
    pages = max(1, -(-found // per)); page = min(page, pages)
    return ok(stats=stats, rows=rows[(page - 1) * per: page * per], found=found, page=page, pages=pages, per=per, counts=counts, f=f)

async def admin_partners(request):
    """партнерские боты для админки: итоги, боты с аналитикой, заявки на вывод"""
    return ok(**partners.overview())

async def admin_partner_payout(request):
    """решение по заявке партнера на вывод: {id, approve}"""
    b = await body(request)
    try:
        pid = int(b.get("id"))
    except (TypeError, ValueError):
        return err("нет заявки")
    e = await partners.decide_payout(pid, bool(b.get("approve")), uid_of(request), src="админка")
    return err(e) if e else ok(done=True)

async def admin_funnel_toggle(request):
    on = B._setting("funnel_nudges", "1") == "1"
    B._set_setting("funnel_nudges", "0" if on else "1")
    return ok(nudges_on=not on)

async def admin_delivery(request):
    per = request.query.get("p", "24")
    span = {"24": 86400, "7": 7 * 86400, "30": 30 * 86400}.get(per, 86400)
    since = int(time.time()) - span
    att = qa("SELECT ok, kind, sec FROM fragment_attempts WHERE ts >= ?", (since,))
    kinds = {}
    for okk, kind, _ in att:
        if not okk:
            kinds[kind] = kinds.get(kind, 0) + 1
    fsecs = [a[2] for a in att if a[0] and a[2] is not None]
    dl = [r[0] for r in qa("SELECT deliver_sec FROM transactions WHERE created_at >= ? AND deliver_sec IS NOT NULL", (since,))]
    P = B._percentile
    return ok(n=len(dl), median=P(dl, 0.5) if dl else None, avg=sum(dl) / len(dl) if dl else None, p95=P(dl, 0.95) if dl else None, max=max(dl) if dl else None,
              fast=sum(1 for d in dl if d <= 30), mid=sum(1 for d in dl if 30 < d <= 120), slow=sum(1 for d in dl if d > 120),
              attempts=len(att), oks=sum(1 for a in att if a[0]), fails=sum(1 for a in att if not a[0]), kinds=kinds,
              f_avg=sum(fsecs) / len(fsecs) if fsecs else None, f_med=P(fsecs, 0.5) if fsecs else None, f_p95=P(fsecs, 0.95) if fsecs else None,
              problems=len(B.find_problem_orders()))


# ---------------------------------------------------------------- админка: заказы

PAY_NAMES = {"sbp": "СБП", "bank_card": "Карта РФ", "platega_crypto": "Platega · крипта", "platega_card": "Иностр. карта", "cryptobot": "CryptoBot", "internal": "Баланс"}

def _pay_name(pid, method):
    if method in PAY_NAMES:
        return PAY_NAMES[method]
    if str(pid).startswith("platega:"):
        return "Platega"
    if str(pid).startswith("cryptobot:"):
        return "CryptoBot"
    return "ЮKassa"

def _tx_order_rows(cond, args, limit):
    """продажи без заказа в orders (оплата с баланса) — строки списка оплат с id «T<n>»"""
    out = []
    for tid, tu, un, amt, stars, recip, created, h, pm, dsec in qa(
            "SELECT t.id, t.user_id, u.username, t.amount_rub, t.stars, t.recipient, t.created_at, t.tx_hash, COALESCE(t.premium_months, 0), t.deliver_sec FROM transactions t LEFT JOIN users u ON u.user_id = t.user_id "
            f"WHERE {cond} ORDER BY t.created_at DESC LIMIT ?", args + (limit,)):
        out.append({"id": f"T{tid}", "uid": tu, "user": uname_of(un, tu), "item": f"Premium {pm} мес" if pm else f"{stars:,} ★".replace(",", " "), "to": recip or "—", "sum": amt,
                    "st": "completed", "pay": "Баланс", "created": created, "paid_at": created, "pid": "—", "reason": "", "kind": "premium" if pm else "stars", "stars": pm or stars, "tx": h, "sec": dsec})
    return out

def _orders_rows(limit=300, uid=None):
    problems = {o["id"]: o for o in B.find_problem_orders()}
    where, args = ("WHERE o.user_id = ?", (uid,)) if uid else ("", ())
    rows = qa(f"SELECT o.id, o.user_id, u.username, o.amount_rub, o.stars, o.recipient, o.pay_type, o.status, o.created_at, COALESCE(o.delivery_status, ''), o.payment_id, COALESCE(o.pay_method, ''), COALESCE(o.paid_at, 0), COALESCE(o.fail_reason, ''), COALESCE(o.resolved, 0), COALESCE(o.balance_part, 0) "
              f"FROM orders o LEFT JOIN users u ON u.user_id = o.user_id {where} ORDER BY o.created_at DESC LIMIT ?", args + (limit,))
    out = []
    now = time.time()
    # подписки grace plus (таблица plus_payments, отдельная от orders): тоже оплаты — идут в тот же список с id «P<n>»
    pwhere, pargs = ("WHERE p.user_id = ?", (uid,)) if uid else ("", ())
    for pid_, puid, pun, pamt, pdays, pkind, pstatus, pcreated, ppaid, ppay in qa(
            f"SELECT p.id, p.user_id, u.username, p.amount, p.days, p.kind, p.status, p.created_at, COALESCE(p.paid_at, 0), p.payment_id FROM plus_payments p LEFT JOIN users u ON u.user_id = p.user_id {pwhere} ORDER BY p.created_at DESC LIMIT ?", pargs + (limit,)):
        pst = "completed" if pstatus == "paid" else ("pending" if pstatus == "pending" and now - pcreated < 3600 else "canceled")
        out.append({"id": f"P{pid_}", "uid": puid, "user": uname_of(pun, puid), "item": f"Grace Plus · {'продление' if pkind == 'renew' else 'подписка'} {pdays} дн.", "to": "—", "sum": pamt, "st": pst,
                    "pay": _pay_name(ppay, "") + (" · автосписание" if pkind == "renew" else ""), "created": pcreated, "paid_at": ppaid or pcreated, "pid": ppay, "reason": "", "kind": "plus", "stars": pdays})
    for oid, ouid, un, amt, stars, recip, ptype, status, created, dst, pid, pm, paid_at, freason, resolved, bpart in rows:
        # сумма заказа — полная цена: счёт оплачивает только остаток, часть с баланса лежит в balance_part
        # (баланс — отдельный кошелёк клиента, покупка с него — обычная продажа по полной цене)
        bpart = round(bpart or 0, 2)
        if ptype == "topup":
            item, to = "Пополнение", "—"
        elif ptype == "premium":
            item, to = f"Premium {stars} мес", recip
        else:
            item, to = f"{stars:,} ★".replace(",", " "), recip
        if status == "pending":
            st = "pending" if now - created < 3600 else "canceled"
        elif oid in problems:
            st = "failed"
        elif ptype == "topup" or dst == "ok" or resolved:
            st = "completed"
        elif dst == "failed":
            st = "failed"
        else:
            st = "fulfilling" if now - (paid_at or created) < 900 else "completed"
        reason = ""
        if oid in problems:
            reason = problems[oid]["reason"] or ("выдача не завершилась (бот перезапускался или не получил ответ)" if problems[oid]["status"] != "failed" else "fragment отказал")
        out.append({"id": oid, "uid": ouid, "user": uname_of(un, ouid), "item": item, "to": to, "sum": round(amt + bpart, 2), "bal": bpart, "invoice": round(amt, 2), "st": st, "pay": _pay_name(pid, pm) + (" + баланс" if bpart else ""),
                    "created": created, "paid_at": paid_at, "pid": pid, "reason": reason, "kind": ptype, "stars": stars})
    if not uid:
        out += _tx_order_rows("NOT EXISTS (SELECT 1 FROM orders o WHERE o.user_id = t.user_id AND o.status = 'paid' AND ABS(COALESCE(o.paid_at, o.created_at) - t.created_at) < 3600)", (), 60)
    out.sort(key=lambda r: -r["created"])
    return out[:limit]

def _tx_for(row):
    if row.get("tx") is not None or row["st"] != "completed" or row["kind"] in ("topup", "plus"):
        return row.get("tx"), row.get("sec")
    col = "premium_months" if row["kind"] == "premium" else "stars"
    r = q1(f"SELECT tx_hash, deliver_sec FROM transactions WHERE user_id = ? AND {col} = ? AND created_at >= ? ORDER BY id LIMIT 1", (row["uid"], row["stars"], (row["paid_at"] or row["created"]) - 5))
    return (r[0], r[1]) if r else (None, None)

def _order_pb(row):
    """заказ из партнерского бота: какой бот, владелец, наценка и сколько ушло партнеру. None — заказ grace"""
    tx = None
    if isinstance(row["id"], str) and row["id"].startswith("T"):
        tx = q1("SELECT pb_id, created_at, user_id FROM transactions WHERE id = ?", (int(row["id"][1:]),))
        if not tx or not tx[0]:
            return None
        bid = tx[0]
        led = q1("SELECT amount, ts FROM partner_ledger WHERE bot_id = ? AND user_id = ? AND kind = 'earn' AND ts BETWEEN ? AND ? ORDER BY ABS(ts - ?) LIMIT 1",
                 (bid, tx[2], tx[1] - 120, tx[1] + 300, tx[1]))
        cut, credited = (led[0], True) if led else (0.0, False)
    elif isinstance(row["id"], int):
        o = q1("SELECT pb_id, COALESCE(pb_cut, 0), COALESCE(pb_credited, 0) FROM orders WHERE id = ?", (row["id"],))
        if not o or not o[0]:
            return None
        bid, cut, credited = o[0], o[1], bool(o[2])
    else:
        return None
    r = B.pb_row(bid) or {}
    return {"id": bid, "bot": r.get("username"), "name": r.get("name"), "owner": r.get("owner_id"), "markup": r.get("markup"), "cut": round(float(cut or 0), 2), "credited": credited}

def _order_profit(row):
    """чистая прибыль заказа: полная цена − себестоимость − рефбонус − кэшбэк за эту покупку.
    комиссия платёжки не входит (как и во всей админке). None — заказ не выдан, это пополнение или нет записи о себестоимости"""
    if row["kind"] == "plus":   # подписка: чистая выручка, себестоимости и рефбонуса нет
        return {"profit": round(row["sum"], 2), "price": round(row["sum"], 2), "cost": 0, "bonus": 0, "margin": 100.0} if row["st"] == "completed" else None
    if row["st"] != "completed" or row["kind"] == "topup":
        return None
    prem = row["kind"] == "premium"
    if isinstance(row["id"], str) and row["id"].startswith("T"):
        tx = q1("SELECT id, amount_rub, created_at, user_id, COALESCE(bonus_stars, 0) FROM transactions WHERE id = ?", (int(row["id"][1:]),))
    else:
        col = "premium_months" if prem else "stars"
        tx = q1(f"SELECT id, amount_rub, created_at, user_id, COALESCE(bonus_stars, 0) FROM transactions WHERE user_id = ? AND {col} = ? AND created_at >= ? ORDER BY id LIMIT 1",
                (row["uid"], row["stars"], (row["paid_at"] or row["created"]) - 5))
    if not tx:
        return None
    _tid, price, ts, uid, gift_n = tx   # gift_n — бонусные звезды из рулетки, ушедшие этим же переводом: себестоимость записана на сумму с ними
    # себестоимость пишется сразу после продажи; берем ближайшую по времени запись на то же количество (у premium stars = 0)
    cost = q1("SELECT cost_rub, cost_mkt_rub, usdt FROM star_costs WHERE stars = ? AND COALESCE(free, 0) = 0 AND created_at BETWEEN ? AND ? ORDER BY ABS(created_at - ?) LIMIT 1",
              (0 if prem else int(row["stars"]) + int(gift_n or 0), ts - 180, ts + 180, ts))
    if not cost:
        return None
    bonus = _tx_ref_bonus(uid, _tid, ts)
    cashback = _tx_cashback(uid, _tid, ts)
    pbi = _order_pb(row)
    partner = pbi["cut"] if pbi else 0.0   # доля партнерского бота (его наценка) — расход grace
    pb_ref = 0.0
    if pbi and bonus > 0 and q1("SELECT 1 FROM partner_ledger WHERE bot_id = ? AND user_id = ? AND kind = 'ref' AND ts BETWEEN ? AND ? LIMIT 1", (pbi["id"], uid, ts - 60, ts + 120)):
        pb_ref = round(bonus * B.PB_REF_SHARE, 2)   # половину рефбонуса оплатил партнер — из его доли
        partner = round(partner - pb_ref, 2)
    profit = price - cost[0] - bonus - partner - cashback
    return {"profit": round(profit, 2), "price": round(price, 2), "cost": round(cost[0], 2), "bonus": round(bonus, 2), "cashback": round(cashback, 2), "partner": round(partner, 2), "pb_ref": pb_ref,
            "margin": round(profit / price * 100, 1) if price else 0,
            "fx": round(cost[1] - cost[0], 2) if cost[1] is not None else None, "fx_cur": "USDT" if cost[2] is not None else "TON"}   # курсовая: куплен дешевле (+) / дороже (−), чем стоил при продаже

_YK_ID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")

async def yk_hook(request):
    """копия уведомления юkassa от nginx (зеркало хука RICH VPN). ключ — заголовок X-Mirror-Key = YK_MIRROR_KEY из .env.
    телу не верим: берем только id платежа и, если это счет grace, будим опрос — статус он спросит у юkassa сам"""
    key = os.getenv("YK_MIRROR_KEY", "")
    if not key or not hmac.compare_digest(request.headers.get("X-Mirror-Key", ""), key):
        return web.Response(status=404)
    try:
        body = await request.json()
        obj = body.get("object") or {}
        pid, event = str(obj.get("id") or ""), str(body.get("event") or "")
    except Exception:
        return web.Response(status=200)
    if _YK_ID.match(pid):
        what = B.yk_hook_kick(pid)
        if what:
            logging.info(f"юkassa уведомление: {event} {pid} → {what}")
    return web.Response(status=200)

def _tx_ref_bonus(uid: int, tid: int, ts: int) -> float:
    """рефбонус за эту продажу. бонус пишется сразу после продажи, но в таблице нет ссылки на неё — берём бонусы покупателя в окне −60…+120 с
    и засчитываем каждый только той продаже, которая к нему ближе всех по времени (29.10.2026: два заказа одного человека с разницей 76 с —
    у первого в карточке был бонус за оба, 20,15 ₽ вместо 10,07)"""
    total = 0.0
    for amt, bts in qa("SELECT amount, created_at FROM referral_bonuses WHERE referee_id = ? AND created_at BETWEEN ? AND ?", (uid, ts - 60, ts + 120)):
        near = q1("SELECT id FROM transactions WHERE user_id = ? AND created_at BETWEEN ? AND ? ORDER BY ABS(created_at - ?), id LIMIT 1", (uid, bts - 120, bts + 60, bts))
        if near and near[0] == tid:
            total += float(amt or 0)
    return total

def _tx_cashback(uid: int, tid: int, ts: int) -> float:
    """Фактически начисленный кэшбэк из журнала, включая старые покупки.
    Ссылки на продажу в журнале нет: каждое начисление относим только к ближайшей
    продаже этого клиента в том же боте, как рефбонус. Текущая ставка plus не влияет."""
    total = 0.0
    for amt, bts, pb in qa("SELECT delta, ts, pb_id FROM balance_log WHERE user_id = ? AND reason = 'cashback' AND delta > 0 AND ts BETWEEN ? AND ?", (uid, ts - 60, ts + 120)):
        near = q1("SELECT id FROM transactions WHERE user_id = ? AND COALESCE(pb_id, 0) = ? AND created_at BETWEEN ? AND ? ORDER BY ABS(created_at - ?), id LIMIT 1",
                  (uid, pb or 0, bts - 120, bts + 60, bts))
        if near and near[0] == tid:
            total += float(amt or 0)
    return total

def _order_review(row):
    """оценка и отзыв клиента по этому заказу (reviews привязаны к продаже): {rating, text, asked} или None, если вопрос не задавали"""
    if row["st"] != "completed" or row["kind"] in ("topup", "plus"):
        return None
    if isinstance(row["id"], str) and row["id"].startswith("T"):
        tid = int(row["id"][1:])
    else:
        col = "premium_months" if row["kind"] == "premium" else "stars"
        t = q1(f"SELECT id FROM transactions WHERE user_id = ? AND {col} = ? AND created_at >= ? ORDER BY id LIMIT 1", (row["uid"], row["stars"], (row["paid_at"] or row["created"]) - 5))
        if not t:
            return None
        tid = t[0]
    r = q1("SELECT rating, text, rated_at, created_at FROM reviews WHERE tx_id = ?", (tid,))
    if not r:
        return None
    return {"rating": r[0], "text": r[1] or "", "ts": r[2] or r[3]}

def _order_why(row):
    """почему у заказа такая цена: состав наценки на момент покупки (снимок из orders/transactions.price_info) и скидка клиента"""
    if row["kind"] in ("topup", "plus"):
        return None
    prem = row["kind"] == "premium"
    if isinstance(row["id"], str) and row["id"].startswith("T"):
        r = q1("SELECT price_info, amount_rub, discount_pct, discount_src FROM transactions WHERE id = ?", (int(row["id"][1:]),))
    else:
        r = q1("SELECT price_info, amount_rub + COALESCE(balance_part, 0), discount_pct, discount_src FROM orders WHERE id = ?", (row["id"],))
    if not r:
        return None
    return B.price_why(r[0], 0 if prem else int(row["stars"] or 0), float(r[1] or 0), r[2], r[3], prem)

PER_PAGE = 15
ORDER_GROUP_ST = {"all": None, "failed": ("failed",), "work": ("paid", "fulfilling", "pending"), "completed": ("completed",), "canceled": ("canceled",)}

def _page_args(request):
    """страница и размер из запроса: page с 1, размер 15 (до 50)"""
    try: page = max(1, int(request.query.get("page", 1)))
    except ValueError: page = 1
    try: per = min(50, max(1, int(request.query.get("per", PER_PAGE))))
    except ValueError: per = PER_PAGE
    return page, per

@live_cache(3.0)
async def admin_orders(request):
    """заказы постранично (по 15). поиск и фильтр — по всей базе, счетчики групп — с учетом поиска"""
    f = request.query.get("f", "all")
    qtext = (request.query.get("q") or "").strip().lower().lstrip("#")
    page, per = _page_args(request)
    rows = _orders_rows(limit=1000000)
    if qtext:
        rows = [r for r in rows if qtext in (str(r["id"]) + " " + r["user"] + " " + str(r["to"]) + " " + str(r["pid"]) + " " + str(r["uid"]) + " " + str(r["item"])).lower()]
    counts = {k: sum(1 for r in rows if not v or r["st"] in v) for k, v in ORDER_GROUP_ST.items()}
    want = ORDER_GROUP_ST.get(f)
    if want:
        rows = [r for r in rows if r["st"] in want]
    found = len(rows)
    pages = max(1, -(-found // per))
    page = min(page, pages)
    rows = rows[(page - 1) * per: page * per]
    for r in rows:
        r["tx"], r["sec"] = _tx_for(r)
        r["profit"] = _order_profit(r)
        r["pb"] = _order_pb(r)   # десктоп рисует карточку из строки списка
        r["why"] = _order_why(r)
        r["review"] = _order_review(r)
    return ok(rows=rows, found=found, page=page, pages=pages, per=per, counts=counts)

async def admin_order(request):
    oid = request.match_info["oid"]
    if oid.startswith("T"):     # оплата с баланса: строки нет в orders — ищем саму продажу (в списке только 60 последних)
        o = next(iter(_tx_order_rows("t.id = ?", (int(oid[1:]),), 1)), None)
    elif oid.startswith("P"):   # оплата grace plus
        o = next((r for r in _orders_rows(limit=2000) if r["id"] == oid), None)
    else:
        oid = int(oid)
        o = next((r for r in _orders_rows(limit=2000) if r["id"] == oid), None)
    if not o:
        return err("заказ не найден", 404)
    o["tx"], o["sec"] = _tx_for(o)
    o["profit"] = _order_profit(o)
    o["why"] = _order_why(o)
    o["review"] = _order_review(o)
    o["pb"] = _order_pb(o)
    pb = next((p for p in B.find_problem_orders() if p["id"] == oid), None)
    o["problem"] = bool(pb)
    return ok(**o)

async def admin_order_action(request):
    oid = int(request.match_info["oid"]); action = request.match_info["action"]
    admin = uid_of(request)
    o = next((p for p in B.find_problem_orders() if p["id"] == oid), None)
    if action == "resolve":   # засчитать выполненным: продажа, лог покупки, прибыль, уведомление клиенту
        if not o:
            return err("заказ уже обработан")
        lock = f"redeliver:{oid}"
        if lock in B.payment_locks:
            return err("уже выполняется")
        B.payment_locks.add(lock)
        try:
            await B.mark_problem_done(o, admin, " (мини-апп)")
        finally:
            B.payment_locks.discard(lock)
        return ok(done=True)
    if not o:
        return err("заказ уже обработан")
    if action == "refund":
        pbo = (q1("SELECT pb_id FROM orders WHERE id = ?", (oid,)) or [None])[0]
        tokr = B.CUR_PB.set(pbo) if pbo in B._pb_bots else None   # заказ из партнерского бота — возврат в его кошелек, сообщение от его бота
        try:
            B.balance_change(o["user_id"], o["amount"], "refund", f"заказ #{oid}", admin)
            try: await B.bot.send_message(o["user_id"], f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> по заказу #{oid} выдать не удалось — <b>{o['amount']:.2f} руб.</b> возвращены на ваш баланс в боте. приносим извинения!")
            except Exception: pass
        finally:
            if tokr is not None:
                B.CUR_PB.reset(tokr)
        qc("UPDATE orders SET resolved = 1, resolution = ? WHERE id = ?", (f"возврат на баланс админом {admin}", oid))
        await B.log_to_group(f"<tg-emoji emoji-id='5323785381286554819'>❤️</tg-emoji> админ {admin} вернул {o['amount']:.2f} руб. на баланс пользователя {o['user_id']} по заказу #{oid}", B.TOPIC_MAIN)
        return ok(done=True)
    if action == "redeliver":
        lock = f"redeliver:{oid}"
        if lock in B.payment_locks:
            return err("уже выполняется")
        B.payment_locks.add(lock)
        try:
            fctx = {}
            prem = o.get("premium")
            prior = await B._prior_payment(o)   # оплата заказа уже есть в кошельке — fragment, скорее всего, выдал: повторная покупка спишет TON второй раз
            if prior:
                return err(f"повторно не выдаю: в кошельке уже есть оплата этого заказа ({prior[1]:.2f} TON, tonviewer.com/transaction/{prior[2]}). проверьте у клиента; если дошло — закройте в боте: «проблемные заказы» → «выдать повторно» → «уже выдан — зафиксировать»")
            okk = await (B.issue_premium_via_fragment if prem else B.issue_stars_via_fragment)(o["recipient"], o.get("send", o["stars"]), fctx)
            if not okk:
                return err("fragment не выдал: " + str(fctx.get("err_text", "неизвестная ошибка"))[:150])
            # продажа, статистика, рефералка, лог в топик покупок, уведомление и оценка — как в боте
            await B._problem_delivered(None, oid, o, fctx, f"выдано повторно админом {admin} (мини-апп)")
            what = f"premium на {B.PREMIUM_NAMES.get(o['stars'], o['stars'])}" if prem else f"{o['stars']} ⭐"
            await B.log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {admin} повторно выдал заказ #{oid}: {what} для {html.escape(str(o['recipient']))} (мини-апп)", B.TOPIC_MAIN)
            return ok(done=True)
        finally:
            B.payment_locks.discard(lock)
    return err("неизвестное действие")


# ---------------------------------------------------------------- админка: куда уходит маржа (24.10.2026)

async def admin_margin(request):
    """разбор чистой прибыли за период: наценка с продаж и все расходы по статьям (как считается net_profit), топ скидок и наград"""
    p = request.query.get("p", "t")
    st, _n, _step, _xl, en, _ps, _pe = _bounds(p)
    st, en = int(st), int(en)
    txs = qa("SELECT id, amount_rub, stars, COALESCE(premium_months, 0), COALESCE(bonus_stars, 0), created_at, COALESCE(discount_pct, 0), COALESCE(discount_src, ''), user_id, pb_id "
             f"FROM transactions WHERE created_at >= ? AND created_at < ? AND {B.TX_REAL}", (st, en))
    revenue = sum(t[1] or 0 for t in txs)
    cost, fx = q1("SELECT COALESCE(SUM(cost_rub), 0), COALESCE(SUM(CASE WHEN cost_mkt_rub IS NOT NULL THEN cost_mkt_rub - cost_rub ELSE 0 END), 0) "
                  "FROM star_costs WHERE created_at >= ? AND created_at < ? AND COALESCE(free, 0) = 0", (st, en))
    cost, fx = cost or 0, fx or 0
    plus_n, plus_sum = B.plus_income(st, en)
    disc = {}
    loss = []
    for tid, amt, stars, pm, bonus, ts, d, src, uid, pb in txs:
        if 0 < d < 100:
            k = src or "без источника"
            k = "рулетка" if k.startswith("рулетка") else k
            v = disc.setdefault(k, [0.0, 0]); v[0] += amt / (1 - d / 100.0) - amt; v[1] += 1
        cc = B.tx_costs(stars, pm, bonus, ts)
        c = cc[0] if cc else None
        if c is not None and amt - c < 2:   # продано почти в ноль или в минус
            why = ((f"скидка {d:g}% ({src})" if d else "") or ("+%d бонусных ⭐" % bonus if bonus else "")
                   or ("TON куплен дороже, чем стоил при продаже" if cc[1] is not None and amt - cc[1] >= 2 else "низкая наценка"))
            loss.append({"id": tid, "uid": uid, "name": uname_of((B.get_user(uid) or [0, None])[1], uid), "stars": stars, "pm": pm, "price": round(amt, 2),
                         "cost": round(c, 2), "margin": round(amt - c, 2), "why": why})
    ref = q1("SELECT COALESCE(SUM(amount), 0), COUNT(*) FROM referral_bonuses WHERE created_at >= ? AND created_at < ?", (st, en))
    free = qa(f"SELECT reason, COALESCE(meta, ''), ROUND(SUM(delta), 2), COUNT(*) FROM balance_log WHERE reason IN ({', '.join('?' * len(B.FREE_BALANCE_REASONS))}) "
              "AND ts >= ? AND ts < ? GROUP BY reason, meta ORDER BY SUM(delta) DESC", (*B.FREE_BALANCE_REASONS, st, en))
    gifts = q1("SELECT COALESCE(SUM(cost_rub), 0), COUNT(*) FROM gift_costs WHERE created_at >= ? AND created_at < ?", (st, en)) if B.gifts_in_profit() else (0, 0)
    partner = q1("SELECT COALESCE(SUM(amount), 0), COALESCE(SUM(kind = 'earn'), 0) FROM partner_ledger WHERE kind IN ('earn', 'promo', 'ref') AND ts >= ? AND ts < ?", (st, en))   # минус коды партнеров «+₽ на баланс» и их половина рефбонусов — как в net_profit
    api_rev, api_cost, api_n = AP.api_profit_rub(st, en)
    gross = revenue + plus_sum - cost + api_rev - api_cost
    names = {"reward": "награды за достижения", "promo": "промокоды на баланс", "admin": "начислено админом", "cashback": "кэшбэк grace plus"}
    items = [{"name": "рефбонусы", "sum": round(ref[0] or 0, 2), "n": ref[1]}]
    for reason, meta, sm, n in free:
        items.append({"name": names.get(reason, reason) + (f" · {meta}" if meta and reason == "reward" else ""), "sum": round(sm or 0, 2), "n": n})
    items.append({"name": "подарки бота (мишки, сердечки)", "sum": round(gifts[0] or 0, 2), "n": gifts[1]})
    items.append({"name": "доли партнёрских ботов", "sum": round(partner[0] or 0, 2), "n": partner[1]})
    merged = {}
    for i in items:   # одна строка на статью (кэшбэк и прочее приходят разбитыми по описанию)
        m = merged.setdefault(i["name"], {"name": i["name"], "sum": 0.0, "n": 0}); m["sum"] = round(m["sum"] + i["sum"], 2); m["n"] += i["n"]
    items = [i for i in merged.values() if i["sum"]]
    items.sort(key=lambda i: -i["sum"])
    net = B.net_profit(st, en)[2]
    disc_list = sorted(({"name": k, "sum": round(v[0], 2), "n": v[1]} for k, v in disc.items()), key=lambda x: -x["sum"])
    loss.sort(key=lambda x: x["margin"])
    return ok(p=p, revenue=round(revenue, 2), plus=round(plus_sum, 2), cost=round(cost, 2), gross=round(gross, 2), sales=len(txs),
              fx=round(fx, 2), cost_mkt=round(cost + fx, 2), fx_partial=st < B.FX_FROM,
              api=round(api_rev - api_cost, 2), api_n=api_n,
              discounts=disc_list, disc_total=round(sum(d["sum"] for d in disc_list), 2), expenses=items, exp_total=round(sum(i["sum"] for i in items), 2),
              net=round(net, 2), loss=loss[:15], loss_n=len(loss))


# ---------------------------------------------------------------- админка: календарь событий (24.10.2026)

_EV_KINDS = {"golden": ("золотой час", "golden_plan", "golden_on"), "puzzle": ("головоломка", "puzzle_plan", "puzzle_on"), "ttt": ("турнир крестики-нолики", "ttt_plan", "ttt_on")}

def _ev_plans():
    return {"golden": B.golden_plan_today(), "puzzle": B.puzzle_plan_today(), "ttt": B.ttt_plan_today()}

async def admin_events_plan(request):
    """сегодняшние события по плану, идущие сейчас и отложенные рассылки"""
    now = int(time.time())
    plans = _ev_plans()
    out = []
    for k, (name, key, on_key) in _EV_KINDS.items():
        pl = plans[k] or {}
        on = B._setting(on_key, "1") != "0"
        st = "off" if not on else "none" if not pl.get("at") else "done" if pl.get("done") else "planned"
        out.append({"kind": k, "name": name, "at": pl.get("at"), "state": st})
    live = []
    fl = q1("SELECT id, ends_at, pct FROM flash_sales WHERE active = 1 AND title = 'золотой час' AND ends_at > ? ORDER BY id DESC LIMIT 1", (now,))
    if fl: live.append({"kind": "golden", "name": f"золотой час −{fl[2]:g}%", "ends": fl[1]})
    pz = q1("SELECT id, ends_at FROM puzzle_events WHERE test_uid IS NULL AND starts_at <= ? AND ends_at > ? ORDER BY id DESC LIMIT 1", (now, now))
    if pz: live.append({"kind": "puzzle", "name": "головоломка", "ends": pz[1]})
    tt = q1("SELECT id, ends_at FROM ttt_events WHERE test_uid IS NULL AND starts_at <= ? AND ends_at > ? ORDER BY id DESC LIMIT 1", (now, now))
    if tt: live.append({"kind": "ttt", "name": "турнир крестики-нолики", "ends": tt[1]})
    other = [{"id": r[0], "name": r[1], "pct": r[2], "ends": r[3]} for r in qa("SELECT id, title, pct, ends_at FROM flash_sales WHERE active = 1 AND title != 'золотой час' AND ends_at > ?", (now,))]
    posts = [{"id": r[0], "key": r[1], "at": r[2], "status": r[3]} for r in qa("SELECT id, key, run_at, status FROM scheduled_posts WHERE status IN ('pending', 'running') ORDER BY run_at")]
    return ok(events=out, live=live, flash=other, posts=posts, now=now)

async def admin_events_action(request):
    """действия с событием дня: now — запустить сейчас, cancel — не запускать сегодня, move — перенести на чч:мм (сегодня, мск)"""
    d = await body(request)
    kind, act = d.get("kind"), d.get("action")
    admin = uid_of(request)
    if kind == "post":   # отложенная рассылка
        pid = int(d.get("id") or 0)
        if act == "cancel":
            qc("UPDATE scheduled_posts SET status = 'canceled' WHERE id = ? AND status = 'pending'", (pid,))
        elif act == "move":
            at = _parse_hhmm(d.get("at"), allow_tomorrow=True)
            if not at:
                return err("время в формате чч:мм")
            qc("UPDATE scheduled_posts SET run_at = ? WHERE id = ? AND status = 'pending'", (at, pid))
        else:
            return err("неизвестное действие")
        return ok(done=True)
    if kind not in _EV_KINDS:
        return err("неизвестное событие")
    name, key, _on = _EV_KINDS[kind]
    pl = _ev_plans()[kind]
    if act == "now":
        starter = {"golden": B.start_golden_hour, "puzzle": B.start_puzzle, "ttt": B.start_ttt}[kind]
        r = await starter(admin)
        if not r:
            return err("не запустилось: " + ("продажи на паузе" if B.fragment_paused() else "уже идёт такое же событие"))
        pl["done"] = True
    elif act == "cancel":
        pl["done"] = True
    elif act == "move":
        at = _parse_hhmm(d.get("at"))
        if not at:
            return err("время сегодня в формате чч:мм, не раньше чем сейчас")
        pl["at"], pl["done"] = at, False
    else:
        return err("неизвестное действие")
    B._set_setting(key, json.dumps(pl))
    await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> {name}: " + {"now": "запущен(а) вручную", "cancel": "сегодня отменен(а)",
                         "move": f"перенесен(а) на {d.get('at')} мск"}[act] + f" (админ {admin})", B.TOPIC_EVENTS)
    return ok(done=True)

def _parse_hhmm(v, allow_tomorrow: bool = False):
    m = re.match(r"^\s*(\d{1,2})[:.](\d{2})\s*$", str(v or ""))
    if not m or int(m.group(1)) > 23 or int(m.group(2)) > 59:
        return None
    now = datetime.datetime.now(B.MSK)
    t = now.replace(hour=int(m.group(1)), minute=int(m.group(2)), second=0, microsecond=0)
    if t.timestamp() < time.time():
        if not allow_tomorrow:
            return None
        t += datetime.timedelta(days=1)
    return int(t.timestamp())


# ---------------------------------------------------------------- админка: клиенты

def referrer_rows() -> list[dict]:
    month_ago = int(time.time()) - 30 * 86400
    earned = {r[0]: (r[1], r[2]) for r in qa("SELECT referrer_id, COALESCE(SUM(amount), 0), COALESCE(SUM(CASE WHEN created_at >= ? THEN amount ELSE 0 END), 0) FROM referral_bonuses GROUP BY referrer_id", (month_ago,))}
    bought = {r[0]: (r[1], r[2]) for r in qa("SELECT u.referrer_id, COUNT(DISTINCT t.user_id), COALESCE(SUM(t.amount_rub), 0) FROM transactions t JOIN users u ON u.user_id = t.user_id WHERE u.referrer_id IS NOT NULL GROUP BY u.referrer_id")}
    out = []
    for uid, un, bal, refs in qa("SELECT r.user_id, r.username, r.balance, COUNT(f.user_id) FROM users r JOIN users f ON f.referrer_id = r.user_id GROUP BY r.user_id"):
        e = earned.get(uid, (0, 0)); b = bought.get(uid, (0, 0))
        out.append({"id": uid, "name": uname_of(un, uid), "bal": bal or 0, "refs": refs, "buyers": b[0], "rev": b[1],
                    "earned": e[0], "earned30": e[1], "orders": 0, "stars": 0, "spent": 0, "src": "", "since": 0, "susp": False, "av": avatar_url(uid)})
    out.sort(key=lambda r: -r["earned"])
    return out

async def admin_clients(request):
    """клиенты постранично (по 15); поиск (@username, имя, id) — по всей базе"""
    f = request.query.get("f", "all")
    qtext = (request.query.get("q") or "").strip().lower().lstrip("@")
    sort = request.query.get("sort") or ("new" if f == "all" else "spent")
    page, per = _page_args(request)
    susp_ids = {s["id"] for s in B.find_suspicious()}
    total = q1("SELECT COUNT(*), COALESCE(SUM(balance), 0) FROM users")
    extra = {}
    if f == "refs":
        full = referrer_rows()
        out = [r for r in full if not qtext or qtext in (r["name"] + str(r["id"])).lower()]
        extra = dict(refs_n=len(full), refs_referred=sum(r["refs"] for r in full), refs_earned=sum(r["earned"] for r in full))
    else:
        rows = qa("SELECT user_id, username, balance, orders_count, stars_bought, total_spent, COALESCE(source, ''), created_at, COALESCE(blocked, 0) FROM users")
        pown = partners.owners() if f == "partners" else set()
        psub = {}
        if f == "plus":   # фильтр «Grace Plus»: только действующие подписчики + сводка по подпискам сверху
            st_, subs_, paid_ = plus_stats()
            nw = time.time()
            psub = {r[0]: {"until": r[2] or 0, "auto": bool(r[3] and r[4]), "card": r[5] or "", "days_left": round(((r[2] or 0) - nw) / 86400, 1),
                           "renewals": r[8] or 0, "paid_n": paid_.get(r[0], (0, 0))[0], "paid_sum": round(paid_.get(r[0], (0, 0))[1], 2)}
                    for r in subs_ if (r[2] or 0) > nw}
            if B.can(uid_of(request), "stats"):
                extra["plus"] = st_
        out = []
        for uid, un, bal, oc, sb, spent, src, created, blocked in rows:
            name = uname_of(un, uid)
            if f == "susp" and uid not in susp_ids:
                continue
            if f == "top" and (oc or 0) < 1:
                continue
            if f == "staff" and B.role_of(uid) is None:
                continue
            if f == "partners" and uid not in pown:
                continue
            if f == "plus" and uid not in psub:
                continue
            if qtext and qtext not in (name + str(uid)).lower():
                continue
            out.append({"id": uid, "name": name, "bal": bal or 0, "orders": oc or 0, "stars": sb or 0, "spent": spent or 0, "src": src or "не определен",
                        "since": created or 0, "susp": uid in susp_ids, "blocked": bool(blocked), "av": avatar_url(uid), "role": B.role_of(uid),
                        **({"plus": psub[uid]} if uid in psub else {})})
        if sort == "new":
            out.sort(key=lambda r: (r["since"], r["id"]), reverse=True)
        else:
            out.sort(key=lambda r: (-r["spent"], -r["orders"]))
    found = len(out)
    pages = max(1, -(-found // per))
    page = min(page, pages)
    return ok(rows=out[(page - 1) * per: page * per], found=found, page=page, pages=pages, per=per, total=total[0], balances=total[1], susp=len(susp_ids), **extra)

def risk_payload(uid: int) -> dict:
    """риск, причины, связанные аккаунты, придержанные бонусы и журнал баланса — для карточки клиента"""
    r = B.risk_of(uid)
    return {"score": r["score"], "level": r["level"], "frozen": r["frozen"],
            "reasons": [{"text": t, "pts": p} for _, p, t in r["reasons"]],
            "linked": [{"id": x, "name": uname_of((B.get_user(x) or [0, None])[1], x)} for x in r["linked"][:8]],
            "holds": [{"id": h["id"], "amount": h["amount"], "reason": h["reason"], "referee": uname_of((B.get_user(h["referee"]) or [0, None])[1], h["referee"])} for h in B.ref_holds_of(uid)],
            "ledger": [{"delta": x["delta"], "after": x["after"], "reason": x["reason"], "meta": x["meta"], "ts": x["ts"]} for x in B.balance_history(uid, 12)]}

async def admin_audit(request):
    """журнал действий сотрудников: постранично (по 15), фильтр по сотруднику и поиск по тексту"""
    page, per = _page_args(request)
    try: actor = int(request.query.get("actor") or 0) or None
    except ValueError: actor = None
    q = (request.query.get("q") or "").strip()
    total, rows = B.audit_rows(per, (page - 1) * per, actor, q)
    pages = max(1, -(-total // per))
    if page > pages:
        page = pages
        total, rows = B.audit_rows(per, (page - 1) * per, actor, q)
    return ok(rows=[{"id": i, "ts": ts, "actor": a, "name": uname_of(n, a) if (n or a) else "—", "role": r, "role_name": B.ROLES[r][0] if r in B.ROLES else None,
                     "action": act, "target": tg or "", "details": dt or "", "src": src or "", "result": res or "ok"}
                    for i, ts, a, n, r, act, tg, dt, src, res in rows], found=total, page=page, pages=pages, per=per)

async def admin_team(request):
    """команда: владельцы и сотрудники с ролями + справочник ролей (кому что можно)"""
    team = [{"id": u, "name": uname_of((B.get_user(u) or [0, None])[1], u), "role": "owner", "role_name": B.ROLES["owner"][0], "since": None, "av": avatar_url(u), "locked": True} for u in B.ADMIN_IDS]
    for u, r, by, at in qa("SELECT user_id, role, granted_by, granted_at FROM staff ORDER BY granted_at"):
        team.append({"id": u, "name": uname_of((B.get_user(u) or [0, None])[1], u), "role": r, "role_name": B.ROLES.get(r, (r,))[0], "since": at, "av": avatar_url(u), "locked": False,
                     "by": uname_of((B.get_user(by) or [0, None])[1], by) if by else None})
    roles = [{"key": k, "name": B.ROLES[k][0], "desc": B.ROLES[k][1], "perms": [B.PERMS[p] for p in B.ROLES[k][2]]} for k in ("owner",) + B.ASSIGNABLE_ROLES]
    return ok(team=team, roles=roles)

# ---------------------------------------------------------------- аналитика клиента (шторка «аналитика» в карточке)

INS_STEPS = {"start": "запустил бота", "buy_open": "открыл «купить»", "amount": "выбрал количество", "recipient": "выбрал получателя", "pay_method": "выбрал способ оплаты",
             "invoice": "получил счёт", "paid": "оплатил", "delivered": "получил звёзды", "sub_gate": "уткнулся в подписку на канал", "sub_pass": "подписался на канал",
             "premium_open": "открыл premium", "premium_pay": "выбрал оплату premium", "premium_invoice": "получил счёт на premium", "premium_delivered": "получил premium",
             "plus_paid": "оформил grace plus", "plus_renewed": "продлил grace plus"}
INS_NUDGES = {"cart": "брошенная корзина", "invoice": "неоплаченный счёт", "idle": "ничего не открыл"}
INS_FREE = {"reward": "награды", "promo": "промокоды", "admin": "от админов", "cashback": "кэшбэк plus"}

def user_insights(uid: int, money: bool = True) -> dict:
    """сводка по клиенту для админа: прибыль, статус и ритм покупок, оценки, воронка, привычки, что выдавали. money=False — без финансов (нет права «stats»)"""
    now = int(time.time())
    u = q1("SELECT username, created_at FROM users WHERE user_id = ?", (uid,)) or (None, 0)
    own = ("@" + u[0]).lower() if u[0] else None
    txs = qa("SELECT id, amount_rub, stars, created_at, recipient, COALESCE(premium_months, 0), COALESCE(bonus_stars, 0), COALESCE(discount_pct, 0) FROM transactions WHERE user_id = ? ORDER BY created_at", (uid,))
    n = len(txs)
    rev = sum(t[1] for t in txs)
    out = {"n": n}

    # --- статус и ритм покупок
    gaps = [(txs[i][3] - txs[i - 1][3]) / 86400.0 for i in range(1, n)]
    med = sorted(gaps)[len(gaps) // 2] if gaps else None
    since = (now - txs[-1][3]) / 86400.0 if n else None
    if not n:
        st, text = "none", "не покупал" + (f" · с нами {int((now - (u[1] or now)) / 86400)} дн." if u[1] else "")
    elif n == 1:
        st, text = ("new", "новичок · одна покупка") if since <= 14 else ("lost", "купил один раз и пропал")
    else:
        exp = max(med, 1.0)
        st, text = ("active", "активный") if since <= exp * 1.5 + 1 else ("sleep", "засыпает") if since <= exp * 3 + 3 else ("lost", "потерян")
    out["seg"] = {"status": st, "text": text, "avg_check": round(rev / n, 2) if n else 0, "med_days": round(med, 1) if med is not None else None,
                  "since_days": round(since, 1) if since is not None else None,
                  "next_ts": int(txs[-1][3] + med * 86400) if n >= 3 and med else None,
                  "overdue_days": round(max(0, now - (txs[-1][3] + med * 86400)) / 86400.0, 1) if n >= 3 and med else None,
                  # сравнение по календарным дням МСК: 0 — ждём сегодня, >0 — через N дней, <0 — опаздывает на N дней
                  # (раньше по часам: в 00:20 показывало «ждём 19.10», хотя 19.10 уже прошло)
                  "next_in_days": ((datetime.datetime.fromtimestamp(txs[-1][3] + med * 86400, B.MSK).date() - datetime.datetime.now(B.MSK).date()).days
                                   if n >= 3 and med else None)}

    # --- прибыль с клиента (как в карточке заказа: цена − себестоимость записи − рефбонус за покупку; плюс бесплатные зачисления ему)
    if money:
        cost = bonus = 0.0; unknown = neg = 0; rev_known = 0.0
        for tid, amt, stars, ts, recip, pm, bn, dp in txs:
            c = B.tx_real_cost(stars, pm, bn, ts)
            rb = _tx_ref_bonus(uid, tid, ts)
            bonus += rb
            if c is None:
                unknown += 1; continue
            cost += c; rev_known += amt
            if amt - c - rb < 0: neg += 1
        free = [(r[0], r[1]) for r in qa("SELECT reason, COALESCE(SUM(delta), 0) FROM balance_log WHERE user_id = ? AND delta > 0 AND reason IN ('reward', 'promo', 'admin', 'cashback') GROUP BY reason", (uid,))]
        free_sum = sum(x[1] for x in free)
        profit = rev_known - cost - bonus - free_sum
        out["profit"] = {"profit": round(profit, 2), "rev": round(rev, 2), "cost": round(cost, 2), "ref": round(bonus, 2), "free": round(free_sum, 2),
                         "free_parts": [{"name": INS_FREE.get(k, k), "sum": round(v, 2)} for k, v in free], "neg": neg, "unknown": unknown,
                         "margin": round(profit / rev_known * 100, 1) if rev_known else 0}

    # --- оценки
    ra = q1("SELECT COUNT(*), COALESCE(AVG(rating), 0) FROM reviews WHERE user_id = ? AND rating IS NOT NULL", (uid,))
    asked = q1("SELECT COUNT(*) FROM reviews WHERE user_id = ?", (uid,))[0]
    out["reviews"] = {"n": ra[0], "avg": round(ra[1], 2) if ra[0] else None, "asked": asked,
                      "last": [{"rating": r[0], "text": r[1] or "", "ts": r[2]} for r in qa("SELECT rating, text, COALESCE(rated_at, created_at) FROM reviews WHERE user_id = ? AND rating IS NOT NULL ORDER BY COALESCE(rated_at, created_at) DESC LIMIT 4", (uid,))]}

    # --- воронка: где остановился, неоплаченные счета, напоминания
    evs = qa("SELECT step, ts, via FROM events WHERE user_id = ? ORDER BY ts DESC LIMIT 8", (uid,))
    unpaid = qa("SELECT id, amount_rub + COALESCE(balance_part, 0), stars, pay_type, created_at FROM orders WHERE user_id = ? AND status = 'pending' AND pay_type != 'topup' ORDER BY created_at DESC LIMIT 5", (uid,))
    inv_all, inv_paid = q1("SELECT COUNT(*), COALESCE(SUM(status = 'paid'), 0) FROM orders WHERE user_id = ? AND pay_type != 'topup'", (uid,))
    nudges = []
    for kind, ts in qa("SELECT kind, ts FROM funnel_nudges WHERE user_id = ? ORDER BY ts DESC LIMIT 4", (uid,)):
        bought = q1("SELECT COUNT(*) FROM transactions WHERE user_id = ? AND created_at BETWEEN ? AND ?", (uid, ts, ts + 48 * 3600))[0]
        nudges.append({"name": INS_NUDGES.get(kind, kind), "ts": ts, "bought": bool(bought)})
    last = evs[0] if evs else None
    out["funnel"] = {
        "events": [{"name": INS_STEPS.get(e[0], e[0]), "ts": e[1], "app": e[2] == "miniapp"} for e in evs],
        "stop": None if not last else ("дошёл до конца" if last[0] in ("delivered", "premium_delivered") else INS_STEPS.get(last[0], last[0])),
        "stop_ts": last[1] if last else None, "invoices": inv_all, "paid": int(inv_paid or 0),
        "unpaid": [{"id": r[0], "sum": round(r[1], 2), "item": (f"premium {r[2]} мес" if r[3] == "premium" else f"{r[2]} ★"), "ts": r[4], "open": now - r[4] < 3600} for r in unpaid],
        "nudges": nudges}

    # --- привычки
    paid = qa("SELECT payment_id, COALESCE(pay_method, ''), via FROM orders WHERE user_id = ? AND status = 'paid' AND pay_type != 'topup'", (uid,))
    pm_cnt = {}
    for pid, pm, via in paid:
        k = _pay_name(pid, pm); pm_cnt[k] = pm_cnt.get(k, 0) + 1
    if n > len(paid):
        pm_cnt["Баланс"] = pm_cnt.get("Баланс", 0) + (n - len(paid))
    packs = {}
    for t in txs:
        if not t[5]:
            packs[t[2]] = packs.get(t[2], 0) + 1
    selfn = sum(1 for t in txs if own and str(t[4] or "").lower() == own)
    others = {str(t[4]).lower() for t in txs if t[4] and not (own and str(t[4]).lower() == own)}
    hours = [0] * 24
    for t in txs:
        hours[int(((t[3] + 3 * 3600) % 86400) // 3600)] += 1
    best = max(range(24), key=lambda h: hours[h] + hours[(h + 1) % 24] + hours[(h + 2) % 24]) if n >= 3 else None
    out["habits"] = {
        "pay": [{"name": k, "n": v} for k, v in sorted(pm_cnt.items(), key=lambda x: -x[1])],
        "app": sum(1 for r in paid if r[2] == "miniapp"), "bot": sum(1 for r in paid if r[2] != "miniapp"),
        "packs": [{"stars": k, "n": v} for k, v in sorted(packs.items(), key=lambda x: (-x[1], -x[0]))[:3]],
        "self": selfn, "other": n - selfn, "others_uniq": len(others), "premium": sum(1 for t in txs if t[5]),
        "hours": f"{best:02d}–{(best + 3) % 24:02d} мск" if best is not None else None}

    # --- что выдавали
    spins = qa("SELECT prize_type, prize_val, created_at FROM roulette_history WHERE user_id = ? ORDER BY created_at DESC LIMIT 8", (uid,))
    sp_all = q1("SELECT COUNT(*) FROM roulette_history WHERE user_id = ?", (uid,))[0]
    disc = [t for t in txs if t[7] > 0]
    saved = sum(t[1] / (1 - t[7] / 100.0) - t[1] for t in disc if t[7] < 100)
    ach = [r[0] for r in qa("SELECT key FROM user_achievements WHERE user_id = ?", (uid,))]
    titles = {a["key"]: a["title"] for a in ACHIEVEMENTS}
    out["given"] = {
        "spins_all": sp_all, "spins": [{"name": B.prize_name(r[0], r[1]), "ts": r[2]} for r in spins],
        "disc_n": len(disc), "saved": round(saved, 2), "bonus_stars": sum(t[6] for t in txs),
        "ach": [titles.get(k, k) for k in ach], "ach_total": len(ACHIEVEMENTS),
        "free": [{"name": INS_FREE.get(r[0], r[0]), "sum": round(r[1], 2), "n": r[2]} for r in qa("SELECT reason, COALESCE(SUM(delta), 0), COUNT(*) FROM balance_log WHERE user_id = ? AND delta > 0 AND reason IN ('reward', 'promo', 'admin', 'cashback') GROUP BY reason", (uid,))]}
    return out

async def admin_user(request):
    uid = int(request.match_info["uid"])
    u = q1("SELECT user_id, username, balance, orders_count, stars_bought, referrer_id, referrals_count, total_spent, discount, created_at, last_roulette_spin, fast_buy, streak_count, bonus_spins, COALESCE(blocked, 0), block_reason, COALESCE(source, '') FROM users WHERE user_id = ?", (uid,))
    if not u:
        return err("пользователь не найден", 404)
    (_, name, balance, oc, sb, ref_id, refs_cnt, spent, discount, created, last_spin, fast_buy, streak, bonus, blocked, breason, src) = u
    sold = q1("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0), COALESCE(SUM(stars), 0), MAX(created_at) FROM transactions WHERE user_id = ?", (uid,))
    topups = q1("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM orders WHERE user_id = ? AND pay_type = 'topup' AND status = 'paid'", (uid,))
    spins = q1("SELECT COUNT(*) FROM roulette_history WHERE user_id = ?", (uid,))[0]
    promos = [r[0] for r in qa("SELECT code FROM promo_uses WHERE user_id = ?", (uid,))]
    alert = B.get_price_alert(uid)
    ref = None
    if ref_id:
        ru = B.get_user(ref_id)
        ref = {"id": ref_id, "name": uname_of(ru[1] if ru else None, ref_id)}
    refs_income = q1("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referrer_id = ?", (uid,))[0]
    refs_earned30 = q1("SELECT COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referrer_id = ? AND created_at >= ?", (uid, int(time.time()) - 30 * 86400))[0]
    refs_bought = q1("SELECT COUNT(DISTINCT t.user_id), COALESCE(SUM(t.amount_rub), 0) FROM transactions t JOIN users u ON u.user_id = t.user_id WHERE u.referrer_id = ?", (uid,))
    exp = B.discount_expires_at(uid)
    return ok(id=uid, av=avatar_url(uid), name=uname_of(name, uid), balance=balance or 0, orders=oc or 0, stars=sb or 0, spent=spent or 0, created=created or 0,
              sold_n=sold[0], sold_sum=sold[1], sold_stars=sold[2], last_buy=sold[3], topups_n=topups[0], topups_sum=topups[1],
              discount=discount or 0, discount_until=exp, streak=B.current_streak(uid), bonus=bonus or 0, spins=spins, last_spin=last_spin or 0,
              promos=promos, fast_buy=bool(fast_buy), alert=alert[0] if alert else None, ref=ref, refs=refs_cnt or 0, refs_income=refs_income, refs_earned30=refs_earned30, refs_buyers=refs_bought[0], refs_rev=refs_bought[1],
              plus=B.plus_info(uid), ins=user_insights(uid, B.can(uid_of(request), "stats")), blocked=bool(blocked), block_reason=breason, warns=B.warns_of(uid, all_=True), warn_limit=B.WARN_LIMIT, is_admin=uid in B.ADMIN_IDS, role=B.role_of(uid), role_name=(B.ROLES[B.role_of(uid)][0] if B.role_of(uid) else None), src=src or "не определен", risk=risk_payload(uid),
              partner_bots=partners.admin_info(uid) if B.can(uid_of(request), "stats") else [],
              ref_custom=B.ref_custom_pcts(uid), ref_pcts=B.ref_pcts(uid), ref_link=B.ref_link(uid), ref_slugs=[r[0] for r in qa("SELECT slug FROM ref_slugs WHERE user_id = ? ORDER BY created_at DESC", (uid,))])

async def admin_user_refs(request):
    uid = int(request.match_info["uid"])
    refs = qa("SELECT user_id, username, orders_count, stars_bought FROM users WHERE referrer_id = ? ORDER BY created_at DESC LIMIT 50", (uid,))
    income = dict(qa("SELECT referee_id, COALESCE(SUM(amount), 0) FROM referral_bonuses WHERE referrer_id = ? GROUP BY referee_id", (uid,)))
    return ok(rows=[{"id": r[0], "name": uname_of(r[1], r[0]), "orders": r[2] or 0, "stars": r[3] or 0, "income": income.get(r[0], 0), "av": avatar_url(r[0])} for r in refs])

async def admin_user_orders(request):
    uid = int(request.match_info["uid"])
    return ok(rows=[{**it, "ts": it["ts"]} for it in B.build_order_history(uid)[:50]])

USER_ACTION_PERMS = {"ref_terms": "clients_manage", "plus": "clients_manage", "balance": "clients_manage", "gift": "clients_manage", "message": "clients_manage", "block": "clients_manage", "unblock": "clients_manage", "warn": "clients_manage", "unwarn": "clients_manage",
                     "risk_clear": "risk", "ref_freeze": "risk", "hold": "risk", "delete": "danger", "role": "roles", "pb_block": "danger"}
USER_ACTION_LABELS = {"ref_terms": "персональные условия реферальной программы", "plus": "grace plus (выдача или снятие)", "balance": "выдача баланса", "gift": "отправка подарка", "message": "сообщение клиенту", "block": "блокировка", "unblock": "разблокировка", "warn": "предупреждение", "unwarn": "снятие предупреждения",
                      "risk_clear": "«всё чисто» по риску", "ref_freeze": "заморозка или разморозка рефбонусов", "hold": "решение по придержанному бонусу",
                      "delete": "удаление аккаунта", "role": "роль в сервисе", "pb_block": "блокировка/удаление партнерского бота"}

async def admin_user_action(request):
    uid = int(request.match_info["uid"]); action = request.match_info["action"]
    admin = uid_of(request)
    d = await body(request)
    need = USER_ACTION_PERMS.get(action)
    if need is None or not B.can(admin, need):
        return err("у вашей роли нет доступа: " + B.PERMS.get(need, "действие недоступно"), 403)
    # сотрудников и владельцев защищаем: блокировать и удалять их может только тот, кто выдает роли; владельцев — никто
    if action in ("block", "delete", "warn") and B.role_of(uid) is not None and (uid in B.ADMIN_IDS or not B.can(admin, "roles")):
        return err("аккаунт сотрудника или владельца блокировать и удалять нельзя", 403)
    if action == "pb_block":   # заблокировать / разблокировать партнерского бота этого клиента
        try: bid = int(d.get("bot"))
        except (TypeError, ValueError): return err("не указан бот")
        if d.get("delete"):
            e = await partners.delete_bot(bid, uid, admin, str(d.get("reason") or ""))
        else:
            e = await partners.set_blocked(bid, uid, bool(d.get("on")), admin, str(d.get("reason") or ""))
        return err(e) if e else ok(done=True)
    if action == "role":
        role = d.get("role") or None
        if uid in B.ADMIN_IDS or uid == admin:
            return err("роль владельца и свою менять нельзя")
        if not B.get_user(uid):
            return err("пользователь не запускал бота")
        if role is not None and role not in B.ASSIGNABLE_ROLES:
            return err("такую роль выдать нельзя")
        B.apply_role(uid, role, admin)
        return ok(done=True, role=role, role_name=B.ROLES[role][0] if role else None)
    if action == "ref_terms":
        if not B.get_user(uid):
            return err("пользователь не найден", 404)
        if d.get("reset") is True:
            B.set_ref_pcts(uid)
        else:
            if d.get("first") is None or d.get("next") is None:
                return err("укажите оба процента")
            try: B.set_ref_pcts(uid, d["first"], d["next"])
            except ValueError as ex: return err(str(ex))
        return ok(done=True, ref_custom=B.ref_custom_pcts(uid), ref_pcts=B.ref_pcts(uid))
    if action == "balance":
        try: amount = float(str(d.get("amount", "")).replace(",", "."))
        except ValueError: return err("введите число")
        if not amount:
            return err("введите число")
        B.balance_change(uid, amount, "admin", "мини-апп", admin)
        nb = (B.get_user(uid) or [0, 0, 0])[2]
        await B.log_to_group(f"<tg-emoji emoji-id='5323467815699655644'>💍</tg-emoji> админ {admin} начислил {amount:g} руб. пользователю {uid} (мини-апп). новый баланс: {nb:.2f} руб.", B.TOPIC_MAIN)
        if amount > 0:
            try: await B.bot.send_message(uid, f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> ваш баланс пополнен на <b>{amount:g} руб.</b> администратором!")
            except Exception: pass
        return ok(balance=nb)
    if action == "plus":
        try: days = int(d.get("days"))
        except (TypeError, ValueError): return err("укажите число дней (0 — снять подписку)")
        if not 0 <= days <= 365:
            return err("дней от 0 до 365")
        if days == 0:
            B.plus_revoke(uid)
            await B.log_to_group(f"<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> админ {admin} снял grace plus у пользователя {uid}", B.TOPIC_MAIN)
            return ok(done=True)
        until = B.plus_activate(uid, days, kind="gift")
        await B._plus_notify(uid, f"<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> <b>вам подарили grace plus</b> до {B._plus_date(until)}\n\n{B.plus_perks_html()}\n\nвсё это — в разделе plus.")
        await B.log_to_group(f"<tg-emoji emoji-id='5323408381942212983'>❤️</tg-emoji> админ {admin} выдал grace plus пользователю {uid} на {days} дн. (до {B._plus_date(until)})", B.TOPIC_MAIN)
        return ok(done=True, until=until)
    if action == "gift":
        text = (d.get("text") or "").strip()[:120] or "подарок от grace"
        st = await B.send_telegram_gift(uid, B.GIFT_BEAR_ID, text, reason="вручную, мини-апп")
        if st == "sent":
            await B.log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {admin} отправил подарок пользователю {uid} (мини-апп). текст: {html.escape(text)}", B.TOPIC_GIFT)
        if st == "queued":
            return ok(done=True, queued=True)
        return ok(done=True) if st == "sent" else err("не удалось отправить подарок — см. топик подарков")
    if action == "message":
        text = (d.get("text") or "").strip()
        if not text:
            return err("пустое сообщение")
        try:
            await B.bot.send_message(uid, html.escape(text))
        except Exception as ex:
            return err(f"не удалось отправить: {str(ex)[:120]}")
        await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {admin} отправил сообщение пользователю {uid} (мини-апп)", B.TOPIC_MAIN)
        return ok(done=True)
    if uid in B.ADMIN_IDS:
        return err("с админом так нельзя")
    if action == "risk_clear":
        B.risk_clear(uid, admin)
        await B.log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {admin} снял подозрения с пользователя {uid} (мини-апп).", B.TOPIC_MAIN)
        return ok(done=True)
    if action == "ref_freeze":
        on = not B.risk_of(uid)["frozen"]
        B.risk_freeze(uid, on)
        await B.log_to_group(f"<tg-emoji emoji-id='5323524165670578490'>❤️</tg-emoji> админ {admin} {'заморозил' if on else 'разморозил'} реферальные бонусы пользователя {uid} (мини-апп).", B.TOPIC_MAIN)
        return ok(done=True, frozen=on)
    if action == "hold":
        h = q1("SELECT referrer_id FROM ref_holds WHERE id = ?", (int(d.get("id") or 0),))
        if not h or h[0] != uid:
            return err("бонус не найден")
        return ok(done=True, text=await B.ref_hold_decide(int(d["id"]), bool(d.get("ok")), admin))
    if action == "block":
        reason = (d.get("reason") or "").strip()[:200]
        if not reason:
            return err("укажите причину")
        qc("UPDATE users SET blocked = 1, block_reason = ?, blocked_at = ? WHERE user_id = ?", (reason, int(time.time()), uid))
        B.live_home.pop(uid, None)
        try: await B.bot.send_message(uid, f"<tg-emoji emoji-id='5323510593573923702'>💥</tg-emoji> ваш аккаунт заблокирован.\nпричина: {html.escape(reason)}\n\nесли это ошибка — напишите в поддержку.")
        except Exception: pass
        await B.log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> админ {admin} заблокировал пользователя {uid} (мини-апп). причина: {html.escape(reason)}", B.TOPIC_MAIN)
        return ok(done=True)
    if action == "warn":
        r = await B.warn_user(uid, d.get("reason") or "", admin, "мини-апп")
        return err(r["error"]) if r.get("error") else ok(done=True, **r)
    if action == "unwarn":
        try: wid = int(d.get("id"))
        except (TypeError, ValueError): return err("не указано предупреждение")
        r = await B.unwarn(wid, admin, uid, "мини-апп")
        return err(r["error"]) if r.get("error") else ok(done=True, count=r["count"])
    if action == "unblock":
        qc("UPDATE users SET blocked = 0, block_reason = NULL, blocked_at = NULL WHERE user_id = ?", (uid,))
        try: await B.bot.send_message(uid, "<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> доступ к боту восстановлен. нажмите /start.")
        except Exception: pass
        await B.log_to_group(f"<tg-emoji emoji-id='5323615283401763691'>🥳</tg-emoji> админ {admin} разблокировал пользователя {uid} (мини-апп)", B.TOPIC_MAIN)
        return ok(done=True)
    if action == "delete":
        u = B.get_user(uid)
        qc("UPDATE users SET referrer_id = NULL WHERE referrer_id = ?", (uid,))
        for tbl in ("users", "price_alerts", "reminders", "suspicious_seen", "live_home", "staff"):
            col = "chat_id" if tbl == "live_home" else "user_id"
            qc(f"DELETE FROM {tbl} WHERE {col} = ?", (uid,))
        B.live_home.pop(uid, None)
        await B.log_to_group(f"<tg-emoji emoji-id='5323780888750763308'>😩</tg-emoji> админ {admin} удалил аккаунт пользователя {uid} ({html.escape(uname_of(u[1] if u else None, uid))}, баланс {u[2] if u else 0:.2f} руб.) (мини-апп)", B.TOPIC_MAIN)
        return ok(done=True)
    return err("неизвестное действие")


# ---------------------------------------------------------------- админка: маркетинг

def _seg_counts():
    return {k: len(B.get_filtered_users_for_broadcast(k)) for k in ("all", "0", "1", "2plus")}

async def admin_marketing(request):
    promos = [{"code": code, "type": ptype, "value": value, "left": left, "used": used,
               "expires_at": expires_at, "deactivated": deactivated_at is not None, "status": B.promo_status(left, expires_at, deactivated_at)}
              for code, ptype, value, left, used, expires_at, deactivated_at in qa(
                  "SELECT code, type, value, uses_left, used_count, expires_at, deactivated_at FROM promocodes "
                  "WHERE deleted_at IS NULL AND owner_id IS NULL AND pb_id IS NULL ORDER BY rowid DESC")]
    promos_deleted = [{"code": r[0], "type": r[1], "value": r[2], "left": r[3], "used": r[4], "deleted_at": r[5]} for r in qa("SELECT code, type, value, uses_left, used_count, deleted_at FROM promocodes WHERE deleted_at IS NOT NULL AND owner_id IS NULL ORDER BY deleted_at DESC")]
    now = int(time.time())
    flashes = []
    for r in qa("SELECT id, title, pct, segment, starts_at, ends_at, active FROM flash_sales ORDER BY id DESC LIMIT 8"):
        s = B.flash_stats(r[:6] + (0,))
        flashes.append({"id": r[0], "title": r[1], "pct": r[2], "segment": r[3], "seg_name": B.FLASH_SEGMENTS.get(r[3], r[3]), "ends": r[5],
                        "active": bool(r[6]) and r[5] > now, "orders": s["orders"], "revenue": s["revenue"]})
    odds = [{"type": t, "val": v, "chance": c, "label": _web_label(t, v)} for t, v, c in B.ROULETTE_ODDS]
    return ok(promos=promos, promos_deleted=promos_deleted, flashes=flashes, segments=_seg_counts(), odds=odds, odds_default=[{"type": t, "val": v, "chance": c} for t, v, c in B.ROULETTE_ODDS_DEFAULT],
              flash_segments=B.FLASH_SEGMENTS)

async def admin_promo_create(request):
    d = await body(request)
    ptype = d.get("type")
    if ptype not in ("balance", "discount", "stars"):
        return err("неверный тип")
    try:
        val = float(str(d.get("value", "")).replace(",", "."))
        uses = int(str(d.get("uses", "")))
    except ValueError:
        return err("проверьте значения")
    code = str(d.get("code", "")).strip().lower()
    if not B.PROMO_CODE_RE.fullmatch(code):
        return err("код должен содержать от 2 до 40 символов: латиница, цифры, дефис или подчёркивание")
    if not (1 <= uses <= 999_999_999) or not math.isfinite(val) or val <= 0 or (ptype == "stars" and (val < 50 or not val.is_integer())) or (ptype == "discount" and val > 90):
        return err("проверьте значение и число активаций")
    try:
        expires_at = B.parse_promo_deadline(str(d.get("deadline") or ""))
    except ValueError as e:
        return err(str(e))
    existing = q1("SELECT deleted_at FROM promocodes WHERE code = ?", (code,))
    if existing:
        return err("код занят удалённым промокодом (статистика сохранена), придумайте другой" if existing[0] else "такой промокод уже есть")
    qc("INSERT INTO promocodes (code, type, value, uses_left, used_count, expires_at, created_at) VALUES (?, ?, ?, ?, 0, ?, ?)",
       (code, ptype, val, uses, expires_at, int(time.time())))
    await B.log_to_group(f"<tg-emoji emoji-id='5323439980016610880'>🏆</tg-emoji> админ {uid_of(request)} создал промокод {html.escape(code)} ({ptype} {val:g}, активаций {uses}) (мини-апп)", B.TOPIC_PROMO)
    return ok(link=f"https://t.me/{B.BOT_USERNAME}?start=promo_{code}")

async def admin_promo_info(request):
    code = request.match_info["code"]
    p = q1("SELECT type, value, uses_left, used_count, deleted_at, expires_at, deactivated_at FROM promocodes "
           "WHERE code = ? AND owner_id IS NULL AND pb_id IS NULL", (code,))
    if not p:
        return err("промокод не найден", 404)
    ptype, value, left, used, deleted_at, expires_at, deactivated_at = p
    return ok(code=code, type=ptype, value=value, left=left, used=used, deleted=bool(deleted_at), deleted_at=deleted_at,
              expires_at=expires_at, deadline=B.promo_deadline_text(expires_at), deactivated=deactivated_at is not None,
              status=B.promo_status(left, expires_at, deactivated_at), stats=await B.promo_stats(code))

async def admin_promo_active(request):
    code = request.match_info["code"]
    data = await body(request)
    active = data.get("active") if isinstance(data, dict) else None
    if not isinstance(active, bool):
        return err("укажите, включить или деактивировать промокод")
    if not B.set_admin_promo_active(code, active):
        return err("промокод не найден или срок истёк", 409)
    return ok()

async def admin_promo_delete(request):
    code = request.match_info["code"]
    if not q1("SELECT 1 FROM promocodes WHERE code = ? AND deleted_at IS NULL AND owner_id IS NULL AND pb_id IS NULL", (code,)):
        return err("промокод не найден или уже удалён", 404)
    qc("UPDATE promocodes SET deleted_at = ? WHERE code = ? AND deleted_at IS NULL", (int(time.time()), code))
    await B.log_to_group(f"<tg-emoji emoji-id='5323439980016610880'>🏆</tg-emoji> админ {uid_of(request)} удалил промокод {html.escape(code)} (мини-апп)", B.TOPIC_PROMO)
    return ok()

async def admin_flash_create(request):
    d = await body(request)
    title = (d.get("title") or "").strip()
    try:
        pct = float(d.get("pct")); hours = float(d.get("hours"))
    except (TypeError, ValueError):
        return err("проверьте скидку и длительность")
    seg = d.get("segment", "all")
    if not (2 <= len(title) <= 40):
        return err("название от 2 до 40 символов")
    if not (1 <= pct <= 60) or not (0.1 <= hours <= 168) or seg not in B.FLASH_SEGMENTS:
        return err("скидка 1–60%, длительность до 168 ч")
    now = int(time.time()); ends = now + int(hours * 3600)
    if q1("SELECT 1 FROM flash_sales WHERE title = ? AND active = 1 AND ends_at > ?", (title, now)):
        return err("акция с таким названием уже идет")
    qc("INSERT INTO flash_sales (title, pct, segment, starts_at, ends_at, active, created_by) VALUES (?, ?, ?, ?, ?, 1, ?)", (title, pct, seg, now, ends, uid_of(request)))
    sid = q1("SELECT MAX(id) FROM flash_sales")[0]
    B._unit_price_cache["ts"] = 0.0
    await B.log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> <b>запущена акция «{html.escape(title)}»</b>: скидка {pct:g}% для «{B.FLASH_SEGMENTS[seg]}» до {B._fmt_dt(ends)} мск (админ {uid_of(request)}, мини-апп)", B.TOPIC_MAIN)
    if d.get("notify"):
        asyncio.create_task(B.broadcast_flash(sid))
    return ok(id=sid)

async def admin_flash_stop(request):
    await B.close_flash_sale(int(request.match_info["sid"]), uid_of(request))
    return ok(done=True)

BC_BUTTONS = {"buy": ("купить звезды", "buy_menu", "5323490746530050167"), "roulette": ("рулетка", "roulette_menu", "5323561935612980423"), "ref": ("рефералы", "ref_menu", "5323449209901326661"),
              "app": ("открыть мини-апп", "", "5323408381942212983")}

async def admin_broadcast(request):
    d = await body(request)
    text = (d.get("text") or "").strip()
    seg = d.get("segment", "all")
    if not text:
        return err("пустое сообщение")
    btn = BC_BUTTONS.get(d.get("button"))
    data = {"bc_content_type": "text", "bc_text": html.escape(text), "bc_has_btn": bool(btn)}
    if btn:
        data.update(btn_text=btn[0], btn_type="callback", btn_target=btn[1], btn_icon=btn[2], btn_style="success")
        if d.get("button") == "app":
            data.update(btn_type="webapp", btn_target=B.WEBAPP_URL + "/")
        elif d.get("button") == "roulette":
            data.update(btn_type="webapp", btn_target=B.WEBAPP_URL + "/?page=roulette")
    users = B.get_filtered_users_for_broadcast(seg)
    admin = uid_of(request)
    async def run():
        markup = B.build_bc_Generating_markup(data)
        okn = 0
        for (u,) in users:
            try:
                await B.send_broadcast_post(u, data, markup); okn += 1
            except Exception:
                pass
            await asyncio.sleep(0.05)
        await B.log_to_group(f"<tg-emoji emoji-id='5323617336396130060'>🎟</tg-emoji> рассылка из мини-аппа (админ {admin}) завершена: доставлено {okn} из {len(users)}", B.TOPIC_MAIN)
    asyncio.create_task(run())
    return ok(count=len(users))

async def admin_odds(request):
    d = await body(request)
    if d.get("reset"):
        B.ROULETTE_ODDS[:] = list(B.ROULETTE_ODDS_DEFAULT)
    else:
        ch = d.get("chances") or []
        if len(ch) != len(B.ROULETTE_ODDS):
            return err("список шансов устарел — обновите страницу")
        try:
            ch = [max(0.0, min(100.0, float(c))) for c in ch]
        except (TypeError, ValueError):
            return err("неверные значения")
        if sum(ch) > 100.0001:
            return err("сумма шансов больше 100%")
        B.ROULETTE_ODDS[:] = [(t, v, c) for (t, v, _), c in zip(B.ROULETTE_ODDS, ch)]
    B._save_odds()
    await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {uid_of(request)} изменил шансы рулетки (мини-апп)", B.TOPIC_MAIN)
    return ok(odds=[{"type": t, "val": v, "chance": c, "label": _web_label(t, v)} for t, v, c in B.ROULETTE_ODDS])

async def admin_roulette_history(request):
    rows = qa("SELECT r.user_id, u.username, r.prize_type, r.prize_val, r.created_at FROM roulette_history r LEFT JOIN users u ON u.user_id = r.user_id ORDER BY r.created_at DESC LIMIT 60")
    return ok(rows=[{"uid": r[0], "name": uname_of(r[1], r[0]), "label": _web_label(r[2], r[3]), "ts": r[4]} for r in rows])

async def admin_roulette_reset(request):
    d = await body(request)
    try: target = int(str(d.get("user_id", "")).strip().lstrip("@") or 0)
    except ValueError:
        un = str(d.get("user_id", "")).strip()
        row = q1("SELECT user_id FROM users WHERE lower(username) = lower(?)", (un if un.startswith("@") else "@" + un,))
        if not row: return err("пользователь не найден")
        target = row[0]
    if target == 0:
        qc("UPDATE users SET last_roulette_spin = 0, roulette_day = 0, roulette_day_n = 0, roulette_slots = NULL")
    else:
        qc("UPDATE users SET last_roulette_spin = 0, roulette_day = 0, roulette_day_n = 0, roulette_slots = '[]' WHERE user_id = ?", (target,))
    await B.log_to_group(f"<tg-emoji emoji-id='5323561935612980423'>🎯</tg-emoji> админ {uid_of(request)} сбросил кулдаун рулетки {'всем' if target == 0 else target} (мини-апп)", B.TOPIC_ROULETTE)
    return ok(done=True)

async def admin_fund(request):
    d = await body(request)
    amount = B.parse_int(str(d.get("amount", "")), 1, 10000)
    if amount is None:
        return err("от 1 до 10000 ⭐")
    link = await B.bot.create_invoice_link(title="пополнение баланса бота", description=f"{amount} ⭐ на баланс бота grace (используются для подарков)",
                                           payload=f"fund_bot_stars:{uid_of(request)}", provider_token="", currency="XTR",
                                           prices=[B.LabeledPrice(label="звезды", amount=amount)])
    return ok(link=link)


# ---------------------------------------------------------------- админка: настройки

async def admin_settings(request):
    fields = {}
    for k, (title, kind, lo, hi, scale, unit, grp) in B.CFG_FIELDS.items():
        fields[k] = {"value": getattr(B, k) / scale, "min": lo, "max": hi, "unit": unit, "group": grp, "int": kind is int}
    hours = [B.HOUR_MARKUP_ADJ.get(h, 0) for h in range(24)]
    autos = B.load_auto_prices()
    manual = {h: (p, t) for h, p, t in qa("SELECT handle, price, updated_at FROM competitors")}
    now = time.time()
    comps = []
    for h in B.COMPETITORS:
        a = autos.get(h) or {}
        if a.get("price") and now - a.get("ts", 0) < B.COMP_AUTO_FRESH_SEC:
            comps.append({"name": h, "price": a["price"], "src": "авто", "ts": a["ts"]})
        elif h in manual and manual[h][0]:
            comps.append({"name": h, "price": manual[h][0], "src": "вручную", "ts": manual[h][1] or 0})
        else:
            comps.append({"name": h, "price": None, "src": "нет", "ts": 0})
    ton_rub = float(B._setting("last_ton_rub", 0) or 0)
    methods = [["С баланса", "внутренний счёт", True], ["СБП", "ЮKassa", True], ["Карта РФ", "ЮKassa", True],
               ["Криптовалюта", "Platega", B.PLATEGA_ENABLED], ["Иностранная карта", "Platega", B.PLATEGA_CARD_ENABLED], ["CryptoBot", "Crypto Pay API", B.CRYPTOBOT_ENABLED]]
    return ok(fields=fields, base=B.get_base_markup(), hours=hours, hours_default=[B.HOUR_MARKUP_ADJ_DEFAULT.get(h, 0) for h in range(24)],
              comps=comps, price=await B.get_unit_price(), cost=B.get_star_cost_ton_db() * (B.ton_cost_rate() or ton_rub), methods=methods, paused=B.fragment_paused(),
              low_balance=B.get_low_balance_mode(), hours_auto=B.hours_auto_on(),
              wordle_words={"answers": q1("SELECT COUNT(*) FROM wordle_words WHERE answer = 1")[0], "total": q1("SELECT COUNT(*) FROM wordle_words")[0]})

async def admin_settings_save(request):
    d = await body(request)
    admin = uid_of(request)
    errors, changed = [], []
    for k, v in (d.get("cfg") or {}).items():
        if k not in B.CFG_FIELDS:
            continue
        val, e = B.cfg_validate(k, str(v))
        if e:
            errors.append(f"{k}: {e}"); continue
        B.cfg_save(k, val); changed.append(k)
    if "base" in d:
        try:
            nb = float(str(d["base"]).replace(",", "."))
            if not (1 <= nb <= 100): raise ValueError
            B.set_markup_percent(nb); B.set_saved_markup_percent(nb); changed.append("base")
        except ValueError:
            errors.append("базовая наценка: от 1 до 100")
    if "hours_auto" in d:
        B._set_setting("hours_auto", "1" if d["hours_auto"] else "0")
        changed.append("hours_auto")
    if "hours" in d:
        hs = d["hours"]
        if isinstance(hs, list) and len(hs) == 24 and all(isinstance(x, (int, float)) and -10 <= x <= 10 for x in hs):
            B.HOUR_MARKUP_ADJ.clear(); B.HOUR_MARKUP_ADJ.update({h: int(x) for h, x in enumerate(hs) if int(x)})
            B._set_setting(B._cfg_key("HOUR_MARKUP_ADJ"), json.dumps({str(h): x for h, x in B.HOUR_MARKUP_ADJ.items()}))
            changed.append("hours")
        else:
            errors.append("наценка по часам: целые числа от −10 до 10")
    for h, p in (d.get("comps") or {}).items():
        if h not in B.COMPETITORS:
            continue
        try:
            pv = float(str(p).replace(",", "."))
            if not (0.1 <= pv <= 100): raise ValueError
            qc("INSERT OR REPLACE INTO competitors (handle, price, updated_at) VALUES (?, ?, ?)", (h, pv, int(time.time()))); changed.append(h)
        except ValueError:
            errors.append(f"{h}: введите цену, например 1.45")
    B._unit_price_cache["ts"] = 0.0
    B._comp_cache["ts"] = 0.0
    if changed:
        await B.log_to_group(f"<tg-emoji emoji-id='5323479888852727676'>🧐</tg-emoji> админ {admin} изменил настройки в мини-аппе: {html.escape(', '.join(changed))}", B.TOPIC_MAIN)
    return ok(errors=errors, changed=changed)


# ---------------------------------------------------------------- API для партнёров (api_partners.py): публичный API по ключу

def jresp(data, status=200):
    """ответ публичного API: кириллица как есть (не \\uXXXX)"""
    return web.json_response(data, status=status, dumps=lambda o: json.dumps(o, ensure_ascii=False))

def api_err(e: "AP.ApiError"):
    return jresp({"ok": False, "error": {"code": e.code, "message": e.message}, **e.extra}, status=e.status)

def need_key(handler):
    """публичный API партнёра: ключ в заголовке Authorization: Bearer gsk_… (или X-Api-Key)"""
    async def wrap(request):
        h = request.headers.get("Authorization", "")
        key = h[7:].strip() if h.lower().startswith("bearer ") else request.headers.get("X-Api-Key", "").strip()
        p = AP.partner_by_key(key)
        if not p:
            return api_err(AP.ApiError("unauthorized", "неверный или отозванный API-ключ", 401))
        if p["status"] != "active":
            return api_err(AP.ApiError("partner_blocked", "доступ к API приостановлен — напишите в поддержку grace", 403))
        request["apip"] = p
        try:
            return await handler(request)
        except AP.ApiError as e:
            return api_err(e)
    return wrap

def _qint(request, name, default=None):
    v = request.query.get(name)
    if v in (None, ""):
        return default
    try:
        return int(v)
    except ValueError:
        raise AP.ApiError("invalid_request", f"{name} — целое число")

async def v1_me(request):
    p = request["apip"]
    return jresp({"ok": True, "partner": {"id": p["id"], "bot": "@" + p["bot_username"], "fee_percent": p["fee_pct"], "rate_limit_per_minute": p["rate_min"],
                              "balance_ton": f"{AP.ton(p['balance']):.9f}", "webhook_url": p["webhook_url"]}})

async def v1_balance(request):
    p = AP.partner(request["apip"]["id"])
    spt = await AP.stars_per_ton(p)
    return jresp({"ok": True, "balance_ton": f"{AP.ton(p['balance']):.9f}", "stars_estimate": int(AP.ton(p["balance"]) * spt),
                              "ton_rub": float(await B.get_ton_rub() or 0)})

async def v1_price(request):
    p = request["apip"]
    kind = request.query.get("type", "stars")
    if kind == "premium":
        qty = _qint(request, "months")
        if qty not in AP.PREMIUM_MONTHS:
            raise AP.ApiError("invalid_request", "months — 3, 6 или 12")
    elif kind == "stars":
        qty = _qint(request, "quantity")
        if qty is None or not AP.API_MIN_STARS <= qty <= AP.API_MAX_STARS:
            raise AP.ApiError("invalid_request", f"quantity — от {AP.API_MIN_STARS} до {AP.API_MAX_STARS}")
    else:
        raise AP.ApiError("invalid_request", "type — stars или premium")
    try:
        q = await AP.quote(p, kind, qty)
    except ValueError as e:
        raise AP.ApiError("price_unavailable", str(e), 503)
    rate = float(await B.get_ton_rub() or 0)
    return jresp({"ok": True, "type": kind, **({"quantity": qty} if kind == "stars" else {"months": qty}),
                              "price_ton": f"{AP.ton(q['charge']):.9f}", "cost_ton": f"{AP.ton(q['cost']):.9f}", "fee_ton": f"{AP.ton(q['fee']):.9f}",
                              "fee_percent": p["fee_pct"], "price_rub_estimate": round(AP.ton(q["charge"]) * rate, 2), "ton_rub": rate,
                              "enough_balance": AP.partner(p["id"])["balance"] >= q["charge"]})

async def v1_recipient(request):
    un = request.query.get("username", "").strip().lstrip("@")
    if not AP.UN_RX.fullmatch(un):
        raise AP.ApiError("invalid_request", "username — юзернейм Telegram")
    if request.query.get("type") == "premium":
        okk, why = await B.premium_eligible("@" + un)
        return jresp({"ok": True, "username": "@" + un, "type": "premium", "eligible": bool(okk), "reason": why or None})
    r = await B.recipient_lookup("@" + un)
    if r is None:
        raise AP.ApiError("lookup_unavailable", "проверка получателя сейчас недоступна — можно создать заказ без неё", 503)
    if r.get("ok"):
        return jresp({"ok": True, "username": "@" + un, "type": "stars", "found": True, "name": r.get("name"), "photo": r.get("photo")})
    return jresp({"ok": True, "username": "@" + un, "type": "stars", "found": False, "reason": r.get("reason")})

async def v1_order_create(request):
    p = request["apip"]
    try:
        d = await request.json()
    except Exception:
        raise AP.ApiError("invalid_request", "тело запроса — JSON")
    if not isinstance(d, dict):
        raise AP.ApiError("invalid_request", "тело запроса — JSON-объект")
    o, new = await AP.create_order(p, d)
    return jresp({"ok": True, "created": new, "order": AP.order_json(o)}, status=201 if new else 200)

async def v1_order_get(request):
    p = request["apip"]
    ref = request.match_info["ref"]
    o = AP.order(p["id"], oid=int(ref)) if ref.isdigit() else None
    if not o:
        o = AP.order(p["id"], ext_id=ref)
    if not o:
        raise AP.ApiError("not_found", "заказ не найден", 404)
    return jresp({"ok": True, "order": AP.order_json(o)})

async def v1_orders(request):
    p = request["apip"]
    ext = request.query.get("external_id")
    if ext:
        o = AP.order(p["id"], ext_id=ext)
        return jresp({"ok": True, "orders": [AP.order_json(o)] if o else []})
    lim = max(1, min(100, _qint(request, "limit", 50)))
    off = max(0, _qint(request, "offset", 0))
    st = request.query.get("status", "")
    rows = AP.qa(f"SELECT {', '.join(AP.O_COLS)} FROM api_orders WHERE partner_id = ?" + (" AND status = ?" if st in ("queued", "done", "failed") else
                 " AND status IN ('processing', 'checking')" if st == "processing" else "") + " ORDER BY id DESC LIMIT ? OFFSET ?",
                 (p["id"], st, lim, off) if st in ("queued", "done", "failed") else (p["id"], lim, off))
    return jresp({"ok": True, "orders": [AP.order_json(AP._o(r)) for r in rows], "limit": lim, "offset": off})

async def v1_deposit(request):
    p = request["apip"]
    try:
        d = await request.json()
    except Exception:
        d = {}
    d = d if isinstance(d, dict) else {}
    if d.get("amount_usdt") not in (None, ""):
        r = await AP.create_deposit(p, d.get("amount_usdt"), asset="USDT")
    else:
        r = await AP.create_deposit(p, d.get("amount_ton"), asset="TON")
    return jresp({"ok": True, "deposit": r})

async def v1_deposit_get(request):
    p = request["apip"]
    x = AP.q1("SELECT id, amount, credited, fee, status, created_at, paid_at, pay_url, COALESCE(asset, 'TON'), asset_amount, usd_rate FROM api_deposits WHERE id = ? AND partner_id = ?",
              (int(request.match_info["did"]), p["id"]))
    if not x:
        raise AP.ApiError("not_found", "пополнение не найдено", 404)
    return jresp({"ok": True, "deposit": {"id": x[0], "asset": x[8], "amount": f"{x[9]:.2f}" if x[8] == "USDT" and x[9] is not None else f"{AP.ton(x[1]):.4f}",
                              "amount_ton": f"{AP.ton(x[1]):.4f}", "credited_ton": f"{AP.ton(x[2]):.9f}" if x[2] is not None else None,
                              "ton_usd_rate": x[10], "status": x[4], "created_at": x[5], "paid_at": x[6], "pay_url": x[7]}})

async def v1_webhook_test(request):
    p = AP.partner(request["apip"]["id"])
    if not p["webhook_url"]:
        raise AP.ApiError("invalid_request", "адрес уведомлений не задан — укажите его в кабинете")
    code, e = await AP.send_hook(p, "ping", {"message": "проверка уведомлений grace"})
    return jresp({"ok": e is None, "status_code": code, "error": e})


# ---------------------------------------------------------------- кабинет API-партнёра (сайт) и карточка в профиле мини-аппа

def need_apip(handler):
    async def wrap(request):
        if request.get("pb"):
            return err("not found", 404)
        p = AP.partner_of(uid_of(request))
        if not p:
            return err("вы не API-партнёр", 403)
        request["apip"] = p
        try:
            return await handler(request)
        except AP.ApiError as e:
            return err(e.message, e.status)
    return wrap

async def apip_dash(request):
    return ok(**await AP.dash(request["apip"], request.query.get("p", "30")))

async def apip_brief(request):
    p = request["apip"]
    spt = await AP.stars_per_ton(p)
    rate = float(await B.get_ton_rub() or 0)
    return ok(bot=p["bot_username"], balance_ton=AP.ton(p["balance"]), balance_rub=round(AP.ton(p["balance"]) * rate, 2), stars_est=int(AP.ton(p["balance"]) * spt),
              stars_per_ton=round(spt, 1), min_deposit=AP.API_MIN_DEPOSIT, status=p["status"], site=AP.site_url() + "panel-api",
              ton_usd=(usd := await AP.ton_usd()), min_usdt=AP.usdt_min(usd))

async def apip_orders(request):
    try:
        page = int(request.query.get("page", 0))
    except ValueError:
        page = 0
    return ok(**AP.orders_page(request["apip"]["id"], request.query.get("f", ""), request.query.get("q", "").strip()[:64], page))

async def apip_deposit(request):
    d = await body(request)
    return ok(**await AP.create_deposit(request["apip"], d.get("amount"), uid_of(request), d.get("asset") or "TON"))

async def apip_key_new(request):
    p = request["apip"]
    if AP.q1("SELECT COUNT(*) FROM api_keys WHERE partner_id = ? AND revoked_at IS NULL", (p["id"],))[0] >= 5:
        return err("не больше 5 действующих ключей — отзовите ненужный")
    d = await body(request)
    return ok(key=AP.new_key(p["id"], str(d.get("name") or "")))

async def apip_key_revoke(request):
    if not AP.revoke_key(request["apip"]["id"], int(request.match_info["kid"])):
        return err("ключ не найден")
    return ok()

async def apip_webhook(request):
    d = await body(request)
    sec, why = AP.set_webhook(request["apip"]["id"], d.get("url"))
    if why:
        return err(why)
    return ok(secret=sec)

async def apip_secret(request):
    return ok(secret=AP.rotate_secret(request["apip"]["id"]))

async def apip_test(request):
    p = AP.partner(request["apip"]["id"])
    if not p["webhook_url"]:
        return err("сначала укажите адрес")
    code, e = await AP.send_hook(p, "ping", {"message": "проверка уведомлений grace"})
    return ok(code=code, error=e)


# ---------------------------------------------------------------- админка: API-партнёры

async def admin_apip(request):
    return ok(rows=AP.admin_list(), fee=AP.API_DEFAULT_FEE, rate=AP.API_DEFAULT_RATE)

async def admin_apip_create(request):
    d = await body(request)
    pid, why = AP.create_partner(d.get("owner"), d.get("bot"), d.get("fee", AP.API_DEFAULT_FEE), uid_of(request))
    if why:
        return err(why)
    p = AP.partner(pid)
    await B.log_to_group(f"<tg-emoji emoji-id='5323449209901326661'>🤝</tg-emoji> <b>новый API-партнёр @{html.escape(p['bot_username'])}</b>\n\n"
                         f"владелец: {B.user_tag(p['owner_id'])} · {p['fee_pct']:g}% сверху себестоимости · завёл {B.user_tag(uid_of(request))}", B.TOPIC_API)
    await AP._tell(p["owner_id"], f"🤝 вы подключены к API grace для бота @{p['bot_username']}.\n\n"
                                  f"кабинет: {AP.site_url()}panel-api (вход через Telegram) — там ключи API, пополнение депозита в TON и статистика.\n"
                                  f"документация: {AP.site_url()}docs-api")
    return ok(id=pid)

async def admin_apip_update(request):
    d = await body(request)
    okk, why = AP.update_partner(int(request.match_info["pid"]), d, uid_of(request))
    if not okk:
        return err(why)
    return ok()

async def admin_apip_delete(request):
    okk, why, _ = await AP.delete_partner(int(request.match_info["pid"]), uid_of(request))
    if not okk:
        return err(why)
    return ok()

async def docs_api(request):
    return web.FileResponse(os.path.join(WEB_DIR, "docs-api.html"), headers=NO_CACHE)


# ---------------------------------------------------------------- сервер

NO_CACHE = {"Cache-Control": "no-cache"}

async def index(request):
    return web.FileResponse(os.path.join(WEB_DIR, "index.html"), headers=NO_CACHE)

# ---------------------------------------------------------------- защита: заголовки и ограничение частоты запросов

# мини-апп открывается внутри telegram (webview/iframe web.telegram.org), поэтому фреймить его можно только telegram-доменам
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob: https:; media-src 'self' blob:; "
       "font-src 'self'; connect-src 'self'; frame-ancestors 'self' https://web.telegram.org https://*.telegram.org https://telegram.org; "
       "base-uri 'self'; form-action 'none'; object-src 'none'")
SEC_HEADERS = {
    "Content-Security-Policy": CSP,
    "Strict-Transport-Security": "max-age=31536000; includeSubDomains",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
    "X-Content-Type-Options": "nosniff",
    "Cross-Origin-Opener-Policy": "same-origin",
}

_rl: dict = {}   # (ключ, ip) -> [время запросов]

def client_ip(request) -> str:
    """реальный ip: за nginx (127.0.0.1) берем X-Real-IP, иначе адрес соединения"""
    peer = request.remote or "?"
    if peer in ("127.0.0.1", "::1", "172.17.0.1") or peer.startswith("172."):
        return (request.headers.get("X-Real-IP") or request.headers.get("X-Forwarded-For", "").split(",")[0].strip() or peer)[:64]
    return peer

def rate_limited(request, key: str, limit: int, per: int = 60) -> bool:
    """скользящее окно: не больше limit запросов за per секунд с одного ip по группе key"""
    now = time.time()
    k = (key, client_ip(request))
    q = [t for t in _rl.get(k, ()) if now - t < per]
    q.append(now)
    _rl[k] = q
    if len(_rl) > 20000:   # чистим старое, чтобы словарь не рос
        for kk in [kk for kk, v in _rl.items() if not v or now - v[-1] > 300]:
            _rl.pop(kk, None)
    return len(q) > limit

def limit_group(request):
    """(группа, лимит в минуту): вход и перебор — строго, остальное — щедро (мини-апп грузит экраны пачками)"""
    p, m = request.path, request.method
    if p == "/api/weblogin" and m == "POST":
        return "wl_start", 6
    if p.startswith("/api/weblogin/"):
        return "wl_poll", 90
    if p == "/api/site/login" and m == "POST":
        return "sl_start", 8
    if p.startswith("/api/site/login/"):
        return "sl_poll", 120
    if p == "/api/site/recipient":
        return "rcp", 25
    if p == "/api/promo":
        return "promo", 10   # перебор промокодов
    if p == "/api/puzzle/solve":
        return "pz", 20
    if p in ("/api/catch/start", "/api/catch/finish"):
        return "catch", 30
    if p in ("/api/wordle/start", "/api/wordle/guess"):
        return "wordle", 60
    if p in ("/api/referrals/slug", "/api/referrals/withdraw"):
        return "refx", 20   # перебор занятых имен
    if p.startswith("/avatar/"):
        return "avatar", 600
    if p == "/api/v1/recipient":
        return "v1rcp", 60   # проверка получателя ходит на fragment той же сессией, что выдаёт звёзды
    if p.startswith("/api/v1/"):
        return "v1", 600
    if p in ("/api/apip/deposit", "/api/apip/keys", "/api/apip/webhook", "/api/apip/webhook/test", "/api/apip/webhook/secret"):
        return "apipw", 20
    if p.startswith("/api/"):
        return "api", 900
    return None

@web.middleware
async def headers_mw(request, handler):
    lg = limit_group(request)
    if lg and rate_limited(request, lg[0], lg[1]):
        resp = web.json_response({"error": "слишком много запросов — подождите минуту"}, status=429, headers={"Retry-After": "60"})
    else:
        try:
            resp = await handler(request)
        except web.HTTPException as e:
            resp = e
    for k, v in SEC_HEADERS.items():
        resp.headers.setdefault(k, v)
    resp.headers.pop("Server", None)
    if request.path.startswith(("/js/", "/screens/", "/style.css")):
        resp.headers["Cache-Control"] = "no-cache"
    elif request.path.startswith(("/assets/", "/vendor/")):
        resp.headers["Cache-Control"] = "public, max-age=21600, stale-while-revalidate=86400"  # картинки, шрифты, видео баннера
    elif request.path.startswith("/api/"):
        resp.headers["Cache-Control"] = "no-store"
    if isinstance(resp, web.HTTPException):
        raise resp
    return resp

def make_app() -> web.Application:
    app = web.Application(middlewares=[headers_mw], client_max_size=256 * 1024)
    r = app.router
    r.add_post("/yk-hook", yk_hook)   # уведомления юkassa (зеркало из nginx хука RICH VPN)
    r.add_get("/", index)
    for _p in ("dashboard", "payments", "orders", "plus", "partners", "clients", "marketing", "settings", "support", "competitors", "audit", "login"):   # адреса страниц десктопа (main.js DESK_PATH)
        r.add_get("/" + _p, index)
    # админка на сайте: grace.eande.dev/admin и /admin/<страница> (на сайте всё, кроме «/» и «/s/…», идет сюда)
    r.add_get("/admin", index)
    r.add_get("/admin/", index)
    for _p in ("dashboard", "payments", "orders", "plus", "partners", "clients", "marketing", "settings", "support", "competitors", "audit", "login"):
        r.add_get("/admin/" + _p, index)
    r.add_post("/api/weblogin", weblogin_start)
    r.add_get("/api/weblogin/{nonce}", weblogin_poll)
    r.add_post("/api/logout", logout)
    r.add_get("/api/site/shop", site_shop)
    r.add_get("/api/site/price", site_price)
    r.add_get("/api/site/recipient", site_recipient)
    r.add_post("/api/site/login", site_login_start)
    r.add_get("/api/site/login/{nonce}", site_login_poll)
    r.add_post("/api/site/logout", site_logout)
    U, A = need_user, need_admin
    r.add_get("/api/me", U(me))
    r.add_get("/api/shop", U(shop))
    r.add_get("/api/price", U(custom_price))
    r.add_post("/api/checkout", U(checkout))
    r.add_post("/api/pay", U(pay))
    r.add_get("/api/order/{ref}", U(order_status))
    r.add_get("/avatar/{uid}", avatar_handler)
    r.add_get("/api/review/offer", U(review_offer_api))
    r.add_post("/api/achievements/claim", U(achievement_claim))
    r.add_post("/api/review", U(review_rate_api))
    r.add_post("/api/review/text", U(review_text_api))
    r.add_post("/api/order/{ref}/check", U(order_check))
    r.add_post("/api/promo", U(promo_apply))
    r.add_get("/api/puzzle", U(puzzle_get))
    r.add_get("/api/ttt", U(ttt_get))
    r.add_post("/api/ttt/join", U(ttt_join))
    r.add_post("/api/ttt/leave", U(ttt_leave))
    r.add_post("/api/ttt/move", U(ttt_move))
    r.add_post("/api/puzzle/solve", U(puzzle_solve))
    r.add_post("/api/puzzle/hint", U(puzzle_hint))
    r.add_post("/api/site/order/{ref}/tg", U(site_order_tg))
    r.add_get("/api/profile", U(profile))
    r.add_post("/api/profile/fast_buy", U(profile_fast_buy))
    r.add_post("/api/profile/alert", U(profile_alert))
    r.add_post("/api/price_back", U(price_back))
    r.add_post("/api/topup", U(topup))
    r.add_get("/api/plus", U(plus_get))
    r.add_post("/api/plus/theme", U(plus_theme))
    r.add_post("/api/plus/subscribe", U(plus_subscribe))
    r.add_post("/api/plus/auto", U(plus_auto))
    r.add_get("/api/referrals", U(referrals))
    r.add_get("/api/catch", U(catch_get))
    r.add_post("/api/catch/start", U(catch_start))
    r.add_post("/api/catch/finish", U(catch_finish))
    r.add_get("/api/wordle", U(wordle_get))
    r.add_post("/api/wordle/start", U(wordle_start))
    r.add_post("/api/wordle/guess", U(wordle_guess))
    r.add_post("/tg/{bid}/{secret}", partner_webhook)
    r.add_post("/api/referrals/slug", U(referrals_slug))
    r.add_post("/api/referrals/withdraw", U(referrals_withdraw))
    r.add_get("/api/support", U(support_get))
    r.add_post("/api/support/message", U(support_send))
    r.add_get("/api/roulette", U(roulette))
    r.add_post("/api/roulette/spin", U(roulette_spin))
    r.add_get("/api/admin/summary", A(admin_summary, "stats"))
    r.add_get("/api/admin/margin", A(admin_margin, "stats"))
    r.add_get("/api/admin/events_plan", A(admin_events_plan, "marketing"))
    r.add_post("/api/admin/events_plan", A(admin_events_action, "marketing", "календарь событий"))
    r.add_get("/api/admin/plus", A(admin_plus, "stats", "просмотр grace plus"))
    r.add_get("/api/admin/partners", A(admin_partners, "stats", "просмотр партнёров"))
    r.add_post("/api/admin/partners/payout", A(admin_partner_payout, "danger", "выплата партнёру"))
    r.add_get("/api/admin/funnel", A(admin_funnel, "stats"))
    r.add_get("/api/admin/heatmap", A(admin_heatmap, "stats"))
    r.add_get("/api/admin/hours_suggest", A(admin_hours_suggest, "settings"))
    r.add_get("/api/admin/health", A(admin_health, "stats"))
    r.add_get("/api/admin/competitors", A(admin_competitors, "stats"))
    r.add_get("/api/admin/tickets", A(admin_tickets, "support"))
    r.add_get("/api/admin/tickets/state", A(admin_tickets_state, "support"))
    r.add_get("/api/admin/tickets/{tid:\\d+}", A(admin_ticket, "support"))
    r.add_post("/api/admin/tickets/{tid:\\d+}/close", A(admin_ticket_close, "support", lambda r, d: f"закрыто обращение #{r.match_info['tid']}"))
    r.add_post("/api/admin/tickets/{tid:\\d+}/reply", A(admin_ticket_reply, "support", lambda r, d: f"ответ клиенту в обращении #{r.match_info['tid']}"))
    r.add_post("/api/admin/funnel/nudges", A(admin_funnel_toggle, "marketing", "переключение авто-напоминаний"))
    r.add_get("/api/admin/delivery", A(admin_delivery, "stats"))
    r.add_get("/api/admin/orders", A(admin_orders, "orders_view"))
    r.add_get("/api/admin/order/{oid:[TP]?\\d+}", A(admin_order, "orders_view"))
    r.add_post("/api/admin/order/{oid:\\d+}/{action}", A(admin_order_action, "orders_manage", lambda r, d: f"заказ #{r.match_info['oid']}: " + {'redeliver': 'повторная выдача', 'refund': 'возврат на баланс', 'resolve': 'засчитан выполненным'}.get(r.match_info['action'], r.match_info['action'])))
    r.add_get("/api/admin/clients", A(admin_clients, "clients_view"))
    r.add_get("/api/admin/user/{uid:\\d+}", A(admin_user, "clients_view"))
    r.add_get("/api/admin/user/{uid:\\d+}/refs", A(admin_user_refs, "clients_view"))
    r.add_get("/api/admin/user/{uid:\\d+}/orders", A(admin_user_orders, "clients_view"))
    r.add_post("/api/admin/user/{uid:\\d+}/{action}", A(admin_user_action, None, lambda r, d: f"клиент {r.match_info['uid']}: " + USER_ACTION_LABELS.get(r.match_info['action'], r.match_info['action'])))
    r.add_get("/api/admin/marketing", A(admin_marketing, "marketing"))
    r.add_post("/api/admin/promo", A(admin_promo_create, "marketing", "создан промокод"))
    r.add_get("/api/admin/promo/{code}", A(admin_promo_info, "marketing"))
    r.add_post("/api/admin/promo/{code}/active", A(admin_promo_active, "marketing", lambda r, d: f"изменён статус промокода {r.match_info['code']}"))
    r.add_post("/api/admin/promo/{code}/delete", A(admin_promo_delete, "marketing", lambda r, d: f"удалён промокод {r.match_info['code']}"))
    r.add_post("/api/admin/flash", A(admin_flash_create, "marketing", "создана акция"))
    r.add_post("/api/admin/flash/{sid:\\d+}/stop", A(admin_flash_stop, "marketing", lambda r, d: f"завершена акция #{r.match_info['sid']}"))
    r.add_post("/api/admin/broadcast", A(admin_broadcast, "marketing", "запущена рассылка"))
    r.add_post("/api/admin/odds", A(admin_odds, "settings", "изменены шансы рулетки"))
    r.add_get("/api/admin/roulette/history", A(admin_roulette_history, "marketing"))
    r.add_post("/api/admin/roulette/reset", A(admin_roulette_reset, "danger", "сброс рулетки"))
    r.add_post("/api/admin/fund", A(admin_fund, "danger", "счёт на пополнение звёзд бота"))
    r.add_get("/api/admin/audit", A(admin_audit, "audit"))
    r.add_get("/api/admin/team", A(admin_team, "roles"))
    r.add_get("/api/admin/settings", A(admin_settings, "settings"))
    r.add_post("/api/admin/settings", A(admin_settings_save, "settings", "изменены настройки"))
    # API для партнёров: публичный по ключу, кабинет (сайт/мини-апп), админка, документация
    K = need_key
    r.add_get("/api/v1/me", K(v1_me))
    r.add_get("/api/v1/balance", K(v1_balance))
    r.add_get("/api/v1/price", K(v1_price))
    r.add_get("/api/v1/recipient", K(v1_recipient))
    r.add_post("/api/v1/orders", K(v1_order_create))
    r.add_get("/api/v1/orders", K(v1_orders))
    r.add_get("/api/v1/orders/{ref}", K(v1_order_get))
    r.add_post("/api/v1/deposits", K(v1_deposit))
    r.add_get("/api/v1/deposits/{did:\\d+}", K(v1_deposit_get))
    r.add_post("/api/v1/webhook/test", K(v1_webhook_test))
    r.add_get("/api/apip/dash", U(need_apip(apip_dash)))
    r.add_get("/api/apip/brief", U(need_apip(apip_brief)))
    r.add_get("/api/apip/orders", U(need_apip(apip_orders)))
    r.add_post("/api/apip/deposit", U(need_apip(apip_deposit)))
    r.add_post("/api/apip/keys", U(need_apip(apip_key_new)))
    r.add_post("/api/apip/keys/{kid:\\d+}/revoke", U(need_apip(apip_key_revoke)))
    r.add_post("/api/apip/webhook", U(need_apip(apip_webhook)))
    r.add_post("/api/apip/webhook/secret", U(need_apip(apip_secret)))
    r.add_post("/api/apip/webhook/test", U(need_apip(apip_test)))
    r.add_get("/api/admin/apip", A(admin_apip, "settings"))
    r.add_get("/api/admin/wordle", A(admin_wordle, "settings"))
    r.add_post("/api/admin/wordle", A(admin_wordle_action, "settings", lambda r, d: f"5 букв: {d.get('action')} {str(d.get('words') or '')[:60]}"))
    r.add_post("/api/admin/apip", A(admin_apip_create, "settings", lambda r, d: f"создан API-партнёр @{d.get('bot')}"))
    r.add_post("/api/admin/apip/{pid:\\d+}", A(admin_apip_update, "settings", lambda r, d: f"API-партнёр #{r.match_info['pid']}: изменён"))
    r.add_post("/api/admin/apip/{pid:\\d+}/delete", A(admin_apip_delete, "settings", lambda r, d: f"удалён API-партнёр #{r.match_info['pid']}"))
    r.add_get("/docs-api", docs_api)
    for d in ("screens", "assets", "vendor", "js"):
        r.add_static(f"/{d}/", os.path.join(WEB_DIR, d))
    r.add_get("/style.css", lambda req: web.FileResponse(os.path.join(WEB_DIR, "style.css")))
    return app

async def start(bot_module):
    global B
    B = bot_module
    init_tables()
    runner = web.AppRunner(make_app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", PORT).start()
    logging.info(f"мини-апп api: порт {PORT}")
