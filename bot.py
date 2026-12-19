"""Telegram entry bot for ChessOnline; uses only the Python standard library."""
from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from dotenv import load_dotenv

load_dotenv()
TOKEN = os.getenv("BOT_TOKEN", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
API = f"https://api.telegram.org/bot{TOKEN}"
GAME_PAYLOAD_RE = re.compile(r"^game_([a-fA-F0-9]{12})$")


def telegram_call(method: str, payload: dict | None = None, timeout: int = 55) -> dict:
    data = json.dumps(payload or {}, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{API}/{method}", data=data,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram API error"))
    return result


def parse_start_payload(message_text: str) -> str | None:
    """Return a validated room ID from /start game_<12 hex chars>."""
    parts = (message_text or "").strip().split(maxsplit=1)
    if not parts or parts[0].split("@", 1)[0] != "/start" or len(parts) < 2:
        return None
    match = GAME_PAYLOAD_RE.fullmatch(parts[1].strip())
    return match.group(1).lower() if match else None


def build_webapp_url(game_id: str | None = None) -> str:
    """Build a Telegram Web App URL, preserving an optional room ID."""
    parts = urlsplit(WEBAPP_URL)
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    if game_id:
        query["game"] = game_id
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query), parts.fragment))


def send_start(chat_id: int, first_name: str = "", game_id: str | None = None) -> None:
    greeting = f", {first_name}" if first_name else ""
    if game_id:
        text = (
            f"♟ Тебя пригласили в ChessOnline{greeting}!\n\n"
            "Нажми кнопку ниже, чтобы открыть именно эту шахматную комнату."
        )
        button_text = "♟ Принять приглашение"
    else:
        text = (
            f"Привет{greeting}! ♟\n\n"
            "Добро пожаловать в ChessOnline. Играй с друзьями, находи соперников "
            "и развивай свой шахматный рейтинг."
        )
        button_text = "♟ Открыть ChessOnline"

    app_url = build_webapp_url(game_id)
    keyboard = {"inline_keyboard": [[{"text": button_text, "web_app": {"url": app_url}}]]}
    telegram_call("sendMessage", {"chat_id": chat_id, "text": text, "reply_markup": keyboard}, timeout=15)


def main() -> None:
    if not TOKEN:
        raise SystemExit("Заполни BOT_TOKEN в переменных Railway")
    if not WEBAPP_URL.startswith("https://"):
        raise SystemExit("В переменной WEBAPP_URL укажи публичный HTTPS адрес")

    # Long polling and webhook cannot be active simultaneously.
    telegram_call("deleteWebhook", {"drop_pending_updates": False}, timeout=15)
    offset = 0
    print("ChessOnline bot is running. Stop with Ctrl+C.", flush=True)
    while True:
        try:
            result = telegram_call(
                "getUpdates",
                {"offset": offset, "timeout": 45, "allowed_updates": ["message"]},
                timeout=55,
            )
            for update in result.get("result", []):
                offset = max(offset, int(update.get("update_id", 0)) + 1)
                message = update.get("message") or {}
                chat = message.get("chat") or {}
                if chat.get("type") != "private":
                    continue
                command_text = str(message.get("text", "")).strip()
                command = command_text.split(maxsplit=1)[0].split("@", 1)[0] if command_text else ""
                if command in {"/start", "/help"}:
                    user = message.get("from") or {}
                    game_id = parse_start_payload(command_text)
                    send_start(int(chat["id"]), str(user.get("first_name", "")), game_id)
        except KeyboardInterrupt:
            break
        except (urllib.error.URLError, TimeoutError, RuntimeError, ValueError) as error:
            print(f"Telegram connection error: {error}", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
