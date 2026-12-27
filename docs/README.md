# Documentation index

**English** · [README.fa.md](../README.fa.md) (Persian project overview)

| Guide | Description |
|-------|-------------|
| [index.md](index.md) | Documentation home (this site) |
| [getting-started.md](getting-started.md) | Install, YAML, secrets, split deploy |
| [architecture.md](architecture.md) | Module map, health gates, data flow |
| [commands.md](commands.md) | Full command reference |
| [ftp-and-restart.md](ftp-and-restart.md) | PACKAGE.txt, verify, restart policy |
| [gui-and-menu.md](gui-and-menu.md) | Tk menu and result dialogs |
| [i18n-persian.md](i18n-persian.md) | RTL probe and terminal notes |
| [stacks.md](stacks.md) | Platform stack profiles |
| [ops/deploy-recovery-runbook.md](ops/deploy-recovery-runbook.md) | Split API/web ops (EN) |
| [ops/deploy-recovery-runbook.fa.md](ops/deploy-recovery-runbook.fa.md) | راهنمای بازیابی deploy (FA) |
| [migration-v2.md](migration-v2.md) | Legacy scripts → v2 package |
| [dual-repo.md](dual-repo.md) | Optional sync from monorepo checkout |
| [contributing.md](contributing.md) | Dev workflow |

Build the site:

```bash
pip install -e ".[dev]"
mkdocs serve
```

Root policies: [CONTRIBUTING.md](../CONTRIBUTING.md) · [SECURITY.md](../SECURITY.md) · [SUPPORT.md](../SUPPORT.md)
