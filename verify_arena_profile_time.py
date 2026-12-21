from pathlib import Path
import re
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

level_block = server[server.index('ARENA_LEVELS = ['):server.index('ARENA_LEVEL_BY_ID')]
server_times = [int(x) for x in re.findall(r'"time_control":\s*(\d+)', level_block)]
client_times_block = app[app.index('const arenaLevelTimes'):app.index(';', app.index('const arenaLevelTimes'))]
client_times = [int(x) for x in re.findall(r':\s*(\d+)', client_times_block)]
check('У всех десяти уровней есть собственное время', len(server_times) == 10 and len(set(server_times)) == 10)
check('Время игрока постепенно сокращается к 10-му уровню', server_times == sorted(server_times, reverse=True) and server_times[-1] == 3)
check('Клиент использует те же десять значений времени', client_times == server_times)
check('Карточка показывает личное время игрока и отсутствие таймера у бота', 'arena-level-time' in app and 'мин тебе · бот без таймера' in app)
check('Сервер назначает фиксированное время только игроку', 'body.time_control = int(ARENA_LEVELS[arena_number - 1]["time_control"])' in server and 'black_time=0 if mode == "arena"' in server)
check('Реванш сохраняет время исходной партии', 'create_game_instance(game.mode, game.level, player, None, game.time_control)' in server)

check('У профиля есть элемент для динамического цвета', 'id="profileHeroCard"' in html)
check('У аватара есть отдельный элемент для выбранного символа', 'id="profileAvatarFallback"' in html)
check('Обработчик аватара сохраняет выбранный символ', "saveProfileAppearance('avatar','avatar_style'" in app and 'avatar_style:value' in app)
check('Обработчик цвета сохраняет выбранную рамку', "saveProfileAppearance('avatarFrame','avatar_frame'" in app and 'avatar_frame:value' in app)
check('Настройки синхронизируются с ответом сервера', 'me.avatar_style || settings.avatar' in app and 'me.avatar_frame || settings.avatarFrame' in app)
check('При ошибке сохранения прежнее оформление восстанавливается', 'settings[settingKey] = previous' in app and 'applyProfileAppearance();' in app)
check('CSS перекрывает фиксированный золотой стиль аватара', all(f'#profileAvatar.frame-{f}' in css and f'#topAvatar.frame-{f}' in css for f in ['gold','blue','emerald','crimson','none']))
check('Цвет применяется к карточке профиля', all(f'#profileHeroCard.profile-color-{f}' in css for f in ['gold','blue','emerald','crimson','none']))


check('В режиме арены время бота всегда равно нулю', 'return white_time, 0.0' in server and 'black_time=0 if row["mode"] == "arena"' in server)
check('Время игрока не уходит во время хода и расчёта бота', 'game.board.turn == chess.WHITE' in server[server.index('def game_time'):server.index('def arena_level_number')])
check('Сервер не завершает арену по несуществующему времени бота', 'if game.mode != "arena" and black_left <= 0' in server)
check('Таймер арены проверяет только часы игрока', 'game.mode == "arena" or game.board.turn == chess.WHITE' in server)
check('Сила бота возрастает на верхних уровнях', '10: (5, 120000, 4.00, 1)' in server and '9: (4, 70000, 3.00, 1)' in server)
check('В интерфейсе скрыты часы бота в арене', "$('opponentClock').hidden = gameState.mode === 'arena'" in app)

failed = [label for label, ok in checks if not ok]
for i, (label, ok) in enumerate(checks, 1):
    print(f"[{'OK' if ok else 'FAIL'} {i:02d}/{len(checks)}] {label}")
print(f"\nРезультат: {len(checks) - len(failed)}/{len(checks)} проверок пройдены.")
if failed:
    sys.exit(1)
