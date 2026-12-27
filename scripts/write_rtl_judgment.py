"""Write rtl-judgment-latest.{json,md} from live rtl-probe."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOCS = ROOT / "docs"


def main() -> int:
    proc = subprocess.run(
        [sys.executable, "-m", "chabokan_ctl", "rtl-probe", "--json-out"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=str(ROOT),
        env={**dict(**__import__("os").environ), "PYTHONPATH": str(ROOT / "src"), "CHABOKAN_HEADLESS": "1"},
    )
    if proc.returncode not in (0, 1) or not proc.stdout.strip():
        sys.stderr.write(proc.stderr or "rtl-probe failed\n")
        return 1
    d = json.loads(proc.stdout)
    (DOCS / "rtl-judgment-latest.json").write_text(
        json.dumps(d, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    lines = [
        "# RTL judgment (latest)",
        "",
        f"- ok: **{d['ok']}**",
        f"- in-app strategy: `{d['strategy']}` (bidi_host={d['modern_bidi_host']})",
        f"- RTL Terminal extension: **{d['rtl_terminal_extension']}**",
        f"- scenarios: {d['scenario_pass']} pass / {d['scenario_pass'] + d['scenario_fail']} total",
        "",
        "## Best",
        f"**{d['best']['id']}** score={d['best']['score']} [{d['best']['verdict']}] — {d['best']['why']}",
        "",
        "## Ranked",
        "| Score | Verdict | Approach | Why |",
        "|---:|---|---|---|",
    ]
    for r in d["ranked"]:
        lines.append(f"| {r['score']} | {r['verdict']} | `{r['id']}` | {r['why']} |")
    lines += [
        "",
        "## Verdict",
        "Use **Ctrl+Shift+T** (RTL Terminal) for joined Persian in Cursor.",
        "In-app keep `logical`. Do **not** use `--rtl shaped|visual` on Cursor.",
        "",
    ]
    (DOCS / "rtl-judgment-latest.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"best={d['best']['id']} score={d['best']['score']} ext={d['rtl_terminal_extension']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
