# chabokan-ctl documentation

Production deploy control for [Chabokan](https://chabokan.net) PaaS: FTP sync, Hub API,
Rich terminal UX, optional Tk menu, and stack-aware HTTP health probes.

**Project overview:** [README.md](../README.md) (EN) · [README.fa.md](../README.fa.md) (FA, RTL)

---

## Start here

| Guide | What you learn |
|-------|----------------|
| [Getting started](getting-started.md) | Install, `chabokan.project.yaml`, secrets, first `preflight` / `ship` |
| [Architecture](architecture.md) | Module map, split API/web deploy, health gates |
| [Commands](commands.md) | Full CLI reference, flags, split-deploy order |
| [FTP & restart](ftp-and-restart.md) | PACKAGE.txt defense, verify, content-only restart |
| [Stacks](stacks.md) | 28 platform profiles, `/api/ready` vs `/api/health` |
| [Deploy recovery runbook](ops/deploy-recovery-runbook.md) | Split FE/API ops, symptom → action (EN) |
| [راهنمای بازیابی deploy](ops/deploy-recovery-runbook.fa.md) | همان runbook به فارسی |

---

## Advanced topics

| Guide | What you learn |
|-------|----------------|
| [GUI & menu](gui-and-menu.md) | Tk command browser, result dialogs, F1 help |
| [Persian / RTL](i18n-persian.md) | English-only product UI; `rtl-probe` lab |
| [Migration v2](migration-v2.md) | Legacy 1.6.x scripts → installable package |
| [Dual-repo sync](dual-repo.md) | Optional mirror into an application monorepo |
| [Contributing](contributing.md) | QA gate, live-test policy, MkDocs nav |

---

## Policies & release notes

| Document | Purpose |
|----------|---------|
| [CONTRIBUTING.md](../CONTRIBUTING.md) | Contribution workflow |
| [SECURITY.md](../SECURITY.md) | Vulnerability reporting |
| [CHANGELOG.md](../CHANGELOG.md) | Version history |
| [ACCEPTANCE.md](../ACCEPTANCE.md) | Definition of done |

---

## Build the site locally

```bash
pip install -e ".[dev]"
mkdocs serve
```

Open `http://127.0.0.1:8000` — navigation is defined in [`mkdocs.yml`](../mkdocs.yml).
