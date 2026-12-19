# Публикация ChessOnline в Telegram через Railway

## Что запускается

- Сервис `web`: FastAPI + WebSocket, команда запуска `python server.py`.
- Сервис `bot`: Telegram long-polling, команда запуска `python bot.py`.
- Для `web` нужен Persistent Volume, смонтированный в `/data`.
- SQLite хранится по пути `/data/chessonline.db`.
- Не запускайте несколько экземпляров `web`: состояние очереди поиска соперника и WebSocket-игр хранится в памяти одного процесса.

## 1. Загрузить код в GitHub

Создайте приватный GitHub-репозиторий и загрузите содержимое этой папки в корень репозитория. Не загружайте `.env`, токен бота, виртуальное окружение и локальную базу данных.

## 2. Создать веб-сервис в Railway

1. В Railway создайте Project → Deploy from GitHub Repo и выберите репозиторий.
2. В Settings сервиса установите Start Command: `python server.py`.
3. В Settings → Networking → Public Networking создайте Railway Domain. Получится HTTPS-адрес вида `https://....up.railway.app`.
4. В сервисе добавьте Volume с Mount Path: `/data`.
5. В Variables добавьте:

   - `BOT_TOKEN` = токен из @BotFather
   - `BOT_USERNAME` = username бота без `@`
   - `WEBAPP_URL` = выданный публичный HTTPS-адрес Railway
   - `DEV_MODE` = `false`
   - `AUTH_MAX_AGE_SECONDS` = `86400`
   - `DATABASE_PATH` = `/data/chessonline.db`
   - `DISCONNECT_GRACE_SECONDS` = `60`

6. Установите Healthcheck Path: `/health`, если Railway предлагает эту настройку.
7. Перезапустите/задеплойте сервис. Проверьте `https://ВАШ-ДОМЕН/health`; должен вернуться JSON со `status: ok`.

Важно: сначала получите Railway Domain, затем укажите его одинаково в `WEBAPP_URL` для веб-сервиса и бота.

## 3. Создать Telegram-сервис бота в Railway

1. В том же Railway Project добавьте второй Service из того же GitHub-репозитория.
2. Установите Start Command: `python bot.py`.
3. Добавьте Variables: `BOT_TOKEN` и `WEBAPP_URL` (тот же токен и HTTPS-адрес). `BOT_USERNAME` можно добавить сюда тоже, но для формирования ссылок достаточно переменной в сервисе `web`.
4. Запустите сервис. В логах должно появиться `ChessOnline bot is running`.

Бот использует long polling. Не запускайте локально `bot.py` одновременно с production-ботом, иначе два процесса будут конкурировать за `getUpdates`.

## 4. Подключить Mini App через @BotFather

1. Откройте @BotFather и выберите своего бота.
2. Для кнопки в чате отправьте `/setmenubutton`, выберите бота, задайте текст `Играть` и укажите Railway HTTPS URL.
3. Дополнительно можно назначить Main Mini App через настройки бота в @BotFather — тогда у бота появится Launch app на профиле.
4. Откройте бота и отправьте `/start`. Нажмите кнопку открытия ChessOnline.

## 5. Проверка после публикации

- Открывается ли Mini App внутри Telegram.
- Авторизация берётся из Telegram initData; `DEV_MODE=false`.
- Работает ли `/health`.
- Создаётся ли игра с компьютером.
- Можно ли создать комнату и подключиться вторым Telegram-аккаунтом.
- После перезапуска сохраняются ли профиль, рейтинг и завершённые партии.

## Безопасность и данные

- Никому не отправляйте `BOT_TOKEN` и не помещайте его в HTML/JavaScript/GitHub.
- Не коммитьте `.env` или `chessonline.db` в GitHub.
- Перед переносом существующей локальной базы отдельно сделайте резервную копию. Эта инструкция создаёт новую базу на Railway в `/data/chessonline.db`.
- Оставьте для веб-сервиса один экземпляр и один worker.

## 6. Исправления v6.4

- Ссылки-приглашения используют `/start game_<id>`; бот отвечает кнопкой Mini App, передавая исходный ID комнаты в `?game=`.
- Реакции отправляются всем участникам, включая автора; отображается имя отправителя.
- Mini App учитывает Telegram `safeAreaInset` и `contentSafeAreaInset`; принудительный fullscreen и отключение вертикальных свайпов не используются.
- После обновления проверьте приглашение с двух разных Telegram-аккаунтов и реакции в обе стороны.
