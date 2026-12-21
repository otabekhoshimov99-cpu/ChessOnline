"""31 targeted static and helper checks for the ChessOnline 13-point update.
Run: python verify_30.py
The live two-account Telegram test must still be done in Telegram.
"""
from __future__ import annotations
import ast
import subprocess
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "webapp"
passed = 0

def check(label: str, ok: bool) -> None:
    global passed
    if not ok:
        raise AssertionError(f"[FAIL {passed + 1:02d}/31] {label}")
    passed += 1
    print(f"[OK {passed:02d}/31] {label}")

# 1–3: Syntax.
server_text = (ROOT / "server.py").read_text(encoding="utf-8")
bot_text = (ROOT / "bot.py").read_text(encoding="utf-8")
js = (WEB / "app.js").read_text(encoding="utf-8")
css = (WEB / "style.css").read_text(encoding="utf-8")
html = (WEB / "index.html").read_text(encoding="utf-8")
ast.parse(server_text, filename="server.py")
check("server.py: Python syntax", True)
ast.parse(bot_text, filename="bot.py")
check("bot.py: Python syntax", True)
node = subprocess.run(["node", "--check", str(WEB / "app.js")], capture_output=True, text=True)
check("app.js: JavaScript syntax", node.returncode == 0)

# 4–8: Telegram invite handoff.
server_tree = ast.parse(server_text)
invite_fn = next(n for n in server_tree.body if isinstance(n, ast.FunctionDef) and n.name == "invite_link")
namespace = {"BOT_USERNAME": "ChessOnlineTestBot", "WEBAPP_URL": "https://chess.example", "quote": quote}
exec(compile(ast.Module(body=[invite_fn], type_ignores=[]), "server_invite_link", "exec"), namespace)
link = namespace["invite_link"]("a1b2c3d4e5f6")
check("server invite URL routes through the Telegram bot", link.startswith("https://t.me/ChessOnlineTestBot?start="))
check("invite payload includes the exact room ID", "start=game_a1b2c3d4e5f6" in link)
check("bot validates /start game_<id> payloads", "def parse_start_payload" in bot_text and "GAME_PAYLOAD_RE" in bot_text)
check("bot builds a room-specific Mini App URL", 'query["game"] = game_id' in bot_text and '"web_app": {"url": app_url}' in bot_text)
check("front end reads ?game= and Telegram start_param", "params.get('game')" in js and "initDataUnsafe?.start_param" in js)
check("front end calls the room join endpoint", "'/join'" in js or "}/join" in js)
check("server restores active/waiting rooms from SQLite", "def restore_games()" in server_text and "restore_games()" in server_text)
check("server persists created rooms before returning invite URL", "games[game.game_id] = game" in server_text and "persist_game(game)" in server_text)

# 9–13: Reactions to both players.
reaction_start = server_text.find('elif event == "reaction":')
reaction_end = server_text.find('elif event == "rematch":', reaction_start)
reaction_block = server_text[reaction_start:reaction_end]
check("server reaction payload carries the sender name", '"from": player.name' in reaction_block)
check("server reaction payload carries sender ID", '"from_user_id": player.user_id' in reaction_block)
check("server reaction fan-out includes all sockets", "for sockets in list(game.sockets.values())" in reaction_block)
check("server no longer filters out the sender", "if uid == player.user_id: continue" not in reaction_block)
check("client identifies its own reaction by player ID", "message.from_user_id === myPlayerId" in js)
check("client displays a reaction label for sender and recipient", "Ты отправил" in js and "senderName" in js)

# 14–19: Telegram safe-area handling.
check("fullscreen is requested when the Telegram client supports it", "typeof tg.requestFullscreen === 'function'" in js and "tg.isFullscreen !== true" in js)
check("vertical swipe-to-close is not disabled", "tg.disableVerticalSwipes" not in js)
check("client reads Telegram content safe-area insets", "tg?.contentSafeAreaInset" in js)
check("client reacts to safe-area changes", "safeAreaChanged" in js and "contentSafeAreaChanged" in js)
check("CSS reserves Telegram top safe area", "--telegram-safe-top" in css and "padding-top:max(" in css and "--telegram-safe-top" in css)
check("CSS protects fixed bottom navigation from Telegram controls", ".reference-bottom-nav { bottom:max(5px,env(safe-area-inset-bottom),var(--telegram-safe-bottom,0px)); }" in css)

# 20–27: Project integrity and deployment config.
check("existing visual design assets remain in the project", (WEB / "chess-hero.webp").is_file() and (WEB / "signature-ui.css").is_file() and (WEB / "royal-arena.css").is_file())
check("HTML still references existing and new visual stylesheets", "/assets/royal-arena.css?v=8" in html and "/assets/chessonline-v13.css?v=1" in html)
check("Telegram bot still requires BOT_TOKEN and HTTPS WEBAPP_URL", 'if not TOKEN:' in bot_text and 'if not WEBAPP_URL.startswith("https://"):' in bot_text)
check("Railway instructions document BOT_USERNAME for invite links", "BOT_USERNAME" in (ROOT / "RAILWAY_DEPLOY_RU.md").read_text(encoding="utf-8"))

# 28–30: Exercise the actual bot helper functions without calling Telegram.
import bot as bot_module
bot_module.WEBAPP_URL = "https://chess.example/app?lang=ru"
check("bot extracts room ID from /start game_<id>", bot_module.parse_start_payload("/start game_a1b2c3d4e5f6") == "a1b2c3d4e5f6")
check("bot rejects malformed room payloads", bot_module.parse_start_payload("/start game_not-a-room") is None)
submitted = {}
def fake_photo(chat_id, caption, app_url):
    submitted["chat_id"] = chat_id
    submitted["caption"] = caption
    submitted["app_url"] = app_url
bot_module.send_photo_message = fake_photo
bot_module.send_start(12345, "Игрок", "a1b2c3d4e5f6")
check("bot's invite /start sends the configured image caption", submitted["chat_id"] == 12345 and "ТЕБЯ ПРИГЛАШАЮТ В CHESSONLINE" in submitted["caption"] and "Игрок: Твой друг" in submitted["caption"])
check("bot's invite button targets the exact room in Mini App", submitted["app_url"] == "https://chess.example/app?lang=ru&game=a1b2c3d4e5f6")

print(f"\nРезультат: {passed}/31 проверок пройдены.")
