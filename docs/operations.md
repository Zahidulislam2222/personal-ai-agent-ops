# Operations Runbook

All commands run on the server as root unless stated. Paths assume the layout in
[architecture.md](architecture.md).

## 1. First install

1. Obtain the official Nod self-host bundle for the target revision
   (`nod-server-linux-amd64-<rev>.tar.gz` and its `.sha256`). Large files go straight to the server, with a
   resumable download.
2. Upload `deploy/nod-mehz/*` and the bundle to `/srv/apps/nod-mehz/incoming/`.
3. Create `incoming/nod.env` from `nod.env.example`; generate secrets locally, for example
   `openssl rand -base64 32`; set `NOD_PUBLIC_URL=https://<your hostname>`. Keep a private copy of every
   secret in your password manager.
4. Point DNS at the server. For the first certificate, use a DNS-only (unproxied) record so Let's Encrypt
   can validate; switch the record to proxied afterwards with SSL mode Full (strict).
5. Run `bash /srv/apps/nod-mehz/incoming/install-nod-mehz.sh`.
   It verifies files, installs `.env` (and shreds the uploaded copy), unpacks and verifies the bundle,
   loads and checks images, starts the stack, installs the Caddy site and backups, and makes the first backup.
6. Open the address, enter the server token, sign in with ChatGPT, then add a backup model and lower the
   monthly API limit (Usage page).

If Docker reports "all predefined address pools have been fully subnetted", the host has no free automatic
networks: pick free `/28` ranges for `compose.mehz.yaml` and record them in your host inventory.

## 2. Updating Nod

1. Read the upstream release notes and diff the new bundle's `compose.yaml` against the previous one.
2. Download the new bundle to `incoming/`, verify its checksum.
3. Run the installer again. It keeps the existing `.env`, unpacks the new release next to the old one,
   stops the old release (volumes are kept) and starts the new one.
4. Check: the web interface loads, a chat answers, the backup model is still listed, the Telegram bot answers.
5. Rollback: point `current` back to the previous release directory and run
   `docker compose --file compose.yaml --file compose.mehz.yaml --env-file .env up -d` there. Database
   migrations may not be reversible, so run a manual backup (section 3) before every update.

## 3. Backups

- Automatic: every night at 22:47 server time, `backup-nod-mehz.sh` runs Nod's own `backup.sh`
  into `/srv/apps/nod-mehz/backups/<UTC time>/`, keeps the newest 14, and logs to `/var/log/nod-mehz-backup.log`.
- The backup briefly stops the server, browser and workspace containers (Nod's design for a consistent copy).
- Manual backup: `/srv/apps/nod-mehz/backup-nod-mehz.sh`.
- Each backup contains `.env` (secrets), a database dump and the volumes. Treat it like a password file.

## 4. Restore

Nod's `restore.sh` restores into a **new** Compose project from a clean copy of the same bundle revision:

1. Unpack the bundle recorded in the backup's `source-commit` into a fresh directory with no `.env`.
2. Copy `compose.mehz.yaml` there and give its networks **new free `/28` ranges**; the restored project must
   not reuse the live project's subnets, and this host has no automatic pools.
3. Run `sh restore.sh /srv/apps/nod-mehz/backups/<time> <new-project-name>`.
4. Start it on a different loopback port, check it, then switch the Caddy site to that port.

A full restore drill is on the [roadmap](roadmap.md); until it is done the recovery time is a target, not a
measured value.

## 5. Monitoring and alerts

| Check | Where | Action on alert |
|---|---|---|
| Endpoint down | External monitor, email alert | `docker compose ps` in `current/`; check Caddy (`systemctl status caddy`); check disk space |
| Model failures | Nod → Usage (failed calls shown in red) | Check provider status; confirm the backup model is set |
| Backup failed | `/var/log/nod-mehz-backup.log` | Run the backup manually; check disk and the helper image |
| Certificate | Caddy renews automatically | Confirm renewal behind the proxy before expiry |

## 6. Failover test (quarterly or after model changes)

```bash
bash nod-chatgpt-cutoff.sh test   # as root, from deploy/nod-mehz/tests/ copied to the server
```

Then give the agent a multi-step task. The script cuts only Nod's connection to ChatGPT 25 seconds after
Nod starts using it, restores after 5 minutes, and `off` restores at once and prints the packet and byte counters of the test rules. Confirm in
Nod's activity log that calls moved to the backup provider.

## 7. Incident response

1. **Contain:** if the server token or a connected account may be exposed, stop the stack
   (`docker compose stop` in `current/`) and revoke the affected credential (see [security.md](security.md)).
2. **Assess:** what data and which connections were reachable; check Caddy and Nod logs.
3. **Recover:** rotate secrets, reconnect apps, restore from a backup older than the incident if needed.
4. **Notify:** if personal data of others may be affected, follow the breach rules that apply
   (for example GDPR Art. 33/34 timelines).
5. **Learn:** record symptom, cause, fix and proof in the defect log.

## 8. Routine checks

| Interval | Check |
|---|---|
| Weekly | Backup log shows success; Usage page shows no unexpected API spend |
| Monthly | Uptime against the 99% target; disk usage; pending Nod releases |
| Quarterly | Failover test; review connected apps and revoke unused ones |
| Yearly | Rotate the server token and API keys |
