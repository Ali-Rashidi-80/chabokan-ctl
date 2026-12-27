# Contributing (developer docs)

```bash
pip install -e ".[dev]"
./scripts/run-qa.ps1   # Windows — full gate
# or manually:
python -m compileall -q src tests
ruff check src tests
black --check src tests
isort --check-only src tests
mypy src/chabokan_ctl
pytest -q
```

## Repository

This is the **standalone** [chabokan-ctl](https://github.com/Ali-Rashidi-80/chabokan-ctl) repository. Edit here for public releases.

If you also maintain a monorepo copy under `packages/chabokan-ctl`, see [dual-repo.md](dual-repo.md).

## Live tests

Hub/FTP live tests: **sandbox project only**, `CHABOKAN_LIVE_TESTS=1`. Never against production systems or customer tenants.

## MkDocs

When adding pages, update `mkdocs.yml` nav. Keep secrets out of docs — use `.env.chabokan.example`.
Ops runbooks live under `docs/ops/` (EN + FA siblings).

See also [CONTRIBUTING.md](../CONTRIBUTING.md) at repo root.
