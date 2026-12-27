# English-only CLI UI

Product copy for `chabokan-ctl` is **English-only** and **project-agnostic**.

* Services / prefixes come only from `chabokan.project.yaml`
* `bilingual(fa, en)` always returns `en` for product strings
* Optional `rtl-probe` remains a lab for terminal reshape experiments (`logical` vs `shaped` vs `visual`)

## Why not bilingual CLI?

Mixed FA/EN in Click help columns breaks BiDi box borders on Windows Terminal and Cursor.
The toolkit ships English help, menu cards, and doctor output. Persian project overview
lives in [README.fa.md](../README.fa.md) and [deploy-recovery-runbook.fa.md](ops/deploy-recovery-runbook.fa.md).

## RTL probe

```bash
chabokan rtl-probe
chabokan rtl-probe --json-out
```

Judges built-in FA/EN/mixed scenarios and recommends a display strategy. Set
`CHABOKAN_RTL=logical` (recommended on modern BiDi hosts) or override per session with `--rtl`.

See [getting-started.md](getting-started.md) and the package root example YAML.
