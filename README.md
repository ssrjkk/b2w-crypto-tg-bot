# B2W Crypto

> **Languages:** [English](README.md) · [Русский](README.ru.md)

B2W Crypto is a personal market monitor named after the [B2W Telegram channel](https://t.me/b2wshitpost).

- [Public website](https://ssrjkk.github.io/b2w-crypto-tg-bot/): a read-only market desk with on-demand CoinGecko quotes, search, browser-local favorites and manual positions with indicative valuation/P&L, a USD converter, historical charts, local price rules, JSON backup/restore, and a read-only Base Sepolia wallet lab. Educational demos are separate. Not a trading product.
- [Private pilot](docs/pilot-deployment.md): Telegram Mini App with BTC/ETH watchlist, locally collected price history, threshold alerts, and manual portfolio with CSV import/export and a journal.
- [Release checklist](docs/release-checklist.md): implemented work, outstanding validation, and intentionally separate legacy modules.

The legacy trading, wallet, payments and airdrop prototypes in this repository are not part of the private pilot.

## Screenshots

The public market desk and private Mini App share the same typography and B2W mark. Screenshots below predate the editorial market desk redesign.
The Mini App screenshot was captured from a local test session, not a live bot.

| Pages (desktop) | Pages (mobile) | Mini App (local pilot) |
| --- | --- | --- |
| <img src="docs/screenshots/site-desktop.png" width="440" alt="B2W market bulletin on desktop"> | <img src="docs/screenshots/site-mobile.png" width="155" alt="B2W market bulletin on mobile"> | <img src="docs/screenshots/mini-app-mobile.png" width="155" alt="B2W Mini App market screen on mobile"> |

## Private pilot features

- Allowlisted Telegram Mini App accounts with private watchlists and portfolios.
- BTC/ETH market snapshots and a chart of observations collected over the last 24 hours.
- Threshold alerts with user-visible delivery status and history.
- Manual positions, indicative USD valuations, and a downloadable CSV.

## Architecture

```
app/
├── pilot/             # Isolated monitoring API, storage and notification worker
├── bot/               # Telegram bot handlers + Mini App
├── api/               # FastAPI endpoints + middleware + health + WebSocket
├── auth/              # JWT authentication
├── core/              # Enums, exceptions, security
├── services/          # Business logic + Wallet Connect
├── adapters/          # DEX integrations
├── trading/           # Trading orchestrator + price feeds
├── airdrop/           # Airdrop engine
├── payments/          # Invoice & verification
├── dashboard/         # Event logging
├── models/            # SQLAlchemy models
├── config/            # Configuration
├── database/          # SQLAlchemy async manager
├── cache/             # Redis cache manager
├── tasks/             # Celery background tasks
└── celery_config/     # Celery configuration
```

## Running the pilot

Follow the [pilot runbook](docs/pilot-deployment.md) for the API, worker and
Telegram configuration. GitHub Pages serves the public market desk and educational demos only; it never hosts private pilot accounts.

## Quick Start (legacy, local only)

```bash
pip install -r requirements.txt
cp .env.example .env
mkdir -p data
uvicorn app.api.main:app --host 127.0.0.1 --port 8000
```

SQLite tables are initialized on first API startup. Check `/health/live` and
`/health/ready`. Read [deployment notes](docs/deployment.md) before using
PostgreSQL, Redis, or Compose. The legacy service is not a public Mini App host.

### Run Tests

```bash
pytest tests/ -v --cov=app
```

## Legacy API endpoints (local development)

### WebSocket
- `WS /ws` - Real-time updates (auth, subscribe, trade updates)

### Health & Monitoring
- `GET /health` - Basic health check
- `GET /health/live` - Liveness probe
- `GET /health/ready` - Readiness probe
- `GET /health/metrics` - Prometheus metrics

### Subscription
- `POST /api/subscription/create`
- `GET /api/subscription/status/{user_id}`
- `POST /api/subscription/activate`
- `GET /api/subscription/check-access/{user_id}`

### Payment
- `POST /api/payment/invoice`
- `POST /api/payment/verify`
- `POST /api/payment/confirm/{payment_id}`
- `GET /api/payment/status/{user_id}`

### Trading
- `POST /api/trading/quote`
- `POST /api/trading/execute`
- `GET /api/trading/history/{user_id}`

### Airdrop
- `POST /api/airdrop/check-eligibility`
- `GET /api/airdrop/campaigns/{user_id}`
- `GET /api/airdrop/tasks/{campaign_id}`

### Dashboard
- `POST /api/dashboard/event`
- `GET /api/dashboard/events/{user_id}`
- `GET /api/dashboard/summary/{user_id}`

## Background Tasks (Celery)

| Task | Schedule | Description |
|------|----------|-------------|
| `check_expired_payments` | Every 5 min | Expire pending payments |
| `update_airdrop_progress` | Every 6 hours | Update airdrop progress |
| `check_daily_loss_limits` | Hourly | Check risk limits |
| `cleanup_old_events` | Daily 2 AM | Clean old dashboard events |

## Local deployment

See [the deployment guide](docs/deployment.md) for private, local-only Compose
instructions. The legacy API and its workers are not approved for public
deployment or for use with real funds.

### Security Checklist

- [x] Rate limiting (slowapi)
- [x] Structured logging (structlog)
- [x] Error tracking (Sentry)
- [x] Health checks
- [x] Metrics endpoint
- [ ] SSL/TLS termination
- [ ] API authentication
- [ ] Rate limiting per-user

## Assumptions & Limitations

1. All user actions are explicitly user-initiated via commands
2. No automated trading or bot-like behavior
3. Payments verified on-chain with required confirmations
4. All actions logged with full audit trail
5. PostgreSQL for production, SQLite for development
6. Demo DEX adapters (not connected to real DEXs)
7. No real wallet integration - uses mock addresses

## Development

### Code Quality

```bash
# Lint
ruff check app/

# Format
black app/

# Type check
mypy app/
```

### Pre-commit

```bash
pre-commit install
```

Автор
ssrjkk — QA Engineer 

Telegram: @ssrjkk
Email: ray013lefe@gmail.com
GitHub: https://github.com/ssrjkk

---

**SSRJKK** — [GitHub](https://github.com/ssrjkk) · [Telegram](https://t.me/ssrjkk) · [Projects hub](https://ssrjkk.github.io/) · [Bot catalogue](https://t.me/ssrjkk_bot)

## Documentation

- [API](docs/api_reference.md)
- [Deploy](docs/deployment.md)
