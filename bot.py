"""Telegram entry bot for ChessOnline; uses only the Python standard library."""
from __future__ import annotations

import json
import os
from pathlib import Path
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
INTERNAL_API_SECRET = os.getenv("INTERNAL_API_SECRET", "").strip()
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


def send_photo_message(chat_id: int, caption: str, app_url: str) -> None:
    photo_path = Path(__file__).resolve().parent / "webapp" / "chessonline_invite.jpg"
    if not photo_path.is_file():
        raise FileNotFoundError(f"Не найдена фотография приглашения: {photo_path}")
    boundary = "----ChessOnlineBotBoundary7MA4YWxkTrZu0gW"
    chunks: list[bytes] = []
    def field(name: str, value: str) -> None:
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8"))
    field("chat_id", str(chat_id))
    field("caption", caption)
    keyboard = {"inline_keyboard": [[{"text": "♟ ПРИНЯТЬ ВЫЗОВ", "web_app": {"url": app_url}}]]}
    field("reply_markup", json.dumps(keyboard, ensure_ascii=False))
    chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"chessonline_invite.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".encode())
    chunks.append(photo_path.read_bytes())
    chunks.append(f"\r\n--{boundary}--\r\n".encode())
    request = urllib.request.Request(
        f"{API}/sendPhoto", data=b"".join(chunks),
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST",
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(result.get("description", "Telegram sendPhoto error"))


def call_internal_api(path: str, payload: dict, timeout: int = 7) -> dict:
    if not WEBAPP_URL.startswith("https://"):
        raise RuntimeError("WEBAPP_URL must be a public HTTPS URL")
    if not INTERNAL_API_SECRET:
        raise RuntimeError("INTERNAL_API_SECRET is not configured for the bot")
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        f"{WEBAPP_URL}{path}", data=data,
        headers={"Content-Type": "application/json", "X-Internal-Token": INTERNAL_API_SECRET},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not isinstance(result, dict):
        raise RuntimeError("Invalid internal API response")
    return result


def handle_pre_checkout(query: dict) -> None:
    query_id = str(query.get("id", ""))
    user_id = str((query.get("from") or {}).get("id", ""))
    payload = str(query.get("invoice_payload", ""))
    accepted = False
    error_message = "Не удалось проверить заказ. Создай новый счёт в ChessOnline."
    try:
        validation = call_internal_api(
            "/api/internal/hints/precheckout",
            {
                "payload": payload,
                "user_id": user_id,
                "currency": str(query.get("currency", "")),
                "total_amount": int(query.get("total_amount", 0)),
            },
            timeout=4,
        )
        accepted = validation.get("ok") is True
        if not accepted:
            error_message = str(validation.get("error_message") or error_message)
    except Exception as error:
        print(f"Pre-checkout validation failed: {error}", flush=True)
    telegram_call(
        "answerPreCheckoutQuery",
        {"pre_checkout_query_id": query_id, "ok": accepted, **({} if accepted else {"error_message": error_message[:200]})},
        timeout=4,
    )


def handle_successful_payment(message: dict) -> None:
    payment = message.get("successful_payment") or {}
    user = message.get("from") or {}
    user_id = str(user.get("id", ""))
    payload = str(payment.get("invoice_payload", ""))
    if not user_id or not payload:
        raise RuntimeError("Successful payment update is missing user or invoice payload")
    result = call_internal_api(
        "/api/internal/hints/complete",
        {
            "payload": payload,
            "user_id": user_id,
            "currency": str(payment.get("currency", "")),
            "total_amount": int(payment.get("total_amount", 0)),
            "telegram_payment_charge_id": str(payment.get("telegram_payment_charge_id", "")),
        },
        timeout=10,
    )
    chat_id = int((message.get("chat") or {}).get("id", user_id))
    telegram_call(
        "sendMessage",
        {"chat_id": chat_id, "text": "✅ Оплата прошла! На твой аккаунт ChessOnline добавлены 3 подсказки. Возвращайся в игру."},
        timeout=10,
    )
    print(f"Stars hint pack delivered for Telegram user {user_id}: {result.get('status')}", flush=True)


def send_start(chat_id: int, first_name: str = "", game_id: str | None = None) -> None:
    greeting = f", {first_name}" if first_name else ""
    app_url = build_webapp_url(game_id)
    if game_id:
        caption = (
            "♟ ТЕБЯ ПРИГЛАШАЮТ В CHESSONLINE!\n\n"
            "⚔️ Твой друг бросает тебе шахматный вызов!\n"
            "Готов проверить свои навыки и побороться за победу? 🔥\n\n"
            "👑 Игрок: Твой друг\n♟ Режим: Игра с другом"
        )
        send_photo_message(chat_id, caption, app_url)
        return
    text = (
        f"Привет{greeting}! ♟\n\n"
        "Добро пожаловать в ChessOnline. Играй с друзьями, находи соперников "
        "и развивай свой шахматный рейтинг."
    )
    keyboard = {"inline_keyboard": [[{"text": "♟ Открыть ChessOnline", "web_app": {"url": app_url}}]]}
    telegram_call("sendMessage", {"chat_id": chat_id, "text": text, "reply_markup": keyboard}, timeout=15)


def main() -> None:
    if not TOKEN:
        raise SystemExit("Заполни BOT_TOKEN в переменных Railway")
    if not WEBAPP_URL.startswith("https://"):
        raise SystemExit("В переменной WEBAPP_URL укажи публичный HTTPS адрес")
    if not INTERNAL_API_SECRET:
        raise SystemExit("Задай INTERNAL_API_SECRET одинаковым значением в web и bot Railway services")

    # Long polling and webhook cannot be active simultaneously.
    telegram_call("deleteWebhook", {"drop_pending_updates": False}, timeout=15)
    offset = 0
    print("ChessOnline bot is running (invites + Telegram Stars payments). Stop with Ctrl+C.", flush=True)
    while True:
        retry_update = False
        try:
            result = telegram_call(
                "getUpdates",
                {"offset": offset, "timeout": 45, "allowed_updates": ["message", "pre_checkout_query"]},
                timeout=55,
            )
            for update in result.get("result", []):
                update_id = int(update.get("update_id", 0))
                try:
                    pre_checkout = update.get("pre_checkout_query")
                    if pre_checkout:
                        handle_pre_checkout(pre_checkout)
                    else:
                        message = update.get("message") or {}
                        chat = message.get("chat") or {}
                        if chat.get("type") == "private":
                            if message.get("successful_payment"):
                                handle_successful_payment(message)
                            else:
                                command_text = str(message.get("text", "")).strip()
                                command = command_text.split(maxsplit=1)[0].split("@", 1)[0] if command_text else ""
                                if command in {"/start", "/help"}:
                                    user = message.get("from") or {}
                                    game_id = parse_start_payload(command_text)
                                    send_start(int(chat["id"]), str(user.get("first_name", "")), game_id)
                    # Advance only after the update has been handled. Payment delivery is
                    # idempotent by telegram_payment_charge_id, so a failed network call retries safely.
                    offset = max(offset, update_id + 1)
                except Exception as error:
                    print(f"Update {update_id} processing failed; will retry: {error}", flush=True)
                    retry_update = True
                    break
            if retry_update:
                time.sleep(3)
        except KeyboardInterrupt:
            break
        except (urllib.error.URLError, TimeoutError, RuntimeError, ValueError) as error:
            print(f"Telegram connection error: {error}", flush=True)
            time.sleep(3)


if __name__ == "__main__":
    main()
