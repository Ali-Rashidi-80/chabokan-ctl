"""Reusable Rich panels / tables for ship dashboards."""

from __future__ import annotations

from rich.console import Group
from rich.text import Text

from .stylekit import (
    GLYPH_STEP,
    bi,
    make_kv_table,
    make_panel,
    t,
)


def status_panel(title_fa: str, title_en: str, body: str, *, border: str = "cyan") -> object:
    kind = {
        "green": "ok",
        "yellow": "warn",
        "red": "error",
        "magenta": "info",
        "cyan": "info",
    }.get(border, "info")
    return make_panel(body, title_fa=title_fa, title_en=title_en, kind=kind)


def kv_table(title: str, rows: list[tuple[str, str]]) -> object:
    return make_kv_table(title, rows)


def ship_header(service_label: str) -> Group:
    text = Text()
    text.append(f"{GLYPH_STEP} ", style="glyph.step")
    text.append(t(bi("Ship", "Ship")), style="title")
    text.append("  ")
    text.append(t(service_label), style="success")
    return Group(text)
