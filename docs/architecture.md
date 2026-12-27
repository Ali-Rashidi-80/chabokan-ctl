# Architecture

High-level layout of the `chabokan_ctl` Python package (`src/chabokan_ctl/`).

```text
cli/       Typer + rich-click entrypoint, usage-assist
core/      config, credentials, Hub API client, project YAML loader
ftp/       FTP client, orphan purge guards, restart_policy
ship/      pipeline, staging (+ optional upload relay helpers)
logs/      build_state, analysis, display, file-logs pull
ui/        console, theme, stylekit, RTL lab, Tk menu
health/    parallel HTTP probes, wait_for_health
billing/   wallet / cost helpers
platform/  stack profiles, DEFAULT_HEALTH_BY_KEY, ready markers
sim/       test doubles (no network in unit suite)
```

`REPO_ROOT` is resolved by walking parents for `chabokan.project.yaml` (or
`chabokan.project.example.yaml`). Works from application roots, `scripts/`, or
`packages/chabokan-ctl` monorepo layouts.

---

## Data flow (ship)

```mermaid
flowchart TB
  subgraph input [Configuration]
    YAML[chabokan.project.yaml]
    ENV[.env.chabokan]
  end

  subgraph ship [ship/pipeline.py]
    STG[stage_service]
    FTP[FtpSyncClient upload + RETR-MD5 verify]
    RST[restart_policy — content only]
    HUB[ChabokanApiClient restart + logs]
    GATE[web_ship_blocked_by_api]
    HLTH[wait_for_health]
  end

  YAML --> STG
  ENV --> FTP
  STG --> FTP
  FTP --> RST
  RST --> HUB
  HUB --> HLTH
  HLTH --> GATE
```

1. **Stage** — build local tree per service (`ship/staging.py`).
2. **FTP** — classify files, parallel RETR-MD5 verify (manifest is hint, not skip authority).
3. **Restart** — only when **content** paths changed; metadata (`PACKAGE.txt`, deploy manifest) ignored.
4. **Hub** — container restart, tail build/runtime logs.
5. **Health** — stack-aware probes from `platform/platform_profiles.py`.
6. **Web gate** — skip web in same batch when API failed or `/api/ready` not OK.

---

## Ship pipeline (split deploy)

```mermaid
flowchart LR
    subgraph apiShip [API ship]
        A1[FTP api] --> A2[Restart container]
        A2 --> A3["GET /api/ready = 200"]
    end
    subgraph webShip [Web ship]
        W1{API gate OK?}
        W1 -->|yes| W2[FTP web]
        W1 -->|no| W3[Skip web — reason logged]
        W2 --> W4[Restart nginx / static]
    end
    A3 --> W1
```

### `web_ship_blocked_by_api()`

Located in `ship/pipeline.py`. Evaluated before web deploy when both `api` and `web`
are in the same `ship` batch:

| Return value | Condition |
|--------------|-----------|
| `api_deploy_failed` | API step `ok` is false |
| `api_health_not_ready` | API restarted but `health_wait_ok` is false |
| `None` | Web may proceed |

Skipped web steps appear in the deploy recap with the reason — no silent failure.

### Health probes (`platform/platform_profiles.py`)

Default API probes in `DEFAULT_HEALTH_BY_KEY["api"]`:

| Probe | Path | `stealth` | `ok_codes` | Role |
|-------|------|-----------|------------|------|
| API ready | `/api/ready` | false | 200 | **Ship gate** |
| API health info | `/api/health` | true | 200, 502, 503 | Ops / doctor only |

Web uses `/health` (nginx local) — not `/api/health` (proxies API, may 502 during warmup).

Custom probes: add `health_probes:` list under a service in `chabokan.project.yaml`.
See [`chabokan.project.yaml`](../chabokan.project.yaml) catalog for examples.

---

## Observability

| Module | Responsibility |
|--------|----------------|
| `logs/build_state.py` | Detect build-in-progress vs runtime-ready from Hub tail |
| `logs/logs_analysis.py` | Pre-deploy audit, post-deploy issue table |
| `health/health.py` | `check_service_health`, `wait_for_health` |
| `cli/commands.py` | `doctor`, `monitor`, `file-logs`, `preflight` |

Persistent logs: Hub `service logs` is ephemeral; `chabokan file-logs api` pulls FTP `logs/`.

---

## UI layer

| Module | Responsibility |
|--------|----------------|
| `ui/stylekit.py` | Panels, tables, progress, bilingual spacing helpers (`bi`) |
| `ui/console.py` | Rich console, `--plain` / `--json` emit path |
| `ui/rtl.py` | `rtl-probe` judgment matrix (not product UI) |
| `ui/menu_app.py` | Tk command menu + result dialog menubar |

Product copy is **English-only**; see [i18n-persian.md](i18n-persian.md).

---

## Related docs

- [Deploy recovery runbook](ops/deploy-recovery-runbook.md) — ops symptom → action
- [FTP & restart](ftp-and-restart.md) — PACKAGE.txt three-layer defense
- [Stacks](stacks.md) — profile keys and `chabokan stacks --coverage`
- [Commands](commands.md) — CLI reference
