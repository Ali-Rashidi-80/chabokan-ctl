# Optional monorepo mirror

If you vendor a copy of `chabokan-ctl` inside an application monorepo (for example under `packages/chabokan-ctl`), install it in editable mode or copy `src/`, `pyproject.toml`, and `README.md` from a tagged release:

```powershell
pip install -e "D:\path\to\chabokan-ctl"
```

## Direction of truth

| Workflow | Source of truth |
|----------|-----------------|
| Public OSS releases | **This repo** (`Ali-Rashidi-80/chabokan-ctl`) |
| App-specific `chabokan.project.yaml` | Application monorepo root |
| Secrets | `.env.chabokan` (never committed) |

## Reverse sync

To contribute monorepo fixes back to this repo, use normal git / PR workflow.
