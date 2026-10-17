"""проверка grace plus: цена без надбавок, кэшбэк, рулетка x2, платежи и продления (юkassa замокана — настоящие платежи не создаются), акции, поддержка, учет прибыли.
копия базы в памяти контейнера: tests/run_plus.sh"""
import asyncio, json, logging, time, datetime, uuid
from types import SimpleNamespace as NS
logging.disable(logging.CRITICAL)
import bot as B, webapp_api as W
W.B = B
B.init_db(); B.cfg_apply_all()
fails = []
def check(name, cond, info=""):
    print(("  ok   " if cond else "  ПРОВАЛ ") + name + (f" — {info}" if info else ""))
    if not cond: fails.append(name)

logs, sent, topics = [], [], []
async def _log(text, topic=None, **k): logs.append(text); topics.append(topic)
class FakeBot:
    async def send_message(self, uid, text, **k): sent.append((uid, text))
B.log_to_group, B.bot = _log, FakeBot()
now = int(time.time())
PL, NP, REF = 990200001, 990200002, 990200003      # подписчик, обычный клиент, реферер
for u, n in ((PL, "plususer"), (NP, "plainuser"), (REF, "refuser")):
    B.db_query("INSERT OR IGNORE INTO users (user_id, username, created_at, orders_count) VALUES (?, ?, ?, 3)", (u, n, now), commit=True)
B.db_query("DELETE FROM plus_subs", commit=True); B.db_query("DELETE FROM plus_payments", commit=True)

# --- ЮKassa: подмена
CALLS = []
class FakePayments:
    mode = {"create_status": "pending", "find": {}}
def fake_create(params, key=None):
    CALLS.append((params, str(key)))
    pid = "fake-" + uuid.uuid4().hex[:10]
    st = FakePayments.mode["create_status"]
    conf = NS(confirmation_url=f"https://pay.test/{pid}") if "confirmation" in params else None
    return NS(id=pid, status=st, confirmation=conf, payment_method=None)
async def fake_check(pid):
    return FakePayments.mode["find"][pid]
B.Payment = NS(create=fake_create)
B.check_yookassa_payment = fake_check

def pay_ok(pm_saved=True, last4="4242"):
    return NS(status="succeeded", captured_at=None, payment_method=NS(id="pm-" + uuid.uuid4().hex[:6], saved=pm_saved, card=NS(last4=last4)))

async def main():
    print("=== 1. цена без надбавок")
    B.HOUR_MARKUP_ADJ.clear(); B.HOUR_MARKUP_ADJ.update({h: 2 for h in range(24)})   # «вечер» в любой час
    B._unit_price_cache["ts"] = 0.0
    B.db_query("UPDATE users SET orders_count = 3 WHERE user_id IN (?, ?)", (PL, NP), commit=True)
    B.plus_activate(PL, 30)
    m_np, m_pl = B.get_markup_percent(NP), B.get_markup_percent(PL)
    check("вечерняя надбавка есть у обычного клиента, у plus ее нет", m_np > m_pl, f"{m_np} vs {m_pl}")
    check("мелкий заказ: надбавка +1,5 у обычного, у plus нет", B.volume_adj(50, NP) > 0 and B.volume_adj(50, PL) <= 0, f"{B.volume_adj(50, NP)} / {B.volume_adj(50, PL)}")
    check("крупный заказ: скидка за объем у plus остается", B.volume_adj(1000, PL) == B.VOL_BIG_ADJ)
    B._set_setting("surge_until", str(time.time() + 3600)); B.HOUR_MARKUP_ADJ.clear()
    check("надбавка за спрос действует на обычного, не действует на plus", B.surge_adjust_now(NP) == B.SURGE_PCT and B.surge_adjust_now(PL) == 0)
    B._set_setting("surge_until", "0")
    B.HOUR_MARKUP_ADJ.update({3: -2})
    check("ночная скидка остается и у plus", B.markup_adjust_now(PL) == min(0, B.HOUR_MARKUP_ADJ.get(datetime.datetime.now(B.MSK).hour, 0)))
    check("снимок состава цены помечает plus", B.price_breakdown(PL, 50).get("plus") is True and not B.price_breakdown(NP, 50).get("plus"))
    B.cfg_apply_all()

    print("=== 2. кэшбэк")
    b0 = B.get_user(PL)[2] or 0
    B.update_user_stats(PL, 200.0, 100)
    b1 = B.get_user(PL)[2]
    check("plus: 2% с покупки на баланс", abs((b1 - b0) - 4.0) < 0.001, f"+{b1 - b0}")
    check("запись в журнале с причиной cashback", B.db_query("SELECT COUNT(*) FROM balance_log WHERE user_id = ? AND reason = 'cashback'", (PL,), fetchone=True)[0] == 1)
    bn0 = B.get_user(NP)[2] or 0
    B.update_user_stats(NP, 200.0, 100)
    check("обычный клиент: кэшбэка нет", (B.get_user(NP)[2] or 0) == bn0)
    t0 = now - 100
    r_free = B.bonus_expense(t0, now + 100)[1]
    check("кэшбэк учитывается как расход в прибыли", r_free >= 4.0 - 1e-6, f"{r_free}")
    check("итог кэшбэка клиента", abs(B.plus_cashback_total(PL) - 4.0) < 0.001)

    print("=== 3. рулетка")
    today = B._msk_day(now); yest = B._msk_day(now - 86400)
    B.db_query("UPDATE users SET last_roulette_spin = ?, roulette_day = 0, roulette_day_n = 0, discount = 5, discount_expires = ?, discount_src = 'рулетка' WHERE user_id IN (?, ?)", (now - 13 * 3600, now + 86400, PL, NP), commit=True)
    check("обычный: через 13 ч после спина еще нельзя", W._roulette_state(NP)[0] > 0)
    check("скидка не блокирует plus", B.roulette_discount_lock(PL) is None and B.roulette_discount_lock(NP) is not None)
    # grace plus: два бесплатных спина в КАЛЕНДАРНЫЕ сутки по мск (не перезарядка 12 часов)
    B.db_query("UPDATE users SET last_roulette_spin = ?, roulette_day = ?, roulette_day_n = 1 WHERE user_id = ?", (now - 30, today, PL), commit=True)
    check("plus: один спин сегодня сделан — второй доступен сразу", W._roulette_state(PL)[0] == 0)
    B.db_query("UPDATE users SET roulette_day_n = 2 WHERE user_id = ?", (PL,), commit=True)
    left = W._roulette_state(PL)[0]
    d0 = datetime.datetime.fromtimestamp(now, B.MSK); nxt = (d0 + datetime.timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    check("plus: два спина сделаны — ждать до полуночи по мск", 0 < left <= 86400 and abs(left - (nxt.timestamp() - now)) < 5, str(left))
    B.db_query("UPDATE users SET roulette_day = ?, roulette_day_n = 2 WHERE user_id = ?", (yest, PL), commit=True)
    check("plus: вчера было два спина — сегодня снова доступны", W._roulette_state(PL)[0] == 0)
    B.db_query("UPDATE users SET last_roulette_spin = ?, roulette_day = 0, roulette_day_n = 0 WHERE user_id = ?", (now - 5, PL), commit=True)
    check("plus: спин до введения счетчика засчитан как один за сегодня", B.roulette_counter(now - 5, 0, 0)[0] == 1 and W._roulette_state(PL)[0] == 0)
    B.db_query("UPDATE users SET last_roulette_spin = 0, roulette_day = 0, roulette_day_n = 0 WHERE user_id = ?", (PL,), commit=True)
    B.roulette_free_spin_used(PL)
    check("после первого спина — осталось ещё одно", W._roulette_state(PL)[0] == 0 and B.roulette_row(PL)[2] == 1)
    B.roulette_free_spin_used(PL)
    check("после второго спина — ждать до полуночи", W._roulette_state(PL)[0] > 0 and B.roulette_row(PL)[2] == 2)
    B.db_query("UPDATE plus_subs SET until = ? WHERE user_id = ?", (now - 5, PL), commit=True); B._plus_cache.clear()
    check("подписка закончилась — снова 24 часа после последнего спина", W._roulette_state(PL)[0] > 0)
    B.plus_activate(PL, 30)

    print("=== 4. подключение: платеж с привязкой карты")
    B.plus_revoke(NP); B.db_query("DELETE FROM plus_subs WHERE user_id = ?", (NP,), commit=True)
    CALLS.clear(); sent.clear(); logs.clear()
    url = await B.plus_start_payment(NP)
    p, key = CALLS[0]
    check("счет: 99 ₽, карта, save_payment_method, capture", p["amount"]["value"] == "99.00" and p["save_payment_method"] is True and "payment_method_data" not in p and p["capture"] is True, str(p))
    check("способ оплаты не навязан: клиент выбирает на странице юkassa (карта, сбп, sberpay)", "payment_method_data" not in p)
    check("описание платежа — как у пополнения баланса", p["description"] == "Пополнение баланса на 99 ₽ (ID %d)" % NP, p["description"])
    check("ссылка на оплату вернулась, строка платежа pending", url.startswith("https://pay.test/") and B.db_query("SELECT status FROM plus_payments WHERE user_id = ?", (NP,), fetchone=True)[0] == "pending")
    url2 = await B.plus_start_payment(NP)
    check("повторный клик переиспользует тот же счет", url2 == url and len(CALLS) == 1)
    pid1 = B.db_query("SELECT payment_id FROM plus_payments WHERE user_id = ?", (NP,), fetchone=True)[0]
    FakePayments.mode["find"][pid1] = NS(status="pending", payment_method=None)
    await B.plus_check((1, pid1, "first", now))
    check("пока не оплачено — подписки нет", not B.is_plus(NP))
    FakePayments.mode["find"][pid1] = pay_ok()
    await B.plus_check((1, pid1, "first", now))
    i = B.plus_info(NP)
    check("оплата → подписка активна на 30 дней, способ оплаты сохранен, автопродление включено", i["active"] and abs(i["until"] - (now + 30 * 86400)) < 60 and i["auto"] and i["card"] == "•••• 4242", str(i))
    check("клиенту ушло сообщение", any(u == NP and "подключён" in t for u, t in sent))
    msg = next(t for u, t in sent if u == NP and "подключён" in t)
    check("в сообщении актуальный перечень, включая реферальные ставки 20% и 7%", "рефералы: 20% с первой покупки друга и 7%" in msg and "кэшбэк 2%" in msg, msg[:400])
    i_log = next((k for k, t in enumerate(logs) if "grace plus" in t), None)
    check("о покупке пишем в топик покупок", i_log is not None and topics[i_log] == B.TOPIC_BUY)
    check("лог оформлен как продажа: «успешная продажа», сумма, оплата, покупатель", all(x in logs[i_log] for x in ("успешная продажа", "99.00 руб.", "оплата:", "покупатель:")), logs[i_log][:300])
    check("в логе нет строки «куплено», нет «@@», эмодзи plus не дублируется", "куплено" not in logs[i_log] and "@@" not in logs[i_log] and logs[i_log].count("5323408381942212983") == 1, logs[i_log][:300])
    hist = B.build_order_history(NP)
    check("в истории покупок клиента подписка показана как покупка", any(h["kind"] == "plus" and h["amount"] == 99.0 and h["status"].startswith("выдано") for h in hist))
    check("«мои заказы» в боте рисует plus без ошибок", "grace plus" in B._order_text(next(h for h in hist if h["kind"] == "plus")))

    until1 = i["until"]
    await B.plus_on_paid(pid1, FakePayments.mode["find"][pid1]); await B.plus_check((1, pid1, "first", now))
    check("повторная обработка того же платежа срок не продлевает", B.plus_info(NP)["until"] == until1)
    check("выручка plus в учете", B.plus_income(now - 10, now + 100)[0] == 1 and abs(B.plus_income(now - 10, now + 100)[1] - 99.0) < 0.001)
    rev0, _, prof0 = B.net_profit(now - 10, now + 100)
    check("прибыль и выручка включают подписки", rev0 >= 99 and prof0 >= 99 - r_free - 200, f"rev {rev0} profit {prof0}")
    rep = await B.build_daily_report(now - 3600, now + 3600, datetime.datetime.now(B.MSK))
    check("дневной отчет показывает строку grace plus", "grace plus" in rep and "оплат" in rep)

    print("=== 5. оплата без автосписания (галочка снята) и без сохранения карты")
    U2 = 990200004; B.db_query("INSERT OR IGNORE INTO users (user_id, username, created_at) VALUES (?, 'nopm', ?)", (U2, now), commit=True)
    CALLS.clear()
    url = await B.plus_start_payment(U2, auto=False); pid = B.db_query("SELECT payment_id FROM plus_payments WHERE user_id = ?", (U2,), fetchone=True)[0]
    check("галочка снята: save_payment_method = False", CALLS[0][0]["save_payment_method"] is False, str(CALLS[0][0]))
    check("в строке платежа запомнено auto = 0", B.db_query("SELECT auto FROM plus_payments WHERE payment_id = ?", (pid,), fetchone=True)[0] == 0)
    CALLS.clear(); url_b = await B.plus_start_payment(U2, auto=True)
    check("смена выбора создает новый счет (старый с другой галочкой не переиспользуется)", len(CALLS) == 1 and CALLS[0][0]["save_payment_method"] is True and url_b != url)
    B.db_query("UPDATE plus_payments SET status = 'canceled' WHERE payment_id != ? AND user_id = ?", (pid, U2), commit=True)
    FakePayments.mode["find"][pid] = pay_ok(pm_saved=False)
    sent.clear(); await B.plus_check((9, pid, "first", now))
    i2 = B.plus_info(U2)
    check("карта не сохранена → подписка есть, автопродления нет", i2["active"] and not i2["auto"] and not i2["has_pm"])
    check("клиенту сказали, что автопродление не включено по его выбору", any("отказались" in t for _, t in sent))
    check("включить автопродление без карты нельзя", B.plus_set_auto(U2, True) is not None)

    print("=== 6. продление")
    B.db_query("UPDATE plus_subs SET until = ? WHERE user_id = ?", (now + 1800, NP), commit=True); B._plus_cache.clear()
    CALLS.clear(); sent.clear(); FakePayments.mode["create_status"] = "succeeded"
    # платеж «сразу успешен»: подменяем find для созданного id
    orig_create = B.Payment.create
    def create_ok(params, key=None):
        r = orig_create(params, key); FakePayments.mode["find"][r.id] = pay_ok(); r.payment_method = FakePayments.mode["find"][r.id].payment_method; return r
    B.Payment = NS(create=create_ok)
    await B.plus_renew_pass()
    renew = [c for c in CALLS if "payment_method_id" in c[0]]
    check("списание с сохраненной карты: payment_method_id, без confirmation", len(renew) == 1 and "confirmation" not in renew[0][0] and renew[0][0]["amount"]["value"] == "99.00", str(renew))
    i = B.plus_info(NP)
    check("срок продлен на 30 дней от конца прошлого периода", abs(i["until"] - (now + 1800 + 30 * 86400)) < 60 and i["renewals"] == 1, str(i))
    check("клиент получил «продлён»", any("продлён" in t for _, t in sent))
    i_ren = max(k for k, t in enumerate(logs) if "grace plus" in t)
    check("продление тоже в топике покупок, помечено автосписанием", topics[i_ren] == B.TOPIC_BUY and "автосписание" in logs[i_ren] and "продление" in logs[i_ren] and "куплено" not in logs[i_ren], logs[i_ren][:260])
    CALLS.clear(); await B.plus_renew_pass()
    check("повторный проход ничего не списывает", not CALLS)

    print("=== 7. неудачное продление")
    B.db_query("UPDATE plus_subs SET until = ?, fails = 0, next_try = 0 WHERE user_id = ?", (now + 600, NP), commit=True); B._plus_cache.clear()
    def create_fail(params, key=None):
        CALLS.append((params, str(key))); pid = "fail-" + uuid.uuid4().hex[:8]
        FakePayments.mode["find"][pid] = NS(status="canceled", payment_method=None, cancellation_details=NS(reason="insufficient_funds"))
        return NS(id=pid, status="canceled", confirmation=None, payment_method=None, cancellation_details=NS(reason="insufficient_funds"))
    B.Payment = NS(create=create_fail); CALLS.clear(); sent.clear(); logs.clear()
    await B.plus_renew_pass()
    i = B.plus_info(NP)
    check("первая неудача: счетчик 1, автопродление пока включено, доступ сохранен", i["fails"] == 1 and i["auto"] and i["active"], str(i))
    check("клиенту сказали, что попробуем завтра", any("ещё раз завтра" in t for _, t in sent) and any("insufficient_funds" in t for t in logs))
    check("следующая попытка не раньше чем через сутки", B.db_query("SELECT next_try FROM plus_subs WHERE user_id = ?", (NP,), fetchone=True)[0] >= now + 86000)
    for k in (2, 3):
        B.db_query("UPDATE plus_subs SET next_try = 0 WHERE user_id = ?", (NP,), commit=True); CALLS.clear(); await B.plus_renew_pass()
    i = B.plus_info(NP)
    check("после 3 неудач автопродление выключено", i["fails"] == 3 and not i["auto"], str(i))
    keys = {c[1] for c in CALLS}
    B.db_query("UPDATE plus_subs SET until = ?, fails = 0, next_try = 0, auto = 1 WHERE user_id = ?", (now + 300, NP), commit=True)
    CALLS.clear(); await B.plus_renew_pass(); k1 = CALLS[0][1]
    B.db_query("UPDATE plus_subs SET next_try = 0 WHERE user_id = ?", (NP,), commit=True); B.db_query("UPDATE plus_payments SET status = 'canceled' WHERE user_id = ? AND kind = 'renew'", (NP,), commit=True)
    # повтор той же попытки (после сбоя сети) использует тот же ключ идемпотентности
    B.db_query("UPDATE plus_subs SET fails = 0 WHERE user_id = ?", (NP,), commit=True); CALLS.clear(); await B.plus_renew_pass()
    check("ключ идемпотентности стабилен для одной попытки", CALLS and CALLS[0][1] == k1, f"{k1} / {CALLS[0][1] if CALLS else None}")

    print("=== 8. отключение, напоминания, окончание")
    B.plus_activate(NP, 0); B.db_query("UPDATE plus_subs SET auto = 1, fails = 0, next_try = 0, until = ? WHERE user_id = ?", (now + 5 * 86400, NP), commit=True); B._plus_cache.clear()
    check("выключение автопродления", B.plus_set_auto(NP, False) is None and not B.plus_info(NP)["auto"])
    check("включение обратно при сохраненной карте", B.plus_set_auto(NP, True) is None and B.plus_info(NP)["auto"])
    B.plus_set_auto(NP, False)
    B.db_query("UPDATE plus_subs SET until = ?, warned_until = 0 WHERE user_id = ?", (now + 2 * 86400, NP), commit=True)
    sent.clear(); B.Payment = NS(create=create_fail); await B.plus_renew_pass()
    check("без автопродления: напоминание за 3 дня", any(u == NP and "закончится" in t for u, t in sent))
    sent.clear(); await B.plus_renew_pass()
    check("напоминание одно", not any(u == NP for u, _ in sent))
    B.db_query("UPDATE plus_subs SET until = ? WHERE user_id = ?", (now - 60, NP), commit=True); B._plus_cache.clear(); sent.clear()
    await B.plus_renew_pass()
    check("срок вышел: plus выключен, клиенту написали «закончился»", not B.is_plus(NP) and any(u == NP and "закончился" in t for u, t in sent))
    check("после окончания цена снова с надбавками", B.get_markup_percent(NP) >= B.get_markup_percent(PL))

    print("=== 9. акции: ранний доступ")
    B.db_query("DELETE FROM flash_sales", commit=True)
    B.db_query("INSERT INTO flash_sales (title, pct, segment, starts_at, ends_at, active, created_by) VALUES ('тест', 10, 'all', ?, ?, 1, 1)", (now, now + 4 * 3600), commit=True)
    B.plus_activate(NP, 30)
    check("plus видит акцию сразу", B.flash_best(NP) is not None)
    check("обычный клиент акцию пока не видит (ранний доступ)", B.flash_best(REF) is None)
    B.db_query("UPDATE flash_sales SET starts_at = ? WHERE title = 'тест'", (now - 31 * 60,), commit=True)
    check("через 30 минут акция открывается всем", B.flash_best(REF) is not None)
    check("голова раннего доступа: не больше четверти длительности", B.flash_plus_head(0, 3600) == 900 and B.flash_plus_head(0, 86400) == B.PLUS_FLASH_HEAD)
    B.db_query("DELETE FROM flash_sales", commit=True)

    print("=== 10. поддержка и оповещения о цене")
    check("метка обращения у plus со звездой", B._ticket_label(NP).startswith("★") and not B._ticket_label(REF).startswith("★"))
    B.db_query("DELETE FROM price_alerts", commit=True)
    check("пауза оповещений о цене: у plus нет", (0 if B.is_plus(NP) else B.PRICE_ALERT_COOLDOWN) == 0 and (0 if B.is_plus(REF) else B.PRICE_ALERT_COOLDOWN) == B.PRICE_ALERT_COOLDOWN)

    print("=== 11. api мини-аппа")
    class Req(dict):
        def __init__(s, uid, body=None): super().__init__(); s["user"] = {"id": uid, "username": "x"}; s["uid"] = uid; s._b = body or {}
    W.uid_of = lambda r: r["uid"]
    async def _body(r): return r._b
    W.body = _body
    def j(resp): return json.loads(resp.text)
    r = j(await W.plus_get(Req(NP)))
    check("GET /plus: активна, цена, кэшбэк, два спина в сутки", r["active"] and r["price"] == 99 and r["cashback_pct"] == 2 and r["spins_per_day"] == 2, str(r))
    B.Payment = NS(create=fake_create); FakePayments.mode["create_status"] = "pending"
    CALLS.clear()
    r = j(await W.plus_subscribe(Req(REF)))
    check("по умолчанию галочка включена: карта привязывается", CALLS and CALLS[0][0]["save_payment_method"] is True)
    check("POST /plus/subscribe отдает ссылку оплаты", r.get("pay_url", "").startswith("https://pay.test/"), str(r))
    B.db_query("UPDATE plus_payments SET status = 'canceled' WHERE user_id = ?", (REF,), commit=True); CALLS.clear()
    r = j(await W.plus_subscribe(Req(REF, {"auto": False})))
    check("API: auto=false → без привязки карты", CALLS and CALLS[0][0]["save_payment_method"] is False and r.get("pay_url"))
    r = j(await W.plus_auto(Req(NP, {"on": False})))
    check("POST /plus/auto", r.get("auto") is False)
    prof = j(await W.profile(Req(NP)))
    check("профиль: признак plus", prof["plus"]["active"] is True)
    check("профиль мини-аппа: подписка среди покупок («Grace Plus · 30 дн.»)", any(o["kind"] == "plus" and "Grace Plus" in o["title"] and o["id"].startswith("#P") and o["id"] != "#plus" for o in prof["orders"]), str([o.get("kind") for o in prof["orders"]][:6]))
    ro = j(await W.roulette(Req(NP)))
    check("рулетка: plus-флаг и нет блокировки", ro["plus"] is True and not ro["lock"])

    print("=== 12. админ: выдача и снятие")
    class AReq(Req): pass
    B.plus_revoke(REF)
    ar = AReq(REF, {"days": 7}); ar.match_info = {"uid": str(REF), "action": "plus"}; ar["admin"] = True
    W.uid_of = lambda r: 1790338771 if r is ar else r["uid"]
    res = j(await W.admin_user_action(ar))
    check("выдача 7 дней", B.is_plus(REF) and abs(B.plus_until(REF) - (time.time() + 7 * 86400)) < 120, str(res))
    ar2 = AReq(REF, {"days": 0}); ar2.match_info = {"uid": str(REF), "action": "plus"}; ar2["admin"] = True
    W.uid_of = lambda r: 1790338771
    res = j(await W.admin_user_action(ar2))
    check("снятие подписки", not B.is_plus(REF))

    print("=== 13. раздел «оплаты»: подписки в общем списке")
    rows = W._orders_rows(limit=500)
    pr = [r for r in rows if r["kind"] == "plus"]
    check("оплаты grace plus есть в списке (id «P…», тип plus)", pr and all(str(r["id"]).startswith("P") for r in pr), str(len(pr)))
    paid_plus = [r for r in pr if r["st"] == "completed"]
    check("оплаченная подписка — «выполнен», сумма 99 ₽, прибыль без себестоимости", paid_plus and paid_plus[0]["sum"] == 99.0 and W._order_profit(paid_plus[0])["profit"] == 99.0)
    check("карточка не падает на подписке (tx, отзыв, состав цены)", W._tx_for(pr[0]) == (None, None) and W._order_review(pr[0]) is None and W._order_why(pr[0]) is None)
    check("список клиента тоже содержит его оплаты plus", any(r["kind"] == "plus" for r in W._orders_rows(limit=100, uid=NP)))
    check("сортировка по времени сохранена", [r["created"] for r in rows] == sorted((r["created"] for r in rows), reverse=True))
    rq = Req(NP); rq.query = {"f": "all", "q": "grace plus"}
    res = j(await W.admin_orders(rq))
    check("API списка оплат: поиск «grace plus» находит подписки", res["found"] > 0 and all(r["kind"] == "plus" for r in res["rows"]), str(res["found"]))

    print("=== 13б. админка: статистика grace plus")
    rq = Req(NP); rq.query = {"f": "all"}
    st = j(await W.admin_plus(rq))
    s_ = st["stats"]
    check("статистика: подписчики, доход, платежи, доли", s_["ever"] >= 3 and s_["active"] >= 1 and s_["rev_all"] >= 99 and s_["pay_all"] >= 1 and len(s_["days14"]) == 14, str({k: s_[k] for k in ("ever", "active", "rev_all", "pay_all")}))
    check("в списке у подписчика: до какого числа, автопродление, сколько заплатил", all(k in st["rows"][0] for k in ("until", "auto", "paid_n", "paid_sum", "renewals", "days_left")))
    rq = Req(NP); rq.query = {"f": "active", "q": "plainuser"}
    one = j(await W.admin_plus(rq))
    check("поиск по @username и фильтр «активные»", one["found"] == 1 and one["rows"][0]["id"] == NP and one["counts"]["all"] == 1, str(one["found"]))
    rq = Req(NP); rq.query = {"f": "ended"}
    check("фильтр «истекшие» не падает", j(await W.admin_plus(rq))["found"] >= 0)

    print("=== 14. реферальная ставка plus")
    RF, FR1, FR2 = 990300001, 990300002, 990300003      # приглашающий (plus), его два реферала
    for u in (RF, FR1, FR2):
        B.db_query("INSERT OR IGNORE INTO users (user_id, username, created_at, orders_count) VALUES (?, ?, ?, 0)", (u, f"r{u}", now), commit=True)
    B.db_query("UPDATE users SET referrer_id = ? WHERE user_id IN (?, ?)", (RF, FR1, FR2), commit=True)
    B.db_query("DELETE FROM plus_subs WHERE user_id = ?", (RF,), commit=True); B._plus_cache.clear()
    check("обычный приглашающий: 15% и 5%", B.ref_pcts(RF) == (15.0, 5.0), str(B.ref_pcts(RF)))
    b0 = B.get_user(RF)[2] or 0
    B.update_user_stats(FR1, 100.0, 50)               # первая покупка реферала без plus у приглашающего
    check("без plus: 15% с первой покупки", abs((B.get_user(RF)[2] - b0) - 15.0) < 0.01, str(B.get_user(RF)[2] - b0))
    B.plus_activate(RF, 30)
    check("с plus: 20% и 7%", B.ref_pcts(RF) == (20.0, 7.0), str(B.ref_pcts(RF)))
    b1 = B.get_user(RF)[2]
    B.update_user_stats(FR2, 100.0, 50)               # первая покупка второго реферала
    check("с plus: 20% с первой покупки реферала", abs((B.get_user(RF)[2] - b1) - 20.0) < 0.01, str(B.get_user(RF)[2] - b1))
    b2 = B.get_user(RF)[2]
    B.update_user_stats(FR1, 100.0, 50)               # вторая покупка первого реферала
    check("с plus: 7% с повторной покупки", abs((B.get_user(RF)[2] - b2) - 7.0) < 0.01, str(B.get_user(RF)[2] - b2))
    check("повышенная ставка записана в referral_bonuses", abs(B.db_query("SELECT amount FROM referral_bonuses WHERE referee_id = ? ORDER BY id DESC LIMIT 1", (FR1,), fetchone=True)[0] - 7.0) < 0.01)
    B.db_query("UPDATE plus_subs SET until = ? WHERE user_id = ?", (now - 10, RF), commit=True); B._plus_cache.clear()
    check("подписка закончилась — снова обычные 15% и 5%", B.ref_pcts(RF) == (15.0, 5.0))
    B.plus_activate(RF, 30)
    W.uid_of = lambda r: r["uid"]   # в разделе 12 подменяли на админа
    rq = Req(RF); r = j(await W.referrals(rq))
    check("API рефералов: ставка 20/7 и признак повышения", r["first_pct"] == 20.0 and r["next_pct"] == 7.0 and r["plus_boost"] is True, str({k: r[k] for k in ("first_pct", "next_pct", "plus_boost")}))
    r = j(await W.plus_get(Req(RF)))
    check("экран plus показывает ставки", r["ref_first"] == 20.0 and r["ref_next"] == 7.0)
    B.PLUS_REF_FIRST_PCT = 10.0
    check("ставка plus не может быть ниже обычной", B.ref_pcts(RF)[0] == 15.0)
    B.PLUS_REF_FIRST_PCT = 20.0

    print("=== 15. планировщики не падают")
    for fn in (B.plus_renew_pass,):
        try: await fn(); check(fn.__name__, True)
        except Exception as e: check(fn.__name__, False, repr(e))
    print()
    print(f"=== ИТОГО plus: провалов {len(fails)}" + ("" if not fails else " — " + "; ".join(fails)))
asyncio.run(main())
