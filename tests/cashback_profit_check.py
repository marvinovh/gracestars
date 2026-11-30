"""Кэшбэк в карточках заказов. Запускать только на копии базы, без сети."""
import time

import bot as B
import webapp_api as W

W.B = B
B.init_db()
uid = 990500098
ts = int(time.time()) + 86400
B.db_query("DELETE FROM transactions WHERE user_id = ?", (uid,), commit=True)
B.db_query("DELETE FROM balance_log WHERE user_id = ?", (uid,), commit=True)
B.db_query("DELETE FROM referral_bonuses WHERE referee_id = ?", (uid,), commit=True)


def sale(at, price, pb=None):
    B.db_query("INSERT INTO transactions (user_id, amount_rub, stars, created_at, pb_id) VALUES (?, ?, 100, ?, ?)",
               (uid, price, at, pb), commit=True)
    tid = W.q1("SELECT MAX(id) FROM transactions WHERE user_id = ?", (uid,))[0]
    B.db_query("INSERT INTO star_costs (stars, cost_rub, created_at, free) VALUES (100, 100, ?, 0)", (at,), commit=True)
    return {"id": f"T{tid}", "kind": "stars", "st": "completed", "uid": uid, "stars": 100,
            "paid_at": at, "created": at, "sum": price}


def credit(at, amount, pb=None):
    B.db_query("INSERT INTO balance_log (user_id, delta, reason, ts, pb_id) VALUES (?, ?, 'cashback', ?, ?)",
               (uid, amount, at, pb), commit=True)


first = sale(ts, 150)
second = sale(ts + 76, 200)
credit(ts + 1, 3)
credit(ts + 77, 4)
p1, p2 = W._order_profit(first), W._order_profit(second)
assert (p1["cashback"], p1["profit"], p1["margin"]) == (3, 47, 31.3), p1
assert (p2["cashback"], p2["profit"]) == (4, 96), p2
assert abs(B.bonus_expense(ts, ts + 80)[1] - 7) < 0.001
print("ok: два близких заказа — кешбэк вычтен ровно один раз, как в общей прибыли")

# Тот же клиент покупает одновременно в другом боте: его кешбэк не забирает основная продажа.
partner = sale(ts + 1, 160, 987654)
credit(ts + 1, 8, 987654)
assert W._order_profit(first)["cashback"] == 3
assert W._order_profit(partner)["cashback"] == 8
print("ok: начисления разных ботов разделены")

plain = sale(ts + 600, 130)
assert W._order_profit(plain)["cashback"] == 0
assert W._order_profit(plain)["profit"] == 30
assert W._order_profit(dict(plain, st="pending")) is None
assert W._order_profit(dict(plain, kind="topup")) is None
plus = W._order_profit(dict(plain, kind="plus", sum=99))
assert plus["profit"] == 99
print("ok: заказ без кешбэка, невыданный заказ, пополнение и подписка plus")

# Старое начисление берётся из журнала, даже когда ставка уже изменилась.
B.PLUS_CASHBACK_PCT = 99
assert W._order_profit(first)["cashback"] == 3
B.db_query("INSERT INTO referral_bonuses (referrer_id, referee_id, amount, created_at) VALUES (1, ?, 5, ?)", (uid, ts), commit=True)
assert W._order_profit(first)["profit"] == 42
print("ok: историческая сумма сохранена, рефбонус и кешбэк вычитаются вместе")
