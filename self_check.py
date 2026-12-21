"""Run after installing requirements: python self_check.py"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

# Isolate checks from the real application database and avoid requiring Telegram credentials.
_temp_dir = tempfile.TemporaryDirectory(prefix="chessonline-check-")
os.environ["DATABASE_PATH"] = str(Path(_temp_dir.name) / "check.db")
os.environ["DEV_MODE"] = "true"

import chess
import server


def require(condition: bool, message: str) -> None:
    if not condition:
        raise RuntimeError(f"CHECK FAILED: {message}")
    print(f"[OK] {message}")


def main() -> None:
    board = chess.Board()
    require(board.is_valid(), "Начальная шахматная позиция корректна")
    require(board.legal_moves.count() == 20, "В начальной позиции 20 легальных ходов")
    board.push_uci("e2e4")
    board.push_uci("e7e5")
    board.push_uci("g1f3")
    require(board.fullmove_number == 2, "Ходы сохраняются в правильном порядке")
    require(board.san(chess.Move.from_uci("b8c6")) == "Nc6", "Преобразование хода в шахматную нотацию работает")

    server.init_db()
    require(server.rank_for_rating(900) == "Бронза", "Звание Бронза рассчитывается правильно")
    require(server.rank_for_rating(1200) == "Серебро", "Звание Серебро рассчитывается правильно")
    require(server.rank_for_rating(1600) == "Золото", "Звание Золото рассчитывается правильно")
    require(server.rank_for_rating(2000) == "Мастер", "Звание Мастер рассчитывается правильно")
    require(server.rank_for_rating(2300) == "Гроссмейстер", "Звание Гроссмейстер рассчитывается правильно")
    require(server.xp_level(0) == 1 and server.xp_level(100) == 2, "Уровень игрока рассчитывается по опыту")

    for level in ("beginner", "medium", "expert"):
        move = server.choose_bot_move(chess.Board(), level)
        require(move in chess.Board().legal_moves, f"Компьютер выбирает легальный ход: {level}")

    search_board = chess.Board()
    search_fen = search_board.fen()
    server.choose_bot_move(search_board, "expert")
    require(search_board.fen() == search_fen, "Поиск лучшего хода не изменяет исходную позицию")

    with server.db() as conn:
        columns = {row["name"] for row in conn.execute("PRAGMA table_info(players)").fetchall()}
    require({"avatar_style", "avatar_frame"}.issubset(columns), "Поля аватара и рамки профиля созданы")
    profile_style = server.ProfileUpdate(avatar_style="♛", avatar_frame="emerald")
    require(profile_style.avatar_style == "♛" and profile_style.avatar_frame == "emerald", "Настройки аватара и рамки проходят валидацию")

    require((Path(__file__).parent / "webapp" / "index.html").is_file(), "HTML интерфейс существует")
    require((Path(__file__).parent / "webapp" / "style.css").is_file(), "CSS оформление существует")
    require((Path(__file__).parent / "webapp" / "app.js").is_file(), "JavaScript логика существует")
    require((Path(__file__).parent / "bot.py").is_file(), "Telegram-бот существует")
    html = (Path(__file__).parent / "webapp" / "index.html").read_text(encoding="utf-8")
    script = (Path(__file__).parent / "webapp" / "app.js").read_text(encoding="utf-8")
    require(html.count('data-theme="') == 3 and all(f'data-theme="{name}"' in html for name in ("royal", "emerald", "rose")), "Доступны ровно три согласованные темы доски")
    require('id="pieceColorChoices"' in html and all(f'data-piece-colors="{name}"' in html for name in ("classic", "red-green", "blue-red")), "Доступны три набора цветов фигур")
    require('id="resultModal"' in html and 'id="analysisModal"' in html, "Экраны результата и анализа добавлены")
    require("dispatchNotification" in script and "openResultExperience" in script, "Уведомления и экран результата подключены")
    print("\nChessOnline self-check completed successfully.")


if __name__ == "__main__":
    try:
        main()
    finally:
        _temp_dir.cleanup()
