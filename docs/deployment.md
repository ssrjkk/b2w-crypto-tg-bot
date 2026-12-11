# Historical deployment: local development

## Legacy service: private development only

`app.api.main:app` is the historical API. Do not expose it to the public
internet, use it with real funds, or use it to host the restricted pilot.
For the supported pilot entry point, use the [pilot runbook](pilot-deployment.md).

The obsolete Kubernetes sample and shell script were removed from the working
tree. They are retained in the [pre-cleanup Git snapshot](https://github.com/ssrjkk/b2w-crypto-tg-bot/tree/f251c19f992e5516a79f85accc13cef07d63239e/k8s)
for reference only. They target the historical API and should not be applied.

For local SQLite:

```bash
pip install -r requirements.txt
cp .env.example .env
mkdir -p data
uvicorn app.api.main:app --host 127.0.0.1 --port 8000
curl -fsS http://127.0.0.1:8000/health/live
curl -fsS http://127.0.0.1:8000/health/ready
```

Readiness checks the database and reports `checks.database.status`; a
configured Telegram token or RPC URL is not a connectivity check.
Debug is disabled by default. For local development only, `DEBUG=true`
enables the API docs at `/api/docs`; `ENVIRONMENT=production` keeps
the OpenAPI and docs endpoints disabled even if debug was set.

### Local Compose with PostgreSQL and Redis

1. Set `POSTGRES_PASSWORD` in your private `.env` to a unique value.
2. Replace the SQLite path in `.env` with a matching
   `DATABASE__PATH=postgresql://postgres:PERCENT_ENCODED_PASSWORD@db:5432/platform`.
   URL-encode special characters in the DSN password. The API selects the
   asyncpg driver for this URI; an explicit `postgresql+asyncpg://` URI also works.
   A previously initialized PostgreSQL data volume retains its own credentials:
   changing `.env` alone does not rotate its password.
3. Remove the localhost `REDIS_URL` template line or set it to
   `redis://redis:6379/0`; localhost inside a container is the container itself.
4. Start only the local API and its dependencies with
   `docker compose up -d --build api`. The API port binds to loopback.
   Do not start historical Celery schedules against real accounts.
5. Optional local TLS: start Nginx with
   `docker compose --profile local-tls up -d nginx` after supplying your own
   `ssl/cert.pem` and `ssl/key.pem`. Both proxy ports bind to loopback.
   The proxy is not needed for the local HTTP health checks.

Keep live credentials out of Git, container build contexts, and screenshots.
The Compose example deliberately requires explicit database credentials.
