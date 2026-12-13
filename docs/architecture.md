# B2W Crypto: architecture map

| Surface | Entry point | Operational status |
| --- | --- | --- |
| Public demo | [Pages](index.html), `docs/assets/` | Static market desk with user-initiated public quote requests and browser-local favorites and manual positions; educational demos are separate. No account or investment activity. |
| Closed Telegram pilot | `app.pilot.server:app`, `app.pilot.worker` | Isolated watchlist, price alerts and manual portfolio. Requires a dedicated Telegram bot and explicit configuration before going live. |
| Historical experiments | `app.api.main:app` and legacy bot/tasks | Local development only. Trading, wallets, payments, airdrops, Celery and the legacy WebSocket are not deployed with the pilot. |

## Closed pilot
- The server serves the Mini App and its same-origin JSON API. It checks signed
  Telegram launch data, checks the allowlist, and uses short server-side
  sessions scoped to the participant.
- SQLite WAL holds the watchlist, price observations, delivery history, and
  the manual portfolio journal. Portfolio import requires preview and explicit
  confirmation in the Mini App; CSVs contain only the participant's records.
- The separate worker accepts fresh quotes and records a price crossing and
  queue entry in one transaction. Delivery is opt-in. Restore invalidates
  sessions and does not send pending notifications from the snapshot.
- See the [pilot runbook](pilot-deployment.md) and [release checklist](release-checklist.md).

## Historical experiments
The old architecture used FastAPI routers, SQLAlchemy, optional PostgreSQL,
Redis and Celery. It is not the application's launch path. See the
[local-only instructions](deployment.md) and [legacy API reference](api_reference.md).
