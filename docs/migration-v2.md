# Migration to v2

| Before | After |
|---|---|
| `PYTHONPATH=scripts` + `python -m chabokan_ctl` | `packages/chabokan-ctl` + `pip install -e` or updated `chabokan.ps1` |
| argparse CLI | Typer + rich-click (same command names) |
| version 1.6.x | **2.0.1** |
| Full tree under `scripts/chabokan_ctl/` | Thin shim only (+ optional `relay.py`) |

`scripts/chabokan_ctl` is retired: `__main__.py` redirects to the package;
importing the shim raises `ImportError` with install instructions.

See [Dual-repo sync](dual-repo.md).
