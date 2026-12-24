#!/usr/bin/env bash
# Run on the server. Makes the key GitHub Actions deploys with, and prints it once to paste into GitHub.
# The key can do one thing: run deploy.sh with a commit that is already on main.
set -euo pipefail
dir=$(mktemp -d); trap 'rm -rf "$dir"' EXIT
ssh-keygen -q -t ed25519 -N '' -C jarvis-github-deploy -f "$dir/key"
keys=/root/.ssh/authorized_keys
sed -i '/jarvis-github-deploy$/d' "$keys"
[ -z "$(tail -c1 "$keys")" ] || echo >> "$keys"
echo "command=\"/opt/jarvis/repo/infra/production/deploy.sh\",restrict $(cat "$dir/key.pub")" >> "$keys"
printf '\n=== SERVER_SSH_KEY (copy everything, including the BEGIN and END lines)\n'
cat "$dir/key"
printf '\n=== SERVER_KNOWN_HOSTS\n'
echo "server $(cut -d' ' -f1,2 /etc/ssh/ssh_host_ed25519_key.pub)"
