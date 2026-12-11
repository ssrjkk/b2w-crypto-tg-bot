# Restricted Telegram Mini App pilot

Use the dedicated pilot only. The legacy app, Nginx config, Celery, trading
and payment modules are not part of this deployment. Do not direct the pilot
hostname to the legacy API.

## Configure

Provide settings through the process supervisor or a private secret
configuration outside the repository. Do not put tokens in command lines,
Docker build args, browser configuration, or logs.

| Setting | Scope |
| --- | --- |
| `B2W_PILOT_ENABLED` | Explicitly enable the pilot. |
| `B2W_PILOT_DB` | Same absolute SQLite file for both processes, on a writable persistent volume. |
| `B2W_PILOT_BOT_TOKEN` | Dedicated pilot bot token. |
| `B2W_PILOT_SESSION_SECRET` | Independent, strong session signing secret; API only. |
| `B2W_PILOT_TELEGRAM_IDS` | Comma-separated numeric Telegram IDs explicitly allowed in the pilot. |
| `B2W_PILOT_BOT_USERNAME` | Optional: confirmed dedicated bot username with a Main Mini App. Adds a link to the alert. |
| `B2W_PILOT_COINGECKO_DEMO_KEY` | CoinGecko Demo key when required by the provider. Worker only. |
| `B2W_PILOT_DELIVERY_ENABLED` | Separate worker opt-in for Telegram sends. Leave unset for initial verification. |

Run both services as the same unprivileged user, with restricted filesystem
permissions. Keep a single worker and keep the pilot database and backups
private; recreating the SQLite file discards pilot state.

## Run and verify

From the repository root, with the environment supplied by the operator:

```bash
uvicorn app.pilot.server:app --host 127.0.0.1 --port 8000
# Run separately only after approving outbound price-feed traffic:
python -m app.pilot.worker
```

1. Check `GET /health/live` and `GET /health/ready`. No legacy routes should be served. Readiness is closed until the dedicated bot token, allowlist and a separate session secret of at least 32 characters are configured.
2. Terminate TLS at your own reverse proxy. Route the pilot hostname only to
   this API, with the Mini App served at `/mini-app/` and the API under
   `/api/pilot/` on the same HTTPS origin. Do not expose port 8000 publicly.
3. Configure the dedicated Telegram bot to open that HTTPS Mini App URL.
   Verify a permitted test account can open it and an account outside the
   allowlist cannot sign in.
4. The worker polls the public CoinGecko price feed even when Telegram
   delivery is disabled. Check views first with the delivery flag unset.
   When ready, turn the worker's delivery flag on separately and verify one
   authorized pilot notification. Leave production accounts, live funds and
   financial actions out of this pilot.
5. For rollback, stop the worker first to stop polling and delivery, disable
   the pilot and remove its proxy route. Preserve the database for audit;
   do not automatically replay uncertain deliveries.


## Preflight checks (no bot token, no external services)

Run from the root with the development dependencies installed:

```bash
TZ=UTC python -m pytest tests/ --allow-hosts=127.0.0.1,::1 --allow-unix-socket
TZ=America/New_York python -m pytest tests/ --allow-hosts=127.0.0.1,::1 --allow-unix-socket
```

Optional end-to-end browser test with the local ASGI process:

```bash
python -m pip install playwright
python -m playwright install chromium
python -m scripts.check_b2w_pilot_browser
```

The browser opens only the isolated loopback test instance. Telegram launch
data is a signed fixture, typography files are replayed locally, and all
other outbound browser requests are blocked. Set `B2W_TEST_CHROMIUM` to a
local Chromium binary or `B2W_TEST_SCREENSHOTS` to a local output directory
if needed. Neither a successful fixture run nor a Pages deployment verifies
real BotFather configuration or actual Telegram delivery.

## Check before inviting participants

Use the [release checklist](release-checklist.md) alongside this runbook. The
24-hour chart shows only observations collected by this worker, so a new
instance does not show a fabricated historical chart. CSV includes only the
requesting participant's positions; stale valuations and PnL are blank.
Verify download behavior inside Telegram on real iOS and Android devices.

The portfolio journal starts recording when this version first runs: older
positions are not backfilled. The screen shows the latest 20 changes; the
separate CSV includes the latest 500, including deleted manual positions.
You can import the portfolio CSV after a preview. Import updates only the
listed BTC/ETH positions, never deletes omitted positions, and ignores computed
values and PnL. It does not place orders or touch wallets.

## SQLite backup and restore drill

On the private host, use SQLite's online snapshot (do not copy just the .db
file while WAL is active). Keep these files on a volume accessible only to the
service owner. The CLI refuses existing destinations and creates copies with
mode 0600.

```bash
python -m app.pilot.backup backup /private/pilot.db /private/pilot-backup-01.db
python -m app.pilot.backup restore /private/pilot-backup-01.db /private/pilot-restored.db
```

Keep delivery disabled during a restore drill. Restore creates a separate file,
clears sessions, and marks undelivered or in-flight messages failed rather
than risking a replay. The source is not changed. Before switching the service
to a restored copy, stop the old app and worker, smoke-check the new database
with delivery disabled, and note that changes newer than the snapshot won't
be present. Do not switch back and forth with both workers running.
