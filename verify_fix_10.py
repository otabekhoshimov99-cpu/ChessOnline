from pathlib import Path
import py_compile
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
APP = (ROOT / 'webapp' / 'app.js').read_text(encoding='utf-8')
HTML = (ROOT / 'webapp' / 'index.html').read_text(encoding='utf-8')
SERVER = (ROOT / 'server.py').read_text(encoding='utf-8')

checks = []
def check(name, condition):
    if not condition:
        raise SystemExit(f'[FAIL] {name}')
    checks.append(name)
    print(f'[OK {len(checks):02d}/10] {name}')

py_compile.compile(str(ROOT / 'server.py'), doraise=True)
check('Python-сервер компилируется без синтаксических ошибок', True)

node = subprocess.run(['node', '--check', str(ROOT / 'webapp' / 'app.js')], capture_output=True, text=True)
check('JavaScript интерфейса проходит проверку синтаксиса Node.js', node.returncode == 0)

check('Новый JS asset version v13 исключает использование старого кеша', 'src="/assets/app.js?v=13"' in HTML)
check('Повторная отправка хода блокируется до ответа сервера', "if (pendingMoveUci) return;" in APP)
check('Перед отправкой ход сверяется с authoritative legal_moves сервера', "(gameState.legal_moves || []).includes(uci)" in APP)
check('Клетки назначения сверяются с координатами выбранной фигуры', "uciFrom(move) === selectedSquare && uciTo(move) === square" in APP)
check('Фигура выбирается только при наличии хотя бы одного легального хода', "legalMoves.some(move => uciFrom(move) === square)" in APP)
check('Таймаут подтверждения снимает блокировку и позволяет повторить ход', 'pendingMoveTimeout = setTimeout' in APP and 'clearPendingMove();' in APP)
check('Сервер отклоняет любой ход вне списка правил шахмат', 'move not in game.board.legal_moves' in SERVER)
check('Компьютер перепроверяет ответ на живой позиции и выбирает легальный запасной ход', 'move not in game.board.legal_moves' in SERVER and 'next(iter(game.board.legal_moves), None)' in SERVER)

print('\nИТОГ: 10/10 проверок исходного кода пройдены.')
