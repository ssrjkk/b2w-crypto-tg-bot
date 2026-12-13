# B2W Crypto

[English](README.md) · [Русский](README.ru.md) · [Сайт](https://ssrjkk.github.io/b2w-crypto-tg-bot/) · [Канал B2W](https://t.me/b2wshitpost)

Инструмент наблюдения за рынком и ручного учёта криптовалют. Публичный сайт (`docs/`) поддерживает восемь активов, котировки по запросу и включаемое вручную автообновление, графики, конвертер, портфель, локальные ценовые правила, JSON-копию и чтение баланса Base Sepolia через браузерный кошелёк.

Закрытый пилот (`app/pilot/`, `app/bot/mini_app/`) — вход разрешённых Telegram-аккаунтов, BTC/ETH, избранное, история наблюдений, алерты, ручной портфель, журнал, экспорт CSV и PNG. Исторические модули торговли, платежей, кошельков и airdrop не входят в пилот.

## Запуск

Python 3.11 или 3.12. Из корня репозитория:

```bash
python -m http.server 8080 --bind 127.0.0.1 --directory docs
```

Сайт: http://127.0.0.1:8080/. Изолированная оболочка пилота без секретов:

```bash
docker build -f Dockerfile.pilot -t b2w-pilot:local .
docker run --rm -p 127.0.0.1:8000:8000 b2w-pilot:local
```

Mini App: http://127.0.0.1:8000/mini-app/. Приватный API по умолчанию закрыт. Настройка окружения, запуск бота/воркера, резервное копирование и восстановление — в [инструкции пилота](docs/pilot-deployment.md). Секреты не коммитить.

## Проверки

В чистом виртуальном окружении без настоящих ключей:

```bash
python -m pip install -r requirements-dev.txt
python -m pip check
python -m flake8 app tests --max-complexity=10 --max-line-length=120
python -m black --check app tests
python -m pytest tests/ --allow-hosts=127.0.0.1,::1 --allow-unix-socket
python -m pip_audit --strict
```

Используй `PYTHON_DOTENV_DISABLED=1`. [GitHub Actions](https://github.com/ssrjkk/b2w-crypto-tg-bot/actions) проверяет Python 3.11/3.12, Chromium, контейнер и CodeQL. Скриншоты проверяемой ревизии сохраняются в артефактах браузерных задач. [Старые скриншоты](docs/screenshots/) не подтверждают живой запуск.

## Ограничения

GitHub Pages публикует статический сайт, а не приватный API. Для живого пилота нужны выделенный бот, HTTPS, постоянная SQLite, один воркер и реальная приёмка интеграций. CoinGecko зависит от доступности внешнего API. Локальные записи не шифруются; для изменений требуется Web Locks, при конфликте вкладок нужно повторить действие. Фоновой отправки алертов с сайта нет. Base Sepolia — только чтение, без подписи, транзакций, WalletConnect и X-авторизации. Зависимости не зафиксированы полным lock-файлом. Исторический API не предназначен для публичного запуска или работы с реальными средствами.

[Критерии приёмки](docs/release-checklist.md) · [Архитектура](docs/architecture.md) · [Исторический API](docs/api_reference.md) · [Локальный запуск legacy](docs/deployment.md) · [Безопасность](SECURITY.md).

[MIT](LICENSE) · Автор: [ssrjkk](https://github.com/ssrjkk) · [Хаб проектов](https://ssrjkk.github.io/) · [Telegram](https://t.me/ssrjkk). [Источники иллюстраций](docs/assets/editorial/CREDITS.txt).
