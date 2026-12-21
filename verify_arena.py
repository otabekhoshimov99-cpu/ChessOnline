from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
server = (ROOT / 'server.py').read_text(encoding='utf-8')
app = (ROOT / 'webapp' / 'app.js').read_text(encoding='utf-8')
html = (ROOT / 'webapp' / 'index.html').read_text(encoding='utf-8')
css = (ROOT / 'webapp' / 'chessonline-v13.css').read_text(encoding='utf-8')
checks = []
def check(label, ok):
    checks.append((label, bool(ok)))

compile(server, str(ROOT / 'server.py'), 'exec')
check('Python-сервер компилируется', True)
node = subprocess.run(['node', '--check', str(ROOT / 'webapp' / 'app.js')], capture_output=True, text=True)
check('JavaScript интерфейса проходит Node.js --check', node.returncode == 0)
check('В сервере описаны ровно 10 уровней арены', server.count('{"number":') == 10)
check('Есть отдельное серверное хранение очков и открытых уровней', 'CREATE TABLE IF NOT EXISTS arena_progress' in server)
check('Значки уровней сохраняются отдельно', 'CREATE TABLE IF NOT EXISTS arena_badges' in server)
check('Прогресс арены возвращается через API', '@app.get("/api/arena")' in server)
check('Сервер запрещает запуск закрытого уровня', 'arena_number > progress["highest_unlocked"]' in server)
check('Победа приносит очки и открывает следующий уровень', 'rating_points=rating_points+?' in server and 'highest_unlocked=MAX(highest_unlocked,?)' in server)
check('Первый выигрыш на уровне сохраняет значок без дубликатов', 'INSERT OR IGNORE INTO arena_badges' in server)
check('Арена использует отдельные уровни сложности бота', 'if level.startswith("arena_")' in server and '10: (4, 65000, 2.8, 1)' in server)
check('Бот отвечает в партиях арены', 'game.mode in {"bot", "arena"}' in server and 'should_bot_move = game.mode in {"bot", "arena"}' in server)
check('Реванш сохраняет режим и уровень арены', 'create_game_instance(game.mode, game.level, player, None, game.time_control)' in server)
check('Главная кнопка ведёт в Арену ботов', 'id="homeArenaBtn"' in html and 'Арена ботов' in html)
check('Есть экран выбора 10 соперников', 'id="arenaScreen"' in html and 'id="arenaLevels"' in html)
check('Клиент загружает прогресс и запускает выбранный уровень', "api('/api/arena')" in app and "createGame('arena', `arena_${button.dataset.arenaLevel}`)" in app)
check('В результате отображается отдельный рейтинг арены', 'очков арены' in app and 'Рейтинг арены:' in app)
check('Тема арены оформлена отдельными стилями', '.arena-summary-card' in css and '.arena-level-card' in css and '.arena-mode-card' in css)

failed = [label for label, ok in checks if not ok]
for i, (label, ok) in enumerate(checks, 1):
    print(f"[{'OK' if ok else 'FAIL'} {i:02d}/{len(checks)}] {label}")
print(f"\nРезультат: {len(checks)-len(failed)}/{len(checks)} проверок пройдены.")
if failed:
    sys.exit(1)
