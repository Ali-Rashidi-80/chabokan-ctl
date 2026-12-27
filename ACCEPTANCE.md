# Chabokan CTL — Acceptance (2.0.6)

Date: 2026-09-04

## Definition of Done

| Criterion | Status | Evidence |
|---|---|---|
| Generic config (no customer hardcodes in defaults) | **PASS** | `test_project_config.py`; empty YAML → empty services |
| English-only product UI | **PASS** | catalog / bi() / help / menu |
| Secrets not printed by default | **PASS** | `credentials fetch` + `redact_secret` |
| False restart defense | **PASS** | contract + unit FTP/restart tests |
| API `/api/ready` ship gate | **PASS** | `test_pipeline_ship_health_gate.py` (5 scenarios) |
| Web skip when API gate fails | **PASS** | `web_ship_blocked_by_api()` + pipeline integration |
| `pip install -e` + `chabokan --help` | **PASS** | entry point `chabokan` |
| Unit suite green | **PASS** | `pytest -q` — 287 passed, 2 skipped |
| Docs without secrets | **PASS** | README, runbooks, getting-started — generic `api.example.com` |

## Commands smoke

```text
chabokan --help
chabokan menu --no-gui
chabokan rtl-probe --json-out
```

## Note

Live Hub/FTP checks are **opt-in** (`CHABOKAN_LIVE_TESTS=1`) and project-specific.
