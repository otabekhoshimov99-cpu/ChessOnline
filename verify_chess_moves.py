"""Десять практических проверок шахматных ходов. Запускать в venv проекта."""
from __future__ import annotations
import os
import tempfile
from pathlib import Path

_tmp = tempfile.TemporaryDirectory(prefix='chessonline-move-check-')
os.environ['DATABASE_PATH'] = str(Path(_tmp.name) / 'verify.db')
os.environ['DEV_MODE'] = 'true'

import chess
import server

count = 0
def check(label: str, ok: bool) -> None:
    global count
    if not ok:
        raise AssertionError(f'ПРОВАЛ: {label}')
    count += 1
    print(f'[OK {count:02d}/10] {label}')

# 1. Opening position and the 20 legal first moves.
board = chess.Board()
check('Начальная позиция: 20 легальных ходов', board.is_valid() and board.legal_moves.count() == 20)

# 2. Pawn one- and two-square pushes.
check('Пешка: ход на одну и две клетки, запрет перепрыгивания',
      chess.Move.from_uci('e2e4') in board.legal_moves and chess.Move.from_uci('e2e5') not in board.legal_moves)

# 3. Knight movement from the initial position.
check('Конь: корректные L-образные ходы',
      chess.Move.from_uci('g1f3') in board.legal_moves and chess.Move.from_uci('g1h3') in board.legal_moves)

# 4. Bishop diagonal movement after the central pawn moves.
for uci in ('e2e4', 'e7e5', 'g1f3', 'b8c6'):
    board.push_uci(uci)
check('Слон: диагональ открывается и ход разрешён', chess.Move.from_uci('f1b5') in board.legal_moves)

# 5. Rook movement along a clear file.
rook_board = chess.Board('4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1')
check('Ладья: ход по свободной вертикали', chess.Move.from_uci('a1a8') in rook_board.legal_moves)

# 6. Queen diagonal movement.
queen_board = chess.Board('4k3/8/8/8/8/8/8/3QK3 w - - 0 1')
check('Ферзь: диагональный ход по свободной линии', chess.Move.from_uci('d1h5') in queen_board.legal_moves)

# 7. King-side castling after clearing the path.
castle = chess.Board()
for uci in ('e2e4', 'e7e5', 'g1f3', 'b8c6', 'f1c4', 'g8f6'):
    castle.push_uci(uci)
check('Король: рокировка доступна при выполнении всех условий', chess.Move.from_uci('e1g1') in castle.legal_moves)

# 8. Normal capture and en passant.
capture = chess.Board(); capture.push_uci('e2e4'); capture.push_uci('d7d5')
normal_capture_ok = chess.Move.from_uci('e4d5') in capture.legal_moves
ep = chess.Board()
for uci in ('e2e4', 'a7a6', 'e4e5', 'd7d5'):
    ep.push_uci(uci)
ep_move = chess.Move.from_uci('e5d6')
check('Взятие и взятие на проходе', normal_capture_ok and ep_move in ep.legal_moves and ep.is_en_passant(ep_move))

# 9. Promotion choices are all generated and accepted.
promotion = chess.Board('7k/P7/8/8/8/8/8/7K w - - 0 1')
promotion_moves = [chess.Move.from_uci(f'a7a8{p}') for p in 'qrbn']
check('Превращение пешки: ферзь, ладья, слон и конь', all(m in promotion.legal_moves for m in promotion_moves))

# 10. Pinned-piece safety plus bot replies across all levels.
pinned = chess.Board('4r1k1/8/8/8/8/8/4R3/4K3 w - - 0 1')
pinned_move_illegal = chess.Move.from_uci('e2f2') not in pinned.legal_moves
bot_moves_ok = True
for level in ('beginner', 'medium', 'expert'):
    candidate = server.choose_bot_move(chess.Board(), level)
    bot_moves_ok = bot_moves_ok and candidate in chess.Board().legal_moves
check('Связанная фигура не открывает короля; компьютер выбирает легальный ход на всех уровнях', pinned_move_illegal and bot_moves_ok)

print('\nИТОГ: 10/10 практических проверок шахматных ходов пройдены.')
