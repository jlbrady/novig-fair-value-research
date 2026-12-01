#!/usr/bin/env bash
# One-time server hardening for the droplet (final review, 2026-12-01). Run as root ON THE
# SERVER after reading it:
#
#   scp scripts/harden_server.sh root@<server>:/root/ && ssh root@<server> bash /root/harden_server.sh
#
# Every step is idempotent, backs up what it changes, and validates before reloading, so a
# typo cannot lock you out or take nginx down. Nothing here costs money or touches the app.
#
#  1. .env readable by root only (it holds the Owls key and the Kalshi key ID).
#  2. SSH: root may log in with a key only (already true in practice), no X11, 3 tries.
#  3. Firewall: allow 22, 80, 443 only (the API itself listens on 127.0.0.1:8000).
#  4. nginx: hide its version; per-IP rate limit on the API (scraping/abuse cannot pin the
#     1-vCPU droplet); noindex and nosniff headers.
#  5. fail2ban for SSH brute force (95 failed bot logins seen; passwords are already off).
set -euo pipefail

ROOT="${DEPLOY_ROOT:-/opt/sillysportsdash}"
SITE=/etc/nginx/sites-enabled/sillysportsdash-api.conf
STAMP=$(date -u +%Y%m%dT%H%M%SZ)
say() { echo "== $*"; }

say "1. .env permissions"
chmod 600 "$ROOT/.env"
stat -c "%a %n" "$ROOT/.env"

say "2. SSH"
cat > /etc/ssh/sshd_config.d/10-hardening.conf <<'EOF'
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
X11Forwarding no
MaxAuthTries 3
EOF
sshd -t
systemctl reload ssh
sshd -T | grep -E "^(permitrootlogin|passwordauthentication|x11forwarding|maxauthtries) "

say "3. Firewall"
ufw allow 22/tcp >/dev/null
ufw allow 80/tcp >/dev/null
ufw allow 443/tcp >/dev/null
ufw default deny incoming >/dev/null
ufw default allow outgoing >/dev/null
ufw --force enable
ufw status verbose | head -12

say "4. nginx"
cat > /etc/nginx/conf.d/sillysportsdash-hardening.conf <<'EOF'
server_tokens off;
# 10 requests/s per client IP with bursts of 60 (a full research page render is ~15).
limit_req_zone $binary_remote_addr zone=ssd_api:10m rate=10r/s;
limit_req_status 429;
EOF
if ! grep -q "zone=ssd_api" "$SITE"; then
  cp "$SITE" "/root/nginx-sillysportsdash-api.conf.$STAMP"
  sed -i '0,/location \/ {/s//location \/ {\n        limit_req zone=ssd_api burst=60 nodelay;\n        add_header X-Robots-Tag "noindex, nofollow" always;\n        add_header X-Content-Type-Options nosniff always;/' "$SITE"
fi
if ! nginx -t; then
  echo "nginx config invalid; restoring the backup"
  [ -f "/root/nginx-sillysportsdash-api.conf.$STAMP" ] && cp "/root/nginx-sillysportsdash-api.conf.$STAMP" "$SITE"
  rm -f /etc/nginx/conf.d/sillysportsdash-hardening.conf
  nginx -t
  exit 1
fi
systemctl reload nginx
curl -fsS -o /dev/null -w "api via nginx: %{http_code}\n" "https://$(hostname -I | awk '{print $1}' | tr . -).sslip.io/api/v1/health" || true

say "5. fail2ban"
if ! command -v fail2ban-client >/dev/null; then
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q fail2ban >/dev/null
fi
systemctl enable --now fail2ban >/dev/null
fail2ban-client status sshd 2>/dev/null | head -4 || true

say "done"
