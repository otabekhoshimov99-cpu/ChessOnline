"""Targeted static and helper checks for ChessOnline v6.8.
Run from the extracted project root: python verify_v6_8.py
A real two-account Telegram test is still required for end-to-end behavior.
"""
from __future__ import annotations
import ast
import re
import subprocess
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "webapp"
SERVER = (ROOT / "server.py").read_text(encoding="utf-8")
BOT = (ROOT / "bot.py").read_text(encoding="utf-8")
JS = (WEB / "app.js").read_text(encoding="utf-8")
HTML = (WEB / "index.html").read_text(encoding="utf-8")
CSS = (WEB / "style.css").read_text(encoding="utf-8")
passed = 0

def check(label: str, ok: bool) -> None:
    global passed
    if not ok:
        raise SystemExit(f"[FAIL {passed + 1:02d}/21] {label}")
    passed += 1
    print(f"[OK   {passed:02d}/21] {label}")

# Python and JavaScript syntax.
ast.parse(SERVER, filename="server.py")
check("server.py компилируется синтаксически", True)
ast.parse(BOT, filename="bot.py")
check("bot.py компилируется синтаксически", True)
node = subprocess.run(["node", "--check", str(WEB / "app.js")], capture_output=True, text=True)
check("app.js проходит Node.js --check", node.returncode == 0)

# Both capture trays.
class IdParser(HTMLParser):
    def __init__(self):
        super().__init__(); self.ids = []
    def handle_starttag(self, tag, attrs):
        self.ids.extend(value for key, value in attrs if key == "id" and value)
parser = IdParser(); parser.feed(HTML)
ids = set(parser.ids)
check("HTML содержит лоток и контейнер твоих захватов", {"capturedTray", "capturedItems"}.issubset(ids))
check("HTML содержит отдельный лоток захватов соперника", {"opponentCapturedTray", "opponentCapturedItems"}.issubset(ids))
check("ID элементов HTML не повторяются", len(parser.ids) == len(set(parser.ids)))
check("JS рассчитывает захваты обоих цветов по истории ходов", "capturedPiecesForPlayer(state.history || [], myColor)" in JS and "capturedPiecesForPlayer(state.history || [], opponentColor)" in JS)
check("JS корректно считает взятие на проходе", "to[0] + from[1]" in JS)
check("JS учитывает превращение пешки", "uci[4]?.toLowerCase()" in JS and "['q','r','b','n']" in JS)
check("JS выводит изображения и количество фигур в обоих лотках", "entry.items.innerHTML" in JS and "entry.counts[kind]" in JS and "captured-token" in JS)

# Safe area and viewport.
check("Telegram fullscreen запрашивается только при наличии метода и необходимости", "typeof tg.requestFullscreen === 'function'" in JS and "tg.isFullscreen !== true" in JS)
check("Высота пересчитывается по viewport и stable viewport", "tg?.viewportHeight || tg?.viewportStableHeight" in JS)
check("Слушаются изменения safe area и fullscreen", all(x in JS for x in ("safeAreaChanged", "contentSafeAreaChanged", "fullscreenChanged")))
check("CSS учитывает Telegram content/device safe area сверху", "--telegram-safe-top" in CSS and "env(safe-area-inset-top)" in CSS)
check("CSS учитывает Telegram safe area снизу", "--telegram-safe-bottom" in CSS and ".reference-bottom-nav" in CSS)
check("Desktop app shell растягивается на ширину окна", "@media (min-width:761px)" in CSS and "#appShell { width:100%; max-width:none; }" in CSS)

# Cache invalidation and existing invite/reaction plumbing.
check("HTML запрашивает обновлённый CSS v13", 'href="/assets/style.css?v=13"' in HTML)
check("HTML запрашивает обновлённый JS v13", 'src="/assets/app.js?v=13"' in HTML)
check("Приглашение сохраняет ID комнаты через Telegram deep link", 'start_payload = "game_" + game_id' in SERVER and "start=" in SERVER)
check("Бот формирует Web App URL с ID приглашённой комнаты", 'query["game"] = game_id' in BOT and '"web_app": {"url": app_url}' in BOT)
reaction_start = SERVER.find('elif event == "reaction":')
reaction_end = SERVER.find('elif event == "rematch":', reaction_start)
reaction_block = SERVER[reaction_start:reaction_end]
check("Реакции рассылаются всем сокетам комнаты, включая автора", "for sockets in list(game.sockets.values())" in reaction_block and "from_user_id" in reaction_block and "if uid == player.user_id: continue" not in reaction_block)

print(f"\nРезультат: {passed}/21 проверок пройдены.")
