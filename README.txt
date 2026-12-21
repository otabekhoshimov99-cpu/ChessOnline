CHESSONLINE — ОБНОВЛЕНИЕ 13 ПУНКТОВ НА БАЗЕ v6.8

Это полный проект ChessOnline, а не упрощённый demo server. Сохранены основные экраны, профиль, рейтинг, друзья, история, шахматные фигуры, режимы и серверная архитектура.

См. INSTALL_v13_RU.md для пошаговой установки на Windows и Railway.
См. CHANGELOG_v13.md для списка изменений.

Для локального просмотра в браузере укажи DEV_MODE=true в .env.
Для публичного Railway-сервиса обязательно DEV_MODE=false.
Не отправляй никому BOT_TOKEN и не добавляй .env в архив или Git.

Проверки после установки зависимостей:
- python self_check.py
- python verify_chess_moves.py
- python verify_30.py
- python verify_v6_8.py
- python verify_v13_update.py
- python verify_15.py
- python verify_fix_10.py

Эти проверки включают статический анализ и проверку контрактов; они не заменяют реальный тест Telegram Mini App на двух аккаунтах.
