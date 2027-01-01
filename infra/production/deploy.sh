#!/usr/bin/env bash
# Runs on the live server.
#   deploy.sh deploy <commit>   put that commit of main live (GitHub Actions does this)
#   deploy.sh restart           apply a change to /opt/jarvis/.env
#   deploy.sh backup            save the database now
# The GitHub key can only run this script, and only its deploy command; see make-deploy-key.sh.
set -euo pipefail

ROOT=/opt/jarvis
REPO=$ROOT/repo
CURRENT=$ROOT/current

compose() { IMAGE_TAG=$1 docker compose --env-file "$ROOT/.env" -f "$REPO/infra/production/docker-compose.yml" "${@:2}"; }

backup() {
  local file; file=$ROOT/backups/jarvis-$(date -u +%Y%m%d-%H%M%S).sql.gz
  mkdir -p -m 700 "$ROOT/backups"
  (umask 077; docker exec jarvis-postgres-1 pg_dump -U jarvis jarvis | gzip > "$file.part")
  mv "$file.part" "$file"
  ls -1t "$ROOT"/backups/jarvis-*.sql.gz | tail -n +15 | xargs -r rm --
  echo "saved $file"
}

# Search reads its settings only when its container is created.
search_settings() {
  docker exec jarvis-searxng-1 cat /etc/searxng/settings.yml | cmp -s - "$REPO/infra/searxng/settings.yml" && return
  compose "$1" up -d --wait --wait-timeout 60 --force-recreate --no-deps searxng
}

# Made here because servers set up before the login vault have none. An existing key is never touched.
vault_key() {
  grep -q '^VAULT_ENCRYPTION_KEY=.' "$ROOT/.env" && return
  sed -i '/^VAULT_ENCRYPTION_KEY=$/d' "$ROOT/.env" &&
  printf '\nVAULT_ENCRYPTION_KEY=%s\n' "$(openssl rand -base64 32 | tr '+/' '-_')" >> "$ROOT/.env"
}

# A version is about 1 GB. Left to pile up they filled the disk, which stops the database. Keeps the two named, and
# Docker keeps whatever a container still uses. Anything removed can be downloaded again.
drop_old_versions() {
  docker images --format '{{.Repository}}:{{.Tag}}' |
    grep -E '^ghcr\.io/saransh1405/jarvis-(api|gateway):' |
    grep -v -E ":($1|$2)\$" |
    xargs -r docker rmi >/dev/null 2>&1 || true
}

# Joined with && because set -e does nothing inside "if start".
start() {
  local tag=$1
  vault_key &&
  compose "$tag" up -d --wait --wait-timeout 120 postgres redis &&
  cat "$REPO"/go/migrations/*.sql | compose "$tag" exec -T postgres psql -qX -U jarvis -d jarvis -v ON_ERROR_STOP=1 >/dev/null &&
  compose "$tag" up -d --wait --wait-timeout 180 --remove-orphans &&
  search_settings "$tag" &&
  curl -fsS --max-time 10 http://127.0.0.1:8080/ready >/dev/null
}

deploy() {
  local tag=${1:-} token="" old="" login
  [[ $tag =~ ^[0-9a-f]{40}$ ]] || { echo "need a full commit id" >&2; exit 2; }
  [ -t 0 ] || read -r -t 10 token || true
  [ -f "$CURRENT" ] && old=$(cat "$CURRENT")
  drop_old_versions "${old:-$tag}" "$tag"  # before the download, which needs the room

  git -C "$REPO" fetch --quiet origin main
  git -C "$REPO" merge-base --is-ancestor "$tag" origin/main || { echo "that commit is not on main" >&2; exit 2; }

  login=$(mktemp -d); trap "rm -rf '$login'" EXIT  # filled in now: the name is gone by the time this runs
  if [ -n "$token" ]; then
    # Kept out of /root/.docker: the token is only for this run.
    DOCKER_CONFIG=$login docker login ghcr.io -u github --password-stdin <<< "$token" >/dev/null
    for name in api gateway; do DOCKER_CONFIG=$login docker pull --quiet "ghcr.io/saransh1405/jarvis-$name:$tag"; done
  fi
  [ -n "$old" ] && backup

  git -C "$REPO" checkout --quiet --force --detach "$tag"
  if start "$tag"; then
    echo "$tag" > "$CURRENT"
    docker image prune -af --filter until=168h >/dev/null
    echo "live: $tag"
    return
  fi
  compose "$tag" logs --tail 40 api worker gateway >&2 || true
  if [ -n "$old" ] && [ "$old" != "$tag" ]; then
    echo "it did not start; going back to $old" >&2
    git -C "$REPO" checkout --quiet --force --detach "$old"
    start "$old" && echo "back on $old" >&2
  fi
  exit 1
}

main() {
  exec 9> "$ROOT/.lock"
  flock -w 600 9
  case ${1:-} in
    deploy) deploy "${2:-}" ;;
    restart) start "$(cat "$CURRENT")" && echo "restarted" ;;
    backup) backup ;;
    *) echo "use: deploy <commit> | restart | backup" >&2; exit 2 ;;
  esac
}

if [ -n "${SSH_ORIGINAL_COMMAND:-}" ]; then
  read -r word tag _ <<< "$SSH_ORIGINAL_COMMAND"
  [ "$word" = deploy ] || { echo "this key can only deploy" >&2; exit 2; }
  set -- deploy "$tag"
fi
main "$@"
exit
