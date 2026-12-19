from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import random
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
BOT_USERNAME = os.getenv("BOT_USERNAME", "").strip().lstrip("@")
WEBAPP_SHORT_NAME = os.getenv("WEBAPP_SHORT_NAME", "").strip()
WEBAPP_URL = os.getenv("WEBAPP_URL", "").strip().rstrip("/")
DEV_MODE = os.getenv("DEV_MODE", "true").lower() in {"1", "true", "yes", "on"}
AUTH_MAX_AGE = max(60, int(os.getenv("AUTH_MAX_AGE_SECONDS", "86400")))
DISCONNECT_GRACE_SECONDS = max(15, int(os.getenv("DISCONNECT_GRACE_SECONDS", "60")))
ALLOWED_REACTIONS = {"👍", "🔥", "👏", "😂", "😮", "🤔", "❤️", "😎"}
TIME_CONTROLS = {1, 3, 5, 10, 15, 30}

app = FastAPI(title="ChessOnline Mini App", version="2.3.0")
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
        CREATE TABLE IF NOT EXISTS games (
            game_id TEXT PRIMARY KEY, mode TEXT NOT NULL, level TEXT NOT NULL, white_id TEXT NOT NULL,
            black_id TEXT, status TEXT NOT NULL, result TEXT, fen TEXT NOT NULL, history_json TEXT NOT NULL,
            last_move TEXT, draw_offer_by TEXT, time_control INTEGER NOT NULL DEFAULT 10,
            white_time REAL NOT NULL DEFAULT 600, black_time REAL NOT NULL DEFAULT 600,
            turn_started_at REAL NOT NULL, started_at REAL NOT NULL, updated_at REAL NOT NULL,
            rematch_offer_by TEXT, result_recorded INTEGER NOT NULL DEFAULT 0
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
    mode: Literal["friend", "bot", "online"]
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
match_queue: dict[str, int] = {}
match_found: dict[str, str] = {}
matchmaking_lock = asyncio.Lock()


class CreateGameBody(BaseModel):
    mode: Literal["friend", "bot"] = "friend"
    level: Literal["beginner", "medium", "expert"] = "medium"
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
    time_control: int = Field(default=10, ge=1, le=30)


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
    if BOT_TOKEN:
        if not init_data:
            raise HTTPException(status_code=401, detail="Открой игру через Telegram-бота.")
        return player_from_user(verify_telegram_init_data(init_data))
    if not DEV_MODE:
        raise HTTPException(status_code=503, detail="Настрой BOT_TOKEN для запуска в Telegram.")
    safe_id = (dev_id or "").strip()[:80]
    if not safe_id:
        raise HTTPException(status_code=401, detail="Не найден ID тестового игрока.")
    clean_name = (dev_name or "").strip()[:32]
    return Player("dev:" + safe_id, clean_name or "Игрок " + safe_id[-4:])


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
    # Use a regular bot deep link so the bot receives /start game_<id>.
    # bot.py then opens the Mini App with ?game=<id>, preserving the room.
    start_payload = "game_" + game_id
    if BOT_USERNAME:
        return f"https://t.me/{BOT_USERNAME}?start={quote(start_payload)}"
    if WEBAPP_URL:
        return f"{WEBAPP_URL}/?game={quote(game_id)}"
    return f"/?game={quote(game_id)}"


def game_time(game: Game) -> tuple[float, float]:
    white_time, black_time = game.white_time, game.black_time
    if game.status == "active":
        elapsed = max(0.0, time.time() - game.turn_started_at)
        if game.board.turn == chess.WHITE: white_time = max(0.0, white_time - elapsed)
        else: black_time = max(0.0, black_time - elapsed)
    return white_time, black_time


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
        "is_my_turn": color is not None and color == game.board.turn,
        "invite_url": invite_link(game.game_id) if game.mode == "friend" else None,
        "turn_name": game.player(game.board.turn).name if game.player(game.board.turn) else ("Компьютер" if game.mode == "bot" else "Соперник"),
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
    elif game.mode == "bot" and game.black:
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
            # Elo is changed only in player-vs-player games.
            if game.mode in {"friend", "online"} and opponent_id != "bot":
                opponent_rating = initial_ratings.get(opponent_id)
                if opponent_rating is not None:
                    delta = _elo_delta(int(own["rating"]), opponent_rating, score)
                    conn.execute("UPDATE players SET rating=MAX(100, rating+?) WHERE user_id=?", (delta, player.user_id))
                    new_rating = max(100, int(own["rating"]) + delta)
                    conn.execute("INSERT INTO rating_events(user_id,delta,rating_after,created_at) VALUES(?,?,?,?)", (player.user_id, delta, new_rating, time.time()))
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
    outcome = game.board.outcome(claim_draw=True)
    if outcome is None:
        return
    game.status = "finished"
    game.result = outcome.result()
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


async def create_game_instance(mode: Literal["friend", "bot", "online"], level: str, white: Player, black: Player | None, time_control: int) -> Game:
    now = time.time()
    is_ready = mode == "bot" or black is not None
    game = Game(
        game_id=uuid.uuid4().hex[:12], mode=mode, level=level, board=chess.Board(), white=white,
        black=Player("bot", "Компьютер") if mode == "bot" else black,
        status="active" if is_ready else "waiting", time_control=time_control,
        white_time=time_control * 60, black_time=time_control * 60, turn_started_at=now, started_at=now,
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
        if game.status != "active" or game.mode != "bot" or game.board.turn != chess.BLACK:
            return
        board_copy, level = game.board.copy(), game.level

    try:
        move = await asyncio.to_thread(choose_bot_move, board_copy, level)
    except Exception:
        # A search failure must not leave the human waiting forever.
        move = None

    async with game.lock:
        if game.status != "active" or game.mode != "bot" or game.board.turn != chess.BLACK:
            return

        white_left, black_left = game_time(game)
        game.white_time, game.black_time = white_left, black_left
        if black_left <= 0:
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
                active_left = white_left if game.board.turn == chess.WHITE else black_left
                if active_left <= 0:
                    loser = game.board.turn
                    game.white_time, game.black_time = white_left, black_left
                    game.status = "finished"
                    game.result = "0-1" if loser == chess.WHITE else "1-0"
                    finalize_game(game)
                else:
                    pass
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
                time_control=row["time_control"], white_time=row["white_time"], black_time=row["black_time"],
                turn_started_at=row["turn_started_at"], started_at=row["started_at"],
                rematch_offer_by=row["rematch_offer_by"], result_recorded=bool(row["result_recorded"]),
            )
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
    return {"status": "ok", "service": "ChessOnline Mini App", "version": "2.1.0"}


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


@app.post("/api/games")
async def create_game(body: CreateGameBody, request: Request) -> dict[str, Any]:
    player = request_player(request)
    if body.time_control not in TIME_CONTROLS: raise HTTPException(400, "Выбери доступное время партии.")
    game = await create_game_instance(body.mode, body.level, player, None, body.time_control)
    state = state_for(game, player.user_id)
    return {"game_id": game.game_id, "invite_url": invite_link(game.game_id), "state": state}


@app.post("/api/games/{game_id}/join")
async def join_game(game_id: str, request: Request) -> dict[str, Any]:
    player = request_player(request)
    game = games.get(game_id)
    if not game: raise HTTPException(404, "Комната не найдена. Возможно, сервер перезапускался.")
    async with game.lock:
        existing = game.player_color(player.user_id)
        if existing is None:
            if game.mode == "bot": raise HTTPException(409, "Это игра против компьютера.")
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


@app.post("/api/matchmaking")
async def matchmaking(body: MatchmakingBody, request: Request) -> dict[str, Any]:
    player = request_player(request)
    if body.time_control not in TIME_CONTROLS: raise HTTPException(400, "Выбери доступное время партии.")
    async with matchmaking_lock:
        match_found.pop(player.user_id, None)
        match_queue.pop(player.user_id, None)
        opponent_id = next((uid for uid, queued_time in match_queue.items() if uid != player.user_id and queued_time == body.time_control and profile_row(uid)), None)
        if opponent_id:
            match_queue.pop(opponent_id, None)
            opponent = player_by_id(opponent_id)
            if not opponent: return {"waiting": True}
            game = await create_game_instance("online", "medium", opponent, player, body.time_control)
            match_found[opponent_id] = game.game_id
            match_found[player.user_id] = game.game_id
            await broadcast(game)
            return {"waiting": False, "game_id": game.game_id, "state": state_for(game, player.user_id)}
        match_queue[player.user_id] = body.time_control
    return {"waiting": True}


@app.get("/api/matchmaking")
async def matchmaking_status(request: Request) -> dict[str, Any]:
    player = request_player(request)
    async with matchmaking_lock:
        game_id = match_found.pop(player.user_id, None)
        if game_id and game_id in games:
            return {"waiting": False, "game_id": game_id, "state": state_for(games[game_id], player.user_id)}
        return {"waiting": player.user_id in match_queue}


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
    url = invite_link(game_id)
    payload = {
        "chat_id": chat_id,
        "text": f"♟ {inviter_name} приглашает тебя сыграть в ChessOnline!",
        "reply_markup": {"inline_keyboard": [[{"text": "Принять приглашение", "url": url}]]},
    }
    def send() -> bool:
        request = urllib.request.Request(
            f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage",
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=8) as response:
                result = json.loads(response.read().decode("utf-8"))
                return bool(result.get("ok"))
        except (urllib.error.URLError, TimeoutError, ValueError):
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
    game.sockets.setdefault(player.user_id, set()).add(websocket)
    game.disconnects.pop(player.user_id, None)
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
                        should_bot_move = game.mode == "bot" and game.status == "active" and game.board.turn == chess.BLACK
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
                    if game.mode != "bot" and game.status == "active": game.draw_offer_by = player.user_id; persist_game(game)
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
                    if game.mode == "bot":
                        new_game = await create_game_instance("bot", game.level, player, None, game.time_control)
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
            game.disconnects[player.user_id] = time.time()
            asyncio.create_task(disconnect_forfeit(game, player.user_id))


@app.post("/api/presence")
async def presence(request: Request) -> dict[str, str]:
    player = request_player(request)
    return {"status": "ok"}


if __name__ == "__main__":
    import uvicorn
    uvicorn.run("server:app", host="0.0.0.0", port=int(os.getenv("PORT", "8000")), reload=DEV_MODE, workers=1)
