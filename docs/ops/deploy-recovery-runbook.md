# Deploy recovery runbook (EN)

Operational guide for split frontend/API deploy on Chabokan + nginx edge.

> Persian version: [`deploy-recovery-runbook.fa.md`](./deploy-recovery-runbook.fa.md)

---

## Goal

Keep the deploy window short and recover open browser tabs without a hard refresh when
the API warms up after a ship.

---

## Probe definitions

| Endpoint | Meaning | Use for |
|----------|---------|---------|
| `/health` (nginx local) | Frontend container alive | FE Docker HEALTHCHECK |
| `/api/health` | API summary (may be degraded) | Ops info only — **not** ship gate |
| `/health/live` | API process alive | optional liveness probe |
| `/api/ready` | DB + startup lock + warmup | **API ship gate**, FE recovery poll |

Toolkit mapping (`platform/platform_profiles.py`):

- `/api/ready` — `stealth: false`, `ok_codes: [200]` — fails ship wait when not ready
- `/api/health` — `stealth: true`, accepts 502/503 — doctor/monitor info only

---

## Standard release

1. **Ship API** — `chabokan ship api` (or the service key from `chabokan.project.yaml`)
2. **Wait for readiness** — toolkit waits on `/api/ready`; confirm manually:
   `curl -fsS https://api.example.com/api/ready` → HTTP 200, `"status":"ready"`
3. **Ship web** — `chabokan ship web` (or `chabokan ship all` for one batch)
4. **Smoke** — `chabokan doctor api --source both` and `chabokan doctor web`

### Web skip reasons (same batch)

When API and web ship together, inspect the deploy recap:

| Reason | Action |
|--------|--------|
| `api_deploy_failed` | Fix API FTP/restart; check Hub build logs |
| `api_health_not_ready` | Wait longer, check DB/migrations, do not ship web until `/api/ready` = 200 |

---

## Rollback

1. Redeploy the previous API image/tag; wait for `/api/ready` 200
2. Redeploy the previous web artifact if JS/CSS changed
3. If users see a version skew banner → one normal refresh

---

## Symptom → action

| Symptom | Likely cause | Action |
|---------|--------------|--------|
| Deploy / warming banner | API warming or gateway circuit open | Wait 10–30s; auto-recovery expected |
| `application_warming_up` 503 | Cache warmup / startup lock | Honor `Retry-After`; do not restart API |
| Persistent 502 after web ship | Stale nginx upstream pin | Re-check readiness; restart FE if needed |
| `version.json` skew banner | Web shipped while tab open | User refresh once |
| WS close 1006 after API-only redeploy | Stale FE pin to old API IP | Restart web container / redeploy FE |
| Web skipped in recap | API gate failed | See web skip reasons above |

---

## Post-deploy checks

- Client errors: `TimeoutError`, `Gateway temporarily unavailable`
- Time from API ship start → first `/api/ready` 200
- `chabokan ship` recap shows API health gate OK before web
- Layer status table lists only services in the current deploy batch

---

## Toolkit verification

```powershell
.\scripts\run-qa.ps1
chabokan doctor api --source both
chabokan doctor web
curl -fsS https://api.example.com/api/ready
```

Replace `api.example.com` with `public_url` from your `chabokan.project.yaml`.

---

## Related

- [Architecture](../architecture.md)
- [Stacks](../stacks.md)
- [FTP & restart](../ftp-and-restart.md)
- [Commands](../commands.md)
