from pathlib import Path
import ast
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
server_path = ROOT / "server.py"
app_path = ROOT / "webapp" / "app.js"
bot_path = ROOT / "bot.py"
server = server_path.read_text(encoding="utf-8")
app = app_path.read_text(encoding="utf-8") if app_path.exists() else ""
bot = bot_path.read_text(encoding="utf-8") if bot_path.exists() else ""

checks = []
def check(label, condition):
    checks.append((label, bool(condition)))

try:
    ast.parse(server)
    check("Python-сервер синтаксически корректен", True)
except SyntaxError:
    check("Python-сервер синтаксически корректен", False)

if app_path.exists():
    node = subprocess.run(["node", "--check", str(app_path)], capture_output=True, text=True)
    check("JavaScript интерфейса проходит Node.js --check", node.returncode == 0)
else:
    check("JavaScript интерфейса присутствует в установленном проекте", False)

check("Для BOT_USERNAME проверяется корректный Telegram username", 're.fullmatch(r"[A-Za-z0-9_]{5,32}"' in server)
check("Если BOT_USERNAME не задан, используется ChessOnline_Play_bot", 'else "ChessOnline_Play_bot"' in server)
check("Приглашение больше не отправляет пользователя на WEBAPP_URL в браузере", 'return f"{WEBAPP_URL}/?game=' not in server and 'return f"/?game=' not in server)
check("Обычная ссылка Telegram передаёт game_<id> через /start", 'https://t.me/{BOT_USERNAME}?start={quote(start_payload)}' in server)
check("Поддерживается прямой Mini App link при заданном WEBAPP_SHORT_NAME", 'https://t.me/{BOT_USERNAME}/{WEBAPP_SHORT_NAME}' in server and 'startapp=' in server)
check("Клиент читает start_param из Telegram Mini App", 'tg?.initDataUnsafe?.start_param' in app)
check("Клиент поддерживает параметр tgWebAppStartParam/startapp", "params.get('tgWebAppStartParam')" in app and "params.get('startapp')" in app)
check("Клиент извлекает game ID из game_<id>", "start.startsWith('game_')" in app)
check("bot.py принимает /start game_<12 hex>", bool(bot and 'GAME_PAYLOAD_RE' in bot and 'game_' in bot and 'send_start' in bot))

for i, (label, ok) in enumerate(checks, 1):
    print(f"[{'OK' if ok else 'FAIL'} {i:02d}/{len(checks):02d}] {label}")
print(f"\nРезультат: {sum(ok for _, ok in checks)}/{len(checks)} проверок пройдено.")
sys.exit(0 if all(ok for _, ok in checks) else 1)
