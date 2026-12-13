# Restricted Telegram Mini App pilot

Use the dedicated pilot only. The legacy app, Nginx config, Celery, trading
and payment modules are not part of this deployment. Do not direct the pilot
hostname to the legacy API.

## Isolated container (optional, local verification first)

Use `Dockerfile.pilot`, not the legacy root Dockerfile or Compose stack.
The image runs as UID/GID 10001 and includes only the pilot modules, Mini App
and its local brand assets. Runtime dependencies are selected from
`requirements.txt`. It does not include the legacy payment or trading API.

```bash
docker build -f Dockerfile.pilot -t b2w-pilot:local .
docker run --rm -p 127.0.0.1:8000:8000 b2w-pilot:local
```

Without configuration, only the public shell and liveness are available;
readiness and authenticated API endpoints return 503. For a configured pilot,
provide separate private environment files for API, worker and bot, and mount
the same writable persistent directory at `/app/data` for API and worker.
The directory must be writable by UID 10001; keep the host port bound to
loopback and terminate HTTPS at the reverse proxy. Use the same image with
`python -m app.pilot.worker` and `python -m app.pilot.bot` as separate
commands; do not mount the database into the bot container.

The API sends no-store for private responses and the Mini App has a CSP
restricting scripts to the same origin and the Telegram SDK. Inline styles
remain permitted for the existing layout and Telegram theme handling.
At the HTTPS ingress, configure HSTS and a bounded request-body size (for
example 32 KiB), plus rate limiting specifically for POST /api/pilot/session.
Do not use a blanket X-Frame-Options DENY header for the Mini App: Telegram Web
must be able to embed it. Confirm actual Telegram Web and native-client
behavior before opening the pilot. Dependency ranges and the base image tag
are not a reproducible lock; a pinned, audited build remains a release gate.

## Configure

Provide settings through the process supervisor or a private secret
configuration outside the repository. Do not put tokens in command lines,
Docker build args, browser configuration, or logs.

| Setting | Scope |
| --- | --- |
| `B2W_PILOT_ENABLED` | Explicitly enable the pilot. |
| `B2W_PILOT_DB` | Same absolute SQLite file for both processes, on a writable persistent volume. |
| `B2W_PILOT_BOT_TOKEN` | Dedicated pilot bot token. |
| `B2W_PILOT_MINI_APP_URL` | Bot process only: the public HTTPS URL ending in `/mini-app/`. |
| `B2W_PILOT_SESSION_SECRET` | Independent, strong session signing secret; API only. |
| `B2W_PILOT_TELEGRAM_IDS` | Comma-separated numeric Telegram IDs explicitly allowed in the pilot. |
| `B2W_PILOT_BOT_USERNAME` | Optional: confirmed dedicated bot username with a Main Mini App. Adds a link to the alert. |
| `B2W_PILOT_COINGECKO_DEMO_KEY` | CoinGecko Demo key when required by the provider. Worker only. |
| `B2W_PILOT_DELIVERY_ENABLED` | Separate worker opt-in for Telegram sends. Leave unset for initial verification. |

Run all three processes as unprivileged users. Only the API and worker need
access to the SQLite directory. The bot process does not need the database or
API session secret. Keep a single worker and keep the pilot database and backups
private; recreating the SQLite file discards pilot state.

## Run and verify

From the repository root, with the environment supplied by the operator:

```bash
uvicorn app.pilot.server:app --host 127.0.0.1 --port 8000
# Run separately only after approving outbound price-feed traffic:
python -m app.pilot.worker
# Run separately with the confirmed dedicated B2W bot token:
python -m app.pilot.bot
```

1. Check `GET /health/live` and `GET /health/ready`. No legacy routes should be served. Readiness is closed until the explicit database path, dedicated bot token, allowlist and a separate session secret of at least 32 characters are configured.
2. Terminate TLS at your own reverse proxy. Route the pilot hostname only to
   this API, with the Mini App served at `/mini-app/` and the API under
   `/api/pilot/` on the same HTTPS origin. Do not expose port 8000 publicly.
3. Set the bot URL and open `/start` or `/app` in a private Telegram chat.
   The home message also links directly to the market, alerts, manual portfolio
   and operations journal. Use `/market`, `/alerts`, `/portfolio` or `/journal`
   for the same shortcuts and `/about` for the B2W channel. Shortcuts select
   an interface tab only after sign-in; signed alert links still get priority.
   On mobile, verify the Telegram Back button and safe-area padding in portrait
   and landscape, including after opening the system keyboard.
   The isolated bot ignores groups and accounts outside the allowlist, and
   refuses to start if a webhook already exists; it never removes the webhook.
   Set the Main Mini App in BotFather separately if alert deep links are enabled.
   Verify an allowed account can open the app and a second unauthorized account
   cannot sign in. Also verify account isolation with two allowed accounts.
4. The worker polls the public CoinGecko price feed even when Telegram
   delivery is disabled. Check views first with the delivery flag unset.
   When ready, turn the worker's delivery flag on separately and verify one
   authorized pilot notification. Leave production accounts, live funds and
   financial actions out of this pilot.
5. For rollback, stop the worker first to stop polling and delivery, then the bot. Disable
   the pilot and remove its proxy route. Preserve the database for audit;
   do not automatically replay uncertain deliveries.


## Preflight checks (no bot token, no external services)

Run from the root with the development dependencies installed:

```bash
TZ=UTC python -m pytest tests/ --allow-hosts=127.0.0.1,::1 --allow-unix-socket
TZ=America/New_York python -m pytest tests/ --allow-hosts=127.0.0.1,::1 --allow-unix-socket
```

To repeat only the offline restart and recovery drill:

```bash
PYTHON_DOTENV_DISABLED=1 TZ=UTC python -m pytest -v \
  tests/integration/test_pilot_recovery.py --allow-hosts=127.0.0.1,::1 --allow-unix-socket
```

This starts the pilot API on an ephemeral loopback port and executes each
worker cycle in a fresh process, with a synthetic clock and in-process HTTP
fixtures for prices and Telegram. It runs the actual backup/restore CLI
against temporary SQLite files. The test checks service health, account
isolation, stale prices, one simulated send, no resend on restart or restore,
and that a new alert can still be delivered. The simulated lost receipt
checks delivery ambiguity policy, not Telegram's actual receipt behavior.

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

The activity summary (7, 30 or 90 UTC days) and its CSV count portfolio
record additions, updates and removals in the retained journal. They do not
count trades or measure returns. If the 500-entry retention may cut into the
period, the app and CSV mark the results as potentially incomplete.

## Manual operations journal

The journal is separate from manual portfolio balances. Record historical
BTC or ETH buys and sells with a UTC date, quantity, unit price and USD fee.
The app does not send orders, connect a wallet or change the manual holdings.
The report for 7, 30, 90 or 365 UTC days includes only recorded operations.
A sale is valued against weighted-average cost including buy fees and
subtracting the sale fee. Earlier purchases remain in the cost basis even
when outside the selected period. Each realized sale is reported to cents
(half-even); the total sums those reported cents. No recorded sale means no
realized result, not zero return.

A correction marks the original record void; it remains visible in the
journal and CSV. The server rejects any mutation that would leave a sale
without holdings at its date. On the same date entries are ordered by ID.
Identical retries with the same request ID are safe. Maximum 2,000 records
per account; the screen shows the latest 100 in the selected period and CSV
includes that full period. This is not a brokerage statement or tax report.
The PNG summary is generated in the browser after preview. It contains
the period and counts; the result in USD is hidden unless the user enables
it for that preview. No ID, balance, or trade sizes are exported in the card.
Downloading it never sends a Telegram message.

## Participant-facing market status

The authenticated Market screen displays the last completed worker cycle
and the number of fresh quotes. A running worker does not imply every asset
has a usable price. Missing or stale observations remain explicitly marked.
The endpoint `GET /api/pilot/status` requires an allowlisted session and
does not expose queue counts, prices, account identifiers or credentials.
The operator-only diagnostics below remain separate.

Each account retains at most eight active sessions; newer logins evict the
oldest session for that account without affecting other accounts. Expired
sessions are cleaned up at login. Keep ingress session rate limiting enabled.
Pending notifications with timestamps in the future after a clock rollback
are marked failed rather than delivered against inconsistent time.

## Operator diagnostics

On the pilot host, read the diagnostic snapshot as the service owner:

```bash
python -m app.pilot.diagnostics /private/pilot.db
```

The output contains the worker start and last completed cycle, whether
delivery is enabled, usable input quotes in the last cycle, quote freshness
per asset, and aggregate delivery counts and pending age. There are no
account IDs, prices, tokens, or messages. No database is created on a bad path,
and no HTTP endpoint exposes these data. A recent cycle can still have no
usable prices; check `quotes_last_cycle` and both freshness flags.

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

### Explicit session termination

The Mini App can revoke the current bearer session using authenticated
`DELETE /api/pilot/session`. Other sessions belonging to the same account are
not revoked. The UI clears private rendered data and returns to the access
screen. If the request fails, local data is still cleared, but the server-side
revocation is explicitly unconfirmed and the old token may remain valid until
expiry. Revocation does not invalidate Telegram launch data itself; a fresh,
valid signed launch can obtain a new session. API requests have a 15-second
client deadline, including JSON and CSV response reads.

### Request and upstream response bounds

The pilot API rejects request bodies larger than 32 KiB with HTTP 413,
including actual streamed ASGI chunks without a declared Content-Length.
The limit applies before parsing JSON or dispatching a pilot route. Retain
the reverse proxy's body limit, connection/read timeouts and session rate
limits: the application limit alone is not protection against slow clients
or distributed denial of service.

The worker reads the price provider response as a stream, with a 64 KiB
decoded body limit and no redirects. Oversized or malformed responses are
discarded in full, with no partial quotes ingested or substitute prices
invented. Existing observations age normally. The feed still covers BTC
and ETH in the closed pilot; the public site has a separate eight-asset
catalog.


### Shared configuration validation

The API, worker (when delivery is enabled), and command bot use the same
parser for the token and allowlist. Whitespace around entries is allowed;
empty entries, non-ASCII digits, signs, invalid IDs and more than 50 raw
entries are rejected. A missing database path leaves the API unready rather
than creating a database at an unintended default location. The worker may
still poll without Telegram credentials when delivery is disabled. Signed
Telegram launch fields reject ambiguous names and literal CR/LF separators
before HMAC verification. This does not remove the need for HTTPS or ingress
rate limits.

### Recovery after restoring a snapshot or correcting the clock

A snapshot must pass both SQLite quick_check and foreign_key_check. Restore
clears sessions and worker health, quarantines pending or uncertain deliveries,
and resets waiting alert baselines. The first accepted observation establishes
a new baseline without sending an alert solely because of a restored price.
After clock rollback, an observation in the future cannot block the new feed;
future history for that asset is removed and waiting rules are initialized
again. Future-dated delivery claims are quarantined, not retried. These
semantics assume a single worker; do not run multiple delivery processes.
Keep a synchronized system clock and preserve an offline backup before recovery.

### Session clock and uncertain journal writes

The API records the latest observed session clock in SQLite. Every successful
session check purges expired rows; a rollback of more than 30 seconds revokes
existing sessions. Smaller out-of-order observations use the latest observed
clock. A new valid Telegram launch can establish a new session. This detects
observed clock changes; it cannot prove elapsed wall time while the machine is
powered off with an incorrect clock. Keep NTP healthy. Telegram initData can be
reused within the existing five-minute launch window; a revoked bearer cannot
be reused, but a still-valid signed launch can issue another bearer. Do not log
or store initData. Session issuance requires ingress rate limits.

The journal stores only the current attempt UUID in tab sessionStorage before
POST (no amounts, credentials or account IDs). If the response is lost, reopen
the same tab and check the attempt using the authenticated, owner-scoped
endpoint. A 404 is not proof that an in-flight write cannot finish. Retry the
same intended operation with its original UUID, or explicitly abandon it after
checking the journal. A new intended operation uses a new UUID. Closing the tab
or clearing its storage loses the recovery identifier; verify the journal
before repeating a record. This is manual accounting, not transaction execution.

### Delivery outcomes and upload time

Only a bounded, parseable Telegram HTTP 429 response with explicit ok=false
and integer retry_after can defer a claim. A durable global cooldown prevents
new delivery requests before that time even after worker restart. At most two
retries per delivery, and only within its five-minute observation window. An
ambiguous result is terminal unknown, never retried; 400/403 rejection does not
block later recipients. Old failed records may include uncertain outcomes, so
the UI does not claim definite non-delivery. Restore quarantines sending as
unknown, pending as failed. API body reads have a total ten-second deadline in
addition to the 32 KiB limit. This is defense in depth, not a substitute for
reverse proxy TLS, connection limits and rate limits.
