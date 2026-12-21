from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
server = (ROOT / 'server.py').read_text(encoding='utf-8')
app = (ROOT / 'webapp' / 'app.js').read_text(encoding='utf-8')
html = (ROOT / 'webapp' / 'index.html').read_text(encoding='utf-8')
checks = []

def check(label, ok):
    checks.append((label, bool(ok)))

compile(server, str(ROOT / 'server.py'), 'exec')
check('Python-сервер компилируется', True)
node = subprocess.run(['node', '--check', str(ROOT / 'webapp' / 'app.js')], capture_output=True, text=True)
check('JavaScript интерфейса проходит Node.js --check', node.returncode == 0)

start = server.index('def arena_progress_for(')
end = server.index('\ndef state_for(', start)
arena_api = server[start:end]
start = server.index('def finalize_game(')
end = server.index('\ndef outcome_for(', start)
finalize = server[start:end]
start = app.index('  async function loadArena()')
end = app.index('  async function openArena()', start)
load_arena = app[start:end]
start = app.index('  async function openResultExperience(')
end = app.index('\n  async function openAnalysis(', start)
result_ui = app[start:end]

check('Награда арены прибавляется непосредственно к players.rating', 'UPDATE players SET rating=? WHERE user_id=?' in finalize and 'new_rating = max(100, int(own["rating"]) + reward)' in finalize)
check('Изменение общего рейтинга записывается в rating_events', 'INSERT INTO rating_events(user_id,delta,rating_after,created_at)' in finalize and 'reward, new_rating, now' in finalize)
check('Награда записывается в rating_delta матча для истории', 'rating_delta,duration_seconds,history_json,created_at' in finalize and 'game.mode, game.result, color, delta, duration' in finalize)
check('Победные очки начисляются только за победу', 'if arena_number and score == 1:' in finalize)
check('Арена хранит прогресс уровней и число побед без отдельного рейтинга', 'highest_unlocked' in arena_api and 'total_wins' in arena_api and 'rating_points' not in arena_api)
check('API арены возвращает текущий общий рейтинг', 'global_rating' in arena_api and 'SELECT rating FROM players WHERE user_id=?' in arena_api)
check('В интерфейсе арены отображается общий Elo', 'id="arenaGlobalRating"' in html and "data.global_rating" in load_arena)
check('Карточки уровней обещают прибавку к общему рейтингу', '+${Number(level.reward || 0)} к рейтингу' in load_arena)
check('Экран победы показывает прибавку к общему рейтингу и текущий Elo', '+${delta} к общему рейтингу' in result_ui and 'Твой рейтинг: ${rating} Elo' in result_ui)
check('Мировой рейтинг продолжает строиться по players.rating', 'SELECT user_id,name,avatar_url,avatar_style,avatar_frame,country_code,rating,level,wins FROM players ORDER BY rating DESC' in server)
check('Старые очки арены переносятся в общий рейтинг только один раз', 'arena_rewards_to_global_rating_v1' in server and 'UPDATE players SET rating=? WHERE user_id=?' in server and 'UPDATE arena_progress SET rating_points=0' in server)
check('Значки и открытие следующих уровней сохраняются', 'UPDATE arena_progress SET highest_unlocked=MAX(highest_unlocked,?), total_wins=total_wins+1' in finalize and 'INSERT OR IGNORE INTO arena_badges(user_id,level,earned_at)' in finalize)
check('В пользовательском интерфейсе больше нет отдельного рейтинга арены', 'arenaRatingPoints' not in html + app and 'Рейтинг арены' not in html + app and 'очков арены' not in html + app)

failed = [label for label, ok in checks if not ok]
for i, (label, ok) in enumerate(checks, 1):
    print(f"[{'OK' if ok else 'FAIL'} {i:02d}/{len(checks)}] {label}")
print(f"\nРезультат: {len(checks) - len(failed)}/{len(checks)} проверок пройдены.")
if failed:
    sys.exit(1)
