# Server hardening checklist (owner runs; 2026-12-11)

Older versions of this repository's docs (still in git history) named the server's IP, its
root login and the SSH key file name. Deleting them from the docs does not delete them from
history, so the lasting fix is on the server: only key-based SSH, and only the ports the site
needs. `scripts/harden_server.sh` (2026-12-01) already does most of this; the checks below show
whether it was applied, and each step can be run on its own if not.

Placeholders: `<server-ip>`, `<deploy-user>` (today `root`), `<ssh-key>`. The real values are
kept privately by the owner (`docs/SERVER_OPERATIONS.local.md`, gitignored). Commands are
marked `# [laptop]` or `# [server]` (as root).

## 0. Never lock yourself out

- Keep one SSH session open for the whole procedure (terminal A). Make every change in A, and
  test it by opening a **new** connection in terminal B. If B fails, undo the change in A.
- `sshd -t` before every reload; never reload if it prints anything.
- DigitalOcean's web console (droplet → Access → Recovery/Droplet Console) still reaches the
  machine if SSH breaks.

## 1. Check the current settings

```bash
# [server]
sshd -T | grep -Ei '^(permitrootlogin|passwordauthentication|pubkeyauthentication|kbdinteractiveauthentication|maxauthtries) '
ls -l /etc/ssh/sshd_config.d/
ufw status verbose
systemctl is-active fail2ban
ss -ltnp | grep -vE '127\.0\.0\.1|\[::1\]'      # everything listening on a public address
```

Already hardened looks like: `permitrootlogin without-password` (that is how `sshd -T` prints
`prohibit-password`), `passwordauthentication no`, `pubkeyauthentication yes`,
`kbdinteractiveauthentication no`; `ufw` active with only 22, 80, 443 allowed; fail2ban
`active`; and only `sshd` (22) and `nginx` (80, 443) on public addresses. If all of that is
true, skip to step 4.

## 2. SSH: keys only, root by key only

```bash
# [server] terminal A
cp -a /etc/ssh/sshd_config.d "/root/sshd_config.d.bak.$(date -u +%Y%m%dT%H%M%SZ)"
cat > /etc/ssh/sshd_config.d/10-hardening.conf <<'EOF'
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
PubkeyAuthentication yes
X11Forwarding no
MaxAuthTries 3
EOF
sshd -t && systemctl reload ssh
sshd -T | grep -Ei '^(permitrootlogin|passwordauthentication|pubkeyauthentication|kbdinteractiveauthentication) '
```

`10-` sorts before Ubuntu's `50-cloud-init.conf`, and sshd keeps the first value it reads, so
these win; `sshd -T` is the proof.

```bash
# [laptop] terminal B: the key still works...
ssh -i <ssh-key> <deploy-user>@<server-ip> 'echo key-login-ok'
# ...and passwords are refused: expect "Permission denied (publickey)."
ssh -o PubkeyAuthentication=no -o PreferredAuthentications=password,keyboard-interactive <deploy-user>@<server-ip>
```

Undo (terminal A): `rm /etc/ssh/sshd_config.d/10-hardening.conf && sshd -t && systemctl reload ssh`.

## 3. Firewall: 22, 80 and 443 only

```bash
# [server] terminal A
ufw status verbose                      # before
ufw allow 22/tcp && ufw allow 80/tcp && ufw allow 443/tcp
ufw default deny incoming && ufw default allow outgoing
ufw --force enable
ufw status verbose                      # after: 22, 80, 443 ALLOW IN; default deny (incoming)
```

```bash
# [laptop] terminal B
ssh -i <ssh-key> <deploy-user>@<server-ip> 'echo ssh-ok'
curl -s -o /dev/null -w '%{http_code}\n' https://162-243-122-231.sslip.io/api/v1/health   # 401 without the token
nc -z -w 5 <server-ip> 8000 && echo "8000 OPEN (bad)" || echo "8000 closed (good)"
```

Docker-published ports skip `ufw` (Docker writes its own iptables rules), so ufw alone does not
protect a container port. `docker-compose.backend.yml` publishes the API only on
`127.0.0.1:8000`, which is why the `nc` check above must say closed. Never change that binding
to `0.0.0.0` or a bare `8000:8000`.

## 4. Later: a non-root deploy user and `PermitRootLogin no`

This is the stronger end state, but **do not turn root login off yet**: `scripts/deploy.sh`
logs in as root (`DEPLOY_HOST`), writes `/etc/cron.d/sillysportsdash`, rsyncs into the
root-owned `/opt/sillysportsdash` and runs `docker`. It needs a small change to run through
`sudo` first (ask for it as its own change). When that is merged:

```bash
# [server] terminal A, as root
adduser --disabled-password --gecos "" deploy
install -d -m 700 -o deploy -g deploy /home/deploy/.ssh
install -m 600 -o deploy -g deploy /root/.ssh/authorized_keys /home/deploy/.ssh/authorized_keys
echo 'deploy ALL=(ALL) NOPASSWD:ALL' > /etc/sudoers.d/90-deploy
chmod 440 /etc/sudoers.d/90-deploy && visudo -cf /etc/sudoers.d/90-deploy
```

```bash
# [laptop] terminal B: must print sudo-ok before going further
ssh -i <ssh-key> deploy@<server-ip> 'sudo -n true && echo sudo-ok'
```

```bash
# [server] terminal A
sed -i 's/^PermitRootLogin .*/PermitRootLogin no/' /etc/ssh/sshd_config.d/10-hardening.conf
sshd -t && systemctl reload ssh
sshd -T | grep -i '^permitrootlogin '        # permitrootlogin no
```

```bash
# [laptop] terminal B
ssh -i <ssh-key> deploy@<server-ip> 'echo deploy-ok'                  # works
ssh -i <ssh-key> root@<server-ip> 'echo root-ok'                      # Permission denied
```

Then deploy with `DEPLOY_HOST=deploy@<server-ip>` and update the private
`docs/SERVER_OPERATIONS.local.md`. Undo (terminal A, still root):
`sed -i 's/^PermitRootLogin .*/PermitRootLogin prohibit-password/' /etc/ssh/sshd_config.d/10-hardening.conf && sshd -t && systemctl reload ssh`.
