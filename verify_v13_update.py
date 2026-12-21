"""Static contract checks for the ChessOnline 13-point update.
These checks validate source wiring; final Telegram/Railway E2E tests are still required.
Run: python verify_v13_update.py
"""
from pathlib import Path
from hashlib import sha256
from html.parser import HTMLParser

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "webapp"
HTML = (WEB / "index.html").read_text(encoding="utf-8")
JS = (WEB / "app.js").read_text(encoding="utf-8")
CSS = (WEB / "chessonline-v13.css").read_text(encoding="utf-8")
SERVER = (ROOT / "server.py").read_text(encoding="utf-8")
BOT = (ROOT / "bot.py").read_text(encoding="utf-8")
passed = 0

def check(label: str, ok: bool) -> None:
    global passed
    if not ok:
        raise SystemExit(f"[FAIL {passed + 1:02d}/14] {label}")
    passed += 1
    print(f"[OK   {passed:02d}/14] {label}")

# Only the three agreed board themes remain.
themes = ["royal", "emerald", "rose"]
check("В настройках оставлены ровно три темы доски", all(f'data-theme=\"{name}\"' in HTML for name in themes) and HTML.count('data-theme=') == 3)
# Three piece color sets are available and persisted.
color_modes = ["classic", "red-green", "blue-red"]
check("Есть три набора цветов фигур", all(f'data-piece-colors=\"{name}\"' in HTML for name in color_modes) and HTML.count('data-piece-colors=') == 3)
check("Цвет фигур сохраняется и применяется к изображениям фигур", "chess_piece_colors" in JS and "dataset.pieceColors" in JS and "data-piece-colors" in JS and "data-piece-colors" in HTML)
# The startup null-reference on a non-existent legacy selector is prevented.
check("Обработчик отсутствующего старого блока фигур больше не ломает запуск", "$('pieceSkins')?.querySelectorAll" in JS)
# Exactly three difficulty levels and the existing four modes remain.
check("Оставлены ровно три уровня сложности", all(f'data-level=\"{level}\"' in HTML for level in ("beginner", "medium", "expert")) and HTML.count('data-level=') == 3)
check("Существующие кнопки режимов сохранены", all(x in HTML for x in ("homeOnlineBtn", "homeFriendBtn", "homeBotBtn", "playOnlineBtn", "createFriendBtn", "openBotBtn")))
# All ten reactions are wired both client- and server-side.
reactions = ["😂", "🔥", "😎", "😮", "😢", "👏", "❤️", "😈", "🤯", "🏆"]
check("В интерфейсе ровно десять согласованных реакций", all(f'data-emoji=\"{emoji}\"' in HTML for emoji in reactions) and HTML.count('data-emoji=') == 10)
check("Сервер принимает все десять реакций", all(f'\"{emoji}\"' in SERVER for emoji in reactions))
# Waiting invite can be cancelled and old code is rejected server-side.
check("Добавлена отмена приглашения до входа друга", "@app.delete(\"/api/games/{game_id}/invite\")" in SERVER and "cancelInviteBtn" in HTML and "cancelInviteAndLeaveGame" in JS)
check("Старая отменённая ссылка отклоняется сервером", 'game.status == "cancelled"' in SERVER and "410" in SERVER)
# Active games can be resumed and clocks pause on a disconnect.
check("Добавлен поиск незавершённой партии при повторном входе", '@app.get(\"/api/games/active\")' in SERVER and "api('/api/games/active')" in JS)
check("Партия и часы приостанавливаются при отключении", 'and not game.disconnects' in SERVER and 'game.disconnects[player.user_id] = time.time()' in SERVER and "state.is_paused" in JS and "!gameState.is_paused" in JS)
# Photo invitation uses the user's provided source image and Telegram sendPhoto.
check("Приглашение отправляет фото и кнопку принятия вызова", "sendPhoto" in BOT and "ПРИНЯТЬ ВЫЗОВ" in BOT and "sendPhoto" in SERVER and "ПРИНЯТЬ ВЫЗОВ" in SERVER)
source = WEB / "chessonline_invite_source.webp"
check("Исходная фотография пользователя сохранена в пакете", source.is_file() and source.stat().st_size > 10000)
print(f"\nРезультат: {passed}/14 проверок пройдены.")
