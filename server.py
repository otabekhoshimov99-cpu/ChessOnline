from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import random
import re
import sqlite3
import time
import uuid
import urllib.error
import urllib.request
from contextlib import contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib.parse import parse_qsl, quote, unquote

import chess
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

load_dotenv()
ROOT = Path(__file__).resolve().parent
WEB_DIR = ROOT / "webapp"
DB_PATH = Path(os.getenv("DATABASE_PATH", str(ROOT / "chessonline.db")))
BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
INTERNAL_API_SECRET = os.getenv("INTERNAL_API_SECRET", "").strip()
HINT_FREE_LIMIT = 3
HINT_WINDOW_SECONDS = 24 * 60 * 60
HINT_PACK_SIZE = 3
HINT_PACK_STARS = 10
HINT_ORDER_TTL_SECONDS = 60 * 60
# Use the known bot username as a safe fallback. Without this, invite_link()
# used to fall back to WEBAPP_URL/?game=..., which opens the site in a browser
# instead of routing the invite through Telegram.
_configured_bot_username = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
BOT_USERNAME = (
    _configured_bot_username
    if re.fullmatch(r"[A-Za-z0-9_]{5,32}", _configured_bot_username)
    else "ChessOnline_Play_bot"
)
WEBAPP_SHORT_NAME = os.getenv("WEBAPP_SHORT_NAME", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
DEFAULT_DEV_MODE = "false" if os.getenv("APP_ENV", "development").lower() in {"production", "prod"} or os.getenv("RAILWAY_ENVIRONMENT") else "true"
DEV_MODE = os.getenv("DEV_MODE", DEFAULT_DEV_MODE).lower() in {"1", "true", "yes", "on"}
AUTH_MAX_AGE = max(60, int(os.getenv("AUTH_MAX_AGE_SECONDS", "86400")))
DISCONNECT_GRACE_SECONDS = max(15, int(os.getenv("DISCONNECT_GRACE_SECONDS", "60")))
ALLOWED_REACTIONS = {"😂", "🔥", "😎", "😮", "😢", "👏", "❤️", "😈", "🤯", "🏆"}
TIME_CONTROLS = {1, 3, 5, 10, 15, 30}
ARENA_LEVELS = [
    # Arena clock belongs only to the human player; the bot has no clock.
    {"number": 1, "id": "arena_1", "name": "Новичок", "description": "Первый соперник для разминки", "reward": 5, "icon": "♟", "time_control": 12},
    {"number": 2, "id": "arena_2", "name": "Лёгкий", "description": "Начинает видеть простые угрозы", "reward": 5, "icon": "♟", "time_control": 11},
    {"number": 3, "id": "arena_3", "name": "Ученик", "description": "Уже замечает тактические возможности", "reward": 10, "icon": "♞", "time_control": 10},
    {"number": 4, "id": "arena_4", "name": "Средний", "description": "Развивает фигуры и защищается", "reward": 10, "icon": "♞", "time_control": 9},
    {"number": 5, "id": "arena_5", "name": "Тактик", "description": "Ищет комбинации и выгодные размены", "reward": 15, "icon": "♜", "time_control": 8},
    {"number": 6, "id": "arena_6", "name": "Сильный", "description": "Стабильно просчитывает варианты", "reward": 15, "icon": "♜", "time_control": 7},
    {"number": 7, "id": "arena_7", "name": "Мастер", "description": "Сильный тактический соперник", "reward": 25, "icon": "♛", "time_control": 6},
    {"number": 8, "id": "arena_8", "name": "Эксперт", "description": "Очень сложный соперник", "reward": 30, "icon": "♛", "time_control": 5},
    {"number": 9, "id": "arena_9", "name": "Гроссмейстер", "description": "Почти не прощает ошибок", "reward": 40, "icon": "♚", "time_control": 4},
    {"number": 10, "id": "arena_10", "name": "Невозможный", "description": "Самый сильный уровень арены", "reward": 50, "icon": "👑", "time_control": 3},
]
ARENA_LEVEL_BY_ID = {item["id"]: item for item in ARENA_LEVELS}

app = FastAPI(title="ChessOnline Mini App", version="2.4.0")
app.mount("/assets", StaticFiles(directory=WEB_DIR), name="assets")

PIECE_VALUES = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 335, chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 20000}
MATE_SCORE = 100000


@contextmanager
def db():
    conn = sqlite3.connect(DB_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys=ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with db() as conn:
        conn.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS players (
            user_id TEXT PRIMARY KEY, name TEXT NOT NULL, username TEXT DEFAULT '', avatar_url TEXT DEFAULT '',
            country_code TEXT DEFAULT '', rating INTEGER NOT NULL DEFAULT 1200, xp INTEGER NOT NULL DEFAULT 0,
            level INTEGER NOT NULL DEFAULT 1, wins INTEGER NOT NULL DEFAULT 0, losses INTEGER NOT NULL DEFAULT 0,
            draws INTEGER NOT NULL DEFAULT 0, win_streak INTEGER NOT NULL DEFAULT 0, best_streak INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'Свободен', last_seen REAL NOT NULL DEFAULT 0, created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS friends (
            user_id TEXT NOT NULL, friend_id TEXT NOT NULL, status TEXT NOT NULL,
            created_at REAL NOT NULL, PRIMARY KEY(user_id, friend_id)
        );
        CREATE TABLE IF NOT EXISTS rating_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, delta INTEGER NOT NULL,
            rating_after INTEGER NOT NULL, created_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS matches (
            match_id TEXT NOT NULL, user_id TEXT NOT NULL, opponent_id TEXT NOT NULL, opponent_name TEXT NOT NULL,
            mode TEXT NOT NULL, result TEXT NOT NULL, my_color TEXT NOT NULL, rating_delta INTEGER NOT NULL DEFAULT 0,
            duration_seconds INTEGER NOT NULL DEFAULT 0, history_json TEXT NOT NULL, created_at REAL NOT NULL,
            PRIMARY KEY(match_id, user_id)
        );
        CREATE TABLE IF NOT EXISTS achievements (
            user_id TEXT NOT NULL, achievement_id TEXT NOT NULL, earned_at REAL NOT NULL,
            PRIMARY KEY(user_id, achievement_id)
        );
        CREATE TABLE IF NOT EXISTS arena_progress (
            user_id TEXT PRIMARY KEY,
            highest_unlocked INTEGER NOT NULL DEFAULT 1, total_wins INTEGER NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS app_migrations (
            migration_key TEXT PRIMARY KEY, applied_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS arena_badges (
            user_id TEXT NOT NULL, level INTEGER NOT NULL, earned_at REAL NOT NULL,
            PRIMARY KEY(user_id, level)
        );
        CREATE TABLE IF NOT EXISTS games (
            game_id TEXT PRIMARY KEY, mode TEXT NOT NULL, level TEXT NOT NULL, white_id TEXT NOT NULL,
            black_id TEXT, status TEXT NOT NULL, result TEXT, fen TEXT NOT NULL, history_json TEXT NOT NULL,
            last_move TEXT, draw_offer_by TEXT, time_control INTEGER NOT NULL DEFAULT 10,
            white_time REAL NOT NULL DEFAULT 600, black_time REAL NOT NULL DEFAULT 600,
            turn_started_at REAL NOT NULL, started_at REAL NOT NULL, updated_at REAL NOT NULL,
            rematch_offer_by TEXT, result_recorded INTEGER NOT NULL DEFAULT 0
        );
        CREATE TABLE IF NOT EXISTS hint_usage (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id TEXT NOT NULL, game_id TEXT NOT NULL,
            source TEXT NOT NULL CHECK(source IN ('free','paid')), used_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_hint_usage_user_time ON hint_usage(user_id,source,used_at DESC);
        CREATE TABLE IF NOT EXISTS hint_wallets (
            user_id TEXT PRIMARY KEY, paid_hints INTEGER NOT NULL DEFAULT 0, updated_at REAL NOT NULL
        );
        CREATE TABLE IF NOT EXISTS hint_orders (
            payload TEXT PRIMARY KEY, user_id TEXT NOT NULL, hints INTEGER NOT NULL DEFAULT 3,
            amount_stars INTEGER NOT NULL DEFAULT 10, status TEXT NOT NULL DEFAULT 'pending',
            created_at REAL NOT NULL, paid_at REAL, telegram_charge_id TEXT UNIQUE
        );
        CREATE INDEX IF NOT EXISTS idx_matches_user_date ON matches(user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_rating_events_date ON rating_events(user_id, created_at DESC);
        CREATE INDEX IF NOT EXISTS idx_players_seen ON players(last_seen DESC);
        """)
        # Safe migrations for profiles created by earlier ChessOnline versions.
        player_columns = {row["name"] for row in conn.execute("PRAGMA table_info(players)").fetchall()}
        if "avatar_style" not in player_columns:
            conn.execute("ALTER TABLE players ADD COLUMN avatar_style TEXT NOT NULL DEFAULT 'auto'")
        if "avatar_frame" not in player_columns:
            conn.execute("ALTER TABLE players ADD COLUMN avatar_frame TEXT NOT NULL DEFAULT 'gold'")

        # One-time migration: move previously accumulated Arena rewards into the
        # existing ChessOnline Elo rating. The legacy column is only read here;
        # new Arena wins never create or update a separate Arena rating.
        migration_key = "arena_rewards_to_global_rating_v1"
        migration_done = conn.execute(
            "SELECT 1 FROM app_migrations WHERE migration_key=?", (migration_key,)
        ).fetchone()
        arena_columns = {row["name"] for row in conn.execute("PRAGMA table_info(arena_progress)").fetchall()}
        if not migration_done:
            if "rating_points" in arena_columns:
                legacy_rows = conn.execute(
                    "SELECT user_id, rating_points, updated_at FROM arena_progress WHERE rating_points > 0"
                ).fetchall()
                for legacy in legacy_rows:
                    user_id = legacy["user_id"]
                    total_legacy_points = int(legacy["rating_points"] or 0)
                    player_row = conn.execute("SELECT rating FROM players WHERE user_id=?", (user_id,)).fetchone()
                    if total_legacy_points <= 0 or not player_row:
                        continue
                    new_rating = int(player_row["rating"]) + total_legacy_points
                    migration_time = time.time()
                    conn.execute("UPDATE players SET rating=? WHERE user_id=?", (new_rating, user_id))
                    conn.execute(
                        "INSERT INTO rating_events(user_id,delta,rating_after,created_at) VALUES(?,?,?,?)",
                        (user_id, total_legacy_points, new_rating, migration_time),
                    )
                    # Clear the legacy value so it cannot be mistaken for a second ladder.
                    conn.execute("UPDATE arena_progress SET rating_points=0 WHERE user_id=?", (user_id,))
            conn.execute(
                "INSERT INTO app_migrations(migration_key,applied_at) VALUES(?,?)",
                (migration_key, time.time()),
            )


@dataclass
class Player:
    user_id: str
    name: str
    username: str = ""
    avatar_url: str = ""
    country_code: str = ""


@dataclass
class Game:
    game_id: str
    mode: Literal["friend", "bot", "online", "arena"]
    level: str
    board: chess.Board
    white: Player
    black: Player | None = None
    status: str = "waiting"
    result: str | None = None
    last_move: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    sockets: dict[str, set[WebSocket]] = field(default_factory=dict)
    draw_offer_by: str | None = None
    time_control: int = 10
    white_time: float = 600
    black_time: float = 600
    turn_started_at: float = field(default_factory=time.time)
    started_at: float = field(default_factory=time.time)
    disconnects: dict[str, float] = field(default_factory=dict)
    rematch_offer_by: str | None = None
    result_recorded: bool = False
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def player_color(self, user_id: str) -> chess.Color | None:
        if self.white.user_id == user_id:
            return chess.WHITE
        if self.black and self.black.user_id == user_id:
            return chess.BLACK
        return None

    def player(self, color: chess.Color) -> Player | None:
        return self.white if color == chess.WHITE else self.black


games: dict[str, Game] = {}
timer_tasks: dict[str, asyncio.Task] = {}
match_queue: dict[str, dict[str, Any]] = {}
match_found: dict[str, str] = {}
matchmaking_lock = asyncio.Lock()
MATCHMAKING_TIMEOUT_SECONDS = 180


class CreateGameBody(BaseModel):
    mode: Literal["friend", "bot", "arena"] = "friend"
    level: str = "medium"
    time_control: int = Field(default=10, ge=1, le=30)


class ProfileUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=32)
    status: Literal["Свободен", "Играю", "Не беспокоить"] | None = None
    country_code: str | None = Field(default=None, max_length=2)
    avatar_style: Literal["auto", "♙", "♞", "♛", "🦊", "🐺", "👑"] | None = None
    avatar_frame: Literal["gold", "blue", "emerald", "crimson", "none"] | None = None


class FriendRequest(BaseModel):
    user_id: str = Field(min_length=1, max_length=100)


class MatchmakingBody(BaseModel):
    # None means any time control.
    time_control: int | None = Field(default=10, ge=1, le=30)


class HintPaymentPreCheckoutBody(BaseModel):
    payload: str = Field(min_length=8, max_length=128)
    user_id: str = Field(min_length=1, max_length=100)
    currency: str = Field(min_length=3, max_length=3)
    total_amount: int = Field(ge=1, le=100000)


class HintPaymentCompleteBody(HintPaymentPreCheckoutBody):
    telegram_payment_charge_id: str = Field(min_length=1, max_length=256)


def verify_telegram_init_data(init_data: str) -> dict[str, Any]:
    if not BOT_TOKEN:
        raise HTTPException(status_code=503, detail="На сервере не настроен BOT_TOKEN.")
    try:
        pairs = parse_qsl(init_data, keep_blank_values=True)
        values = dict(pairs)
        received_hash = values.pop("hash", "")
        if not received_hash:
            raise ValueError("hash missing")
        data_check_string = "\n".join(f"{key}={value}" for key, value in sorted(values.items()))
        secret_key = hmac.new(b"WebAppData", BOT_TOKEN.encode(), hashlib.sha256).digest()
        calculated_hash = hmac.new(secret_key, data_check_string.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(calculated_hash, received_hash):
            raise ValueError("hash mismatch")
        auth_date = int(values.get("auth_date", "0"))
        if auth_date <= 0 or time.time() - auth_date > AUTH_MAX_AGE or auth_date > time.time() + 30:
            raise ValueError("initData expired or invalid")
        user = json.loads(values.get("user", "{}"))
        if not user.get("id"):
            raise ValueError("user missing")
        return user
    except (ValueError, TypeError, json.JSONDecodeError):
        raise HTTPException(status_code=401, detail="Не удалось проверить Telegram. Закрой и заново открой Mini App.")


def player_from_user(user: dict[str, Any]) -> Player:
    name = " ".join(filter(None, [str(user.get("first_name", "Игрок")), str(user.get("last_name", ""))])).strip()
    return Player(str(user["id"]), name[:32] or "Игрок", str(user.get("username", ""))[:32], str(user.get("photo_url", ""))[:500])


def identity_from_values(init_data: str | None, dev_id: str | None, dev_name: str | None = None) -> Player:
    # Telegram initData is always preferred when supplied. A local development
    # identity is allowed only when DEV_MODE=true; set DEV_MODE=false in production.
    if init_data:
        return player_from_user(verify_telegram_init_data(init_data))
    if DEV_MODE and dev_id:
        safe_id = dev_id.strip()[:80]
        if not safe_id:
            raise HTTPException(status_code=401, detail="Не найден ID тестового игрока.")
        clean_name = (dev_name or "").strip()[:32]
        return Player("dev:" + safe_id, clean_name or "Игрок " + safe_id[-4:])
    if BOT_TOKEN:
        raise HTTPException(status_code=401, detail="Открой игру через Telegram-бота.")
    raise HTTPException(status_code=503, detail="Настрой BOT_TOKEN для запуска в Telegram.")


def upsert_player(player: Player) -> None:
    now = time.time()
    with db() as conn:
        existing = conn.execute("SELECT name FROM players WHERE user_id=?", (player.user_id,)).fetchone()
        if existing:
            # Keep explicitly chosen names in dev mode; Telegram names/photos remain refreshed from initData.
            conn.execute("UPDATE players SET name=?, username=?, avatar_url=?, last_seen=? WHERE user_id=?",
                         (player.name or existing["name"], player.username, player.avatar_url, now, player.user_id))
        else:
            conn.execute("INSERT INTO players(user_id,name,username,avatar_url,last_seen,created_at) VALUES(?,?,?,?,?,?)",
                         (player.user_id, player.name, player.username, player.avatar_url, now, now))


def request_player(request: Request) -> Player:
    raw_dev_name = request.headers.get("X-Dev-Name")
    dev_name = unquote(raw_dev_name) if raw_dev_name else None
    player = identity_from_values(request.headers.get("X-Telegram-Init-Data"), request.headers.get("X-Dev-User"), dev_name)
    upsert_player(player)
    return player


def websocket_player(websocket: WebSocket) -> Player:
    player = identity_from_values(websocket.query_params.get("init_data"), websocket.query_params.get("dev_id"), websocket.query_params.get("dev_name"))
    upsert_player(player)
    return player


def profile_row(user_id: str) -> dict[str, Any] | None:
    with db() as conn:
        row = conn.execute("SELECT * FROM players WHERE user_id=?", (user_id,)).fetchone()
    return dict(row) if row else None


def player_by_id(user_id: str) -> Player | None:
    row = profile_row(user_id)
    if not row:
        return None
    return Player(row["user_id"], row["name"], row["username"], row["avatar_url"], row["country_code"])


def rank_for_rating(rating: int) -> str:
    if rating < 1000: return "Бронза"
    if rating < 1400: return "Серебро"
    if rating < 1800: return "Золото"
    if rating < 2200: return "Мастер"
    return "Гроссмейстер"


def xp_level(xp: int) -> int:
    return max(1, int((xp / 100) ** 0.5) + 1)


def public_profile(user_id: str) -> dict[str, Any] | None:
    row = profile_row(user_id)
    if not row:
        return None
    total = row["wins"] + row["losses"] + row["draws"]
    win_rate = round(100 * row["wins"] / total) if total else 0
    return {
        "user_id": row["user_id"], "name": row["name"], "username": row["username"], "avatar_url": row["avatar_url"],
        "avatar_style": row["avatar_style"], "avatar_frame": row["avatar_frame"],
        "country_code": row["country_code"], "rating": row["rating"], "rank": rank_for_rating(row["rating"]),
        "xp": row["xp"], "level": row["level"], "wins": row["wins"], "losses": row["losses"], "draws": row["draws"],
        "win_streak": row["win_streak"], "best_streak": row["best_streak"], "win_rate": win_rate,
        "status": row["status"], "online": time.time() - row["last_seen"] < 45,
    }


def invite_link(game_id: str) -> str:
    """Return a Telegram deep link, never a public website URL.

    If a Direct Mini App short name is configured in BotFather, launch it with
    startapp. Otherwise route through /start; bot.py replies with a Telegram
    Web App button that opens WEBAPP_URL inside Telegram and preserves game_id.
    """
    start_payload = "game_" + game_id
    if WEBAPP_SHORT_NAME and re.fullmatch(r"[A-Za-z0-9_-]{1,64}", WEBAPP_SHORT_NAME):
        return (
            f"https://t.me/{BOT_USERNAME}/{WEBAPP_SHORT_NAME}"
            f"?startapp={quote(start_payload)}&mode=fullscreen"
        )
    return f"https://t.me/{BOT_USERNAME}?start={quote(start_payload)}"


def game_time(game: Game) -> tuple[float, float]:
    white_time, black_time = game.white_time, game.black_time
    if game.mode == "arena":
        # The arena opponent has no clock. Only the human (White) clock runs.
        if game.status == "active" and not game.disconnects and game.board.turn == chess.WHITE:
            elapsed = max(0.0, time.time() - game.turn_started_at)
            white_time = max(0.0, white_time - elapsed)
        return white_time, 0.0
    if game.status == "active" and not game.disconnects:
        elapsed = max(0.0, time.time() - game.turn_started_at)
        if game.board.turn == chess.WHITE: white_time = max(0.0, white_time - elapsed)
        else: black_time = max(0.0, black_time - elapsed)
    return white_time, black_time


def arena_level_number(level_id: str) -> int | None:
    try:
        number = int(level_id.removeprefix("arena_")) if level_id.startswith("arena_") else 0
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 10 else None


def arena_progress_for(user_id: str) -> dict[str, Any]:
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO arena_progress(user_id,updated_at) VALUES(?,?)", (user_id, time.time()))
        row = conn.execute("SELECT highest_unlocked,total_wins FROM arena_progress WHERE user_id=?", (user_id,)).fetchone()
        profile = conn.execute("SELECT rating FROM players WHERE user_id=?", (user_id,)).fetchone()
        badges = {int(item[0]) for item in conn.execute("SELECT level FROM arena_badges WHERE user_id=?", (user_id,)).fetchall()}
    highest = int(row["highest_unlocked"]) if row else 1
    return {
        "global_rating": int(profile["rating"]) if profile else 1200,
        "highest_unlocked": highest,
        "total_wins": int(row["total_wins"]) if row else 0,
        "badges": sorted(badges),
        "levels": [dict(item, unlocked=item["number"] <= highest, earned=item["number"] in badges) for item in ARENA_LEVELS],
    }


def state_for(game: Game, user_id: str) -> dict[str, Any]:
    color = game.player_color(user_id)
    white_time, black_time = game_time(game)
    outcome_for(game)
    return {
        "game_id": game.game_id, "mode": game.mode, "level": game.level, "fen": game.board.fen(),
        "turn": "white" if game.board.turn == chess.WHITE else "black",
        "my_color": "white" if color == chess.WHITE else "black" if color == chess.BLACK else None,
        "status": game.status, "result": game.result, "last_move": game.last_move, "history": game.history[-300:],
        "legal_moves": [move.uci() for move in game.board.legal_moves] if game.status == "active" else [],
        "in_check": game.board.is_check(), "draw_offer_by": game.draw_offer_by,
        "rematch_offer_by": game.rematch_offer_by, "time_control": game.time_control,
        "white_time": round(white_time, 1), "black_time": round(black_time, 1),
        "players": {"white": {"name": game.white.name, "id": game.white.user_id},
                    "black": ({"name": game.black.name, "id": game.black.user_id} if game.black else None)},
        "waiting_for_opponent": game.mode == "friend" and game.black is None,
        "is_paused": bool(game.disconnects) and game.status == "active",
        "is_my_turn": color is not None and color == game.board.turn,
        "invite_url": invite_link(game.game_id) if game.mode == "friend" else None,
        "turn_name": game.player(game.board.turn).name if game.player(game.board.turn) else ("Бот" if game.mode in {"bot", "arena"} else "Соперник"),
        "arena_level": arena_level_number(game.level) if game.mode == "arena" else None,
    }


def persist_game(game: Game) -> None:
    with db() as conn:
        conn.execute("""INSERT INTO games(game_id,mode,level,white_id,black_id,status,result,fen,history_json,last_move,
            draw_offer_by,time_control,white_time,black_time,turn_started_at,started_at,updated_at,rematch_offer_by,result_recorded)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(game_id) DO UPDATE SET mode=excluded.mode,level=excluded.level,white_id=excluded.white_id,
            black_id=excluded.black_id,status=excluded.status,result=excluded.result,fen=excluded.fen,
            history_json=excluded.history_json,last_move=excluded.last_move,draw_offer_by=excluded.draw_offer_by,
            time_control=excluded.time_control,white_time=excluded.white_time,black_time=excluded.black_time,
            turn_started_at=excluded.turn_started_at,updated_at=excluded.updated_at,
            rematch_offer_by=excluded.rematch_offer_by,result_recorded=excluded.result_recorded""",
            (game.game_id, game.mode, game.level, game.white.user_id, game.black.user_id if game.black else None,
             game.status, game.result, game.board.fen(), json.dumps(game.history, ensure_ascii=False), game.last_move,
             game.draw_offer_by, game.time_control, game.white_time, game.black_time, game.turn_started_at,
             game.started_at, time.time(), game.rematch_offer_by, int(game.result_recorded)))


def _elo_delta(ra: int, rb: int, score_a: float, k: int = 24) -> int:
    expected = 1 / (1 + 10 ** ((rb - ra) / 400))
    return round(k * (score_a - expected))


def check_achievements(user_id: str) -> None:
    row = profile_row(user_id)
    if not row:
        return
    total = row["wins"] + row["losses"] + row["draws"]
    earned: list[str] = []
    if total >= 1: earned.append("first_game")
    if row["wins"] >= 1: earned.append("first_win")
    if row["wins"] >= 10: earned.append("ten_wins")
    if row["wins"] >= 50: earned.append("fifty_wins")
    if row["best_streak"] >= 3: earned.append("streak_3")
    if row["best_streak"] >= 5: earned.append("streak_5")
    if row["rating"] >= 1000: earned.append("silver_rating")
    if row["rating"] >= 1400: earned.append("gold_rating")
    with db() as conn:
        for achievement in earned:
            conn.execute("INSERT OR IGNORE INTO achievements(user_id,achievement_id,earned_at) VALUES(?,?,?)", (user_id, achievement, time.time()))


def finalize_game(game: Game) -> None:
    if game.result_recorded or not game.result:
        return
    game.result_recorded = True
    duration = max(0, int(time.time() - game.started_at))
    white_result = 1.0 if game.result == "1-0" else 0.0 if game.result == "0-1" else 0.5
    players = [(game.white, "white", white_result)]
    if game.black and game.black.user_id != "bot":
        players.append((game.black, "black", 1 - white_result))
    elif game.mode in {"bot", "arena"} and game.black:
        players.append((game.black, "black", 1 - white_result))
    with db() as conn:
        rating_rows = conn.execute(
            "SELECT user_id,rating FROM players WHERE user_id IN (?,?)",
            (game.white.user_id, game.black.user_id if game.black else "bot"),
        ).fetchall()
    initial_ratings = {row["user_id"]: int(row["rating"]) for row in rating_rows}
    for player, color, score in players:
        if player.user_id == "bot":
            continue
        opponent = game.black if color == "white" else game.white
        opponent_id = opponent.user_id if opponent else "bot"
        opponent_name = opponent.name if opponent else "Соперник"
        delta = 0
        with db() as conn:
            own = conn.execute("SELECT rating,wins,losses,draws,win_streak,best_streak,xp FROM players WHERE user_id=?", (player.user_id,)).fetchone()
            if not own:
                continue
            # Rated PvP matches and Arena victories both update the same global
            # ChessOnline rating. Ordinary games against the training bot remain unranked.
            if game.mode in {"friend", "online"} and opponent_id != "bot":
                opponent_rating = initial_ratings.get(opponent_id)
                if opponent_rating is not None:
                    delta = _elo_delta(int(own["rating"]), opponent_rating, score)
                    new_rating = max(100, int(own["rating"]) + delta)
                    conn.execute("UPDATE players SET rating=? WHERE user_id=?", (new_rating, player.user_id))
                    conn.execute("INSERT INTO rating_events(user_id,delta,rating_after,created_at) VALUES(?,?,?,?)", (player.user_id, delta, new_rating, time.time()))
            if game.mode == "arena":
                arena_number = arena_level_number(game.level)
                if arena_number and score == 1:
                    reward = int(ARENA_LEVELS[arena_number - 1]["reward"])
                    now = time.time()
                    new_rating = max(100, int(own["rating"]) + reward)
                    conn.execute("UPDATE players SET rating=? WHERE user_id=?", (new_rating, player.user_id))
                    conn.execute("INSERT INTO rating_events(user_id,delta,rating_after,created_at) VALUES(?,?,?,?)", (player.user_id, reward, new_rating, now))
                    conn.execute("INSERT OR IGNORE INTO arena_progress(user_id,updated_at) VALUES(?,?)", (player.user_id, now))
                    conn.execute("UPDATE arena_progress SET highest_unlocked=MAX(highest_unlocked,?), total_wins=total_wins+1, updated_at=? WHERE user_id=?", (min(10, arena_number + 1), now, player.user_id))
                    conn.execute("INSERT OR IGNORE INTO arena_badges(user_id,level,earned_at) VALUES(?,?,?)", (player.user_id, arena_number, now))
                    delta = reward
            if score == 1:
                wins, losses, draws = own["wins"] + 1, own["losses"], own["draws"]
                streak = own["win_streak"] + 1
            elif score == 0:
                wins, losses, draws = own["wins"], own["losses"] + 1, own["draws"]
                streak = 0
            else:
                wins, losses, draws = own["wins"], own["losses"], own["draws"] + 1
                streak = 0
            xp_gain = 20 if score == 1 else 12 if score == 0.5 else 8
            new_xp = own["xp"] + xp_gain
            level = xp_level(new_xp)
            conn.execute("""UPDATE players SET wins=?,losses=?,draws=?,win_streak=?,best_streak=MAX(best_streak,?),
                xp=?,level=? WHERE user_id=?""", (wins, losses, draws, streak, streak, new_xp, level, player.user_id))
            conn.execute("""INSERT OR REPLACE INTO matches(match_id,user_id,opponent_id,opponent_name,mode,result,my_color,
                rating_delta,duration_seconds,history_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                (game.game_id, player.user_id, opponent_id, opponent_name, game.mode, game.result, color, delta, duration,
                 json.dumps(game.history, ensure_ascii=False), time.time()))
        check_achievements(player.user_id)
    persist_game(game)


def outcome_for(game: Game) -> None:
    """Finish on checkmate first; only automatic draws end without a claim."""
    if game.status != "active":
        return

    if game.board.is_checkmate():
        # The side to move is the side that has just been checkmated.
        game.result = "0-1" if game.board.turn == chess.WHITE else "1-0"
    else:
        outcome = game.board.outcome(claim_draw=False)
        if outcome is None:
            return
        game.result = outcome.result()

    game.status = "finished"
    finalize_game(game)


async def broadcast(game: Game) -> None:
    dead: list[tuple[str, WebSocket]] = []
    for user_id, sockets in list(game.sockets.items()):
        payload = {"type": "state", "state": state_for(game, user_id)}
        for socket in list(sockets):
            try:
                await socket.send_json(payload)
            except Exception:
                dead.append((user_id, socket))
    for user_id, socket in dead:
        game.sockets.get(user_id, set()).discard(socket)


async def create_game_instance(mode: Literal["friend", "bot", "online", "arena"], level: str, white: Player, black: Player | None, time_control: int) -> Game:
    now = time.time()
    is_bot_game = mode in {"bot", "arena"}
    is_ready = is_bot_game or black is not None
    arena_number = arena_level_number(level) if mode == "arena" else None
    arena_name = ARENA_LEVELS[arena_number - 1]["name"] if arena_number else ""
    opponent_name = f"Бот · {arena_name}" if mode == "arena" else "Бот" if mode == "bot" else ""
    game = Game(
        game_id=uuid.uuid4().hex[:12], mode=mode, level=level, board=chess.Board(), white=white,
        black=Player("bot", opponent_name) if is_bot_game else black,
        status="active" if is_ready else "waiting", time_control=time_control,
        white_time=time_control * 60, black_time=0 if mode == "arena" else time_control * 60,
        turn_started_at=now, started_at=now,
    )
    games[game.game_id] = game
    persist_game(game)
    if game.status == "active":
        ensure_timer(game)
    return game


# --- Computer opponent ---
def evaluate_white(board: chess.Board) -> int:
    if board.is_checkmate(): return -MATE_SCORE if board.turn == chess.WHITE else MATE_SCORE
    if board.is_stalemate() or board.is_insufficient_material() or board.can_claim_draw(): return 0
    score = 0
    for square, piece in board.piece_map().items():
        value = PIECE_VALUES[piece.piece_type]
        file_no, rank_no = chess.square_file(square), chess.square_rank(square)
        center = 3.5 - (abs(3.5 - file_no) + abs(3.5 - rank_no)) / 2
        if piece.piece_type == chess.PAWN:
            value += (rank_no if piece.color == chess.WHITE else 7 - rank_no) * 7
        elif piece.piece_type in (chess.KNIGHT, chess.BISHOP):
            value += int(center * (7 if piece.piece_type == chess.KNIGHT else 4))
        elif piece.piece_type == chess.QUEEN: value += int(center * 2)
        score += value if piece.color == chess.WHITE else -value
    if board.fullmove_number < 30:
        mobility = board.legal_moves.count()
        score += (mobility if board.turn == chess.WHITE else -mobility) * 2
    return score


class SearchStopped(Exception): pass


def ordered_moves(board: chess.Board) -> list[chess.Move]:
    def key(move: chess.Move) -> int:
        score = 0
        if board.is_capture(move):
            victim, attacker = board.piece_at(move.to_square), board.piece_at(move.from_square)
            score += 10000 + (PIECE_VALUES[victim.piece_type] if victim else 100) - (PIECE_VALUES[attacker.piece_type] // 10 if attacker else 0)
        if move.promotion: score += 8000 + PIECE_VALUES.get(move.promotion, 0)
        return score
    return sorted(list(board.legal_moves), key=key, reverse=True)


def negamax(board: chess.Board, depth: int, alpha: int, beta: int, ctx: dict[str, Any], ply: int = 0) -> int:
    ctx["nodes"] += 1
    if ctx["nodes"] > ctx["max_nodes"] or time.monotonic() > ctx["deadline"]: raise SearchStopped
    if board.is_checkmate(): return -MATE_SCORE + ply
    if board.is_stalemate() or board.is_insufficient_material() or board.can_claim_draw(): return 0
    if depth <= 0:
        value = evaluate_white(board)
        return value if board.turn == chess.WHITE else -value
    best = -MATE_SCORE
    for move in ordered_moves(board):
        board.push(move)
        try:
            score = -negamax(board, depth - 1, -beta, -alpha, ctx, ply + 1)
        finally:
            board.pop()
        best = max(best, score)
        alpha = max(alpha, score)
        if alpha >= beta: break
    return best


def choose_bot_move(board: chess.Board, level: str) -> chess.Move:
    moves = ordered_moves(board)
    if not moves: raise ValueError("No legal moves")

    # Ten arena levels: early opponents make intentionally simpler choices;
    # the top levels use a deeper bounded search so they remain responsive.
    if level.startswith("arena_"):
        number = arena_level_number(level) or 1
        if number == 1: return random.choice(moves[:min(14, len(moves))])
        if number == 2: return random.choice(moves[:min(10, len(moves))])
        if number == 3: return random.choice(moves[:min(7, len(moves))])
        config = {
            4: (1, 2200, 0.30, 3),
            5: (2, 5000, 0.55, 2),
            6: (2, 9000, 0.80, 1),
            7: (3, 18000, 1.30, 1),
            8: (3, 32000, 1.90, 1),
            9: (4, 70000, 3.00, 1),
            10: (5, 120000, 4.00, 1),
        }[number]
        depth, max_nodes, seconds, shortlist = config
        ctx = {"nodes": 0, "max_nodes": max_nodes, "deadline": time.monotonic() + seconds}
        scored: list[tuple[int, chess.Move]] = []
        best_move, best_score = moves[0], -MATE_SCORE
        try:
            for move in moves:
                board.push(move)
                try:
                    score = -negamax(board, depth - 1, -MATE_SCORE, MATE_SCORE, ctx, 1)
                finally:
                    board.pop()
                scored.append((score, move))
                if score > best_score: best_score, best_move = score, move
        except SearchStopped:
            pass
        if number <= 6 and len(scored) > 1:
            scored.sort(key=lambda item: item[0], reverse=True)
            return random.choice([move for _, move in scored[:min(shortlist, len(scored))]])
        return best_move

    if level == "beginner": return random.choice(moves[:min(12, len(moves))])
    depth = 2 if level == "medium" else 3
    ctx = {"nodes": 0, "max_nodes": 7000 if level == "medium" else 32000,
           "deadline": time.monotonic() + (0.75 if level == "medium" else 2.0)}
    best_move, best_score = moves[0], -MATE_SCORE
    try:
        for move in moves:
            board.push(move)
            try:
                score = -negamax(board, depth - 1, -MATE_SCORE, MATE_SCORE, ctx, 1)
            finally:
                board.pop()
            if score > best_score: best_score, best_move = score, move
    except SearchStopped:
        pass
    return best_move


async def make_bot_move(game: Game) -> None:
    """Make one authoritative legal reply for the computer, even if search fails."""
    await asyncio.sleep(0.3)
    async with game.lock:
        if game.status != "active" or game.mode not in {"bot", "arena"} or game.board.turn != chess.BLACK:
            return
        board_copy, level = game.board.copy(), game.level

    try:
        move = await asyncio.to_thread(choose_bot_move, board_copy, level)
    except Exception:
        # A search failure must not leave the human waiting forever.
        move = None

    async with game.lock:
        if game.status != "active" or game.mode not in {"bot", "arena"} or game.board.turn != chess.BLACK:
            return

        white_left, black_left = game_time(game)
        game.white_time, game.black_time = white_left, black_left
        if game.mode != "arena" and black_left <= 0:
            game.status = "finished"
            game.result = "1-0"
            finalize_game(game)
            persist_game(game)
        else:
            # Always revalidate against the live position; use a legal fallback if
            # the search timed out or returned a stale/invalid candidate.
            if move is None or move not in game.board.legal_moves:
                move = next(iter(game.board.legal_moves), None)
            if move is None:
                outcome_for(game)
                persist_game(game)
            else:
                san, move_number = game.board.san(move), game.board.fullmove_number
                game.board.push(move)
                game.last_move = move.uci()
                game.history.append({"san": san, "uci": move.uci(), "color": "black", "number": move_number})
                game.draw_offer_by = None
                game.turn_started_at = time.time()
                outcome_for(game)
                persist_game(game)
    await broadcast(game)


async def timer_loop(game: Game) -> None:
    try:
        while game.status == "active":
            await asyncio.sleep(1)
            async with game.lock:
                if game.status != "active": break
                white_left, black_left = game_time(game)
                active_left = white_left if (game.mode == "arena" or game.board.turn == chess.WHITE) else black_left
                if active_left <= 0:
                    loser = game.board.turn
                    game.white_time, game.black_time = white_left, black_left
                    game.status = "finished"
                    game.result = "0-1" if loser == chess.WHITE else "1-0"
                    finalize_game(game)
                else:
                    game.white_time, game.black_time = white_left, black_left
                    game.turn_started_at = time.time()
                    persist_game(game)
            await broadcast(game)
    except asyncio.CancelledError:
        raise
    finally:
        timer_tasks.pop(game.game_id, None)


def ensure_timer(game: Game) -> None:
    task = timer_tasks.get(game.game_id)
    if task is None or task.done():
        timer_tasks[game.game_id] = asyncio.create_task(timer_loop(game))


async def disconnect_forfeit(game: Game, user_id: str) -> None:
    await asyncio.sleep(DISCONNECT_GRACE_SECONDS)
    async with game.lock:
        if user_id not in game.disconnects or game.sockets.get(user_id) or game.status != "active": return
        color = game.player_color(user_id)
        if color is None: return
        game.white_time, game.black_time = game_time(game)
        game.status = "finished"
        game.result = "0-1" if color == chess.WHITE else "1-0"
        finalize_game(game)
    await broadcast(game)


def restore_games() -> None:
    with db() as conn:
        rows = conn.execute("SELECT * FROM games WHERE status IN ('waiting','active')").fetchall()
    for row in rows:
        white, black = player_by_id(row["white_id"]), player_by_id(row["black_id"]) if row["black_id"] else None
        if not white: continue
        try:
            game = Game(
                game_id=row["game_id"], mode=row["mode"], level=row["level"], board=chess.Board(row["fen"]),
                white=white, black=black, status=row["status"], result=row["result"], last_move=row["last_move"],
                history=json.loads(row["history_json"] or "[]"), draw_offer_by=row["draw_offer_by"],
                time_control=row["time_control"], white_time=row["white_time"],
                black_time=0 if row["mode"] == "arena" else row["black_time"],
                turn_started_at=row["turn_started_at"], started_at=row["started_at"],
                rematch_offer_by=row["rematch_offer_by"], result_recorded=bool(row["result_recorded"]),
            )
            if game.status == "active":
                now = time.time()
                game.disconnects[game.white.user_id] = now
                if game.black:
                    game.disconnects[game.black.user_id] = now
            games[game.game_id] = game
        except Exception:
            continue


@app.on_event("startup")
async def startup() -> None:
    init_db()
    restore_games()
    for game in games.values():
        if game.status == "active": ensure_timer(game)


@app.get("/")
async def index() -> FileResponse:
    return FileResponse(WEB_DIR / "index.html")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"status": "ok", "service": "ChessOnline Mini App", "version": "2.4.0"}


@app.get("/api/me")
async def me(request: Request) -> dict[str, Any]:
    player = request_player(request)
    profile = public_profile(player.user_id)
    with db() as conn:
        earned = [row[0] for row in conn.execute("SELECT achievement_id FROM achievements WHERE user_id=?", (player.user_id,)).fetchall()]
        count = conn.execute("SELECT COUNT(*) FROM matches WHERE user_id=?", (player.user_id,)).fetchone()[0]
    return {"profile": profile, "achievements": earned, "matches_played": count}


@app.patch("/api/profile")
async def update_profile(body: ProfileUpdate, request: Request) -> dict[str, Any]:
    player = request_player(request)
    updates, params = [], []
    if body.name is not None: updates.append("name=?"); params.append(body.name.strip())
    if body.status is not None: updates.append("status=?"); params.append(body.status)
    if body.country_code is not None: updates.append("country_code=?"); params.append(body.country_code.upper())
    if body.avatar_style is not None: updates.append("avatar_style=?"); params.append(body.avatar_style)
    if body.avatar_frame is not None: updates.append("avatar_frame=?"); params.append(body.avatar_frame)
    if updates:
        params.append(player.user_id)
        with db() as conn: conn.execute(f"UPDATE players SET {','.join(updates)} WHERE user_id=?", params)
    return {"profile": public_profile(player.user_id)}


@app.get("/api/profile/{user_id}")
async def get_profile(user_id: str, request: Request) -> dict[str, Any]:
    request_player(request)
    profile = public_profile(user_id)
    if not profile: raise HTTPException(404, "Игрок не найден.")
    with db() as conn:
        recent = conn.execute("SELECT match_id,opponent_name,result,my_color,rating_delta,created_at FROM matches WHERE user_id=? ORDER BY created_at DESC LIMIT 10", (user_id,)).fetchall()
    profile["recent_matches"] = [dict(x) for x in recent]
    return {"profile": profile}


@app.get("/api/stats")
async def stats(request: Request) -> dict[str, Any]:
    player = request_player(request)
    with db() as conn:
        events = conn.execute("SELECT rating_after,created_at FROM rating_events WHERE user_id=? ORDER BY created_at ASC", (player.user_id,)).fetchall()
        matches = conn.execute("SELECT result,my_color,mode,rating_delta,created_at FROM matches WHERE user_id=? ORDER BY created_at DESC LIMIT 100", (player.user_id,)).fetchall()
    return {"rating_history": [dict(x) for x in events], "recent_matches": [dict(x) for x in matches]}


@app.get("/api/achievements")
async def achievements(request: Request) -> dict[str, Any]:
    player = request_player(request)
    with db() as conn:
        rows = conn.execute("SELECT achievement_id,earned_at FROM achievements WHERE user_id=? ORDER BY earned_at DESC", (player.user_id,)).fetchall()
    return {"earned": [dict(x) for x in rows]}


@app.get("/api/leaderboard")
async def leaderboard(request: Request, period: Literal["all", "day", "week", "month"] = "all") -> dict[str, Any]:
    request_player(request)
    now = time.time()
    since = {"all": 0, "day": now - 86400, "week": now - 7 * 86400, "month": now - 30 * 86400}[period]
    with db() as conn:
        if period == "all":
            rows = conn.execute("SELECT user_id,name,avatar_url,avatar_style,avatar_frame,country_code,rating,level,wins FROM players ORDER BY rating DESC,wins DESC LIMIT 100").fetchall()
            data = [dict(x, score=x["rating"]) for x in rows]
        else:
            rows = conn.execute("""SELECT p.user_id,p.name,p.avatar_url,p.avatar_style,p.avatar_frame,p.country_code,p.rating,p.level,p.wins,
                COALESCE(SUM(e.delta),0) AS score FROM players p LEFT JOIN rating_events e
                ON e.user_id=p.user_id AND e.created_at>=? GROUP BY p.user_id
                ORDER BY score DESC,p.rating DESC LIMIT 100""", (since,)).fetchall()
            data = [dict(x) for x in rows]
    return {"period": period, "players": data}


@app.get("/api/friends")
async def friends(request: Request) -> dict[str, Any]:
    player = request_player(request)
    with db() as conn:
        accepted = conn.execute("""SELECT p.*,f.created_at FROM friends f JOIN players p ON p.user_id=f.friend_id
            WHERE f.user_id=? AND f.status='accepted' ORDER BY p.name COLLATE NOCASE""", (player.user_id,)).fetchall()
        incoming = conn.execute("""SELECT p.user_id,p.name,p.avatar_url,p.avatar_style,p.avatar_frame,p.rating,p.level,p.status,p.last_seen
            FROM friends f JOIN players p ON p.user_id=f.user_id WHERE f.friend_id=? AND f.status='pending'""", (player.user_id,)).fetchall()
        outgoing = conn.execute("""SELECT p.user_id,p.name,p.avatar_url,p.avatar_style,p.avatar_frame,p.rating,p.level,p.status,p.last_seen
            FROM friends f JOIN players p ON p.user_id=f.friend_id WHERE f.user_id=? AND f.status='pending'""", (player.user_id,)).fetchall()
    def pack(row):
        item = dict(row); item["online"] = time.time() - item.pop("last_seen", 0) < 45; item.pop("created_at", None); return item
    return {"friends": [pack(x) for x in accepted], "incoming": [pack(x) for x in incoming], "outgoing": [pack(x) for x in outgoing]}


@app.get("/api/players/search")
async def search_players(q: str, request: Request) -> dict[str, Any]:
    current = request_player(request)
    query = q.strip().lstrip("@").lower()
    if len(query) < 2: return {"players": []}
    with db() as conn:
        rows = conn.execute("""SELECT user_id,name,username,avatar_url,avatar_style,avatar_frame,rating,level,last_seen FROM players
            WHERE user_id<>? AND (lower(name) LIKE ? OR lower(username) LIKE ? OR user_id LIKE ?) ORDER BY last_seen DESC LIMIT 20""",
            (current.user_id, f"%{query}%", f"%{query}%", f"%{query}%")).fetchall()
    return {"players": [dict(x, online=time.time() - x["last_seen"] < 45) for x in rows]}


@app.post("/api/friends/request")
async def friend_request(body: FriendRequest, request: Request) -> dict[str, str]:
    player = request_player(request)
    if body.user_id == player.user_id: raise HTTPException(400, "Нельзя добавить самого себя.")
    if not profile_row(body.user_id): raise HTTPException(404, "Игрок не найден.")
    with db() as conn:
        existing = conn.execute("SELECT status FROM friends WHERE user_id=? AND friend_id=?", (player.user_id, body.user_id)).fetchone()
        reverse = conn.execute("SELECT status FROM friends WHERE user_id=? AND friend_id=?", (body.user_id, player.user_id)).fetchone()
        if reverse and reverse["status"] == "pending":
            conn.execute("UPDATE friends SET status='accepted' WHERE user_id=? AND friend_id=?", (body.user_id, player.user_id))
            conn.execute("INSERT OR REPLACE INTO friends(user_id,friend_id,status,created_at) VALUES(?,?, 'accepted',?)", (player.user_id, body.user_id, time.time()))
            return {"status": "accepted"}
        if existing and existing["status"] == "accepted": return {"status": "accepted"}
        conn.execute("INSERT OR REPLACE INTO friends(user_id,friend_id,status,created_at) VALUES(?,?, 'pending',?)", (player.user_id, body.user_id, time.time()))
    return {"status": "pending"}


@app.post("/api/friends/{user_id}/accept")
async def accept_friend(user_id: str, request: Request) -> dict[str, str]:
    player = request_player(request)
    with db() as conn:
        row = conn.execute("SELECT status FROM friends WHERE user_id=? AND friend_id=?", (user_id, player.user_id)).fetchone()
        if not row or row["status"] != "pending": raise HTTPException(404, "Заявка не найдена.")
        now = time.time()
        conn.execute("UPDATE friends SET status='accepted' WHERE user_id=? AND friend_id=?", (user_id, player.user_id))
        conn.execute("INSERT OR REPLACE INTO friends(user_id,friend_id,status,created_at) VALUES(?,?, 'accepted',?)", (player.user_id, user_id, now))
    return {"status": "accepted"}


@app.delete("/api/friends/{user_id}")
async def remove_friend(user_id: str, request: Request) -> dict[str, str]:
    player = request_player(request)
    with db() as conn:
        conn.execute("DELETE FROM friends WHERE user_id=? AND friend_id=?", (player.user_id, user_id))
        conn.execute("DELETE FROM friends WHERE user_id=? AND friend_id=?", (user_id, player.user_id))
    return {"status": "removed"}


@app.get("/api/history")
async def match_history(request: Request) -> dict[str, Any]:
    player = request_player(request)
    with db() as conn:
        rows = conn.execute("SELECT match_id,opponent_id,opponent_name,mode,result,my_color,rating_delta,duration_seconds,created_at FROM matches WHERE user_id=? ORDER BY created_at DESC LIMIT 50", (player.user_id,)).fetchall()
    return {"matches": [dict(x) for x in rows]}


@app.get("/api/games/{game_id}/replay")
async def replay(game_id: str, request: Request) -> dict[str, Any]:
    player = request_player(request)
    with db() as conn:
        row = conn.execute("SELECT * FROM matches WHERE match_id=? AND user_id=?", (game_id, player.user_id)).fetchone()
    if not row: raise HTTPException(404, "Повтор партии не найден.")
    history = json.loads(row["history_json"])
    board = chess.Board()
    positions = [board.fen()]
    for entry in history:
        move = chess.Move.from_uci(entry["uci"])
        if move in board.legal_moves:
            board.push(move); positions.append(board.fen())
    return {"match_id": game_id, "opponent_name": row["opponent_name"], "result": row["result"], "my_color": row["my_color"], "history": history, "positions": positions}




@app.get("/api/games/{game_id}/analysis")
async def analyze_match_move(game_id: str, request: Request, ply: int = -1) -> dict[str, Any]:
    """Analyse one recorded position and suggest a strong continuation.

    Search is intentionally bounded by choose_bot_move's node/time limits so a
    single request cannot monopolise the server.
    """
    player = request_player(request)
    with db() as conn:
        row = conn.execute(
            "SELECT history_json,my_color FROM matches WHERE match_id=? AND user_id=?",
            (game_id, player.user_id),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Завершённая партия для анализа не найдена.")

    history = json.loads(row["history_json"])
    if len(history) > 300:
        history = history[-300:]
    if not history:
        selected = 0
        board = chess.Board()
        played_move = None
        played_san = ""
    else:
        selected = len(history) - 1 if ply < 0 else max(0, min(int(ply), len(history) - 1))
        board = chess.Board()
        for entry in history[:selected]:
            move = chess.Move.from_uci(entry["uci"])
            if move in board.legal_moves:
                board.push(move)
        entry = history[selected]
        played_move = chess.Move.from_uci(entry["uci"])
        played_san = str(entry.get("san") or board.san(played_move)) if played_move in board.legal_moves else ""

    if board.is_checkmate() or board.is_stalemate() or board.is_insufficient_material() or not any(board.legal_moves):
        return {
            "match_id": game_id, "my_color": row["my_color"], "ply": selected, "moves_count": len(history), "fen": board.fen(),
            "best_move_uci": "", "best_move_san": "", "played_move_uci": played_move.uci() if played_move else "",
            "played_move_san": played_san, "classification": "Партия завершена", "centipawn_loss": 0,
            "explanation": "В этой позиции больше нет легальных ходов.",
        }

    mover = board.turn
    # Search on a copy: even if the bounded search reaches its time limit, the
    # stored game position and replay state remain untouched.
    best_move = choose_bot_move(board.copy(), "expert")
    best_san = board.san(best_move)

    def score_after(move: chess.Move) -> int:
        candidate = board.copy()
        candidate.push(move)
        white_score = evaluate_white(candidate)
        return white_score if mover == chess.WHITE else -white_score

    best_score = score_after(best_move)
    played_score = score_after(played_move) if played_move and played_move in board.legal_moves else best_score
    centipawn_loss = max(0, int(best_score - played_score))
    if not played_move:
        classification = "Начальная позиция"
        explanation = "Выбери ход на шкале, чтобы сравнить его с рекомендацией движка."
    elif played_move == best_move or centipawn_loss < 20:
        classification = "Лучший ход" if played_move == best_move else "Хороший ход"
        explanation = "Твой ход близок к лучшему продолжению по оценке встроенного поиска."
    elif centipawn_loss < 80:
        classification = "Неточность"
        explanation = "Ход немного ухудшил позицию. Рекомендованный вариант сохраняет больше преимуществ."
    elif centipawn_loss < 180:
        classification = "Ошибка"
        explanation = "После этого хода позиция стала заметно хуже. Попробуй рекомендованный вариант."
    else:
        classification = "Грубая ошибка"
        explanation = "Этот ход сильно ухудшил оценку позиции. Лучший ход помогает избежать потери преимущества."

    return {
        "match_id": game_id, "my_color": row["my_color"], "ply": selected, "moves_count": len(history), "fen": board.fen(),
        "best_move_uci": best_move.uci(), "best_move_san": best_san,
        "played_move_uci": played_move.uci() if played_move else "", "played_move_san": played_san,
        "classification": classification, "centipawn_loss": centipawn_loss,
        "explanation": explanation,
    }


def _hint_quota_from_conn(conn: sqlite3.Connection, user_id: str, now: float | None = None) -> dict[str, Any]:
    now = time.time() if now is None else now
    cutoff = now - HINT_WINDOW_SECONDS
    recent_free = conn.execute(
        "SELECT used_at FROM hint_usage WHERE user_id=? AND source='free' AND used_at>? ORDER BY used_at ASC",
        (user_id, cutoff),
    ).fetchall()
    free_used = len(recent_free)
    free_remaining = max(0, HINT_FREE_LIMIT - free_used)
    wallet = conn.execute("SELECT paid_hints FROM hint_wallets WHERE user_id=?", (user_id,)).fetchone()
    paid_remaining = max(0, int(wallet[0])) if wallet else 0
    next_free_at = None
    if free_remaining == 0 and recent_free:
        next_free_at = float(recent_free[0][0]) + HINT_WINDOW_SECONDS
    return {
        "free_limit": HINT_FREE_LIMIT,
        "free_used": free_used,
        "free_remaining": free_remaining,
        "paid_remaining": paid_remaining,
        "total_remaining": free_remaining + paid_remaining,
        "next_free_at": next_free_at,
        "window_seconds": HINT_WINDOW_SECONDS,
        "pack_size": HINT_PACK_SIZE,
        "pack_stars": HINT_PACK_STARS,
    }


def hints_quota_for(user_id: str) -> dict[str, Any]:
    with db() as conn:
        conn.execute("INSERT OR IGNORE INTO hint_wallets(user_id,paid_hints,updated_at) VALUES(?,0,?)", (user_id, time.time()))
        return _hint_quota_from_conn(conn, user_id)


def consume_hint_credit(user_id: str, game_id: str) -> tuple[str, dict[str, Any]]:
    now = time.time()
    with db() as conn:
        # Serialise concurrent clicks so the free daily allowance cannot be overspent.
        conn.execute("BEGIN IMMEDIATE")
        conn.execute("INSERT OR IGNORE INTO hint_wallets(user_id,paid_hints,updated_at) VALUES(?,0,?)", (user_id, now))
        quota = _hint_quota_from_conn(conn, user_id, now)
        if quota["free_remaining"] > 0:
            source = "free"
            conn.execute("INSERT INTO hint_usage(user_id,game_id,source,used_at) VALUES(?,?,?,?)", (user_id, game_id, source, now))
        elif quota["paid_remaining"] > 0:
            source = "paid"
            conn.execute("UPDATE hint_wallets SET paid_hints=paid_hints-1,updated_at=? WHERE user_id=? AND paid_hints>0", (now, user_id))
            if conn.execute("SELECT changes()").fetchone()[0] != 1:
                raise HTTPException(402, "Подсказки закончились. Купи ещё 3 за 10 ⭐.")
            conn.execute("INSERT INTO hint_usage(user_id,game_id,source,used_at) VALUES(?,?,?,?)", (user_id, game_id, source, now))
        else:
            raise HTTPException(402, "Бесплатные подсказки на сегодня закончились. Купи ещё 3 за 10 ⭐.")
        return source, _hint_quota_from_conn(conn, user_id, now)


def telegram_bot_api(method: str, payload: dict[str, Any]) -> Any:
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN не настроен")
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{BOT_TOKEN}/{method}", data=body,
        headers={"Content-Type": "application/json"}, method="POST",
    )
    with urllib.request.urlopen(req, timeout=15) as response:
        result = json.loads(response.read().decode("utf-8"))
    if not result.get("ok"):
        raise RuntimeError(str(result.get("description") or "Telegram Bot API error"))
    return result.get("result")


def require_internal_payment_auth(request: Request) -> None:
    if not INTERNAL_API_SECRET:
        raise HTTPException(503, "На сервере не настроен INTERNAL_API_SECRET.")
    supplied = request.headers.get("X-Internal-Token", "")
    if not hmac.compare_digest(supplied, INTERNAL_API_SECRET):
        raise HTTPException(401, "Недействительный внутренний ключ платежа.")


@app.get("/api/hints")
async def get_hint_quota(request: Request) -> dict[str, Any]:
    player = request_player(request)
    return hints_quota_for(player.user_id)


@app.post("/api/games/{game_id}/hint")
async def request_game_hint(game_id: str, request: Request) -> dict[str, Any]:
    player = request_player(request)
    game = games.get(game_id)
    if not game:
        raise HTTPException(404, "Партия не найдена или сервер ещё не восстановил её.")

    # Avoid spending a hint or CPU time when the player has no balance.
    quota_before = hints_quota_for(player.user_id)
    if quota_before["total_remaining"] <= 0:
        raise HTTPException(402, "Бесплатные подсказки на 24 часа закончились. Купи ещё 3 за 10 ⭐.")

    async with game.lock:
        color = game.player_color(player.user_id)
        if color is None:
            raise HTTPException(403, "Ты не участник этой партии.")
        if game.status != "active":
            raise HTTPException(409, "Подсказка доступна только во время активной партии.")
        if color != game.board.turn:
            raise HTTPException(409, "Подсказка доступна только в твой ход.")
        board_snapshot = game.board.copy(stack=False)
        fen_snapshot = game.board.fen()

    if not any(board_snapshot.legal_moves):
        raise HTTPException(409, "В этой позиции нет доступных ходов.")
    try:
        # The existing expert search is deterministic and always returns a legal move.
        best_move = await asyncio.to_thread(choose_bot_move, board_snapshot.copy(), "expert")
    except Exception:
        best_move = next(iter(board_snapshot.legal_moves), None)
    if best_move is None or best_move not in board_snapshot.legal_moves:
        best_move = next(iter(board_snapshot.legal_moves), None)
    if best_move is None:
        raise HTTPException(409, "Не удалось найти легальный ход в этой позиции.")
    best_san = board_snapshot.san(best_move)

    # Re-check position and turn after search. If the opponent moved during analysis,
    # do not charge a hint for a stale recommendation.
    async with game.lock:
        if game.status != "active" or game.player_color(player.user_id) != game.board.turn or game.board.fen() != fen_snapshot:
            raise HTTPException(409, "Позиция изменилась во время подсказки. Запроси её ещё раз.")
        source, quota = consume_hint_credit(player.user_id, game_id)

    return {
        "game_id": game_id, "fen": fen_snapshot, "uci": best_move.uci(),
        "from": best_move.uci()[:2], "to": best_move.uci()[2:4], "san": best_san,
        "source": source, "quota": quota,
    }


@app.post("/api/hints/invoice")
async def create_hint_invoice(request: Request) -> dict[str, Any]:
    player = request_player(request)
    # Telegram Stars purchases must be tied to a real Telegram account, not local dev IDs.
    if not player.user_id.isdigit():
        raise HTTPException(403, "Покупка подсказок за Stars доступна только внутри Telegram.")
    if not BOT_TOKEN:
        raise HTTPException(503, "На сервере не настроен BOT_TOKEN.")
    if not INTERNAL_API_SECRET:
        raise HTTPException(503, "Для оплаты настрой INTERNAL_API_SECRET на сервере и у бота.")

    payload = "hintpack_" + uuid.uuid4().hex
    now = time.time()
    with db() as conn:
        conn.execute("UPDATE hint_orders SET status='expired' WHERE status='pending' AND created_at<?", (now - HINT_ORDER_TTL_SECONDS,))
        conn.execute(
            "INSERT INTO hint_orders(payload,user_id,hints,amount_stars,status,created_at) VALUES(?,?,?,?, 'pending',?)",
            (payload, player.user_id, HINT_PACK_SIZE, HINT_PACK_STARS, now),
        )
    try:
        invoice_url = await asyncio.to_thread(
            telegram_bot_api,
            "createInvoiceLink",
            {
                "title": "3 подсказки ChessOnline",
                "description": "Ещё три подсказки для шахматных партий.",
                "payload": payload,
                "currency": "XTR",
                "prices": [{"label": "3 подсказки", "amount": HINT_PACK_STARS}],
            },
        )
    except Exception as error:
        with db() as conn:
            conn.execute("UPDATE hint_orders SET status='failed' WHERE payload=? AND status='pending'", (payload,))
        raise HTTPException(502, "Telegram не смог создать счёт Stars. Проверь настройки бота и попробуй позже.") from error
    return {"invoice_url": str(invoice_url), "hints": HINT_PACK_SIZE, "stars": HINT_PACK_STARS}


@app.post("/api/internal/hints/precheckout")
async def validate_hint_precheckout(body: HintPaymentPreCheckoutBody, request: Request) -> dict[str, Any]:
    require_internal_payment_auth(request)
    now = time.time()
    with db() as conn:
        row = conn.execute("SELECT user_id,hints,amount_stars,status,created_at FROM hint_orders WHERE payload=?", (body.payload,)).fetchone()
    valid = bool(
        row and row["status"] == "pending" and now - float(row["created_at"]) <= HINT_ORDER_TTL_SECONDS
        and str(row["user_id"]) == body.user_id and body.currency == "XTR"
        and int(row["amount_stars"]) == body.total_amount == HINT_PACK_STARS
        and int(row["hints"]) == HINT_PACK_SIZE
    )
    if not valid:
        return {"ok": False, "error_message": "Заказ подсказок недействителен или устарел. Создай новый счёт в ChessOnline."}
    return {"ok": True}


@app.post("/api/internal/hints/complete")
async def complete_hint_payment(body: HintPaymentCompleteBody, request: Request) -> dict[str, Any]:
    require_internal_payment_auth(request)
    now = time.time()
    with db() as conn:
        conn.execute("BEGIN IMMEDIATE")
        existing = conn.execute(
            "SELECT payload,user_id FROM hint_orders WHERE telegram_charge_id=?",
            (body.telegram_payment_charge_id,),
        ).fetchone()
        if existing:
            if str(existing["user_id"]) != body.user_id or existing["payload"] != body.payload:
                raise HTTPException(409, "Платёж уже привязан к другому заказу.")
            wallet = conn.execute("SELECT paid_hints FROM hint_wallets WHERE user_id=?", (body.user_id,)).fetchone()
            return {"status": "already_credited", "paid_remaining": int(wallet[0]) if wallet else 0}

        order = conn.execute("SELECT * FROM hint_orders WHERE payload=?", (body.payload,)).fetchone()
        valid = bool(
            order and order["status"] == "pending" and now - float(order["created_at"]) <= HINT_ORDER_TTL_SECONDS
            and str(order["user_id"]) == body.user_id and body.currency == "XTR"
            and int(order["amount_stars"]) == body.total_amount == HINT_PACK_STARS
            and int(order["hints"]) == HINT_PACK_SIZE
        )
        if not valid:
            raise HTTPException(400, "Оплата не соответствует ожидающему заказу подсказок.")

        conn.execute("INSERT OR IGNORE INTO hint_wallets(user_id,paid_hints,updated_at) VALUES(?,0,?)", (body.user_id, now))
        conn.execute("UPDATE hint_wallets SET paid_hints=paid_hints+?,updated_at=? WHERE user_id=?", (HINT_PACK_SIZE, now, body.user_id))
        conn.execute(
            "UPDATE hint_orders SET status='paid',paid_at=?,telegram_charge_id=? WHERE payload=? AND status='pending'",
            (now, body.telegram_payment_charge_id, body.payload),
        )
        wallet = conn.execute("SELECT paid_hints FROM hint_wallets WHERE user_id=?", (body.user_id,)).fetchone()
    return {"status": "credited", "added": HINT_PACK_SIZE, "paid_remaining": int(wallet[0]) if wallet else HINT_PACK_SIZE}


@app.get("/api/arena")
async def get_arena_progress(request: Request) -> dict[str, Any]:
    player = request_player(request)
    return arena_progress_for(player.user_id)


@app.post("/api/games")
async def create_game(body: CreateGameBody, request: Request) -> dict[str, Any]:
    player = request_player(request)
    if body.mode == "arena":
        arena_number = arena_level_number(body.level)
        if not arena_number: raise HTTPException(400, "Неизвестный уровень арены.")
        progress = arena_progress_for(player.user_id)
        if arena_number > progress["highest_unlocked"]:
            raise HTTPException(403, "Сначала победи на предыдущем уровне арены.")
        # Arena levels have fixed player-only clocks; the bot has no time limit.
        body.time_control = int(ARENA_LEVELS[arena_number - 1]["time_control"])
    else:
        if body.time_control not in TIME_CONTROLS: raise HTTPException(400, "Выбери доступное время партии.")
        if body.level not in {"beginner", "medium", "expert"} and body.mode == "bot":
            raise HTTPException(400, "Неизвестная сложность бота.")
    game = await create_game_instance(body.mode, body.level, player, None, body.time_control)
    state = state_for(game, player.user_id)
    return {"game_id": game.game_id, "invite_url": invite_link(game.game_id), "state": state}


@app.get("/api/games/active")
async def active_game(request: Request) -> dict[str, Any] | None:
    player = request_player(request)
    candidates = [g for g in games.values() if g.status in {"waiting", "active"} and g.player_color(player.user_id) is not None]
    if not candidates:
        return None
    game = max(candidates, key=lambda item: item.started_at)
    return {"game_id": game.game_id, "state": state_for(game, player.user_id)}


@app.delete("/api/games/{game_id}/invite")
async def cancel_game_invite(game_id: str, request: Request) -> dict[str, str]:
    player = request_player(request)
    game = games.get(game_id)
    if not game or game.mode != "friend" or game.white.user_id != player.user_id:
        raise HTTPException(404, "Приглашение не найдено.")
    async with game.lock:
        if game.status != "waiting" or game.black is not None:
            raise HTTPException(409, "Друг уже присоединился. Это приглашение нельзя отменить.")
        game.status = "cancelled"
        persist_game(game)
    return {"status": "cancelled"}


@app.post("/api/games/{game_id}/join")
async def join_game(game_id: str, request: Request) -> dict[str, Any]:
    player = request_player(request)
    game = games.get(game_id)
    if not game: raise HTTPException(404, "Комната не найдена. Возможно, сервер перезапускался.")
    if game.status == "cancelled": raise HTTPException(410, "Приглашение отменено создателем. Попроси новую ссылку.")
    async with game.lock:
        existing = game.player_color(player.user_id)
        if existing is None:
            if game.mode in {"bot", "arena"}: raise HTTPException(409, "Это игра против компьютера.")
            if game.black is not None: raise HTTPException(409, "В этой комнате уже есть два игрока.")
            game.black, game.status, game.turn_started_at, game.started_at = player, "active", time.time(), time.time()
            ensure_timer(game)
        game.disconnects.pop(player.user_id, None)
        persist_game(game)
    await broadcast(game)
    return {"state": state_for(game, player.user_id)}


@app.get("/api/games/{game_id}")
async def get_game(game_id: str, request: Request) -> dict[str, Any]:
    player = request_player(request)
    game = games.get(game_id)
    if not game or game.player_color(player.user_id) is None: raise HTTPException(404, "Игра не найдена или у тебя нет доступа.")
    game.disconnects.pop(player.user_id, None)
    return {"state": state_for(game, player.user_id)}


def cleanup_expired_match_queue(now: float | None = None) -> set[str]:
    """Remove queue entries that have waited for three minutes."""
    current = time.time() if now is None else now
    expired: set[str] = set()
    for user_id, entry in list(match_queue.items()):
        queued_at = float(entry.get("queued_at", current)) if isinstance(entry, dict) else current
        if current - queued_at >= MATCHMAKING_TIMEOUT_SECONDS:
            match_queue.pop(user_id, None)
            expired.add(user_id)
    return expired


def queue_times_compatible(first: int | None, second: int | None) -> bool:
    """Any-time searches can pair with every time control; fixed times must match."""
    return first is None or second is None or first == second


@app.post("/api/matchmaking")
async def matchmaking(body: MatchmakingBody, request: Request) -> dict[str, Any]:
    player = request_player(request)
    if body.time_control is not None and body.time_control not in TIME_CONTROLS:
        raise HTTPException(400, "Выбери доступное время партии или вариант «Любое время».")
    now = time.time()
    async with matchmaking_lock:
        cleanup_expired_match_queue(now)
        match_found.pop(player.user_id, None)
        match_queue.pop(player.user_id, None)

        opponent_id = None
        opponent_entry = None
        for queued_id, entry in match_queue.items():
            if queued_id == player.user_id:
                continue
            other_time = entry.get("time_control") if isinstance(entry, dict) else entry
            if not queue_times_compatible(body.time_control, other_time):
                continue
            row = profile_row(queued_id)
            # Ignore a player who stopped sending requests and is no longer online.
            if not row or now - float(row.get("last_seen", 0)) > 60:
                continue
            opponent_id, opponent_entry = queued_id, entry
            break

        if opponent_id:
            match_queue.pop(opponent_id, None)
            opponent = player_by_id(opponent_id)
            if not opponent:
                match_queue[player.user_id] = {"time_control": body.time_control, "queued_at": now}
                return {"waiting": True, "remaining_seconds": MATCHMAKING_TIMEOUT_SECONDS}

            opponent_time = opponent_entry.get("time_control") if isinstance(opponent_entry, dict) else opponent_entry
            if body.time_control is None and opponent_time is not None:
                actual_time = int(opponent_time)
            elif body.time_control is not None:
                actual_time = int(body.time_control)
            elif opponent_time is not None:
                actual_time = int(opponent_time)
            else:
                actual_time = 10

            game = await create_game_instance("online", "medium", opponent, player, actual_time)
            match_found[opponent_id] = game.game_id
            match_found[player.user_id] = game.game_id
            await broadcast(game)
            return {"waiting": False, "game_id": game.game_id, "state": state_for(game, player.user_id)}

        match_queue[player.user_id] = {"time_control": body.time_control, "queued_at": now}
    return {"waiting": True, "remaining_seconds": MATCHMAKING_TIMEOUT_SECONDS}


@app.get("/api/matchmaking")
async def matchmaking_status(request: Request) -> dict[str, Any]:
    player = request_player(request)
    now = time.time()
    async with matchmaking_lock:
        expired_ids = cleanup_expired_match_queue(now)
        game_id = match_found.pop(player.user_id, None)
        if game_id and game_id in games:
            return {"waiting": False, "game_id": game_id, "state": state_for(games[game_id], player.user_id)}
        if player.user_id in expired_ids:
            return {"waiting": False, "expired": True}
        entry = match_queue.get(player.user_id)
        if entry is None:
            return {"waiting": False, "expired": True}
        queued_at = float(entry.get("queued_at", now)) if isinstance(entry, dict) else now
        remaining = max(0, MATCHMAKING_TIMEOUT_SECONDS - int(now - queued_at))
        return {"waiting": True, "remaining_seconds": remaining}


@app.delete("/api/matchmaking")
async def matchmaking_cancel(request: Request) -> dict[str, str]:
    player = request_player(request)
    async with matchmaking_lock:
        match_queue.pop(player.user_id, None)
        match_found.pop(player.user_id, None)
    return {"status": "cancelled"}


async def send_telegram_invite(chat_id: str, game_id: str, inviter_name: str) -> bool:
    if not BOT_TOKEN:
        return False
    photo_path = WEB_DIR / "chessonline_invite.jpg"
    if not photo_path.is_file():
        return False
    app_url = f"{WEBAPP_URL}/?game={quote(game_id)}" if WEBAPP_URL else invite_link(game_id)
    caption = (
        "♟ ТЕБЯ ПРИГЛАШАЮТ В CHESSONLINE!\n\n"
        "⚔️ Твой друг бросает тебе шахматный вызов!\n"
        "Готов проверить свои навыки и побороться за победу? 🔥\n\n"
        f"👑 Игрок: {inviter_name}\n♟ Режим: Игра с другом"
    )
    markup = {"inline_keyboard": [[{"text": "♟ ПРИНЯТЬ ВЫЗОВ", "web_app": {"url": app_url}}]]}
    def send() -> bool:
        boundary = "----ChessOnlineInviteBoundary7MA4YWxkTrZu0gW"
        chunks: list[bytes] = []
        def field(name: str, value: str) -> None:
            chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8"))
        field("chat_id", str(chat_id))
        field("caption", caption)
        field("reply_markup", json.dumps(markup, ensure_ascii=False))
        chunks.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"photo\"; filename=\"chessonline_invite.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".encode())
        chunks.append(photo_path.read_bytes())
        chunks.append(f"\r\n--{boundary}--\r\n".encode())
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendPhoto", data=b"".join(chunks),
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                result = json.loads(response.read().decode("utf-8"))
                return bool(result.get("ok"))
        except (urllib.error.URLError, TimeoutError, ValueError, OSError):
            return False
    return await asyncio.to_thread(send)

@app.post("/api/games/{game_id}/invite/{friend_id}")
async def notify_friend_invite(game_id: str, friend_id: str, request: Request) -> dict[str, Any]:
    player = request_player(request)
    game = games.get(game_id)
    if not game or game.white.user_id != player.user_id or game.mode != "friend":
        raise HTTPException(404, "Комната приглашения не найдена.")
    with db() as conn:
        row = conn.execute("SELECT status FROM friends WHERE user_id=? AND friend_id=?", (player.user_id, friend_id)).fetchone()
    if not row or row["status"] != "accepted":
        raise HTTPException(403, "Приглашать можно только друзей.")
    sent = await send_telegram_invite(friend_id, game_id, player.name)
    return {"sent": sent, "message": "Приглашение отправлено в Telegram." if sent else "Не удалось отправить уведомление. Поделись ссылкой на комнату вручную."}


@app.websocket("/ws/{game_id}")
async def game_socket(websocket: WebSocket, game_id: str) -> None:
    game = games.get(game_id)
    if not game:
        await websocket.close(code=4404, reason="Game not found"); return
    try:
        player = websocket_player(websocket)
    except HTTPException:
        await websocket.close(code=4401, reason="Open the Mini App through Telegram"); return
    if game.player_color(player.user_id) is None:
        await websocket.close(code=4403, reason="Not a player in this game"); return
    await websocket.accept()
    async with game.lock:
        game.sockets.setdefault(player.user_id, set()).add(websocket)
        game.disconnects.pop(player.user_id, None)
        if game.status == "active" and not game.disconnects:
            game.turn_started_at = time.time()
            persist_game(game)
        if game.status == "active": ensure_timer(game)
    await websocket.send_json({"type": "state", "state": state_for(game, player.user_id)})
    await broadcast(game)
    try:
        while True:
            data = await websocket.receive_json()
            event = data.get("type")
            if event == "move":
                message = ""; should_bot_move = False
                async with game.lock:
                    color = game.player_color(player.user_id)
                    uci = str(data.get("uci", ""))
                    try: move = chess.Move.from_uci(uci)
                    except ValueError: move = None
                    white_left, black_left = game_time(game)
                    active_left = white_left if game.board.turn == chess.WHITE else black_left
                    if game.status != "active": message = "Игра уже завершена или ждёт соперника."
                    elif color is None or color != game.board.turn: message = "Сейчас не твой ход."
                    elif active_left <= 0:
                        game.white_time, game.black_time = white_left, black_left
                        game.status = "finished"; game.result = "0-1" if color == chess.WHITE else "1-0"; finalize_game(game)
                        message = "Время вышло."
                    elif move is None or move not in game.board.legal_moves: message = "Недопустимый ход. Выбери подсвеченную клетку."
                    else:
                        if color == chess.WHITE: game.white_time = white_left
                        else: game.black_time = black_left
                        san, move_number = game.board.san(move), game.board.fullmove_number
                        game.board.push(move); game.last_move = move.uci()
                        game.history.append({"san": san, "uci": move.uci(), "color": "white" if color == chess.WHITE else "black", "number": move_number})
                        game.draw_offer_by = None; game.turn_started_at = time.time()
                        outcome_for(game)
                        should_bot_move = game.mode in {"bot", "arena"} and game.status == "active" and game.board.turn == chess.BLACK
                        persist_game(game)
                await broadcast(game)
                if message: await websocket.send_json({"type": "error", "message": message})
                elif should_bot_move: await make_bot_move(game)

            elif event == "resign":
                async with game.lock:
                    color = game.player_color(player.user_id)
                    if color is not None and game.status == "active":
                        game.white_time, game.black_time = game_time(game)
                        game.status = "finished"; game.result = "0-1" if color == chess.WHITE else "1-0"; finalize_game(game)
                await broadcast(game)

            elif event == "offer_draw":
                async with game.lock:
                    if game.mode not in {"bot", "arena"} and game.status == "active": game.draw_offer_by = player.user_id; persist_game(game)
                await broadcast(game)

            elif event == "accept_draw":
                async with game.lock:
                    if game.draw_offer_by and game.draw_offer_by != player.user_id and game.status == "active":
                        game.status = "finished"; game.result = "1/2-1/2"; game.white_time, game.black_time = game_time(game); finalize_game(game)
                await broadcast(game)

            elif event == "reaction":
                emoji = str(data.get("emoji", ""))
                if emoji in ALLOWED_REACTIONS:
                    # Echo the reaction to every connected player, including the sender.
                    # This makes the sender see the same animation as the opponent.
                    payload = {
                        "type": "reaction",
                        "emoji": emoji,
                        "from": player.name,
                        "from_user_id": player.user_id,
                    }
                    for sockets in list(game.sockets.values()):
                        for peer in list(sockets):
                            try: await peer.send_json(payload)
                            except Exception: pass

            elif event == "rematch":
                async with game.lock:
                    if game.status != "finished": continue
                    if game.mode in {"bot", "arena"}:
                        new_game = await create_game_instance(game.mode, game.level, player, None, game.time_control)
                        for peer in list(game.sockets.get(player.user_id, set())):
                            try: await peer.send_json({"type": "rematch_ready", "game_id": new_game.game_id})
                            except Exception: pass
                    elif game.rematch_offer_by and game.rematch_offer_by != player.user_id and game.white and game.black:
                        first = player_by_id(player.user_id)
                        second = player_by_id(game.black.user_id if player.user_id == game.white.user_id else game.white.user_id)
                        if first and second:
                            new_game = await create_game_instance("friend", "medium", first, second, game.time_control)
                            game.rematch_offer_by = "ready:" + new_game.game_id
                            persist_game(game)
                            for sockets in game.sockets.values():
                                for peer in list(sockets):
                                    try: await peer.send_json({"type": "rematch_ready", "game_id": new_game.game_id})
                                    except Exception: pass
                    else:
                        game.rematch_offer_by = player.user_id; persist_game(game)
                        for sockets in game.sockets.values():
                            for peer in list(sockets):
                                try: await peer.send_json({"type": "rematch_offer", "from": player.name})
                                except Exception: pass

            elif event == "ping":
                await websocket.send_json({"type": "pong"})
    except WebSocketDisconnect:
        pass
    except Exception:
        try: await websocket.close(code=1011)
        except Exception: pass
    finally:
        game.sockets.get(player.user_id, set()).discard(websocket)
        if not game.sockets.get(player.user_id) and game.status == "active":
            async with game.lock:
                if not game.sockets.get(player.user_id) and game.status == "active":
                    game.white_time, game.black_time = game_time(game)
                    game.disconnects[player.user_id] = time.time()
                    persist_game(game)
            await broadcast(game)


@app.post("/api/presence")
async def presence(request: Request) -> dict[str, str]:
    player = request_player(request)
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=DEV_MODE, workers=1)
