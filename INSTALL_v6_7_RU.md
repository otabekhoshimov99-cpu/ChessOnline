# Установка ChessOnline v6.7

1. Обнови файлы проекта из этого архива в GitHub, сохранив свои секреты и настройки Railway. Не загружай `.env` в GitHub.
2. В Railway оставь `WEBAPP_URL=https://ТВОЙ-ДОМЕН.up.railway.app`.
3. В Railway добавь `BOT_USERNAME` — username бота без символа `@` (например, `MyChessOnlineBot`). Без него сервер не сможет сформировать Telegram deep link-приглашение, и ссылка может вести на веб-адрес.
4. Команда запуска единственного сервиса (если бот и сайт работают в одном сервисе): `sh -c "python bot.py & exec python server.py"`.
5. Убедись, что `BOT_TOKEN` задан, а `DATABASE_PATH` и подключённый Railway Volume не изменены.
6. После деплоя открой Mini App заново из Telegram. Проверь верхнюю панель, оба списка взятых фигур и реакции в двух аккаунтах.

Не меняй `BOT_TOKEN`, `DATABASE_PATH` и Volume. Архив не содержит твоего `.env` и секретов.
