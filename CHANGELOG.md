# Changelog

## 2.0.6 — 2026-09-04

### Added
- **Deploy resilience:** API ship gate on `/api/ready` (`ok_codes: [200]`, `stealth: false` on gate probe).
- `web_ship_blocked_by_api()` — skip web ship when API health gate fails in the same batch.
- Unit tests: `tests/unit/test_pipeline_ship_health_gate.py`.

### Docs
- Split deploy order and web skip reasons in `docs/stacks.md`, `docs/commands.md`, `docs/ftp-and-restart.md`.
- Expanded `docs/architecture.md` (mermaid split-deploy flow, `web_ship_blocked_by_api` table).
- Bilingual ops runbooks: `docs/ops/deploy-recovery-runbook.md` + `.fa.md` (generic `api.example.com`, `doctor` smoke commands).
- Enriched getting-started, index, gui-and-menu, and MkDocs nav for runbooks.

## 2.0.5 — 2026-08-06

### Changed
- **Public / generic toolkit:** no hard-coded customer service names
  (customer-specific hardcodes). Services load only from `chabokan.project.yaml`.
- **English-only product UI** (CLI, menu, panels, docs). RTL reshape remains
  optional via `rtl-probe`.
- Credentials CLI redacts secrets by default (`--show-secrets` to reveal).
- README / LICENSE / example YAML rewritten for standalone public use.
- Multi-repo sync guidance updated to require an explicit target root (no machine path default).

### Added
- `chabokan.project.example.yaml` inside the package.
- `tests/unit/test_project_config.py` guards against customer default regressions.

## 2.0.4 — 2026-08-06

### Changed
- **Terminal chrome:** new `ui/stylekit.py` — teal/slate theme, editorial
  bilingual spacing (`·` / `—` / `…`), aligned status glyphs, rounded panels,
  zebra tables, 12 fps progress (Spinner `dots12` + Bar + MofN + ETA), and
  Live wait dashboards. Pipeline / usage-assist / commands share one emit API.

### Fixed
- **Persian on Cursor/WT (critical):** auto strategy for BiDi hosts is now
  ``logical`` (not ``shaped``). Live evidence: Presentation Forms rendered as
  disconnected LTR garbage (`ﺑﺮﺭﺳﯽ…`) while raw logical Unicode displayed
  correctly. ``shaped`` remains a manual override only.
- Missing Typer ``help=`` on most commands (empty rows in ``--help``).
- Headless ``menu`` cards: soft-wrap long Persian lines; use shared panels.

### Added
- `chabokan rtl-probe` (+ `--json-out`) — prints the same automatic judgment
  matrix (FA/EN/mixed/edge cases) that runs silently on first console use.
- Expanded unit/judgment tests in `tests/unit/test_rtl.py`.
- Auto-calibration: `resolve_display_strategy()` judges all built-in scenarios
  once per process and falls back to `logical` if the pipeline is unhealthy.

## 2.0.3 — 2026-07-24

### Fixed
- **Fake FTP skip/verify (critical):** skip no longer trusts
  `.chabokan-deploy-manifest.json` for content equality. That manifest is
  self-authored from *local* fingerprints, so ship could report
  `0 uploaded / N skipped` + `FTP verify OK` while remote bytes (or the
  running Docker image) stayed stale. Skip and verify now require RETR-MD5
  proof (size+mtime only for oversized files). Manifest is a fast-path
  *upload* hint when it disagrees, never a skip authority.
- Deploy-manifest writes only **proven** hashes (uploaded or RETR-verified),
  not the full local stage fingerprint set.
- Verify recovers hash-mismatched files (not only missing ones) via forced
  re-upload before restart is allowed.
- When FTP content is unchanged, ship prints an explicit hint to use
  `--force-restart` so Docker rebuilds from the current FTP tree.

### Performance
- **No double RETR:** verify reuses session-proven paths (instant) instead of
  downloading every file a second time.
- **Warm-ship fast path:** manifest stores remote MDTM; if size+md5+mtime still
  match the live FTP object, skip without RETR (`manifest_mtime`).
- **`manifest_stamp`:** proven md5+size without mtime skips RETR and stamps
  MLSD mtime (avoids re-downloading 1000+ files every cold ship).
- **Parallel RETR** (6 FTP connections) only for files that still need hashing;
  SIZE RTT skipped when MLSD `known_size` is available.
- **Phased upload_tree:** classify → parallel RETR → upload changed only.
- **One MLSD index** per ship for size/mtime; orphan purge reuses the same index
  (no second tree walk).
- **Deduped local MD5:** pipeline passes `local_manifest` into `upload_tree`.
- **Skip predeploy Hub logs + post health wait** when there is no restart /
  no content change (saves ~50s+ on warm ships).
- **Cached `_ensure_remote_dir`** and in-memory prior deploy-manifest merge
  (no second manifest RETR at write time).
- Parallel local MD5 when hashing large stage trees.
## 2.0.2 — 2026-07-19

### Fixed
- FTP orphan purge false mass-delete: remote walk under `/` listed paths as
  `./alembic/...` while the stage manifest used `alembic/...`, so nearly every
  file was deleted then force-recovered (slow no-op ship). `_normalize_remote`
  now collapses `.` / `./` segments; purge also aborts when ≥50% of the staged
  tree would be removed (≥20 candidates) unless intentionally overridden.

## 2.0.1 — 2026-07-16

### Added
- Interactive command menu: `chabokan menu` (GUI + headless catalog).
- Result dialog menubar (File / Edit / Navigate / Commands / Help), F1 help browser, section jump buttons.
- Persistent file-logs FTP pull (`chabokan file-logs`) + doctor `--source files|both`.
- Docs: `docs/gui-and-menu.md`, `docs/dual-repo.md`.
- Optional monorepo sync wrapper keeps thin `scripts/chabokan_ctl` shims aligned.

### Fixed
- Tkinter dialog crash `bad screen distance "0 8"` (Frame tuple padding).
- RTL reshape disabled by default on modern BiDi terminals / wrapper `CHABOKAN_RTL=off`.
- `menu --no-gui` local flag (global flags must precede subcommand).

## 2.0.0 — 2026-07-16

### Added
- Publishable package layout (`packages/chabokan-ctl`, Hatchling, `pip install -e`).
- Typer + rich-click CLI with bilingual help and global `--plain` / `--rtl` / `--json`.
- Rich UI layer (`ui/`): theme, Live helpers, panels, RTL reshape via `arabic-reshaper` + `python-bidi`.
- Content-only restart policy: metadata uploads (`PACKAGE.txt`, deploy manifest) never restart.
- Parallel HTTP health probes; lighter log polling after runtime-via-http.
- MkDocs Material documentation set.
- Optional API FTP relay module (`ship/relay.py`) for environments without direct FTP access.

### Fixed
- False restart loop from unstable `PACKAGE.txt` (timestamp + UTF-8 BOM).
- ASCII `?` destruction of Persian UI text on Windows consoles.

### Changed
- Version bump from 1.6.x toolkit scripts to `chabokan-ctl` 2.0.0.
- Default FTP skip includes `PACKAGE.txt` for all services.
