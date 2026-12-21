"""15 static and protocol-safety release checks for ChessOnline v13.
Run: python verify_15.py
These checks do not replace a live browser game or Telegram production test.
"""
from __future__ import annotations
import ast
from html.parser import HTMLParser
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote, unquote

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "webapp"
passed = 0

def check(number: int, description: str, condition: bool) -> None:
    global passed
    if not condition:
        print(f"[FAIL {number:02d}/15] {description}")
        raise SystemExit(1)
    passed += 1
    print(f"[OK   {number:02d}/15] {description}")

# 1–2: Python syntax.
for idx, filename in ((1, "server.py"), (2, "bot.py")):
    source = (ROOT / filename).read_text(encoding="utf-8")
    ast.parse(source, filename=filename)
    check(idx, f"{filename}: синтаксис Python корректен", True)

# 3: JavaScript syntax via Node.js.
node = subprocess.run(["node", "--check", str(WEB / "app.js")], capture_output=True, text=True)
check(3, "app.js: синтаксис JavaScript корректен (Node --check)", node.returncode == 0)

html = (WEB / "index.html").read_text(encoding="utf-8")
js = (WEB / "app.js").read_text(encoding="utf-8")
server = (ROOT / "server.py").read_text(encoding="utf-8")
bot = (ROOT / "bot.py").read_text(encoding="utf-8")

# 4–8: HTML and asset integrity.
check(4, "страница использует мобильный viewport для Telegram Mini App", 'name="viewport"' in html and "width=device-width" in html)
check(5, "сохранён актуальный v6 hero-текст и приветствие", "Добро пожаловать," in html and "Каждый ход" in html)
local_assets = re.findall(r'(?:src|href)=["\'](/assets/[^"\']+)', html)
asset_paths = [WEB / url.split("/assets/", 1)[1].split("?", 1)[0] for url in local_assets]
check(6, "все локальные CSS/JS-файлы, подключённые HTML, существуют", bool(asset_paths) and all(p.is_file() for p in asset_paths))
check(7, "фоновая шахматная сцена присутствует в пакете", (WEB / "chess-hero.webp").is_file())
class IdParser(HTMLParser):
    def __init__(self): super().__init__(); self.ids=[]
    def handle_starttag(self, tag, attrs):
        self.ids.extend(v for k,v in attrs if k == "id" and v)
parser=IdParser(); parser.feed(html)
check(8, "HTML не содержит повторяющихся id", len(parser.ids) == len(set(parser.ids)))

# 9: all statically referenced $() ids exist or are deliberately injected by JS.
html_ids = set(parser.ids)
js_ids = set(re.findall(r"\$\(['\"]([^'\"]+)['\"]\)", js))
dynamic_ids = {"modalAddFriend", "pieceSkins", "resultAnalysisBtn", "resultHomeBtn", "resultRematchBtn", "resultReplayBtn"}
check(9, "JS-ссылки на элементы интерфейса существуют или создаются динамически", (js_ids - html_ids).issubset(dynamic_ids))

# 10–12: fix for Cyrillic header and auth flow.
node_header_test = subprocess.run(["node", "-e", "const v=encodeURIComponent('Муслим Chess'); const h=new Headers({'X-Dev-Name':v}); if(h.get('X-Dev-Name')!==v) process.exit(1);"], capture_output=True, text=True)
check(10, "Fetch Headers принимает русское имя после URL-кодирования", node_header_test.returncode == 0 and "'X-Dev-Name'] = encodeURIComponent(devName())" in js)
encoded = quote("Муслим Chess", safe="~()*!.'-")
check(11, "UTF-8 имя успешно восстанавливается сервером после URL-кодирования", unquote(encoded) == "Муслим Chess")
check(12, "сервер декодирует X-Dev-Name до создания тестового пользователя", "dev_name = unquote(raw_dev_name)" in server and "from urllib.parse import parse_qsl, quote, unquote" in server)

# 13–15: key computer opponent, legal move and Telegram configuration paths.
check(13, "обработчик создания партии передаёт выбранный режим в фабрику игры", '@app.post("/api/games")' in server and 'create_game_instance(body.mode, body.level, player, None, body.time_control)' in server and 'Literal["friend", "bot", "online"]' in server)
check(14, "после хода белых сервер запускает ответ компьютера чёрными", "should_bot_move = game.mode == \"bot\"" in server and "await make_bot_move(game)" in server and "move not in game.board.legal_moves" in server)
check(15, "Telegram-бот требует BOT_TOKEN и публичный HTTPS WEBAPP_URL", 'if not TOKEN:' in bot and 'if not WEBAPP_URL.startswith("https://"):' in bot)

print(f"\nРезультат: {passed}/15 проверок пройдены.")
