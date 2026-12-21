from pathlib import Path
import subprocess, sys
ROOT = Path(__file__).resolve().parent
APP = ROOT / 'webapp' / 'app.js'
HTML = (ROOT / 'webapp' / 'index.html').read_text(encoding='utf-8')
CSS = (ROOT / 'webapp' / 'style.css').read_text(encoding='utf-8')
JS = APP.read_text(encoding='utf-8')
SERVER = (ROOT / 'server.py').read_text(encoding='utf-8')
checks = []
def check(name, ok):
    checks.append((name, bool(ok)))
    print(f"[{'OK' if ok else 'FAIL'} {len(checks):02d}] {name}")

for filename in ['server.py','bot.py']:
    try:
        compile((ROOT/filename).read_text(encoding='utf-8'), filename, 'exec')
        ok=True
    except Exception:
        ok=False
    check(f'{filename} syntax', ok)

node = None
try:
    p = subprocess.run(['node','--check',str(APP)],capture_output=True,text=True,timeout=10)
    node = p.returncode == 0
except (FileNotFoundError, subprocess.TimeoutExpired):
    node = None
check('app.js syntax (Node.js available)', node is True)

pieces = ROOT/'webapp'/'pieces'
expected = {f'{color}-{kind}.png' for color in ('black','white') for kind in 'rnbqkp'}
actual = {p.name for p in pieces.glob('*.png')} if pieces.exists() else set()
check('12 white/black piece image assets exist', actual == expected)
check('piece renderer references supplied PNG artwork', 'class="piece-image"' in JS and '/assets/pieces/${color}-${kind}.png' in JS)
check('new pieces preview is present in settings', 'new-piece-preview' in HTML and 'data-piece-preview="classic"' in HTML)
check('captured-piece tray exists in game screen', 'id="capturedTray"' in HTML and 'id="capturedItems"' in HTML)
check('captured-piece counter rebuilds from move history', 'capturedPiecesForPlayer' in JS and 'state.history || []' in JS)
check('en-passant capture square is handled', "to[0] + from[1]" in JS)
check('captured-piece icon and count are displayed', 'captured-token' in JS and '×${entry.counts[kind]}' in JS)
check('capture tray has responsive styling', '.captured-tray' in CSS and '@media (max-width:760px)' in CSS)
check('online exit confirmation modal exists', 'id="exitGameModal"' in HTML)
check('continue and resign actions are wired', "continueGameBtn" in JS and "resignAndExitBtn" in JS)
check('active online game uses Telegram closing confirmation', 'enableClosingConfirmation' in JS and 'disableClosingConfirmation' in JS)
check('Telegram Back button is handled', "backButtonClicked" in JS and 'requestLeaveGame' in JS)
check('Telegram safe-area CSS variables are applied', '--telegram-safe-top' in JS and 'var(--telegram-safe-top' in CSS)
check('result modal remains available', 'id="resultModal"' in HTML and 'openResultExperience(state)' in JS)
check('room invitation still preserves game ID', 'start_payload = "game_" + game_id' in SERVER and 'start=' in SERVER)
check('reaction is broadcast to sender and opponent', 'for sockets in list(game.sockets.values())' in SERVER and 'from_user_id' in SERVER)
check('static file server serves new pieces folder', 'StaticFiles(directory=WEB_DIR)' in SERVER and (pieces/'white-q.png').exists())

# Exercise the exact browser-side capture reconstruction for normal and en-passant captures.
if node is True:
    test = r'''const fs=require('fs');const s=fs.readFileSync(process.argv[1],'utf8');const a=s.slice(s.indexOf('  function parseFenPieces(fen) {'),s.indexOf('  function squareOrder(color) {'));const b=s.slice(s.indexOf('  function capturedPiecesForPlayer(history, myColor) {'),s.indexOf('  function renderCapturedTray(state) {'));eval(a+'\n'+b+'\nglobalThis.count=(h,c)=>capturedPiecesForPlayer(h,c)');const h=[{uci:'e2e4',color:'white'},{uci:'d7d5',color:'black'},{uci:'e4d5',color:'white'},{uci:'d8d5',color:'black'},{uci:'b1c3',color:'white'},{uci:'d5e4',color:'black'},{uci:'c3e4',color:'white'}];const w=count(h,'white');if(w.p!==1||w.q!==1)process.exit(2);const ep=[{uci:'e2e4',color:'white'},{uci:'a7a6',color:'black'},{uci:'e4e5',color:'white'},{uci:'d7d5',color:'black'},{uci:'e5d6',color:'white'}];if(count(ep,'white').p!==1)process.exit(3);if(count(h,'black').p!==1||count(h,'black').q!==0)process.exit(4);'''
    p = subprocess.run(['node','-e',test,str(APP)],capture_output=True,text=True,timeout=10)
    capture_ok = p.returncode == 0
else:
    capture_ok = False
check('capture counter test: queen, pawn, en passant, both colors', capture_ok)

failed = [name for name, ok in checks if not ok]
print(f'\nResult: {len(checks)-len(failed)}/{len(checks)} checks passed.')
if failed:
    print('Failed:', ', '.join(failed))
    sys.exit(1)
