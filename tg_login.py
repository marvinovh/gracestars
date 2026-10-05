"""разовый вход в аккаунт telegram для парсинга конкурентов: печатает строку сессии.
запуск (из папки бота):
  docker run --rm -it -v "$PWD":/w -w /w python:3.11-slim sh -c "pip install -q telethon && python tg_login.py"
api_id и api_hash берутся на https://my.telegram.org -> API development tools
"""
from telethon.sync import TelegramClient
from telethon.sessions import StringSession

api_id = int(input("api_id: ").strip())
api_hash = input("api_hash: ").strip()
with TelegramClient(StringSession(), api_id, api_hash) as client:  # спросит телефон, код из telegram и пароль 2fa (если есть)
    print("\nTG_SESSION=" + client.session.save())
