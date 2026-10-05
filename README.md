# gracestars

Telegram-бот [@gracestars_bot](https://t.me/gracestars_bot): продажа Telegram Stars и Premium через Fragment.

- `bot.py` — сам бот (aiogram 3), sqlite, оплата ЮKassa / Platega / CryptoBot, выдача через fragment-api
- `scraper/` — отдельный контейнер: парсит цены конкурентов через Telegram Web (Playwright)
- `docker-compose.yml` — запуск обоих сервисов
- `CLAUDE.md` — подробное описание устройства, правил и состояния проекта

Секреты (`.env`), база (`data/`) и сессия Telegram (`scraper_data/`) в репозиторий не входят.
Нужные переменные окружения перечислены в `CLAUDE.md` (раздел «Окружение»).

```bash
docker compose up -d --build
```
