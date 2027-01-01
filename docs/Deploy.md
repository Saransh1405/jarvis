# Live server

| Part | Where |
|---|---|
| Web app, `sidekickpro.online` | Cloudflare, built from `web/` on every push to `main` |
| API, `api.sidekickpro.online` | the server: nginx → gateway → Python API |
| Job worker, Postgres, Redis, SearXNG | the server, not reachable from the internet |

Everything on the server is in `/opt/jarvis`: `.env` (settings), `repo` (this repository), `backups`, `current` (the live commit).

## Deploying

Push to `main`. GitHub Actions tests it, builds the images and runs `infra/production/deploy.sh` on the server, which
backs up the database, updates it and starts the new version. If that doesn't start, it goes back to the previous one
(database changes stay, so keep them backward compatible).

Before downloading, it removes older Jarvis versions from the server and keeps the running one, so the disk doesn't fill.

### One-time setup

1. On the server, run `/opt/jarvis/repo/infra/production/make-deploy-key.sh`. The key it prints can only deploy commits
   that are already on `main`. Running it again replaces the old key.
2. In GitHub, **Settings → Secrets and variables → Actions**, add `SERVER_HOST` (the server's IP), `SERVER_SSH_KEY` and
   `SERVER_KNOWN_HOSTS`.
3. In Cloudflare, add the build variable `VITE_API_URL=https://api.sidekickpro.online`, remove `VITE_SHOW_HARDCODED_UI`, and
   set **SSL/TLS** to **Full**.

If the repository is made private, the server needs a read-only deploy key to fetch it.

## Changing settings

```bash
nano /opt/jarvis/.env
/opt/jarvis/repo/infra/production/deploy.sh restart
```

`infra/production/env.example` explains each one. Never change `TOKEN_ENCRYPTION_KEY`: saved Google logins and users'
own AI keys can't be read without it. Keep a copy off the server.

## Backups

Every night at 21:17 UTC, and before each deploy; the last 14 are kept in `/opt/jarvis/backups`. They are on the same
disk as the database, so also copy them elsewhere or turn on Hetzner's backups. To restore one into an empty database:

```bash
zcat FILE.sql.gz | docker exec -i jarvis-postgres-1 psql -U jarvis -d jarvis -v ON_ERROR_STOP=1
```

## Looking at problems

```bash
docker ps
docker logs --tail 100 jarvis-api-1      # or jarvis-gateway-1, jarvis-worker-1
```

## Telegram

Set `TELEGRAM_BOT_TOKEN` and `TELEGRAM_BOT_USERNAME`, restart, then tell Telegram where to send messages. A bot can only
have one address, so use a different bot for development.

```bash
set -a; . /opt/jarvis/.env; set +a
curl -s "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
  -d url=https://api.sidekickpro.online/api/v1/channels/telegram/webhook -d secret_token="$TELEGRAM_WEBHOOK_SECRET"
```
