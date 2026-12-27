"""Persian-capable UI font selection for Tkinter surfaces."""

from __future__ import annotations

from collections.abc import Iterable
from tkinter import font as tkfont
from typing import Any

# Prefer dedicated Persian/Arabic faces, then solid system fallbacks.
PREFERRED_UI_FONTS: tuple[str, ...] = (
    "Vazirmatn",
    "Vazir",
    "IRANSansX",
    "IRANSans",
    "IranSans",
    "Noto Naskh Arabic",
    "Noto Sans Arabic",
    "Arabic Typesetting",
    "Simplified Arabic",
    "B Nazanin",
    "B Lotus",
    "Tahoma",
    "Segoe UI",
    "Arial",
)

PREFERRED_MONO_FONTS: tuple[str, ...] = (
    "Cascadia Mono",
    "Cascadia Code",
    "JetBrains Mono",
    "Consolas",
    "Courier New",
    "monospace",
)


def _family_map(root: Any) -> dict[str, str]:
    return {f.lower(): f for f in tkfont.families(root)}


def resolve_ui_font_family(root: Any, preferred: Iterable[str] | None = None) -> str:
    """Return the best installed UI font family for Persian glyphs."""
    families = _family_map(root)
    for name in preferred or PREFERRED_UI_FONTS:
        hit = families.get(name.lower())
        if hit:
            return hit
    return "TkDefaultFont"


def resolve_mono_font_family(root: Any, preferred: Iterable[str] | None = None) -> str:
    families = _family_map(root)
    for name in preferred or PREFERRED_MONO_FONTS:
        hit = families.get(name.lower())
        if hit:
            return hit
    return "Courier"


def pick_ui_font(root: Any, size: int, *, bold: bool = False) -> tkfont.Font:
    family = resolve_ui_font_family(root)
    return tkfont.Font(
        root=root,
        family=family,
        size=size,
        weight="bold" if bold else "normal",
    )


def pick_mono_font(root: Any, size: int) -> tkfont.Font:
    family = resolve_mono_font_family(root)
    return tkfont.Font(root=root, family=family, size=size)


def describe_font_choice(root: Any) -> str:
    """Short diagnostic line for rtl-probe / doctor."""
    ui = resolve_ui_font_family(root)
    mono = resolve_mono_font_family(root)
    available = []
    families = _family_map(root)
    for name in PREFERRED_UI_FONTS[:8]:
        if name.lower() in families:
            available.append(name)
    avail = ", ".join(available) if available else "(none of preferred Persian faces)"
    return f"UI={ui}  mono={mono}  preferred_hit={avail}"
