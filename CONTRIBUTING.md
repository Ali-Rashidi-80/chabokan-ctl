<p align="right"><strong>English</strong> · <a href="CONTRIBUTING.fa.md">فارسی</a></p>

# Contributing to chabokan-ctl

Thank you for improving the Chabokan deploy toolkit. This is a **public, MIT-licensed** project intended for any team on [Chabokan PaaS](https://chabokan.net).

## Before you start

1. Read [README.md](README.md) — architecture, false-restart policy, and safety expectations.
2. Follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).
3. **Never commit secrets:** `.env.chabokan`, Hub tokens, FTP passwords, or customer hostnames in examples.

## Local setup

```bash
git clone https://github.com/Ali-Rashidi-80/chabokan-ctl.git
cd chabokan-ctl
python -m venv .venv
source .venv/bin/activate   # Windows: .\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
pytest -q
```

Windows optional wrapper:

```powershell
.\scripts\chabokan.ps1 menu --no-gui
```

## What we expect in a PR

| Expectation | How |
|-------------|-----|
| Focused diff | One concern per PR |
| Tests | Add/update tests for behavior you change |
| Lint | `ruff check src tests` |
| Safety | Do not weaken FTP verify, orphan purge guards, or restart policy |
| Docs | English default; add `.fa.md` sibling for community-facing files when touching README-level content |
| Live tests | Opt-in only — `CHABOKAN_LIVE_TESTS=1` against a **sandbox** project |

## Suggested checks

```bash
pytest -q
ruff check src tests
chabokan --help
python -m build
```

## Documentation

- User docs live under `docs/` and `mkdocs.yml`.
- Update [CHANGELOG.md](CHANGELOG.md) for user-visible changes.
- Keep [ACCEPTANCE.md](ACCEPTANCE.md) criteria in mind for release readiness.

## Using from a monorepo

Some teams vendor this package under `packages/chabokan-ctl`. Optional mirror sync: [docs/dual-repo.md](docs/dual-repo.md).

## Questions

Open a [Discussion](https://github.com/Ali-Rashidi-80/chabokan-ctl/discussions) or issue labeled `question`.
