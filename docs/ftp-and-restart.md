# FTP and restart policy

## Three-layer PACKAGE defense

1. **Stable content** — `Content-Fingerprint` from sorted path+size; no `Generated:` timestamp.
2. **UTF-8 no BOM** — PowerShell must not write `EF BB BF`.
3. **Skip + content restart** — default `ftp_skip_paths` includes `PACKAGE.txt`; `METADATA_BASENAMES` ignore PACKAGE + `.chabokan-deploy-manifest.json`.

## Expected log

When only metadata would upload:

```text
Restart skipped — metadata only
```

No `Restarting …` line.

When FTP content is unchanged but a Docker rebuild is required:

```bash
chabokan ship api --force-restart
```

---

## FTP, FTPS, and SFTP support on Chabokan

- **SFTP (port 22) is disabled/unsupported** on Chabokan PaaS shared/Docker app hosts (port 22 resets immediately; SSH shell access is not exposed for SFTP sync). Setting `ftp_protocol: sftp` or `CHABOKAN_<KEY>_FTP_PROTOCOL=sftp` fails closed with a clear diagnostic error.
- **FTP (`ftp_protocol: ftp`) on port 21 (`vsFTPd`)**: some Chabokan nodes close or reject `AUTH TLS` with `530 Please login with USER and PASS.` prior to authentication.
  - Set `ftp_tls: off` in `chabokan.project.yaml` (or `CHABOKAN_FTP_TLS=off` in env) to skip the failed TLS probe and connect cleanly without warning noise.
  - Set `ftp_tls: required` (or `ftp_protocol: ftps`) on servers that support Explicit FTPS (`AUTH TLS` + `PROT P`).
  - Default `auto` tries verified `AUTH TLS` first and falls back to plain FTP only when handshake/auth is unsupported (never bypassing certificate verification failures).

---

## Verify authority (v2.0.3+)

Skip and verify require **RETR-MD5 proof**. The deploy manifest
(`.chabokan-deploy-manifest.json`) is a fast upload hint only — never skip authority.
Warm-ship optimizations (`manifest_mtime`, `manifest_stamp`) avoid double RETR when size,
md5, and mtime still match live FTP.

---

## Persistent file logs (backend)

Hub `service logs` is only the temporary container stream. For durable history on the API container:

```bash
chabokan file-logs api
chabokan doctor api --source files   # or --source both / auto
```

FTP path default: `logs/` (`server.log*`, `operations.log*`; also tries `app/logs`).
Prefixes `logs` and `backups` are preserved from orphan purge.

---

## Split deploy and web skip gate (v2.0.6+)

When `chabokan ship all` (or any batch containing both `api` and `web`):

1. API ships first (FTP → verify → conditional restart → `/api/ready` wait).
2. `web_ship_blocked_by_api()` in `ship/pipeline.py` checks the API step.
3. If blocked, web is skipped with reason `api_deploy_failed` or `api_health_not_ready`.

**Production order:**

```text
chabokan ship api  →  GET /api/ready = 200  →  chabokan ship web
```

Manual verification:

```bash
curl -fsS https://api.example.com/api/ready
chabokan doctor api --source both
```

---

## API redeploy and nginx repin

After **API-only** FTP ship + container restart, the frontend nginx may still pin a stale
API IP until the web container restarts or `01-api-upstream-watch.sh` repins.

If users report `Gateway temporarily unavailable` or WebSocket `1006` after API-only deploy,
restart/redeploy the **web** service once `/api/ready` is 200.

---

## Orphan purge path safety

Remote listings under FTP root start at `.`, which used to produce paths like
`./app/main.py` while the local deploy manifest uses `app/main.py`. That
mismatch caused a false orphan sweep (delete almost everything → verify recover).
Paths are normalized (`.` / `./` collapsed) before compare, and a mass-delete
guard aborts purge when ≥50% of the staged tree would be removed.

---

## Related

- [Deploy recovery runbook](ops/deploy-recovery-runbook.md)
- [Architecture](architecture.md) — `web_ship_blocked_by_api` flow
- [Commands](commands.md) — `ship` flags
