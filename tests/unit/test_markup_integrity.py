"""Static integrity: panel bodies must not wrap Rich markup with Text(t(...)).

Catches the class of bug that leaked ``[error]…[/error]`` / ``[bold]…[/bold]``
into ship summaries.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

SRC_ROOT = Path(__file__).resolve().parents[2] / "src" / "chabokan_ctl"

# Call sites that historically broke markup by wrapping tagged strings in t()/Text().
# Require a word-boundary so ``print(`` / ``get(`` do not false-positive as ``t(``.
_DANGEROUS = re.compile(
    r"""\bt\(\s*(?:f)?['\"][^'\"]*\[(?:error|warn|build|success|meta|bold)\]""",
    re.MULTILINE,
)


def _py_files() -> list[Path]:
    return sorted(SRC_ROOT.rglob("*.py"))


def test_no_t_wrapping_rich_markup_literals() -> None:
    offenders: list[str] = []
    for path in _py_files():
        text = path.read_text(encoding="utf-8")
        for m in _DANGEROUS.finditer(text):
            line_no = text.count("\n", 0, m.start()) + 1
            offenders.append(f"{path.relative_to(SRC_ROOT)}:{line_no}: {m.group(0)[:80]}")
    assert not offenders, "t() must not wrap Rich markup literals:\n" + "\n".join(offenders)


def test_make_panel_uses_as_renderable() -> None:
    stylekit = (SRC_ROOT / "ui" / "stylekit.py").read_text(encoding="utf-8")
    assert "def as_renderable" in stylekit
    assert "as_renderable(body)" in stylekit
    # Guard against regression to Text(t(body)) for all string bodies.
    tree = ast.parse(stylekit)
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == "make_panel":
            src = ast.get_source_segment(stylekit, node) or ""
            assert "as_renderable" in src
            assert "Text(t(body))" not in src
            break
    else:
        raise AssertionError("make_panel not found")


def test_wallet_and_runway_helpers_exist() -> None:
    billing = (SRC_ROOT / "billing" / "billing.py").read_text(encoding="utf-8")
    assert "def wallet_display_name" in billing
    pipeline = (SRC_ROOT / "ship" / "pipeline.py").read_text(encoding="utf-8")
    assert "wallet_display_name" in pipeline
    assert "count_summary" in pipeline
    assert "predeploy_audit_skipped" in pipeline
