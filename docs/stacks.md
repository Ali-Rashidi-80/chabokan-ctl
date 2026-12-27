# Stacks

Stack profiles live in `platform/platform_profiles.py`. Each service in
`chabokan.project.yaml` sets `stack:` to select ready markers, issue rules, and default
HTTP probes.

```bash
chabokan stacks --coverage
```

Maps official Chabokan stack types → toolkit profile keys.

---

## Profile categories (28 keys)

| Category | Example `stack:` keys |
|----------|----------------------|
| Python | `python-fastapi`, `python-django`, `python-flask`, `python-generic` |
| Node / JS | `node-next`, `node-nuxt`, `node-express`, `node-generic`, `nginx-static` |
| PHP | `php-wordpress`, `php-laravel`, `php-generic` |
| JVM | `java-spring`, `java-generic` |
| Go / Rust | `go-generic`, `rust-generic` |
| Docker | `docker-generic`, `docker-compose` |
| Data / workers | `postgres`, `mysql`, `redis`, `mongodb`, `minio`, `rabbitmq`, `celery-worker` |
| Other | `generic`, `wp` (WordPress shortcut) |

Ready markers (log substrings that indicate runtime ready) and issue rules are
stack-specific. `all_ready_markers()` unions markers for doctor/predeploy analysis.

---

## Default health probes

Probes resolve in order:

1. `health_probes:` in `chabokan.project.yaml` (if set)
2. `DEFAULT_HEALTH_BY_KEY[service_key]` in `platform_profiles.py`
3. Fallback: `GET /`

Override example in YAML:

```yaml
services:
  api:
    stack: python-fastapi
    health_probes:
      - name: API ready
        path: /api/ready
        ok_codes: [200]
        stealth: false
      - name: API health info
        path: /api/health
        ok_codes: [200, 502, 503]
        stealth: true
```

| Field | Meaning |
|-------|---------|
| `path` | URL path on `public_url` |
| `ok_codes` | HTTP codes treated as success |
| `stealth` | When true, failure does not fail ship gate / doctor severity |
| `method` | HTTP method (default GET) |

---

## Split deploy (API + web)

Typical production layout:

| Step | Service key | Stack | Gate |
|------|-------------|-------|------|
| 1 | `api` | `python-fastapi` | `GET /api/ready` → 200, `stealth: false` |
| 2 | `web` | `nginx-static` or `node-next` | Skipped if API gate failed in `pipeline.py` |

Default API probes in `DEFAULT_HEALTH_BY_KEY["api"]`:

- **Primary:** `/api/ready` — ship gate (`ok_codes: [200]` only)
- **Secondary:** `/api/health` — stealth ops info (`200`, `502`, `503`)

Web probes use `/health` (nginx local) — **not** `/api/health` (proxies API and may 502 during warmup).

---

## Nginx upstream repin

After API-only deploy, frontend nginx may pin a stale API IP until web restarts or an
upstream watch script repins. Symptom: `Gateway temporarily unavailable` or WebSocket `1006`.

**Fix:** complete the web ship step or restart the web container after `/api/ready` is 200.

See [FTP & restart](ftp-and-restart.md) and [Deploy recovery runbook](ops/deploy-recovery-runbook.md).
