#!/usr/bin/env bash
# Prepares a new Ubuntu server with Docker and nginx. Safe to run again: it never replaces secrets.
set -euo pipefail
ROOT=/opt/jarvis
HERE=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$ROOT"

if [ ! -f "$ROOT/.env" ]; then
  umask 077
  cp "$HERE/env.example" "$ROOT/.env"
  put() { sed -i "s|^$1=.*|$1=$2|" "$ROOT/.env"; }
  password=$(openssl rand -hex 24)
  url="postgres://jarvis:$password@postgres:5432/jarvis?sslmode=disable"
  put POSTGRES_PASSWORD "$password"; put DATABASE_URL "$url"; put POSTGRES_DSN "$url"
  put JWT_SECRET "$(openssl rand -hex 48)"
  put INTERNAL_API_TOKEN "$(openssl rand -hex 32)"
  put TOKEN_ENCRYPTION_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
  put VAULT_ENCRYPTION_KEY "$(openssl rand -base64 32 | tr '+/' '-_')"
  put SEARXNG_SECRET "$(openssl rand -hex 32)"
  put TELEGRAM_WEBHOOK_SECRET "$(openssl rand -hex 32)"
  umask 022
fi

if ! swapon --show | grep -q .; then
  fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile >/dev/null && swapon /swapfile
  echo '/swapfile none swap sw 0 0' >> /etc/fstab
fi

# Self-signed: Cloudflare is the only visitor, and its Full mode accepts it.
mkdir -p /etc/nginx/ssl
if [ ! -f /etc/nginx/ssl/api.key ]; then
  (umask 077; openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=api.sidekickpro.online" \
    -addext "subjectAltName=DNS:api.sidekickpro.online" -keyout /etc/nginx/ssl/api.key -out /etc/nginx/ssl/api.crt 2>/dev/null)
fi
# Visitors arrive through Cloudflare; without this they would all share its address and one rate limit.
ranges=$(curl -fsS https://www.cloudflare.com/ips-v4; echo; curl -fsS https://www.cloudflare.com/ips-v6)
{ grep -E '^[0-9a-f.:]+/[0-9]+$' <<< "$ranges" | sed 's/.*/set_real_ip_from &;/'; echo "real_ip_header CF-Connecting-IP;"; } > /etc/nginx/cloudflare.conf
[ -f /etc/nginx/default.before-jarvis ] || cp /etc/nginx/sites-available/default /etc/nginx/default.before-jarvis
cp "$HERE/nginx.conf" /etc/nginx/sites-available/default
nginx -t && systemctl reload nginx

echo "17 21 * * * root $ROOT/repo/infra/production/deploy.sh backup >> /var/log/jarvis-backup.log 2>&1" > /etc/cron.d/jarvis-backup
echo "ready"
