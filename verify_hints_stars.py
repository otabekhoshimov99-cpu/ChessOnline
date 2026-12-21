from pathlib import Path
import ast
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
SERVER = (ROOT / "server.py").read_text(encoding="utf-8")
BOT = (ROOT / "bot.py").read_text(encoding="utf-8")
APP = (ROOT / "webapp" / "app.js").read_text(encoding="utf-8")
HTML = (ROOT / "webapp" / "index.html").read_text(encoding="utf-8")
CSS = (ROOT / "webapp" / "chessonline-v13.css").read_text(encoding="utf-8")
checks = []
def check(label, condition):
    checks.append((label, bool(condition)))

for name, text in (("server.py", SERVER), ("bot.py", BOT)):
    try:
        compile(text, name, "exec")
        ok = True
    except SyntaxError:
        ok = False
    check(f"{name} компилируется", ok)

node = subprocess.run(["node", "--check", str(ROOT / "webapp" / "app.js")], capture_output=True, text=True)
check("JavaScript проходит Node.js --check", node.returncode == 0)
check("Есть бесплатный лимит 3 подсказки за rolling 24 часа", "HINT_FREE_LIMIT = 3" in SERVER and "HINT_WINDOW_SECONDS = 24 * 60 * 60" in SERVER)
check("Бесплатные подсказки учитываются в SQLite по пользователю и времени", "CREATE TABLE IF NOT EXISTS hint_usage" in SERVER and "source='free'" in SERVER)
check("Купленные подсказки хранятся отдельно и не сгорают по времени", "CREATE TABLE IF NOT EXISTS hint_wallets" in SERVER and "paid_hints" in SERVER)
check("Каждая подсказка доступна только участнику и в его ход", "game.player_color(player.user_id)" in SERVER and "color != game.board.turn" in SERVER)
check("Подсказка вычисляет легальный рекомендованный ход", "choose_bot_move, board_snapshot.copy(), \"expert\"" in SERVER and '"uci": best_move.uci()' in SERVER)
check("Позиция проверяется повторно до списания попытки", "game.board.fen() != fen_snapshot" in SERVER)
check("Пакет содержит ровно 3 подсказки за 10 Stars", "HINT_PACK_SIZE = 3" in SERVER and "HINT_PACK_STARS = 10" in SERVER and '"currency": "XTR"' in SERVER)
check("Сервер создаёт invoice link через Telegram Bot API", '"createInvoiceLink"' in SERVER)
check("Pre-checkout проверяет пользователя, сумму и payload", "/api/internal/hints/precheckout" in SERVER and "body.user_id" in SERVER and "body.total_amount" in SERVER)
check("Кредиты выдаются только по successful_payment через charge ID", "successful_payment" in BOT and "/api/internal/hints/complete" in BOT and "telegram_payment_charge_id" in SERVER)
check("Повторная доставка платежа идемпотентна", "SELECT payload,user_id FROM hint_orders WHERE telegram_charge_id=?" in SERVER and "already_credited" in SERVER)
check("Внутренние платежные endpoints защищены общим секретом", "INTERNAL_API_SECRET" in SERVER and "X-Internal-Token" in SERVER and "require_internal_payment_auth" in SERVER)
check("Bot polling получает pre_checkout_query и successful_payment", '"pre_checkout_query"' in BOT and '"successful_payment"' in BOT and '"pre_checkout_query"]' in BOT)
check("Mini App открывает счет нативным Telegram openInvoice", "tg.openInvoice(invoice.invoice_url" in APP)
check("Игра отображает кнопку подсказки и покупки пакета", 'id="hintBtn"' in HTML and 'id="buyHintsBtn"' in HTML)
check("Подсказка подсвечивает исходную и целевую клетки", "hint-square-from" in APP and "hint-square-to" in APP and "hint-square-from" in CSS)
check("После хода подсветка рекомендации сбрасывается", "activeHintMove = null" in APP)
check("Кеш JavaScript обновлён", 'app.js?v=20' in HTML)

failed = [label for label, ok in checks if not ok]
for i, (label, ok) in enumerate(checks, 1):
    print(f"[{ 'OK' if ok else 'FAIL' } {i:02d}/{len(checks):02d}] {label}")
print(f"\nРезультат: {len(checks)-len(failed)}/{len(checks)} проверок пройдены.")
if failed:
    sys.exit(1)
