# B2W Crypto

> **Языки:** [English](README.md) · [Русский](README.ru.md)

B2W Crypto — личный инструмент наблюдения за рынком, названный в честь [канала B2W](https://t.me/b2wshitpost).

- [Публичный сайт](https://ssrjkk.github.io/b2w-crypto-tg-bot/) предназначен для просмотра котировок CoinGecko, исторических графиков, учёта портфеля и локальных ценовых алертов. Есть поиск, избранное, конвертер, JSON-копия и проверка кошелька Base Sepolia в режиме чтения. Автообновление включается вручную и работает только в видимой вкладке.
- [Закрытый пилот](docs/pilot-deployment.md): Mini App с избранным BTC/ETH, историей наблюдений, ценовыми алертами и ручным портфелем, журналом изменений и импортом/экспортом CSV.
- [Чек-лист выпуска](docs/release-checklist.md) отделяет реализованные функции от открытых задач.

Старые модули торговли, кошельков, оплат и airdrop хранятся в репозитории, но не включены в пилот.

[Скриншоты сайта и Mini App](README.md#screenshots) · [Исходники](https://github.com/ssrjkk/b2w-crypto-tg-bot)

Для запуска Mini App и воркера см. [инструкцию пилота](docs/pilot-deployment.md).
GitHub Pages публикует публичный крипторадар и учебные демо, но не приватный API и не торговые операции.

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

**Сделано [ssrjkk](https://github.com/ssrjkk).**
