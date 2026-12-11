# B2W Crypto

> **Языки:** [English](README.md) · [Русский](README.ru.md)

Telegram-бот и Mini App для отслеживания криптовалютного портфеля, ценовых алертов,
подписок, торговли на perpetual DEX и учёта airdrop-кампаний.

**Сайт:** https://ssrjkk.github.io/b2w-crypto-tg-bot/  
**Исходники:** https://github.com/ssrjkk/b2w-crypto-tg-bot

## Возможности

- Команды Telegram и веб-интерфейс Mini App.
- Мониторинг цен и уведомления через WebSocket.
- JWT-авторизация и подключение кошелька MetaMask.
- Подписки с Invoice и проверкой оплаты в сети.
- Адаптеры perpetual DEX, лимиты позиций, slippage и kill switch.
- Отслеживание airdrop и журнал действий.

## Стек

Python, FastAPI, SQLAlchemy, Redis, Celery, aiogram, JavaScript и Web3 SDK.

## Локальный запуск исторического API

```bash
pip install -r requirements.txt
cp .env.example .env
mkdir -p data
uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

SQLite создаёт таблицы при старте; проверка: `/health/live` и `/health/ready`.
[Инструкция по конфигурации](docs/deployment.md) объясняет локальный Compose.
Исторический API не предназначен для публикации или использования с реальными средствами.
Секреты не коммитятся.

## Проверки

```bash
pytest tests/ -v --cov=app
ruff check app/
mypy app/
```

## Документация

- [API](docs/api_reference.md)
- [Деплой](docs/deployment.md)
- [Безопасность](SECURITY.md)

## Лицензия

MIT — см. [LICENSE](LICENSE).
