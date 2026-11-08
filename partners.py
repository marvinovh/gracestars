"""партнерские боты grace (24.10.2026): любой человек подключает своего бота из @BotFather и продает звезды под своим названием.

как устроено:
- токен партнерского бота хранится зашифрованным (AES-GCM, ключ PARTNER_KEY из .env) и нигде не логируется;
- партнерские боты работают через вебхуки на наш домен (/tg/<id>/<секрет>), обновления разбирает отдельный диспетчер `pdp`
  с «оболочкой»: /start с брендом, кнопки мини-аппа (?pb=<id>), панель владельца /panel. покупка, рулетка, рефералы — в мини-аппе;
- B.CUR_PB = id бота, в контексте которого идет работа: сообщения людям уходят от партнерского бота, цена — с его наценкой,
  подписка проверяется на его канал (bot.py);
- партнер сам ставит наценку сверху нашей цены (0–25%): с каждой выдачи ему начисляется эта надбавка (partner_ledger),
  вывод — заявкой от PB_MIN_PAYOUT ₽, владелец grace платит по СБП вручную и отмечает кнопкой в инфо.
"""
import asyncio
import base64
import hashlib
import hmac
import html
import json
import logging
import os
import re
import secrets
import time
from datetime import datetime

from aiogram import Bot, Dispatcher, Router, F, BaseMiddleware, types
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.filters import Command, CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError, TelegramRetryAfter
from aiogram.types import InlineKeyboardMarkup as KM, InlineKeyboardButton as KB, WebAppInfo

B = None                     # модуль бота, задается в setup()

PB_MIN_PAYOUT = 300          # минимальная сумма вывода, ₽
PB_MAX_MARKUP = 25           # наценка партнера, % сверху нашей цены
PB_DEFAULT_MARKUP = 5
PB_MAX_PER_OWNER = 3         # ботов на одного человека
PB_BCAST_GAP = 12 * 3600     # рассылка владельца партнерского бота — не чаще раза в 12 ч
TOKEN_RX = re.compile(r"^\d{6,12}:[A-Za-z0-9_-]{30,50}$")

router = Router()
pdp = Dispatcher(storage=MemoryStorage())
pdp.include_router(router)


class PbStates(StatesGroup):
    photo = State()
    team_goal = State()
    markup = State()
    channel = State()
    name = State()
    welcome = State()
    payout = State()
    bcast = State()
    pr_code = State()
    pr_value = State()
    pr_uses = State()


# ---------------------------------------------------------------- токены

def _key() -> bytes:
    k = os.getenv("PARTNER_KEY", "")
    if len(k) >= 32:
        return hashlib.sha256(k.encode()).digest()
    logging.warning("partners: PARTNER_KEY не задан — ключ шифрования токенов берется из BOT_TOKEN")
    return hashlib.sha256(("pb:" + B.BOT_TOKEN).encode()).digest()

def enc(token: str) -> str:
    from Cryptodome.Cipher import AES
    nonce = secrets.token_bytes(12)
    c = AES.new(_key(), AES.MODE_GCM, nonce=nonce)
    ct, tag = c.encrypt_and_digest(token.encode())
    return base64.b64encode(nonce + tag + ct).decode()

def dec(blob: str) -> str:
    from Cryptodome.Cipher import AES
    raw = base64.b64decode(blob)
    c = AES.new(_key(), AES.MODE_GCM, nonce=raw[:12])
    return c.decrypt_and_verify(raw[28:], raw[12:28]).decode()

def token_of(bid: int) -> str | None:
    r = B.db_query("SELECT token_enc FROM partner_bots WHERE id = ?", (bid,), fetchone=True)
    try:
        return dec(r[0]) if r and r[0] else None
    except Exception:
        logging.error(f"partners: не удалось расшифровать токен бота {bid}")
        return None


# ---------------------------------------------------------------- боты и вебхуки

def _base_url() -> str:
    return (os.getenv("WEBAPP_URL") or "https://grace.richvpn.fun").rstrip("/")

def app_url(bid: int, page: str = "") -> str:
    return f"{_base_url()}/?pb={bid}" + (f"&page={page}" if page else "")

def make_bot(token: str) -> Bot:
    return Bot(token=token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))

async def activate(bid: int) -> str | None:
    """запустить бота: экземпляр в памяти, вебхук, кнопка меню, команды. None — ок, иначе ошибка"""
    row = B.db_query("SELECT secret FROM partner_bots WHERE id = ?", (bid,), fetchone=True)
    tok = token_of(bid)
    if not row or not tok:
        return "бот не найден"
    pbot = B._pb_bots.get(bid) or make_bot(tok)
    B.ensure_pb_tables(bid)   # свои таблицы людей у этого бота
    try:
        await pbot.set_webhook(f"{_base_url()}/tg/{bid}/{row[0]}", secret_token=row[0], allowed_updates=["message", "callback_query"], drop_pending_updates=False)
        await pbot.set_chat_menu_button(menu_button=types.MenuButtonWebApp(text="купить", web_app=WebAppInfo(url=app_url(bid))))
        await pbot.set_my_commands([types.BotCommand(command="start", description="меню")])   # всё остальное — кнопками (владелец)
    except Exception as e:
        logging.warning(f"partners: бот {bid} не запустился: {e}")
        if "Unauthorized" in str(e) or "Not Found" in str(e):
            B.db_query("UPDATE partner_bots SET status = 'off' WHERE id = ?", (bid,), commit=True)
            B._pb_bots.pop(bid, None)
        return str(e)[:150]
    B._pb_bots[bid] = pbot
    return None

async def start_all():
    for (bid,) in B.db_query("SELECT id FROM partner_bots WHERE status = 'active'", fetchall=True) or []:
        await activate(bid)
        await asyncio.sleep(0.2)
    logging.info(f"partners: запущено ботов {len(B._pb_bots)}")
    for bc_id, bid in B.db_query("SELECT id, bot_id FROM pb_broadcasts WHERE status = 'running'", fetchall=True) or []:
        pbot = B._pb_bots.get(bid)
        if pbot:   # бот перезапускался посреди рассылки — продолжаем с места остановки
            asyncio.create_task(_run_bcast(pbot, bc_id))
        else:
            B.db_query("UPDATE pb_broadcasts SET status = 'stopped', done_at = ? WHERE id = ?", (int(time.time()), bc_id), commit=True)

async def register(owner_id: int, token: str) -> tuple[bool, str]:
    """подключить бота партнера по токену из @BotFather"""
    token = (token or "").strip()
    if not TOKEN_RX.match(token):
        return False, "это не похоже на токен. скопируйте его из @BotFather целиком: 123456789:AAE…"
    try:
        tmp = make_bot(token)
        me = await tmp.get_me()
        await tmp.session.close()
    except Exception:
        return False, "telegram не принял токен — проверьте, что скопировали его полностью и не отозвали"
    if me.id == B._main_bot.id:
        return False, "это токен самого grace"
    row = B.db_query("SELECT owner_id, status FROM partner_bots WHERE id = ?", (me.id,), fetchone=True)
    if row and row[0] != owner_id:
        return False, "этот бот уже подключен другим человеком"
    if row and row[1] == "blocked":
        return False, "этот бот заблокирован администрацией grace"
    if row and row[1] == "deleted":
        return False, "этот бот удалён администрацией grace — подключить его снова нельзя"
    if not row:
        n = B.db_query("SELECT COUNT(*) FROM partner_bots WHERE owner_id = ? AND status = 'active'", (owner_id,), fetchone=True)[0]
        if n >= PB_MAX_PER_OWNER:
            return False, f"у вас уже {n} бота — больше подключить нельзя"
        B.db_query("INSERT INTO partner_bots (id, owner_id, username, name, token_enc, secret, markup, status, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, 'active', ?)",
                   (me.id, owner_id, me.username, me.first_name[:32], enc(token), secrets.token_hex(16), PB_DEFAULT_MARKUP, int(time.time())), commit=True)
    else:   # тот же владелец прислал новый токен (перевыпустил в @BotFather)
        B.db_query("UPDATE partner_bots SET token_enc = ?, username = ? , status = 'active' WHERE id = ?", (enc(token), me.username, me.id), commit=True)
        old = B._pb_bots.pop(me.id, None)
        if old:
            try: await old.session.close()
            except Exception: pass
    e = await activate(me.id)
    if e:
        return False, f"бот подключен, но не запустился: {html.escape(e)}"
    await B.log_to_group(f"🤝 новый партнерский бот @{me.username} ({html.escape(me.first_name)}) — владелец {owner_id}, наценка {PB_DEFAULT_MARKUP}%", B.TOPIC_MAIN)
    return True, me.username

async def handle_update(bid: int, path_secret: str, hdr_secret: str, data: dict) -> bool:
    """вебхук: проверка секрета и передача обновления в диспетчер партнерских ботов"""
    row = B.db_query("SELECT secret, status FROM partner_bots WHERE id = ?", (bid,), fetchone=True)
    if not row or row[1] != "active" or not hmac.compare_digest(row[0], path_secret) or not hmac.compare_digest(row[0], hdr_secret or ""):
        return False
    pbot = B._pb_bots.get(bid)
    if pbot is None:
        return False
    upd = types.Update.model_validate(data, context={"bot": pbot})
    asyncio.create_task(_feed(pbot, upd))
    return True

async def _feed(pbot, upd):
    try:
        await pdp.feed_update(pbot, upd)
    except Exception:
        logging.exception("partners: ошибка обработки обновления")


# ---------------------------------------------------------------- деньги

def balance(bid: int) -> dict:
    earn = B.db_query("SELECT COALESCE(SUM(amount), 0) FROM partner_ledger WHERE bot_id = ? AND kind = 'earn'", (bid,), fetchone=True)[0] or 0
    paid = B.db_query("SELECT COALESCE(SUM(amount), 0) FROM partner_payouts WHERE bot_id = ? AND status = 'paid'", (bid,), fetchone=True)[0] or 0
    pend = B.db_query("SELECT COALESCE(SUM(amount), 0) FROM partner_payouts WHERE bot_id = ? AND status = 'pending'", (bid,), fetchone=True)[0] or 0
    promo = -(B.db_query("SELECT COALESCE(SUM(amount), 0) FROM partner_ledger WHERE bot_id = ? AND kind = 'promo'", (bid,), fetchone=True)[0] or 0)   # «+₽ на баланс» по его кодам
    ref = -(B.db_query("SELECT COALESCE(SUM(amount), 0) FROM partner_ledger WHERE bot_id = ? AND kind = 'ref'", (bid,), fetchone=True)[0] or 0)   # его половина рефбонусов (B.pb_ref_split)
    return {"earn": round(earn, 2), "promo": round(promo, 2), "ref": round(ref, 2), "net": round(earn - promo - ref, 2), "paid": round(paid, 2), "pending": round(pend, 2),
            "avail": round(max(0.0, earn - promo - ref - paid - pend), 2)}

def credit(bid: int, uid: int, amount: float, ref: str, meta: str = ""):
    """начисление партнеру его наценки с выданного заказа (один раз на ref)"""
    if not bid or amount <= 0:
        return
    B.db_query("INSERT OR IGNORE INTO partner_ledger (bot_id, kind, amount, ref, user_id, ts, meta) VALUES (?, 'earn', ?, ?, ?, ?, ?)",
               (bid, round(amount, 2), ref, uid, int(time.time()), meta), commit=True)

def cut_of(price: float, bid: int | None = None, promo_pct: float = 0) -> float:
    """доля партнера в цене (цена уже с его наценкой).
    promo_pct — скидка по коду самого партнера: ее оплачивает он, наша часть цены остается без скидки (доля = цена − наша цена без скидки)"""
    m = B.pb_mult(bid)
    if m <= 1:
        return 0.0
    k = 1 - max(0.0, float(promo_pct or 0)) / 100.0
    return round(max(0.0, price - price / (m * k)), 2) if k > 0 else 0.0

def reconcile():
    """выданные заказы из партнерских ботов → начисления партнерам (оплата картой/СБП; с баланса начисляет сам мини-апп)"""
    for oid, bid, uid, cut in B.db_query("SELECT id, pb_id, user_id, COALESCE(pb_cut, 0) FROM orders WHERE pb_id IS NOT NULL AND COALESCE(pb_credited, 0) = 0 "
                                         "AND status = 'paid' AND delivery_status = 'ok'", fetchall=True) or []:
        credit(bid, uid, cut, f"o{oid}", f"заказ #{oid}")
        B.db_query("UPDATE orders SET pb_credited = 1 WHERE id = ?", (oid,), commit=True)

async def scheduler():
    while True:
        await asyncio.sleep(30)
        try:
            reconcile()
        except Exception as e:
            logging.error(f"partners scheduler: {e}")

def touch_user(uid: int, bid: int):
    now = int(time.time())
    B.db_query("INSERT INTO user_bots (user_id, bot_id, first_at, last_at) VALUES (?, ?, ?, ?) ON CONFLICT(user_id, bot_id) DO UPDATE SET last_at = excluded.last_at",
               (uid, bid, now, now), commit=True)

def stats(bid: int) -> dict:
    users = B.db_query("SELECT COUNT(*) FROM user_bots WHERE bot_id = ?", (bid,), fetchone=True)[0]
    o = B.db_query("SELECT COUNT(*), COALESCE(SUM(amount_rub + COALESCE(balance_part, 0)), 0) FROM orders WHERE pb_id = ? AND status = 'paid' AND delivery_status = 'ok'", (bid,), fetchone=True)
    j = B.db_query("SELECT COUNT(*) FROM partner_ledger WHERE bot_id = ? AND kind = 'earn' AND ref LIKE 'j%'", (bid,), fetchone=True)[0]
    t = B.db_query("SELECT COUNT(DISTINCT user_id), COALESCE(SUM(stars), 0), COUNT(*), COALESCE(SUM(amount_rub), 0), COALESCE(SUM(CASE WHEN COALESCE(premium_months, 0) > 0 THEN 1 ELSE 0 END), 0) "
                   "FROM transactions WHERE pb_id = ?", (bid,), fetchone=True)
    d30 = int(time.time()) - 30 * 86400
    t30 = B.db_query("SELECT COUNT(*), COALESCE(SUM(stars), 0), COALESCE(SUM(amount_rub), 0) FROM transactions WHERE pb_id = ? AND created_at >= ?", (bid, d30), fetchone=True)
    return {"users": users, "orders": (o[0] or 0) + j, "turnover": round(o[1] or 0, 2),
            "buyers": t[0] or 0, "stars": int(t[1] or 0), "premium": int(t[4] or 0), "sales": t[2] or 0, "sales_rub": round(t[3] or 0, 2),
            "orders30": t30[0] or 0, "stars30": int(t30[1] or 0), "turnover30": round(t30[2] or 0, 2)}


def admin_info(owner_id: int) -> list:
    """для карточки клиента в админке grace: его партнерские боты, оборот, заработок партнера и наш доход с них"""
    out = []
    for bid, un, name, markup, status, created, theme, rl, tm, ch in B.db_query(
            "SELECT id, username, name, markup, status, created_at, COALESCE(theme, 'classic'), COALESCE(roulette_on, 1), COALESCE(team_on, 0), channel "
            "FROM partner_bots WHERE owner_id = ? AND status != 'deleted' ORDER BY created_at", (owner_id,), fetchall=True) or []:
        txs = B.db_query("SELECT amount_rub, stars, COALESCE(premium_months, 0), COALESCE(bonus_stars, 0), created_at FROM transactions WHERE pb_id = ?", (bid,), fetchall=True) or []
        turnover = sum(t[0] or 0 for t in txs)
        cost = sum((B.tx_real_cost(t[1], t[2], t[3], t[4]) or 0) for t in txs)
        b = balance(bid)
        users = B.db_query("SELECT COUNT(*) FROM user_bots WHERE bot_id = ?", (bid,), fetchone=True)[0]
        B.ensure_pb_tables(bid)
        tok = B.CUR_PB.set(bid)   # люди этого бота — в его таблице
        try:
            regs = B.db_query("SELECT COUNT(*) FROM users", fetchone=True)[0]
        finally:
            B.CUR_PB.reset(tok)
        buyers = B.db_query("SELECT COUNT(DISTINCT user_id) FROM transactions WHERE pb_id = ?", (bid,), fetchone=True)[0]
        d30 = int(time.time()) - 30 * 86400
        t30 = B.db_query("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM transactions WHERE pb_id = ? AND created_at >= ?", (bid, d30), fetchone=True)
        out.append({"id": bid, "username": un, "name": name, "markup": markup, "status": status, "created": created, "theme": theme,
                    "block_reason": (B.db_query("SELECT block_reason FROM partner_bots WHERE id = ?", (bid,), fetchone=True) or [None])[0] if status == "blocked" else None,
                    "roulette": bool(rl), "team": bool(tm), "channel": ch, "users": users, "regs": regs, "buyers": buyers,
                    "orders": len(txs), "turnover": round(turnover, 2), "orders30": t30[0], "turnover30": round(t30[1] or 0, 2),
                    "partner_earn": b["earn"], "paid": b["paid"], "pending": b["pending"], "avail": b["avail"],
                    "promo_spent": b["promo"], "ref_spent": b["ref"],
                    # без комиссии платежки; рефбонусы за покупки в боте делим пополам — наша половина равна его половине (b["ref"])
                    "our_profit": round(turnover - cost - b["net"] - b["ref"], 2)})
    return out

async def _owner_note(bid: int, owner_id: int, text: str, pbot=None):
    """сообщение владельцу от его бота (если бот выгружен — поднимаем его ненадолго по токену)"""
    tmp = None
    if pbot is None:
        tok = token_of(bid)
        if not tok:
            return
        pbot = tmp = make_bot(tok)
    try:
        await pbot.send_message(owner_id, text)
    except Exception:
        pass
    finally:
        if tmp:
            try: await tmp.session.close()
            except Exception: pass

async def _unload(bid: int):
    """остановить бота: снять вебхук и выгрузить из памяти. возвращает выгруженный экземпляр (сессия уже закрыта)"""
    pbot = B._pb_bots.pop(bid, None)
    if pbot:
        try:
            await pbot.delete_webhook()
        except Exception:
            pass
    return pbot

async def set_blocked(bid: int, owner_id: int, on: bool, admin: int, reason: str = "") -> str | None:
    """блокировка партнерского бота владельцем grace (с причиной): вебхук снимается, бот не отвечает, мини-апп с его меткой не пускает.
    уже оплаченные заказы выдаются как обычно (сообщения о них — от grace). разблокировка — бот снова работает"""
    r = B.db_query("SELECT owner_id, username, status FROM partner_bots WHERE id = ?", (bid,), fetchone=True)
    if not r or r[0] != owner_id or r[2] == "deleted":
        return "бот не найден"
    reason = (reason or "").strip()[:300]
    if on:
        if not reason:
            return "укажите причину блокировки"
        B.db_query("UPDATE partner_bots SET status = 'blocked', block_reason = ? WHERE id = ?", (reason, bid), commit=True)
        pbot = await _unload(bid)
        await _owner_note(bid, owner_id, f"⛔ ваш бот заблокирован администрацией grace — продажи в нём остановлены.\n\nпричина: {html.escape(reason)}\n\nвопросы — в поддержку grace.", pbot)
        if pbot:
            try: await pbot.session.close()
            except Exception: pass
        await B.log_to_group(f"⛔ партнерский бот @{r[1]} заблокирован (админ {admin}, владелец {owner_id})\nпричина: {html.escape(reason)}", B.TOPIC_MAIN)
        return None
    B.db_query("UPDATE partner_bots SET status = 'active', block_reason = NULL WHERE id = ?", (bid,), commit=True)
    e = await activate(bid)
    if e:
        return f"разблокирован, но не запустился: {e}"
    await _owner_note(bid, owner_id, "✅ ваш бот снова работает — блокировка снята администрацией grace.", B._pb_bots.get(bid))
    await B.log_to_group(f"✅ партнерский бот @{r[1]} разблокирован (админ {admin})", B.TOPIC_MAIN)
    return None

async def delete_bot(bid: int, owner_id: int, admin: int, reason: str = "") -> str | None:
    """удалить партнерского бота: останавливается, токен стирается, из списков пропадает, снова подключить его нельзя.
    история (продажи, начисления, выплаты, люди бота) остается в базе — прибыль grace не меняется.
    нельзя, пока есть заявка на вывод, которая ждет решения"""
    r = B.db_query("SELECT owner_id, username, status FROM partner_bots WHERE id = ?", (bid,), fetchone=True)
    if not r or r[0] != owner_id or r[2] == "deleted":
        return "бот не найден"
    reason = (reason or "").strip()[:300]
    if not reason:
        return "укажите причину удаления"
    if B.db_query("SELECT COUNT(*) FROM partner_payouts WHERE bot_id = ? AND status = 'pending'", (bid,), fetchone=True)[0]:
        return "у бота есть заявка на вывод — сначала выплатите или отклоните её"
    left = balance(bid)["avail"]
    pbot = await _unload(bid)
    await _owner_note(bid, owner_id, f"🗑 ваш бот удалён из grace администрацией — он больше не продаёт и не отвечает.\n\nпричина: {html.escape(reason)}\n\nвопросы — в поддержку grace.", pbot)
    if pbot:
        try: await pbot.session.close()
        except Exception: pass
    B.db_query("UPDATE partner_bots SET status = 'deleted', token_enc = '', secret = ?, block_reason = ?, deleted_at = ?, deleted_by = ? WHERE id = ?",
               (secrets.token_hex(16), reason, int(time.time()), admin, bid), commit=True)
    await B.log_to_group(f"🗑 партнерский бот @{r[1]} удалён (админ {admin}, владелец {owner_id})\nпричина: {html.escape(reason)}"
                         + (f"\nневыведенный заработок партнера {left:.2f} ₽ сгорел" if left > 0 else ""), B.TOPIC_MAIN)
    return None

def owners() -> set:
    return {r[0] for r in B.db_query("SELECT DISTINCT owner_id FROM partner_bots WHERE status != 'deleted'", fetchall=True) or []}


# ---------------------------------------------------------------- оболочка партнерского бота

class PbContext(BaseMiddleware):
    """все обработчики партнерского бота работают в его контексте (B.CUR_PB): цены, подписка, адресат сообщений"""
    async def __call__(self, handler, event, data):
        pbot = data["bot"]
        u = getattr(event, "from_user", None)
        if u and B.block_reason(u.id) is not None:
            return
        tok = B.CUR_PB.set(pbot.id)
        try:
            if u:
                touch_user(u.id, pbot.id)
                B.sync_username(u.id, u.username, u.first_name)
            return await handler(event, data)
        finally:
            B.CUR_PB.reset(tok)

router.message.outer_middleware(PbContext())
router.callback_query.outer_middleware(PbContext())

def _row(bot) -> dict:
    return B.pb_row(bot.id) or {}

def _home_kb(bid: int, owner: bool, channel: str | None) -> KM:
    r = B.pb_row(bid) or {}
    rows = [[KB(text="⭐ купить звёзды", web_app=WebAppInfo(url=app_url(bid)))]]
    if r.get("roulette_on", 1):
        rows.append([KB(text="🎰 рулетка", web_app=WebAppInfo(url=app_url(bid, "roulette"))), KB(text="👤 профиль", web_app=WebAppInfo(url=app_url(bid, "profile")))])
    else:
        rows.append([KB(text="👤 профиль", web_app=WebAppInfo(url=app_url(bid, "profile")))])
    rows.append([KB(text="🤝 рефералы", web_app=WebAppInfo(url=app_url(bid, "referrals")))])
    if channel:
        rows.append([KB(text="📣 наш канал", url=f"https://t.me/{channel.lstrip('@')}")])
    if owner:
        rows.append([KB(text="⚙️ панель партнера", callback_data="pb_panel")])
    return KM(inline_keyboard=rows)

async def _home_text(r: dict) -> str:
    unit = await B.pb_unit_cost_price() * B.pb_mult(r["id"])   # наша фиксированная наценка партнерских ботов + его
    welcome = html.escape(r.get("welcome") or "") or "звёзды telegram быстро и дешевле, чем в приложении. выдача за несколько секунд после оплаты."
    return (f"<b>{html.escape(r.get('name') or 'магазин звёзд')}</b>\n\n{welcome}\n\n"
            f"⭐ цена: от <b>{unit:.2f} ₽</b> за звезду · 50 ⭐ ≈ {unit * 50:.0f} ₽\n"
            f"💳 оплата по СБП и картой РФ")

def _photo(bid: int):
    r = B.db_query("SELECT photo FROM partner_bots WHERE id = ?", (bid,), fetchone=True)
    return r[0] if r and r[0] else None

async def show_home(target, bot):
    """главный экран бота партнера: его картинка (если загружена) с подписью, иначе текст"""
    r = _row(bot)
    uid = target.from_user.id
    text = await _home_text(r)
    kb = _home_kb(bot.id, uid == r.get("owner_id"), r.get("channel"))
    photo = _photo(bot.id)
    if isinstance(target, types.CallbackQuery):
        await target.answer()
        try:
            await target.message.delete()   # тип сообщения может смениться (текст ↔ картинка) — проще прислать заново
        except Exception:
            pass
    try:
        if photo:
            return await bot.send_photo(uid, photo, caption=text, reply_markup=kb)
    except Exception as e:
        logging.warning(f"partners: картинка бота {bot.id} не отправилась: {e}")
    await bot.send_message(uid, text, reply_markup=kb)

@router.message(CommandStart())
async def pb_start(message: types.Message, state: FSMContext, bot: Bot):
    await state.clear()
    r = _row(bot)
    uid = message.from_user.id
    args = (message.text or "").split()
    ref = None
    if len(args) > 1 and args[1].startswith("ref_"):
        try:
            ref = int(args[1][4:])
        except ValueError:
            ref = None
        if ref == uid:
            ref = None
    name = f"@{message.from_user.username}" if message.from_user.username else html.escape(message.from_user.first_name or "")
    is_new, ref_db = B.register_user(uid, name, ref)
    src = f"партнер @{r.get('username')}" + (" · реферал" if ref_db else "")
    B.track(uid, "start", src)
    if is_new:
        B.db_query("UPDATE users SET source = ?, reg_pb = ? WHERE user_id = ?", (src, bot.id, uid), commit=True)
        if ref_db:
            try:
                await bot.send_message(ref_db, f"🤝 по вашей ссылке пришёл новый пользователь: {html.escape(name)}")
            except Exception:
                pass
    if len(args) > 1 and args[1].startswith("promo_"):   # ссылка на промокод этого бота (или общий код grace)
        okp, txt = await B.apply_promo_code(uid, message.from_user.username, args[1][6:], is_new=is_new)
        await bot.send_message(uid, ("🎟 " if okp else "😩 ") + txt)
    await show_home(message, bot)

@router.callback_query(F.data == "pb_panel")
async def pb_panel_cb(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    await state.clear()
    await show_panel(callback, bot)

@router.message(Command("panel"))
async def pb_panel_cmd(message: types.Message, state: FSMContext, bot: Bot):
    await state.clear()
    await show_panel(message, bot)

def _n(x) -> str:
    return f"{int(x or 0):,}".replace(",", " ")

THEME_NAMES = {"classic": "оранжевая", "gold": "золото", "neon": "неон", "ice": "лёд"}

def _panel_kb(r: dict) -> KM:
    return KM(inline_keyboard=[
        [KB(text="👥 пользователи", callback_data="pb_people_u_0"), KB(text="🛒 покупатели", callback_data="pb_people_b_0")],
        [KB(text="🧾 история покупок", callback_data="pb_hist_0"), KB(text="🎟 промокоды", callback_data="pb_promos")],
        [KB(text="💸 вывести", callback_data="pb_payout"), KB(text="📢 рассылка", callback_data="pb_bcast")],
        [KB(text="📈 наценка", callback_data="pb_set_markup"), KB(text="📣 канал", callback_data="pb_set_channel")],
        [KB(text="✏️ название", callback_data="pb_set_name"), KB(text="💬 приветствие", callback_data="pb_set_welcome")],
        [KB(text=f"🎨 цвет: {THEME_NAMES.get(r.get('theme'), 'оранжевая')}", callback_data="pb_theme"), KB(text="🖼 картинка в меню", callback_data="pb_set_photo")],
        [KB(text=f"🎰 рулетка: {'вкл' if r.get('roulette_on') else 'выкл'}", callback_data="pb_toggle_roulette"),
         KB(text=f"🏆 копилка недели: {'вкл' if r.get('team_on') else 'выкл'}", callback_data="pb_toggle_team")],
        *([[KB(text=f"🎯 цель копилки: {r.get('team_goal')} ⭐", callback_data="pb_set_team_goal")]] if r.get("team_on") else []),
        [KB(text="‹ в меню", callback_data="start_menu")]])

async def show_panel(target, bot: Bot):
    r = _row(bot)
    uid = target.from_user.id
    if uid != r.get("owner_id"):
        if isinstance(target, types.CallbackQuery):
            return await target.answer("панель — только для владельца бота", show_alert=True)
        return await show_home(target, bot)
    b, st = balance(bot.id), stats(bot.id)
    text = (f"<b>панель партнера · @{html.escape(r['username'] or '')}</b>\n\n"
            f"наценка: <b>{r['markup']:g}%</b> сверху цены grace — это ваш заработок с каждой покупки\n"
            f"канал для подписки: {html.escape(r['channel']) if r['channel'] else 'не задан (подписка не нужна)'}\n"
            f"рулетка: {'включена' if r['roulette_on'] else 'выключена'} · копилка недели: {'цель ' + str(r['team_goal']) + ' ⭐' if r['team_on'] else 'выключена'}\n\n"
            f"пользователей: <b>{st['users']}</b> · покупателей: <b>{st['buyers']}</b> · покупок: <b>{st['sales']}</b> на {_rub(st['sales_rub'])}\n"
            f"куплено звёзд: <b>{_n(st['stars'])} ⭐</b>" + (f" · premium: {st['premium']}" if st["premium"] else "") + "\n"
            f"за 30 дней: {st['orders30']} покуп. · {_n(st['stars30'])} ⭐ · {_rub(st['turnover30'])}\n\n"
            f"заработано всего: <b>{b['earn']:.2f} ₽</b>\n"
            + (f"потрачено на промокоды «+₽ на баланс»: {b['promo']:.2f} ₽\n" if b["promo"] else "")
            + (f"ваша половина реферальных бонусов: {b['ref']:.2f} ₽\n" if b["ref"] else "") +
            f"выплачено: {b['paid']:.2f} ₽" + (f" · в обработке: {b['pending']:.2f} ₽" if b["pending"] else "") + "\n"
            f"доступно к выводу: <b>{b['avail']:.2f} ₽</b> (от {PB_MIN_PAYOUT} ₽, по СБП)\n\n"
            f"звёзды выдаёт grace, оплата — через нашу кассу. вы приводите людей и зарабатываете на наценке.\n"
            f"реферальные бонусы в вашем боте (15% с первой покупки друга, 5% с остальных) оплачиваем пополам: половина — из вашего заработка.")
    kb = _panel_kb(r)
    if isinstance(target, types.CallbackQuery):
        try:
            await target.message.edit_text(text, reply_markup=kb)
        except Exception:
            await bot.send_message(uid, text, reply_markup=kb)
        await target.answer()
    else:
        await target.answer(text, reply_markup=kb)

def _owner(callback_or_msg, bot) -> bool:
    return callback_or_msg.from_user.id == (_row(bot).get("owner_id"))

_PROMPTS = {
    "pb_set_markup": (PbStates.markup, f"пришлите наценку в процентах от 0 до {PB_MAX_MARKUP} (например 7). она добавляется к цене grace — это ваш заработок."),
    "pb_set_channel": (PbStates.channel, "пришлите @username вашего канала — без подписки на него рулетка и покупки будут закрыты.\n"
                                          "сначала добавьте этого бота в канал администратором. «-» — убрать проверку подписки."),
    "pb_set_name": (PbStates.name, "пришлите название магазина (2–32 символа) — его увидят в боте и мини-аппе."),
    "pb_set_welcome": (PbStates.welcome, "пришлите текст приветствия (до 500 символов). «-» — вернуть стандартный."),
    "pb_set_photo": (PbStates.photo, "пришлите картинку (как фото, не файлом) — она будет в главном меню бота над приветствием. «-» — убрать картинку."),
    "pb_set_team_goal": (PbStates.team_goal, "цель копилки недели в звёздах (сколько все покупатели вашего бота должны купить за неделю). "
                                              "набрали — всем, кто покупал на этой неделе, скидка на сутки."),
}

@router.callback_query(F.data == "pb_theme")
async def pb_theme(callback: types.CallbackQuery, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца", show_alert=True)
    rows = [[KB(text=("✓ " if _row(bot).get("theme") == k else "") + v, callback_data=f"pb_theme_{k}")] for k, v in THEME_NAMES.items()]
    rows.append([KB(text="‹ назад", callback_data="pb_panel")])
    await callback.message.edit_text("цвет мини-аппа вашего бота — кнопки, акценты и свечения:", reply_markup=KM(inline_keyboard=rows))
    await callback.answer()

@router.callback_query(F.data.startswith("pb_theme_"))
async def pb_theme_set(callback: types.CallbackQuery, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца", show_alert=True)
    t = callback.data[len("pb_theme_"):]
    if t not in THEME_NAMES:
        return await callback.answer()
    B.db_query("UPDATE partner_bots SET theme = ? WHERE id = ?", (t, bot.id), commit=True)
    await callback.answer(f"цвет: {THEME_NAMES[t]} — откройте мини-апп заново")
    await show_panel(callback, bot)

@router.callback_query(F.data.in_({"pb_toggle_roulette", "pb_toggle_team"}))
async def pb_toggle(callback: types.CallbackQuery, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца", show_alert=True)
    col = "roulette_on" if callback.data == "pb_toggle_roulette" else "team_on"
    default = 1 if col == "roulette_on" else 0
    B.db_query(f"UPDATE partner_bots SET {col} = 1 - COALESCE({col}, {default}) WHERE id = ?", (bot.id,), commit=True)
    await show_panel(callback, bot)

@router.message(PbStates.team_goal)
async def pb_team_goal(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    t = (message.text or "").replace(" ", "")
    if not t.isdigit() or not 100 <= int(t) <= 1000000:
        return await message.answer("число звёзд от 100 до 1 000 000")
    B.db_query("UPDATE partner_bots SET team_goal = ? WHERE id = ?", (int(t), bot.id), commit=True)
    await state.clear()
    await message.answer("готово")
    await show_panel(message, bot)

@router.callback_query(F.data.in_(set(_PROMPTS)))
async def pb_ask(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца", show_alert=True)
    st, text = _PROMPTS[callback.data]
    await state.set_state(st)
    await callback.message.answer(text, reply_markup=KM(inline_keyboard=[[KB(text="отмена", callback_data="pb_panel")]]))
    await callback.answer()

@router.message(PbStates.markup)
async def pb_markup(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    try:
        v = float((message.text or "").replace(",", ".").replace("%", "").strip())
    except ValueError:
        return await message.answer(f"нужно число от 0 до {PB_MAX_MARKUP}")
    if not 0 <= v <= PB_MAX_MARKUP:
        return await message.answer(f"нужно число от 0 до {PB_MAX_MARKUP}")
    B.db_query("UPDATE partner_bots SET markup = ? WHERE id = ?", (round(v, 1), bot.id), commit=True)
    await state.clear()
    await message.answer(f"готово: наценка {v:g}%")
    await show_panel(message, bot)

@router.message(PbStates.channel)
async def pb_channel(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    t = (message.text or "").strip()
    if t == "-":
        B.db_query("UPDATE partner_bots SET channel = NULL WHERE id = ?", (bot.id,), commit=True)
        await state.clear()
        await message.answer("проверка подписки выключена")
        return await show_panel(message, bot)
    m = re.match(r"^(?:https?://t\.me/|@)?([A-Za-z][A-Za-z0-9_]{4,31})$", t)
    if not m:
        return await message.answer("пришлите @username канала, например @my_channel")
    ch = "@" + m.group(1)
    try:
        me = await bot.get_chat_member(chat_id=ch, user_id=bot.id)
        if me.status not in ("administrator", "creator"):
            raise ValueError("not admin")
    except Exception:
        return await message.answer(f"бот не администратор в {html.escape(ch)} — добавьте его в канал администратором и пришлите снова")
    B.db_query("UPDATE partner_bots SET channel = ? WHERE id = ?", (ch, bot.id), commit=True)
    await state.clear()
    await message.answer(f"готово: подписка на {html.escape(ch)}")
    await show_panel(message, bot)

@router.message(PbStates.name)
async def pb_name(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    t = (message.text or "").strip()
    if not 2 <= len(t) <= 32:
        return await message.answer("от 2 до 32 символов")
    B.db_query("UPDATE partner_bots SET name = ? WHERE id = ?", (t, bot.id), commit=True)
    await state.clear()
    await message.answer("готово")
    await show_panel(message, bot)

@router.message(PbStates.photo)
async def pb_photo(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    if (message.text or "").strip() == "-":
        B.db_query("UPDATE partner_bots SET photo = NULL WHERE id = ?", (bot.id,), commit=True)
        await state.clear()
        await message.answer("картинка убрана")
        return await show_panel(message, bot)
    if not message.photo:
        return await message.answer("пришлите картинку как фото (не файлом) или «-», чтобы убрать")
    B.db_query("UPDATE partner_bots SET photo = ? WHERE id = ?", (message.photo[-1].file_id, bot.id), commit=True)   # file_id этого бота
    await state.clear()
    await message.answer("готово — так теперь выглядит меню:")
    await show_home(message, bot)

@router.message(PbStates.welcome)
async def pb_welcome(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    t = (message.text or "").strip()
    if t != "-" and not 1 <= len(t) <= 500:
        return await message.answer("до 500 символов")
    B.db_query("UPDATE partner_bots SET welcome = ? WHERE id = ?", (None if t == "-" else t, bot.id), commit=True)
    await state.clear()
    await message.answer("готово")
    await show_panel(message, bot)

@router.callback_query(F.data == "pb_payout")
async def pb_payout(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца", show_alert=True)
    b = balance(bot.id)
    if b["avail"] < PB_MIN_PAYOUT:
        return await callback.answer(f"доступно {b['avail']:.2f} ₽ — вывод от {PB_MIN_PAYOUT} ₽", show_alert=True)
    await state.set_state(PbStates.payout)
    await callback.message.answer(f"выведем <b>{b['avail']:.2f} ₽</b> по СБП.\nпришлите номер телефона и банк, например: <code>+79991234567 т-банк</code>",
                                  reply_markup=KM(inline_keyboard=[[KB(text="отмена", callback_data="pb_panel")]]))
    await callback.answer()

@router.message(PbStates.payout)
async def pb_payout_details(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    t = (message.text or "").strip()
    if not re.search(r"(\+7|8)\s*\(?\d{3}", t) or len(t) > 120:
        return await message.answer("пришлите номер телефона (+7…) и банк одной строкой")
    b = balance(bot.id)
    if b["avail"] < PB_MIN_PAYOUT:
        await state.clear()
        return await message.answer(f"доступно {b['avail']:.2f} ₽ — вывод от {PB_MIN_PAYOUT} ₽")
    r = _row(bot)
    pid = B.db_insert("INSERT INTO partner_payouts (bot_id, owner_id, amount, details, status, created_at) VALUES (?, ?, ?, ?, 'pending', ?)",
                      (bot.id, message.from_user.id, b["avail"], t, int(time.time())))
    await state.clear()
    await message.answer(f"заявка #{pid} на {b['avail']:.2f} ₽ принята — переведём в течение 1–2 дней и напишем сюда.")
    kb = KM(inline_keyboard=[[KB(text="✅ выплачено", callback_data=f"pbp_ok_{pid}"), KB(text="✖️ отклонить", callback_data=f"pbp_no_{pid}")]])
    text = B.with_usernames(f"💸 <b>заявка на вывод партнеру #{pid}</b>\n\nбот: @{html.escape(r.get('username') or '')}\nвладелец: {message.from_user.id}\n"
                            f"сумма: <b>{b['avail']:.2f} ₽</b>\nреквизиты: <code>{html.escape(t)}</code>\n\n@cakewatch переведите по СБП и нажмите «выплачено»")
    try:
        await B._main_bot.send_message(B.LOG_GROUP_ID, text, message_thread_id=B.TOPIC_MAIN, reply_markup=kb)
    except Exception as e:
        logging.error(f"partners: заявка на вывод не ушла в инфо: {e}")

# ---------------------------------------------------------------- рассылка владельца по людям своего бота

_bcast_busy: set = set()   # боты, у которых сейчас идет рассылка

class _BcastLost(Exception):
    pass

def _bcast_ids(bid: int, owner: int) -> list:
    """все, кто запускал этого бота (user_bots), кроме владельца и заблокированных в grace"""
    ids = [u for (u,) in B.db_query("SELECT user_id FROM user_bots WHERE bot_id = ? ORDER BY first_at", (bid,), fetchall=True) or []]
    return [u for u in ids if u != owner and u > 0 and B.block_reason(u) is None]

def _bcast_kb(bid: int) -> KM:
    return KM(inline_keyboard=[[KB(text="⭐ купить звёзды", web_app=WebAppInfo(url=app_url(bid)))]])

def _bcast_wait(bid: int) -> int:
    """сколько секунд до следующей разрешенной рассылки (0 — можно)"""
    last = B.db_query("SELECT MAX(created_at) FROM pb_broadcasts WHERE bot_id = ?", (bid,), fetchone=True)[0]
    return max(0, int(last + PB_BCAST_GAP - time.time())) if last else 0

def _bcast_kind(m: types.Message) -> str:
    for k in ("photo", "video", "animation", "document", "audio", "voice", "video_note", "sticker"):
        if getattr(m, k, None):
            return k
    return "text"

async def _bcast_check(callback, bot) -> int | None:
    """можно ли начать рассылку: возвращает число получателей или None (причину уже показали)"""
    if not _owner(callback, bot):
        await callback.answer("только для владельца", show_alert=True)
        return None
    if bot.id in _bcast_busy:
        await callback.answer("рассылка уже идёт — дождитесь отчёта", show_alert=True)
        return None
    w = _bcast_wait(bot.id)
    if w:
        await callback.answer(f"рассылка — не чаще раза в {PB_BCAST_GAP // 3600} ч. следующая через {B.left_text(time.time() + w)}", show_alert=True)
        return None
    n = len(_bcast_ids(bot.id, callback.from_user.id))
    if not n:
        await callback.answer("пока некому отправлять — бота ещё никто не запускал", show_alert=True)
        return None
    return n

@router.callback_query(F.data == "pb_bcast")
async def pb_bcast(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    n = await _bcast_check(callback, bot)
    if n is None:
        return
    await state.set_state(PbStates.bcast)
    await callback.message.answer(
        f"пришлите сообщение для рассылки — текст, фото, видео или файл с подписью. получат <b>{n}</b> чел. — все, кто запускал бота.\n\n"
        f"под сообщением будет кнопка «⭐ купить звёзды». сначала покажу, как оно выглядит, и спрошу подтверждение.\n"
        f"рассылка — не чаще раза в {PB_BCAST_GAP // 3600} ч. не присылайте спам и чужую рекламу — за это бота заблокируют.",
        reply_markup=KM(inline_keyboard=[[KB(text="отмена", callback_data="pb_panel")]]))
    await callback.answer()

@router.message(PbStates.bcast)
async def pb_bcast_msg(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    if (message.text or "").startswith("/"):
        await state.clear()
        return await show_home(message, bot)
    if message.poll or message.contact or message.location or message.dice:
        return await message.answer("такое не разослать — пришлите текст, фото, видео или файл")
    uid = message.from_user.id
    n = len(_bcast_ids(bot.id, uid))
    try:
        await bot.copy_message(uid, uid, message.message_id, reply_markup=_bcast_kb(bot.id))
    except Exception as e:
        return await message.answer(f"не получилось подготовить сообщение: {html.escape(str(e)[:120])}")
    await state.update_data(bc_mid=message.message_id, bc_kind=_bcast_kind(message),
                            bc_prev=(message.text or message.caption or "")[:400])
    await message.answer(f"👆 так его увидят <b>{n}</b> чел. отправляем?\nчтобы заменить — просто пришлите другое сообщение.",
                         reply_markup=KM(inline_keyboard=[[KB(text=f"✅ отправить {n} чел.", callback_data="pb_bcast_go")],
                                                          [KB(text="отмена", callback_data="pb_panel")]]))

@router.callback_query(F.data == "pb_bcast_go")
async def pb_bcast_go(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    d = await state.get_data()
    if await state.get_state() != PbStates.bcast.state or not d.get("bc_mid"):
        return await callback.answer("сообщение не найдено — начните заново из панели", show_alert=True)
    if await _bcast_check(callback, bot) is None:
        return
    await state.clear()
    uid = callback.from_user.id
    ids = _bcast_ids(bot.id, uid)
    bc_id = B.db_insert("INSERT INTO pb_broadcasts (bot_id, owner_id, msg_id, kind, preview, total, status, created_at) VALUES (?, ?, ?, ?, ?, ?, 'running', ?)",
                        (bot.id, uid, d["bc_mid"], d.get("bc_kind"), d.get("bc_prev"), len(ids), int(time.time())))
    try:
        await callback.message.edit_text(f"📢 рассылка пошла: {len(ids)} чел. пришлю отчёт, когда закончится.")
    except Exception:
        pass
    await callback.answer()
    r = _row(bot)
    kind = {"text": "текст", "photo": "фото", "video": "видео", "animation": "гиф", "document": "файл"}.get(d.get("bc_kind"), d.get("bc_kind"))
    await B.log_to_group(f"📢 <b>рассылка в партнерском боте</b> @{html.escape(r.get('username') or '')}\nвладелец: {uid}\nполучателей: {len(ids)} · {kind}\n\n"
                         f"<blockquote>{html.escape(d.get('bc_prev') or '(без текста)')}</blockquote>", B.TOPIC_MAIN)
    asyncio.create_task(_run_bcast(bot, bc_id))

async def _run_bcast(bot: Bot, bc_id: int):
    """рассылка копией сообщения владельца. кому отправлено — пишется до отправки (после рестарта не повторяем, возможен один пропуск)"""
    row = B.db_query("SELECT bot_id, owner_id, msg_id, sent, blocked, failed FROM pb_broadcasts WHERE id = ?", (bc_id,), fetchone=True)
    if not row or row[0] in _bcast_busy:
        return
    bid, owner, mid, sent, blocked, failed = row
    _bcast_busy.add(bid)
    kb = _bcast_kb(bid)
    try:
        done = {u for (u,) in B.db_query("SELECT user_id FROM pb_bcast_sent WHERE bc_id = ?", (bc_id,), fetchall=True) or []}
        todo = [u for u in _bcast_ids(bid, owner) if u not in done]
        for i, u in enumerate(todo):
            B.db_query("INSERT OR IGNORE INTO pb_bcast_sent (bc_id, user_id) VALUES (?, ?)", (bc_id, u), commit=True)
            for _ in range(3):
                try:
                    await bot.copy_message(u, owner, mid, reply_markup=kb)
                    sent += 1
                except TelegramRetryAfter as e:
                    await asyncio.sleep(e.retry_after + 1)
                    continue
                except TelegramForbiddenError:
                    blocked += 1
                except TelegramBadRequest as e:
                    if "message to copy not found" in str(e).lower():   # владелец удалил исходное сообщение — дальше смысла нет
                        failed += len(todo) - i
                        raise _BcastLost
                    if "chat not found" in str(e).lower() or "deactivated" in str(e).lower():
                        blocked += 1
                    else:
                        failed += 1
                except Exception as e:
                    failed += 1
                    logging.warning(f"partners: рассылка {bc_id} → {u}: {e}")
                break
            if i % 25 == 24:
                B.db_query("UPDATE pb_broadcasts SET sent = ?, blocked = ?, failed = ? WHERE id = ?", (sent, blocked, failed, bc_id), commit=True)
            await asyncio.sleep(0.05)   # ~20 в секунду, ниже лимита telegram
        status = "done"
    except _BcastLost:
        status = "lost"
    except Exception as e:
        logging.exception(f"partners: рассылка {bc_id} упала: {e}")
        status = "error"
    finally:
        _bcast_busy.discard(bid)
    B.db_query("UPDATE pb_broadcasts SET sent = ?, blocked = ?, failed = ?, status = ?, done_at = ? WHERE id = ?",
               (sent, blocked, failed, status, int(time.time()), bc_id), commit=True)
    note = {"lost": "\n\nисходное сообщение удалено — остальным не отправлено.", "error": "\n\nрассылка прервалась из-за ошибки."}.get(status, "")
    try:
        await bot.send_message(owner, f"📢 рассылка готова\n\nдоставлено: <b>{sent}</b>\nзаблокировали бота: {blocked}" + (f"\nошибки: {failed}" if failed else "") + note)
    except Exception:
        pass
    un = (B.pb_row(bid) or {}).get("username") or ""
    await B.log_to_group(f"📢 рассылка в @{html.escape(un)} закончилась: доставлено {sent}, заблокировали {blocked}, ошибки {failed}"
                         + (f" ({status})" if status != "done" else ""), B.TOPIC_MAIN)


# ---------------------------------------------------------------- люди и покупки (только владельцу бота)

PEOPLE_PER = 15

def _names(bid: int, ids) -> dict:
    """@ник / имя людей этого бота (из его таблицы users)"""
    ids = list(ids)
    if not ids:
        return {}
    B.ensure_pb_tables(bid)
    tok = B.CUR_PB.set(bid)
    try:
        out = {}
        for i in range(0, len(ids), 500):
            part = ids[i:i + 500]
            for uid, un in B.db_query(f"SELECT user_id, username FROM users WHERE user_id IN ({','.join('?' * len(part))})", tuple(part), fetchall=True) or []:
                out[uid] = un
        return out
    finally:
        B.CUR_PB.reset(tok)

def _who(uid: int, names: dict) -> str:
    un = (names.get(uid) or "").strip()
    if un.startswith("@"):
        return html.escape(un)
    return (html.escape(un) + " · " if un else "") + f"<code>{uid}</code>"

def _dm(ts) -> str:
    return datetime.fromtimestamp(int(ts or 0), B.MSK).strftime("%d.%m.%y") if ts else "—"

def _rub(x) -> str:
    return _n(round(x or 0)) + " ₽"

def people(bid: int, mode: str, page: int) -> tuple[str, int]:
    """mode u — все, кто запускал бота (новые сверху); b — покупатели (по сумме покупок)"""
    spent = {uid: (n, rub or 0, st or 0, pm or 0, last)
             for uid, n, rub, st, pm, last in B.db_query(
                 "SELECT user_id, COUNT(*), SUM(amount_rub), SUM(stars), SUM(CASE WHEN COALESCE(premium_months, 0) > 0 THEN 1 ELSE 0 END), MAX(created_at) "
                 "FROM transactions WHERE pb_id = ? GROUP BY user_id", (bid,), fetchall=True) or []}
    if mode == "b":
        rows = sorted(spent.items(), key=lambda kv: -kv[1][1])
        ids = [u for u, _ in rows]
        first = {}
    else:
        ub = B.db_query("SELECT user_id, first_at, last_at FROM user_bots WHERE bot_id = ? ORDER BY first_at DESC", (bid,), fetchall=True) or []
        ids = [u for u, _, _ in ub]
        first = {u: (f, l) for u, f, l in ub}
    total = len(ids)
    pages = max(1, (total + PEOPLE_PER - 1) // PEOPLE_PER)
    page = max(0, min(page, pages - 1))
    chunk = ids[page * PEOPLE_PER:(page + 1) * PEOPLE_PER]
    names = _names(bid, chunk)
    if mode == "b":
        head = f"<b>покупатели · {total}</b>\nсумма всех покупок: <b>{_rub(sum(v[1] for v in spent.values()))}</b>"
    else:
        head = f"<b>пользователи · {total}</b>\nзапускали бота, новые сверху · купили: <b>{len(spent)}</b>"
    lines = []
    for k, uid in enumerate(chunk, page * PEOPLE_PER + 1):
        s = spent.get(uid)
        what = ""
        if s:
            n, rub, st, pm, last = s
            what = f"{n} покуп. · <b>{_rub(rub)}</b>" + (f" · {_n(st)} ⭐" if st else "") + (f" · premium ×{pm}" if pm else "")
        if mode == "b":
            lines.append(f"{k}. {_who(uid, names)}\n    {what} · последняя {_dm(s[4])}")
        else:
            f, _l = first.get(uid, (None, None))
            lines.append(f"{k}. {_who(uid, names)} · с {_dm(f)}\n    " + (what or "не покупал"))
    body = "\n".join(lines) if lines else "пока никого"
    return f"{head}\n\n{body}" + (f"\n\nстраница {page + 1} из {pages}" if pages > 1 else ""), pages

def history(bid: int, page: int) -> tuple[str, int]:
    total = B.db_query("SELECT COUNT(*) FROM transactions WHERE pb_id = ?", (bid,), fetchone=True)[0] or 0
    pages = max(1, (total + PEOPLE_PER - 1) // PEOPLE_PER)
    page = max(0, min(page, pages - 1))
    rows = B.db_query("SELECT user_id, stars, COALESCE(premium_months, 0), COALESCE(bonus_stars, 0), recipient, amount_rub, created_at FROM transactions "
                      "WHERE pb_id = ? ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?", (bid, PEOPLE_PER, page * PEOPLE_PER), fetchall=True) or []
    names = _names(bid, {r[0] for r in rows})
    lines = []
    for uid, st, pm, bonus, rcp, rub, ts in rows:
        what = f"premium {pm} мес." if pm else f"{_n(st)} ⭐" + (f" (+{bonus} бонус)" if bonus else "")
        buyer = _who(uid, names)
        to = ""
        r = (rcp or "").strip()
        if r and r.lstrip("@").lower() != (names.get(uid) or "").lstrip("@").lower():
            to = f" → {html.escape(r if r.startswith('@') else '@' + r)}"
        when = datetime.fromtimestamp(int(ts or 0), B.MSK).strftime("%d.%m %H:%M")
        lines.append(f"{when} · {buyer}{to}\n    {what} · <b>{_rub(rub or 0)}</b>")
    head = f"<b>история покупок · {total}</b>\nвремя по москве, новые сверху"
    body = "\n".join(lines) if lines else "покупок пока не было"
    return f"{head}\n\n{body}" + (f"\n\nстраница {page + 1} из {pages}" if pages > 1 else ""), pages

def _pager(prefix: str, page: int, pages: int) -> KM:
    nav = []
    if page > 0:
        nav.append(KB(text="‹", callback_data=f"{prefix}{page - 1}"))
    if pages > 1:
        nav.append(KB(text=f"{page + 1}/{pages}", callback_data=f"{prefix}{page}"))
    if page < pages - 1:
        nav.append(KB(text="›", callback_data=f"{prefix}{page + 1}"))
    return KM(inline_keyboard=([nav] if nav else []) + [[KB(text="‹ в панель", callback_data="pb_panel")]])

async def _show_list(callback: types.CallbackQuery, bot: Bot, text: str, kb: KM):
    try:
        await callback.message.edit_text(text, reply_markup=kb)
    except TelegramBadRequest as e:
        if "not modified" not in str(e):
            await bot.send_message(callback.from_user.id, text, reply_markup=kb)
    except Exception:
        await bot.send_message(callback.from_user.id, text, reply_markup=kb)
    try:
        await callback.answer()
    except Exception:
        pass   # уже ответили (например, «промокод создан»)

@router.callback_query(F.data.regexp(r"^pb_people_[ub]_\d{1,5}$"))
async def pb_people(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    await state.clear()
    _, _, mode, page = callback.data.split("_")
    text, pages = people(bot.id, mode, int(page))
    await _show_list(callback, bot, text, _pager(f"pb_people_{mode}_", min(int(page), pages - 1), pages))

@router.callback_query(F.data.regexp(r"^pb_hist_\d{1,5}$"))
async def pb_hist(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    await state.clear()
    page = int(callback.data.rsplit("_", 1)[1])
    text, pages = history(bot.id, page)
    await _show_list(callback, bot, text, _pager("pb_hist_", min(page, pages - 1), pages))


# ---------------------------------------------------------------- промокоды бота (только владельцу; действуют только в этом боте)

PB_PROMO_MAX = 30            # действующих кодов на бота
PB_PROMO_BAL_MAX = 1000      # «+₽ на баланс» за одну активацию
PR_EXP = (0, 1, 3, 7, 30)    # срок кода, дни (0 — бессрочно)
PR_HRS = (0, 24, 72, 168)    # сколько живёт скидка после активации, часы (0 — до покупки)

def _pr_rows(bid: int):
    return B.db_query("SELECT rowid, code, type, value, uses_left, used_count, COALESCE(new_only, 0), expires_at, disc_hours, deleted_at FROM promocodes "
                      "WHERE pb_id = ? AND deleted_at IS NULL ORDER BY rowid DESC", (bid,), fetchall=True) or []

def _pr_shown(bid: int, key: str) -> str:
    pre = f"pb{int(bid)}_"
    return key[len(pre):] if key.startswith(pre) else key

def _pr_what(t, v) -> str:
    return f"скидка {v:g}%" if t == "discount" else f"+{v:g} ₽ на баланс"

def _pr_state(r) -> str:
    if r[7] and r[7] < time.time():
        return "истёк"
    if (r[4] or 0) <= 0:
        return "закончились активации"
    return "работает"

def _pr_link(bot, code: str) -> str:
    un = (_row(bot).get("username") or "")
    return f"https://t.me/{un}?start=promo_{code}"

@router.callback_query(F.data == "pb_promos")
async def pb_promos(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    await state.clear()
    rows = _pr_rows(bot.id)
    cap = B.pb_promo_cap(bot.id)
    lines = []
    for r in rows:
        code = _pr_shown(bot.id, r[1])
        lines.append(f"<code>{html.escape(code)}</code> · {_pr_what(r[2], r[3])} · активаций {r[5] or 0}" + (f" из {(r[4] or 0) + (r[5] or 0)}" if r[4] is not None else "")
                     + (" · первая покупка" if r[6] else "") + f" · {_pr_state(r)}")
    text = ("<b>промокоды вашего бота</b>\n\n"
            "работают только в этом боте. скидку и «+₽ на баланс» оплачиваете вы — из вашей наценки и заработка, цена grace не уменьшается.\n"
            f"самая большая скидка сейчас — <b>{cap:g}%</b> (вся ваша наценка {(_row(bot).get('markup') or 0):g}%).\n\n"
            + ("\n".join(lines) if lines else "кодов пока нет"))
    kb = [[KB(text="➕ создать промокод", callback_data="pbpr_new")]]
    kb += [[KB(text=f"🎟 {_pr_shown(bot.id, r[1])} · {_pr_what(r[2], r[3])}", callback_data=f"pbpr_v_{r[0]}")] for r in rows[:20]]
    kb.append([KB(text="‹ в панель", callback_data="pb_panel")])
    await _show_list(callback, bot, text, KM(inline_keyboard=kb))

@router.callback_query(F.data == "pbpr_new")
async def pbpr_new(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    if len(_pr_rows(bot.id)) >= PB_PROMO_MAX:
        return await callback.answer(f"не больше {PB_PROMO_MAX} действующих кодов — удалите ненужные", show_alert=True)
    await state.set_state(PbStates.pr_code)
    await state.update_data(pr={})
    await _show_list(callback, bot, "пришлите сам промокод: 3–20 символов, латиница, цифры, «_» или «-» (например <code>sale10</code>).\n"
                     "«-» — придумать случайный.", KM(inline_keyboard=[[KB(text="‹ отмена", callback_data="pb_promos")]]))

@router.message(PbStates.pr_code)
async def pbpr_code(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    t = (message.text or "").strip().lower()
    if t == "-":
        t = "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(7))
    if not re.fullmatch(r"[a-z0-9_\-]{3,20}", t):
        return await message.answer("код — 3–20 символов: латиница, цифры, «_» или «-». пришлите ещё раз или «-».")
    if B.db_query("SELECT 1 FROM promocodes WHERE code = ?", (B.pb_promo_key(bot.id, t),), fetchone=True):
        return await message.answer("такой код у вас уже был — придумайте другой.")
    await state.update_data(pr={"code": t})
    await state.set_state(None)
    await message.answer(f"код <code>{html.escape(t)}</code>. что он даёт?", reply_markup=KM(inline_keyboard=[
        [KB(text="💸 скидку в %", callback_data="pbpr_t_discount")],
        [KB(text="💰 рубли на баланс в вашем боте", callback_data="pbpr_t_balance")],
        [KB(text="‹ отмена", callback_data="pb_promos")]]))

@router.callback_query(F.data.in_({"pbpr_t_discount", "pbpr_t_balance"}))
async def pbpr_type(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    pr = (await state.get_data()).get("pr") or {}
    if not pr.get("code"):
        return await pb_promos(callback, state, bot)
    t = callback.data[7:]
    cap = B.pb_promo_cap(bot.id)
    if t == "discount" and cap <= 0:
        return await callback.answer("у бота наценка 0% — скидку давать не из чего. сначала поставьте наценку.", show_alert=True)
    pr["type"] = t
    await state.update_data(pr=pr)
    await state.set_state(PbStates.pr_value)
    if t == "discount":
        txt = (f"сколько процентов скидки? от 1 до <b>{cap:g}</b>.\n"
               f"скидка идёт из вашей наценки: при {cap:g}% вы с такой покупки ничего не заработаете.")
    else:
        txt = (f"сколько рублей зачислить на баланс в вашем боте? от 10 до {PB_PROMO_BAL_MAX}.\n"
               f"деньги списываются из вашего заработка в момент активации (сейчас доступно {balance(bot.id)['avail']:.2f} ₽). "
               f"когда заработок кончится, код перестанет срабатывать до новых продаж.")
    await _show_list(callback, bot, txt, KM(inline_keyboard=[[KB(text="‹ отмена", callback_data="pb_promos")]]))

@router.message(PbStates.pr_value)
async def pbpr_value(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    pr = (await state.get_data()).get("pr") or {}
    try:
        v = round(float((message.text or "").replace(",", ".").replace("%", "").replace("₽", "").strip()), 1)
    except ValueError:
        v = None
    if pr.get("type") == "discount":
        cap = B.pb_promo_cap(bot.id)
        if v is None or not (1 <= v <= cap):
            return await message.answer(f"нужно число от 1 до {cap:g}.")
    else:
        if v is None or not (10 <= v <= PB_PROMO_BAL_MAX):
            return await message.answer(f"нужно число от 10 до {PB_PROMO_BAL_MAX}.")
        v = float(int(v))
    pr["value"] = v
    await state.update_data(pr=pr)
    await state.set_state(PbStates.pr_uses)
    await message.answer("сколько всего активаций? (1–10000; один человек — один раз)",
                         reply_markup=KM(inline_keyboard=[[KB(text="‹ отмена", callback_data="pb_promos")]]))

def _pr_draft(pr: dict, bot) -> tuple[str, KM]:
    disc = pr["type"] == "discount"
    exp, hrs = int(pr.get("exp", 0)), int(pr.get("hrs", 0))
    text = (f"<b>новый промокод <code>{html.escape(pr['code'])}</code></b>\n\n"
            f"даёт: {_pr_what(pr['type'], pr['value'])}\n"
            f"активаций: {pr['uses']}\n"
            f"{'только на первую покупку — для тех, кто ещё не покупал в вашем боте' if pr.get('new') else 'на любую покупку — для всех'}\n"
            f"код действует: {'бессрочно' if not exp else str(exp) + ' дн.'}\n"
            + (f"скидка после активации: {'до первой покупки' if not hrs else str(hrs) + ' ч'}\n" if disc else "")
            + ("\nскидка — из вашей наценки, на нашу цену не влияет." if disc else "\nрубли — из вашего заработка в момент активации."))
    kb = [[KB(text=f"{'✅' if pr.get('new') else '❌'} только первая покупка", callback_data="pbpr_o_new"),
           KB(text=f"срок: {'∞' if not exp else str(exp) + ' дн.'}", callback_data="pbpr_o_exp")]]
    if disc:
        kb.append([KB(text=f"скидка живёт: {'до покупки' if not hrs else str(hrs) + ' ч'}", callback_data="pbpr_o_hrs")])
    kb.append([KB(text="✅ создать", callback_data="pbpr_go")])
    kb.append([KB(text="‹ отмена", callback_data="pb_promos")])
    return text, KM(inline_keyboard=kb)

@router.message(PbStates.pr_uses)
async def pbpr_uses(message: types.Message, state: FSMContext, bot: Bot):
    if not _owner(message, bot):
        return
    n = B.parse_int((message.text or "").strip(), 1, 10000)
    if n is None:
        return await message.answer("нужно целое число от 1 до 10000.")
    pr = (await state.get_data()).get("pr") or {}
    if not pr.get("type"):
        await state.clear()
        return await show_panel(message, bot)
    pr["uses"] = n
    await state.update_data(pr=pr)
    await state.set_state(None)
    text, kb = _pr_draft(pr, bot)
    await message.answer(text, reply_markup=kb)

@router.callback_query(F.data.in_({"pbpr_o_new", "pbpr_o_exp", "pbpr_o_hrs"}))
async def pbpr_opt(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    pr = (await state.get_data()).get("pr") or {}
    if not pr.get("uses"):
        return await pb_promos(callback, state, bot)
    k = callback.data[7:]
    if k == "new":
        pr["new"] = not pr.get("new")
    else:
        seq = PR_EXP if k == "exp" else PR_HRS
        cur = int(pr.get(k, 0))
        pr[k] = seq[(seq.index(cur) + 1) % len(seq)] if cur in seq else seq[0]
    await state.update_data(pr=pr)
    text, kb = _pr_draft(pr, bot)
    await _show_list(callback, bot, text, kb)

@router.callback_query(F.data == "pbpr_go")
async def pbpr_go(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    pr = (await state.get_data()).get("pr") or {}
    if not pr.get("uses"):
        return await pb_promos(callback, state, bot)
    if len(_pr_rows(bot.id)) >= PB_PROMO_MAX:
        return await callback.answer(f"не больше {PB_PROMO_MAX} действующих кодов", show_alert=True)
    if pr["type"] == "discount" and pr["value"] > B.pb_promo_cap(bot.id):
        return await callback.answer("скидка больше вашей наценки — создайте код заново", show_alert=True)
    key = B.pb_promo_key(bot.id, pr["code"])
    if B.db_query("SELECT 1 FROM promocodes WHERE code = ?", (key,), fetchone=True):
        return await callback.answer("такой код уже есть", show_alert=True)
    now = int(time.time())
    exp = now + int(pr.get("exp", 0)) * 86400 if pr.get("exp") else None
    B.db_query("INSERT INTO promocodes (code, type, value, uses_left, used_count, owner_id, new_only, pb_id, expires_at, disc_hours, created_at) "
               "VALUES (?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
               (key, pr["type"], pr["value"], pr["uses"], callback.from_user.id, int(bool(pr.get("new"))), bot.id, exp,
                int(pr.get("hrs", 0)) if pr["type"] == "discount" else None, now), commit=True)
    await state.clear()
    r = _row(bot)
    await B.log_to_group(f"🎟 партнер @{html.escape(r.get('username') or '')} создал промокод <b>{html.escape(pr['code'])}</b>: {_pr_what(pr['type'], pr['value'])}, "
                         f"активаций {pr['uses']}" + (", только на первую покупку" if pr.get("new") else ""), B.TOPIC_PROMO)
    rid = B.db_query("SELECT rowid FROM promocodes WHERE code = ?", (key,), fetchone=True)[0]
    await callback.answer("промокод создан")
    await _pr_view(callback, bot, rid)

async def _pr_view(callback, bot, rid: int):
    r = B.db_query("SELECT rowid, code, type, value, uses_left, used_count, COALESCE(new_only, 0), expires_at, disc_hours, deleted_at, created_at FROM promocodes "
                   "WHERE rowid = ? AND pb_id = ?", (rid, bot.id), fetchone=True)
    if not r or r[9]:
        return await _show_list(callback, bot, "промокод удалён", KM(inline_keyboard=[[KB(text="‹ к промокодам", callback_data="pb_promos")]]))
    code = _pr_shown(bot.id, r[1])
    n, rub = B.db_query("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM transactions WHERE pb_id = ? AND discount_src = ?",
                        (bot.id, f"промокод {code}"), fetchone=True)
    text = (f"<b>промокод <code>{html.escape(code)}</code></b> · {_pr_state(r)}\n\n"
            f"даёт: {_pr_what(r[2], r[3])}\n"
            f"активаций: {r[5] or 0} · осталось {r[4] or 0}\n"
            f"{'только на первую покупку' if r[6] else 'на любую покупку'}\n"
            f"код действует: {'бессрочно' if not r[7] else 'до ' + datetime.fromtimestamp(r[7], B.MSK).strftime('%d.%m.%y %H:%M')}\n"
            + (f"скидка после активации: {'до первой покупки' if not r[8] else str(r[8]) + ' ч'}\n" if r[2] == "discount" else "")
            + (f"покупок со скидкой по коду: {n} на {_rub(rub)}\n" if r[2] == "discount" else f"выдано на баланс: {_rub((r[5] or 0) * r[3])}\n")
            + f"\nссылка: {_pr_link(bot, code)}\nили ввести код в поле «промокод» при оплате.")
    kb = KM(inline_keyboard=[[KB(text="🗑 удалить", callback_data=f"pbpr_d_{r[0]}")], [KB(text="‹ к промокодам", callback_data="pb_promos")]])
    await _show_list(callback, bot, text, kb)

@router.callback_query(F.data.regexp(r"^pbpr_v_\d{1,9}$"))
async def pbpr_view(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    await state.clear()
    await _pr_view(callback, bot, int(callback.data[7:]))

@router.callback_query(F.data.regexp(r"^pbpr_d_\d{1,9}$"))
async def pbpr_del(callback: types.CallbackQuery, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    rid = int(callback.data[7:])
    await _show_list(callback, bot, "удалить промокод? уже выданные скидки и рубли останутся у людей, новых активаций не будет.",
                     KM(inline_keyboard=[[KB(text="да, удалить", callback_data=f"pbpr_dd_{rid}")], [KB(text="‹ нет", callback_data=f"pbpr_v_{rid}")]]))

@router.callback_query(F.data.regexp(r"^pbpr_dd_\d{1,9}$"))
async def pbpr_del_yes(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    if not _owner(callback, bot):
        return await callback.answer("только для владельца бота", show_alert=True)
    rid = int(callback.data[8:])
    B.db_query("UPDATE promocodes SET deleted_at = ? WHERE rowid = ? AND pb_id = ? AND deleted_at IS NULL", (int(time.time()), rid, bot.id), commit=True)
    await callback.answer("удалён")
    await pb_promos(callback, state, bot)


@router.callback_query()
async def pb_any_cb(callback: types.CallbackQuery, state: FSMContext, bot: Bot):
    await state.clear()
    await show_home(callback, bot)

@router.message()
async def pb_any_msg(message: types.Message, state: FSMContext, bot: Bot):
    await show_home(message, bot)


# ---------------------------------------------------------------- решение по выплате (кнопки в инфо, основной бот)

async def decide_payout(pid: int, approve: bool, admin: int, src: str = "инфо") -> str | None:
    """выплата партнеру: «выплачено» или «отклонить» (сумма снова доступна). None — готово, иначе причина отказа"""
    row = B.db_query("SELECT id, bot_id, owner_id, amount, status FROM partner_payouts WHERE id = ?", (int(pid),), fetchone=True)
    if not row or row[4] != "pending":
        return "заявка уже обработана"
    st = "paid" if approve else "rejected"
    B.db_query("UPDATE partner_payouts SET status = ?, decided_at = ?, decided_by = ? WHERE id = ? AND status = 'pending'", (st, int(time.time()), admin, row[0]), commit=True)
    pbot = B._pb_bots.get(row[1])
    if pbot:
        try:
            await pbot.send_message(row[2], f"✅ выплата по заявке #{row[0]} — {row[3]:.2f} ₽ отправлена по СБП" if st == "paid"
                                    else f"заявка #{row[0]} отклонена — {row[3]:.2f} ₽ снова доступны к выводу. если есть вопросы — напишите в поддержку grace")
        except Exception:
            pass
    if src != "инфо":
        un = (B.pb_row(row[1]) or {}).get("username") or ""
        await B.log_to_group(f"💸 заявка партнера #{row[0]} (@{html.escape(un)}, {row[3]:.2f} ₽): " + ("выплачено" if st == "paid" else "отклонено") + f" — {src}, админ {admin}", B.TOPIC_MAIN)
    return None

async def payout_decide(callback: types.CallbackQuery):
    if callback.from_user.id not in B.ADMIN_IDS:
        return await callback.answer("только владелец", show_alert=True)
    _, act, pid = callback.data.split("_")
    e = await decide_payout(int(pid), act == "ok", callback.from_user.id)
    if e:
        return await callback.answer(e, show_alert=True)
    try:
        await callback.message.edit_text((callback.message.html_text or "") + ("\n\n✅ выплачено" if act == "ok" else "\n\n✖️ отклонено, сумма вернулась партнеру"))
    except Exception:
        pass
    await callback.answer("готово")


def overview() -> dict:
    """все партнерские боты для админки grace: итоги, боты с аналитикой, заявки на вывод, оборот по дням, рассылки"""
    now = int(time.time())
    bots = []
    for oid in sorted(owners()):
        oname = B.db_query("SELECT username FROM users WHERE user_id = ?", (oid,), fetchone=True)
        for b in admin_info(oid):
            last = B.db_query("SELECT MAX(created_at) FROM transactions WHERE pb_id = ?", (b["id"],), fetchone=True)[0]
            bc = B.db_query("SELECT COUNT(*), MAX(created_at), COALESCE(SUM(sent), 0) FROM pb_broadcasts WHERE bot_id = ?", (b["id"],), fetchone=True)
            b.update(owner=oid, owner_name=(oname[0] if oname and oname[0] else str(oid)), last_sale=last or 0,
                     bcasts=bc[0] or 0, bcast_last=bc[1] or 0, bcast_sent=bc[2] or 0)
            bots.append(b)
    bots.sort(key=lambda b: (b["status"] != "active", -b["turnover30"], -b["turnover"]))
    tot = lambda k: round(sum(b[k] for b in bots), 2)
    pays = []
    for pid, bid, oid, amount, details, status, created, decided, by in B.db_query(
            "SELECT id, bot_id, owner_id, amount, details, status, created_at, decided_at, decided_by FROM partner_payouts "
            "ORDER BY CASE status WHEN 'pending' THEN 0 ELSE 1 END, created_at DESC LIMIT 60", fetchall=True) or []:
        un = (B.pb_row(bid) or {}).get("username") or ""
        oname = B.db_query("SELECT username FROM users WHERE user_id = ?", (oid,), fetchone=True)
        pays.append({"id": pid, "bot": un, "owner": oid, "owner_name": (oname[0] if oname and oname[0] else str(oid)), "amount": round(amount or 0, 2),
                     "details": details or "", "status": status, "created": created or 0, "decided": decided or 0, "by": by})
    import datetime as _dt
    d0 = _dt.datetime.now(B.MSK).replace(hour=0, minute=0, second=0, microsecond=0)
    days14 = []
    for i in range(14):
        a = int((d0 - _dt.timedelta(days=i)).timestamp())
        n, sm = B.db_query("SELECT COUNT(*), COALESCE(SUM(amount_rub), 0) FROM transactions WHERE pb_id IS NOT NULL AND created_at >= ? AND created_at < ?", (a, a + 86400), fetchone=True)
        days14.append({"dm": (d0 - _dt.timedelta(days=i)).strftime("%d.%m"), "n": n, "sum": round(sm or 0, 2), "today": i == 0})
    pend = [p for p in pays if p["status"] == "pending"]
    stats = {"bots": len(bots), "active": sum(1 for b in bots if b["status"] == "active"), "blocked": sum(1 for b in bots if b["status"] == "blocked"),
             "off": sum(1 for b in bots if b["status"] == "off"), "owners": len({b["owner"] for b in bots}),
             "users": sum(b["users"] for b in bots), "buyers": sum(b["buyers"] for b in bots), "orders": sum(b["orders"] for b in bots),
             "orders30": sum(b["orders30"] for b in bots), "turnover": tot("turnover"), "turnover30": tot("turnover30"),
             "partner_earn": tot("partner_earn"), "paid": tot("paid"), "pending": tot("pending"), "avail": tot("avail"), "our_profit": tot("our_profit"),
             "pend_n": len(pend), "pend_sum": round(sum(p["amount"] for p in pend), 2), "min_payout": PB_MIN_PAYOUT, "max_markup": PB_MAX_MARKUP,
             "avg_markup": round(sum(b["markup"] for b in bots) / len(bots), 1) if bots else 0,
             "bcasts": sum(b["bcasts"] for b in bots), "selling30": sum(1 for b in bots if b["orders30"]), "days14": days14}
    return {"stats": stats, "bots": bots, "payouts": pays}


def setup(bot_module):
    global B
    B = bot_module
