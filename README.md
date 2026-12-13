# B2W Crypto

[English](README.md) · [Русский](README.ru.md) · [Public site](https://ssrjkk.github.io/b2w-crypto-tg-bot/) · [B2W channel](https://t.me/b2wshitpost)

Personal crypto market monitoring and manual accounting. This repository contains two supported local components and older experimental code.

| Component | Scope |
| --- | --- |
| Public site (`docs/`) | Eight assets, on-demand and opt-in automatic quotes, historical charts, converter, manual portfolio, local threshold alerts, JSON backup, read-only injected Base Sepolia wallet |
| Private pilot (`app/pilot/`, `app/bot/mini_app/`) | Allowlisted Telegram sign-in, BTC/ETH observations, watchlist, threshold alerts, delivery history, manual positions, journal, CSV and PNG export |
| Legacy modules | Trading, payment, subscription, wallet and airdrop prototypes; local experiments only, not part of the pilot |

## Local start

Use Python 3.11 or 3.12. To view the public site locally:

```bash
python -m http.server 8080 --bind 127.0.0.1 --directory docs
```

Open http://127.0.0.1:8080/. Market data requests require explicit user interaction; the public page has no private accounts or transaction execution.

For an isolated pilot shell (without credentials):

```bash
docker build -f Dockerfile.pilot -t b2w-pilot:local .
docker run --rm -p 127.0.0.1:8000:8000 b2w-pilot:local
```

Open http://127.0.0.1:8000/mini-app/. Liveness is available; private API readiness is closed by default. Follow the [pilot runbook](docs/pilot-deployment.md) for private configuration, worker, bot, health checks, backup and restore. Never commit credentials.

## Tests

In a clean virtual environment from the repository root:

```bash
python -m pip install -r requirements-dev.txt
python -m pip check
python -m flake8 app tests --max-complexity=10 --max-line-length=120
python -m black --check app tests
python -m pytest tests/ --allow-hosts=127.0.0.1,::1 --allow-unix-socket
python -m pip_audit --strict
```

Use `PYTHON_DOTENV_DISABLED=1` and no live credentials when testing. [GitHub Actions](https://github.com/ssrjkk/b2w-crypto-tg-bot/actions) runs Python 3.11/3.12, offline Chromium checks with viewport screenshots, an isolated Docker smoke test and CodeQL. Inspect results for the specific commit being used. The [release checklist](docs/release-checklist.md) separates fixture acceptance from live acceptance.

## Screenshots

The browser jobs provide screenshots of the tested revision in their workflow artifacts. [Historical local captures](docs/screenshots/) predate subsequent UI changes and are not proof of a live service.

## Deployment and limits

GitHub Pages serves the static public site only. Private pilot deployment requires a dedicated Telegram bot, HTTPS ingress, persistent SQLite, one worker and a real integration acceptance run. See [pilot deployment](docs/pilot-deployment.md), [architecture](docs/architecture.md) and [security policy](SECURITY.md).

- CoinGecko availability, rate limits and CORS are external dependencies. Stale/missing prices do not produce current portfolio valuations.
- Local workspace writes require Web Locks in a secure context; conflicting tabs require a retry. Browser records and JSON copies are not encrypted. The public site does not send background alerts.
- Telegram delivery requires a separately enabled pilot worker. Ambiguous outcomes are not retried.
- Base Sepolia is read-only, with no signing, transfers, WalletConnect or X sign-in. Real wallet and Telegram client acceptance remain required.
- Dependency ranges are not a reproducible lock. Do not use legacy routes with real funds or expose them publicly. See the [legacy API](docs/api_reference.md) and [local-only deployment](docs/deployment.md).

## License and author

[MIT](LICENSE) · [ssrjkk](https://github.com/ssrjkk) · [Projects hub](https://ssrjkk.github.io/) · [Telegram](https://t.me/ssrjkk). Image provenance: [editorial credits](docs/assets/editorial/CREDITS.txt).
