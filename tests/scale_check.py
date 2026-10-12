"""нагрузочный замер на копии базы, умноженной в N раз: сколько времени главный поток бота блокируют горячие функции.
запуск: tests/run_scale.sh (копия в памяти контейнера; боевая база и бот не трогаются)"""
import asyncio, json, logging, sqlite3, sys, time
logging.disable(logging.CRITICAL)
import bot as B, webapp_api as W
W.B = B

def blow_up(k):
    """размножаем users/orders/transactions/events/reviews/... в k раз (новые user_id и payment_id): получаем объем «в k раз больше»"""
    c = sqlite3.connect("data/database.db")
    def cols(t): return [r[1] for r in c.execute(f"pragma table_info({t})")]
    tables = [t for t in ("users", "orders", "transactions", "events", "reviews", "roulette_history", "star_costs", "referral_bonuses", "balance_log", "user_ips") if cols(t)]
    top = {t: c.execute(f"select coalesce(max(rowid), 0) from {t}").fetchone()[0] for t in tables}
    for rep in range(1, k):
        off = rep * 10_000_000_000
        for t in tables:
            cs = cols(t); names = [n for n in cs if n != "id"]; sel = []
            for n in names:
                if n in ("user_id", "referrer_id", "chat_id", "referee_id"): sel.append(f"CASE WHEN {n} IS NULL THEN NULL ELSE {n} + {off} END")
                elif n == "payment_id": sel.append(f"payment_id || ':{rep}'")
                elif n == "tx_hash": sel.append("NULL")
                else: sel.append(n)
            try: c.execute(f"INSERT OR IGNORE INTO {t} ({', '.join(names)}) SELECT {', '.join(sel)} FROM {t} WHERE rowid <= {top[t]}")
            except Exception as e: print("  (пропуск", t, str(e)[:70], ")")
    c.commit(); c.close()

class Req(dict):
    def __init__(self, uid, **q): super().__init__(user={"id": uid, "username": "bench"}, admin=True); self.query = q; self.match_info = {}; self.method = "GET"; self.headers = {}
def timeit(name, fn, n=3):
    best = 1e9
    for _ in range(n):
        t = time.perf_counter(); r = fn(); best = min(best, time.perf_counter() - t)
    flag = "  ← БЛОКИРУЕТ ЦИКЛ" if best > 0.25 else ""
    print(f"  {name:48} {best * 1000:9.1f} мс{flag}"); return best
async def atime(name, coro_fn, n=3):
    best = 1e9
    for _ in range(n):
        t = time.perf_counter(); await coro_fn(); best = min(best, time.perf_counter() - t)
    flag = "  ← БЛОКИРУЕТ ЦИКЛ" if best > 0.25 else ""
    print(f"  {name:48} {best * 1000:9.1f} мс{flag}"); return best

async def main():
    k = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    B.init_db()   # создает недостающие индексы, как при старте бота
    if k > 1: blow_up(k)
    c = sqlite3.connect("data/database.db")
    cnt = {t: c.execute(f"select count(*) from {t}").fetchone()[0] for t in ("users", "orders", "transactions", "events")}
    c.close()
    print(f"=== объем ×{k}: {cnt}")
    B.cfg_apply_all()
    uid = B.db_query("SELECT user_id FROM users ORDER BY created_at DESC LIMIT 1", fetchone=True)[0]
    adm = B.ADMIN_IDS[0]
    print("-- путь покупателя (каждый запрос клиента)")
    timeit("get_user", lambda: B.get_user(uid), 20)
    await atime("get_unit_price(user)", lambda: B.get_unit_price(uid), 5)
    timeit("get_user_discount", lambda: B.get_user_discount(uid), 20)
    timeit("reviews_badge", lambda: (setattr(B, "_reviews_cache", None), B.reviews_badge()), 3) if hasattr(B, "reviews_badge") else None
    timeit("delivery_avg_sec", B.delivery_avg_sec, 3)
    timeit("hit_pack (мини-апп, кэш 10 мин)", W.hit_pack, 3)
    try: await atime("API /shop", lambda: W.shop(Req(uid)), 3)
    except Exception as e: print("  /shop пропущен:", str(e)[:80])
    print("-- фоновые задачи бота (идут в том же потоке)")
    timeit("find_problem_orders (каждые 60 с + при каждом открытии админки)", B.find_problem_orders, 3)
    timeit("risk_scan(force) (раз в 10 мин)", lambda: B.risk_scan(True), 2)
    timeit("find_suspicious", B.find_suspicious, 2)
    timeit("net_profit (весь период)", lambda: B.net_profit(0), 3)
    timeit("funnel_counts (всё время)", lambda: B.funnel_counts(0), 3)
    await atime("auto retry (проход по проблемным)", B.problem_auto_retry, 2) if False else None
    print("-- админка (десктоп обновляется раз в 5 с)")
    timeit("_orders_rows(все)", lambda: W._orders_rows(limit=1000000), 3)
    for name, fn in (("admin_summary p=t", lambda: W.admin_summary(Req(adm, p="t"))), ("admin_summary p=a", lambda: W.admin_summary(Req(adm, p="a"))),
                     ("admin_orders (стр.1)", lambda: W.admin_orders(Req(adm, f="all", q="", page="1"))), ("admin_orders поиск", lambda: W.admin_orders(Req(adm, f="all", q="tester", page="1"))),
                     ("admin_clients все", lambda: W.admin_clients(Req(adm, f="all", q="", page="1"))), ("admin_clients refs", lambda: W.admin_clients(Req(adm, f="refs", q="", page="1")))):
        inner = getattr(fn, "__wrapped__", None)
        try: await atime(name, fn, 1)   # один раз: ответы админки кэшируются на 3 с
        except Exception as e: print(f"  {name}: пропущено ({str(e)[:70]})")
asyncio.run(main())
