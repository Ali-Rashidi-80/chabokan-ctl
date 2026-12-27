# Getting started

This guide walks through a first successful deploy with **chabokan-ctl** on Chabokan PaaS.
All service names, URLs, and FTP roots come from **your** `chabokan.project.yaml` — nothing
customer-specific is hard-coded in the toolkit.

---

## 1. Install

From a clone of this repository:

```bash
git clone https://github.com/Ali-Rashidi-80/chabokan-ctl.git
cd chabokan-ctl
pip install -e ".[dev]"
chabokan --help
```

From an application monorepo that vendors the package:

```bash
pip install -e packages/chabokan-ctl
```

Windows optional UTF-8 wrapper:

```powershell
.\scripts\chabokan.ps1 --help
```

---

## 2. Project file

Copy [`chabokan.project.example.yaml`](../chabokan.project.example.yaml) to your
**application repo root** as `chabokan.project.yaml`.

Edit at minimum:

| Key | Example | Notes |
|-----|---------|-------|
| `name` / `project_prefix` | `myapp` | Logical project id |
| `services.api.service_name` | `myapp-api` | Chabokan Hub service name |
| `services.api.public_url` | `https://api.example.com` | Used for HTTP probes |
| `services.api.ftp_remote_root` | `app` | FTP upload root for API |
| `services.web.*` | `myapp-web`, `https://www.example.com` | Frontend / nginx |

For every supported stack type (Python, Node, PHP, JVM, Docker, DBs, …) see the full
reference catalog [`chabokan.project.yaml`](../chabokan.project.yaml) in this repo.

`REPO_ROOT` is detected by walking parents for `chabokan.project.yaml` — works from
app roots, monorepo layouts (`packages/`), or this standalone checkout.

---

## 3. Secrets

Create `.env.chabokan` at the same root (gitignored). Start from
[`.env.chabokan.example`](../.env.chabokan.example):

```env
CHABOKAN_API_TOKEN=...
CHABOKAN_API_FTP_HOST=...
CHABOKAN_API_FTP_USER=...
CHABOKAN_API_FTP_PASS=...
CHABOKAN_WEB_FTP_HOST=...
CHABOKAN_WEB_FTP_USER=...
CHABOKAN_WEB_FTP_PASS=...
```

Or point `env_file:` in YAML to another path. **Never commit** tokens or FTP passwords.

Fetch credentials from Hub (redacted by default):

```bash
chabokan credentials fetch myapp-api
chabokan credentials fetch myapp-api --show-secrets   # intentional reveal only
```

---

## 4. Preflight

Validate API token, FTP connectivity, remote logs, and HTTP probes before shipping:

```bash
chabokan preflight all
chabokan preflight api
```

Fix any red rows before `ship`. Use `chabokan menu` for an interactive command catalog.

---

## 5. First ship

### Single service or full stack

```bash
chabokan ship api          # API only
chabokan ship web          # Web only (see split deploy below)
chabokan ship all          # API then web in one batch (with API health gate)
```

Useful flags:

| Flag | Effect |
|------|--------|
| `--preflight` | Run preflight before deploy; abort on failure |
| `--force-restart` | Restart even when FTP content unchanged (Docker rebuild) |
| `--no-health-wait` | Skip post-restart HTTP wait |
| `--health-timeout 600` | Seconds to wait for probes (default 600) |
| `--plain` / `--json` | Machine-friendly output |

---

## 6. Split deploy (API + web)

For production apps with separate API and nginx/Next.js frontends:

1. **Ship API** — `chabokan ship api`
2. **Wait for readiness** — `GET /api/ready` returns HTTP 200 (toolkit waits automatically when `health_wait` is on)
3. **Ship web** — `chabokan ship web`

When running `chabokan ship all`, the pipeline calls `web_ship_blocked_by_api()` in
`ship/pipeline.py`. If the API step failed or `/api/ready` did not pass after restart,
web is **skipped** with reason `api_deploy_failed` or `api_health_not_ready`.

Probe definitions:

| Endpoint | Ship gate? | Purpose |
|----------|------------|---------|
| `/api/ready` | **Yes** (200 only) | DB + startup lock + warmup |
| `/api/health` | No (stealth, ops info) | May return 502/503 while warming |
| `/health` (web) | Web container liveness | nginx local probe |

Full ops guide: [Deploy recovery runbook](ops/deploy-recovery-runbook.md).

---

## 7. Post-deploy smoke

```bash
chabokan doctor api --source both
chabokan doctor web
curl -fsS https://api.example.com/api/ready
```

Replace `api.example.com` with `public_url` from your YAML.

---

## 8. QA before you contribute

```bash
pip install -e ".[dev]"
.\scripts\run-qa.ps1          # Windows — mirrors CI
# or: pytest -q && ruff check src tests && mypy src/chabokan_ctl
```

See [contributing.md](contributing.md) and [CONTRIBUTING.md](../CONTRIBUTING.md).
