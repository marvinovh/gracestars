"""Isolated runtime for actual bot code: synthetic credentials, fresh DB, no network."""
import importlib
import os
from contextlib import ExitStack, contextmanager
from pathlib import Path
import socket
import tempfile
from unittest.mock import patch


@contextmanager
def offline_bot():
    previous = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="grace-offline-") as directory, ExitStack() as stack:
        os.chdir(directory)
        try:
            stack.enter_context(patch.dict(os.environ, {
                "BOT_TOKEN": "123456:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "ADMIN_IDS": "1"
            }, clear=True))
            stack.enter_context(patch("dotenv.load_dotenv", return_value=False))
            for method in ("connect", "connect_ex"):
                stack.enter_context(patch.object(socket.socket, method,
                                                side_effect=RuntimeError("Offline runtime forbids network")))
            bot = importlib.import_module("bot")
            bot.init_db()
            yield bot
        finally:
            os.chdir(previous)
