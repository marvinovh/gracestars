"""Generate a shareable price/payment matrix using the current Grace business rules."""
import argparse
import csv
from contextlib import ExitStack
from datetime import datetime, timezone
import html
import json
from pathlib import Path
from unittest.mock import patch
from scripts.offline import offline_bot


def generate(output, unit_price=2.0, markup=10.0):
    output = Path(output).resolve()
    output.mkdir(parents=True, exist_ok=True)
    rows = []
    with offline_bot() as bot, ExitStack() as stack:
        # Model a regular customer and fixed market conditions, not live market quotes.
        for name, value in {"at_cost": False, "in_pb": False, "get_markup_percent": markup,
                            "has_fixed_markup": False, "get_low_balance_mode": False,
                            "is_plus": False}.items():
            stack.enter_context(patch.object(bot, name, return_value=value))
        for discount in [0, 5, 10]:
            with patch.object(bot, "current_discount_info", return_value=(discount, "scenario")):
                prices = bot.home_pack_prices(unit_price, 42, [50, 100, 300, 500, 1000])
            for stars, price, _ in prices:
                price = round(price, 2)
                for balance in [0, 50, 100, 500]:
                    split = bot.balance_split(balance, price)
                    part, rest = (price, 0) if balance >= price else split or (0, price)
                    rows.append(dict(stars=stars, discount_percent=discount, price_rub=price,
                                     balance_rub=balance, debit_rub=part, external_payment_rub=rest))
    with (output / "prices.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    metadata = {"generated_at": datetime.now(timezone.utc).isoformat(), "rows": len(rows),
                "unit_price_rub": unit_price, "markup_percent": markup,
                "assumptions": "Synthetic regular customer; fixed unit price and markup; no live quotes or purchases."}
    (output / "prices.json").write_text(json.dumps({"metadata": metadata, "scenarios": rows},
                                                 ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    headers = "".join(f"<th>{html.escape(k)}</th>" for k in rows[0])
    body = "".join("<tr>" + "".join(f"<td>{v}</td>" for v in row.values()) + "</tr>" for row in rows)
    (output / "index.html").write_text(
        '<!doctype html><html lang="ru"><meta charset="utf-8"><title>Grace — сценарии оплаты</title>'
        '<style>body{font:16px system-ui;margin:2rem}table{border-collapse:collapse}th,td{padding:8px;border:1px solid #bbb}</style>'
        '<h1>Grace: матрица цен и способов оплаты</h1><p>Модельные условия, не текущие цены магазина. '
        'Сравните размер заказа, скидку и необходимую доплату. Данные вычислены функциями действующего бота.</p>'
        f'<p>Цена звезды: {unit_price} ₽; базовая наценка: {markup}%; сценариев: {len(rows)}.</p>'
        '<p>stars — звёзды; discount_percent — скидка; price_rub — итог; balance_rub — доступный баланс; '
        'debit_rub — списание; external_payment_rub — доплата, всё в рублях.</p>'
        f'<table><thead><tr>{headers}</tr></thead><tbody>{body}</tbody></table></html>', encoding="utf-8")
    print(f"Generated {len(rows)} scenarios using bot.home_pack_prices / volume_factor / balance_split: {output}")
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", default="report")
    parser.add_argument("--unit-price", type=float, default=2)
    parser.add_argument("--markup", type=float, default=10)
    args = parser.parse_args()
    if not (0 < args.unit_price <= 1000 and 1 <= args.markup <= 100):
        parser.error("unit-price must be in (0, 1000], markup in [1, 100]")
    generate(args.output, args.unit_price, args.markup)


if __name__ == "__main__":
    main()
