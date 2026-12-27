"""Headless menu cards that stay BiDi/box-stable on Windows Terminal / Cursor."""

from __future__ import annotations

import textwrap

from rich.console import Console, Group
from rich.padding import Padding
from rich.rule import Rule
from rich.text import Text

from chabokan_ctl.ui.command_catalog import CommandEntry
from chabokan_ctl.ui.console import get_console
from chabokan_ctl.ui.rtl import anchor_ltr_paragraph
from chabokan_ctl.ui.stylekit import GLYPH_STEP


def _wrap_body(text: str, *, width: int) -> list[str]:
    """Word-wrap at spaces — never mid-word (Rich soft_wrap does)."""
    body = (text or "").strip()
    if not body:
        return [""]
    return textwrap.fill(
        body,
        width=max(24, width),
        break_long_words=False,
        break_on_hyphens=False,
    ).splitlines() or [""]


def _meta_lines(text: str, *, width: int) -> list[Text]:
    return [
        Text(anchor_ltr_paragraph(line), style="meta", overflow="ignore", no_wrap=True)
        for line in _wrap_body(text, width=width)
    ]


def render_menu_card(entry: CommandEntry, *, console: Console | None = None) -> Group:
    """Compact catalog card — no full-width Panel (avoids orphan ``│`` under BiDi)."""
    con = console or get_console()
    # Padding(0, 2) + some chrome → keep wrap inside the visible column.
    width = max(24, min(88, int(con.width) - 6))

    title = Text(overflow="ignore", no_wrap=True)
    title.append(f"{GLYPH_STEP} ", style="glyph.step")
    title.append(anchor_ltr_paragraph(entry.title_en), style="title")

    body_lines: list[Text] = [
        title,
        Text(
            anchor_ltr_paragraph(f"Command: {entry.synopsis}"),
            style="info",
            overflow="ignore",
            no_wrap=True,
        ),
        Text(""),
        Text(anchor_ltr_paragraph("Description:"), style="warn", overflow="ignore", no_wrap=True),
        *_meta_lines(entry.description, width=width),
        Text(""),
        Text(anchor_ltr_paragraph("Suggestion:"), style="warn", overflow="ignore", no_wrap=True),
        *_meta_lines(entry.suggestion, width=width),
        Text(""),
        Text(anchor_ltr_paragraph("Example:"), style="warn", overflow="ignore", no_wrap=True),
        Text(entry.example, style="path", overflow="ignore", no_wrap=True),
    ]
    if entry.keys:
        body_lines.append(Text(""))
        body_lines.extend(_meta_lines(f"Keys: {entry.keys}", width=width))
    if entry.related:
        body_lines.append(Text(""))
        body_lines.extend(_meta_lines("Related: " + ", ".join(entry.related), width=width))

    return Group(
        Rule(anchor_ltr_paragraph(f"{entry.title_en} · {entry.id}"), style="rule.section"),
        Padding(Group(*body_lines), (0, 2)),
        Text(""),
    )
