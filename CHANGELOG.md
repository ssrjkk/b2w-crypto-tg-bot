# Changelog

Все заметные изменения проекта. Формат — Keep a Changelog, версии по смыслу правок.

## [Unreleased]

### Fixed
- **Критично:** `app/tasks/{airdrop,dashboard,payment,risk}_tasks.py` использовали
  `async with`/`await` внутри синхронных `@shared_task` — это compile-time
  `SyntaxError`, ни один модуль не импортировался. Задачи переписаны на
  sync-обёртку с `asyncio.run`; на `main` `loader.import_default_modules()` давал
  0 зарегистричных задач, теперь 11.
- **Критично:** `PaymentVerifier` не вызывался ниоткуда — `verify_payment`
  помечал платёж `PAID` без единого RPC-запроса. Теперь `PAID` ставится только по
  подтверждённому переводу: `receipt.status`, получатель, контракт токена, сумма с
  учётом `decimals`, и `confirmations = latest_block - receipt_block + 1`
  (`eth_getTransactionReceipt` поля `confirmations` не возвращает).
- **Критично:** `create_invoice` не заполнял `transaction_hash`, поэтому сравнение
  `transaction_hash != payment.transaction_hash` было истинным всегда и оплата не
  подтверждалась никогда. Сравнение убрано, хеш пишется при верификации, добавлен
  запрет повторно засчитать тот же хеш.
- **Критично:** `_generate_crypto_address` возвращал случайный hex (44 символа,
  не адрес). Заменён BIP-44-деривацией `m/44'/60'/0'/0/<index>` из
  `DEPOSIT_MNEMONIC`; индекс хранится в `payments.address_index`, без ключа
  создание инвойса отказывается, а не выдаёт потерянный адрес.
- **Критично:** JWT подписывался `TELEGRAM_BOT_TOKEN` (публичен для любого, кто
  написал боту) или строкой `"dev-secret-key"`. Ключ берётся только из
  `JWT_SECRET`, при отсутствии — падение на старте.
- **Критично:** `action_queue` читался через `eval()` — запись в таблицу давала
  выполнение произвольного Python. Payload пишется и читается как JSON с
  валидацией схемы.
- `_get_payment_by_user` брал `scalar_one_or_none()` по всем `PENDING` — два
  инвойса давали `MultipleResultsFound`. Теперь выбирается самый свежий.
- `_get_active_subscription` страдал тем же: два ряда `ACTIVE` роняли запрос
  `MultipleResultsFound`. Выбор упорядочен и ограничен одним рядом.
- `verify_payment` вызывал `PaymentVerifier.evaluate_transaction` с несуществующим
  именем аргумента `transaction_hash` — `TypeError` на каждой верификации. Скрыто
  моком, который принимал `**kwargs`; после отказа от моков упало сразу.
- Повторная отправка того же хеша искала `PENDING`-инвойс и не находила: ветка
  «уже оплачено» была недостижима. Теперь повтор возвращает оплаченный инвойс.
- `ActionQueueService` не делал `commit` после `INSERT` и после `UPDATE` — запись
  жила только в своей транзакции и терялась при рестарте воркера. Второй коннект к
  той же базе не видел ни одной задачи.
- `_update_status` решала дважды, какие колонки писать (в SQL) и какие значения
  биндить: `error=""` давал `Incorrect number of bindings`, и ряд залипал в
  `EXECUTING`. Колонки и параметры собираются одним проходом, добавлены
  `started_at`/`completed_at`.
- WebSocket не принимал handshake до первого кадра: клиент, отправивший `ping`
  до авторизации, получал `WebSocket is not connected. Need to call "accept"
  first.` и соединение висело. `accept()` вызывается до чтения, повторный вызов
  защищён по состоянию.
- `app/api/dependencies.Database` нёс собственный текст `CREATE TABLE`, и копии
  уже разошлись с моделями: писался столбец `metadata` там, где модель читает
  `event_metadata` (любое событие дашборда падало на этом входe), таблицы
  `risk_limits` не было вовсе. Схема создаётся из `Base.metadata`.
- `risk_tasks` импортировал несуществующий `RiskDecisionEnum` и писал в
  `metadata=` вместо колонки `event_metadata`; `airdrop_tasks` читал
  `r.rule_id`, которого у `RuleResult` нет, и вызывал async
  `check_eligibility` синхронно.
- `bind=True` на задачах без `self` сдвигал аргументы
  (`check_airdrop_eligibility`, `record_risk_violation` и др.).
- `app.tasks.dashboard_tasks` не было в `celery include`, хотя beat слал
  `cleanup-old-events`; `crontab(hour="*")` и `crontab(hour="*/6")` без минуты
  означали запуск каждую минуту.
- Bot flow: `create_invoice(network="arbitrum")` и `invoice.address` —
  сеть передаётся как `Network`, обращения к несуществующему атрибуту убраны.
- **Критично (сегодняшний `pip install -r requirements.txt`):** fastapi 0.165
  вызывает `opentelemetry._logs.get_logger()` позиционными аргументами, а в
  opentelemetry-api 1.46.0 они стали keyword-only — любой HTTP-запрос, включая
  `/health`, отвечал пустым 500. Добавлен пин `opentelemetry-api<1.46.0`
  (`pip install --dry-run -r requirements.txt`: с пином 1.45.3, без — 1.46.0).
  Зелёный прогон `main` в CI собран на opentelemetry-api 1.45.2, красный — на 1.46.0.

### Added
- CI-шаг `python -m compileall -q app tests`. Flake8 и black строят только AST,
  поэтому ошибки класса «async with внутри синхронной функции» для них невидимы:
  прогон flake8 7.5.0 на сломанных модулях выдаёт 0 замечаний и exit 0.
- Регрессионные тесты: компиляция и регистрация задач, верификация ERC-20 и
  нативного перевода, отказ неподписанного/поддельного JWT, отсутствие
  `eval`/`exec` в `app/` через AST-обход.
- Тестовый контур без моков: `unittest.mock` в `tests/` отсутствует. Платёжная
  проверка отвечает по настоящему JSON-RPC на loopback (`tests/support/chain.py`,
  тот же сервер обслуживает REST для DEX-адаптеров), строки коммитятся в
  файловый SQLite и читаются второй сессией, очередь задач и `/ws` проверяются
  через реальные соединения и реальные ASGI-кадры. `pytest-socket` оставляет
  доступными только 127.0.0.1 и ::1, поэтому green-прогон не требует сети.
- Тест успешного запроса: `/health/live` обязан ответить 200 и JSON. До него
  полностью мёртвое приложение ловилось только на ошибочном пути.

### Changed
- Токены вне `PAYMENT__TOKENS` больше не принимаются: контракт и `decimals`
  задаёт оператор, а не угадываются по символу.

## [1.1.0] — 2026-11-16

### Fixed
- **Критично:** `DatabaseSettings.path` больше не захватывает системную переменную
  `PATH` (pydantic-settings матчил поле без алиаса case-insensitively) — добавлены
  алиасы `DATABASE__PATH` (compose/.env) и `DB_PATH` (README systemd-пример).
- **Критично:** восстановлена инфраструктура alembic — `alembic.ini` был env.py,
  переименованным в `.ini`; теперь настоящие `alembic.ini` + `alembic/env.py` +
  `script.py.mako` + `versions/`, цикл autogenerate → upgrade проверен запуском.
- Global 500-handler больше не падает сам (logger.error без kwargs) — контракт
  JSON-ошибки `{"error", "code": "INTERNAL_ERROR"}` возвращается всегда.
- Mini App: API и WebSocket выводятся из `window.location` (same-origin деплой по
  deploy/nginx.conf), `file://`-дев фолбэкается на localhost:8000.
- SECURITY.md: репорты уязвимостей через GitHub Private Vulnerability Reporting
  (включён на репо) или email владельца — прежний контакт указывал на домен
  другого проекта.
- `docs/api_reference.md`: все эндпоинты приведены к `/api/*`-префиксу.
- Мёртвая ветка в `get_database_url()` схлопнута; obsolete `version:` убран из
  docker-compose.yml.

### Changed
- README: срезан дубль Quick Start из хвоста; шаг миграций теперь честен
  (autogenerate + upgrade, create_all для sqlite-дева); compose-блок заменён
  указателем на реальный файл.

### Added
- tests/unit/test_settings_regression.py — регрессионные тесты PATH-бага и
  контракта 500-ответа.
- og:image/Twitter-карточки шаринга (docs/og-card.png), favicon, canonical,
  robots.txt, sitemap.xml.

## [1.0.0] — до 2026-11
Начальная платформа: подписки с on-chain оплатами, perp-трейдинг через DEX-адаптеры,
airdrop-трекер, Mini App, WebSocket, JWT, celery.
