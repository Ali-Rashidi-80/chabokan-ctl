"""Shared Console factory — UTF-8 safe, Persian-aware, auto-calibrated."""

from __future__ import annotations

import logging
import os
import sys
from functools import lru_cache
from typing import Any

from rich.console import Console
from rich.text import Text

from .rtl import contains_arabic_script, prepare_display_text, resolve_display_strategy
from .theme import CHABOKAN_THEME

logger = logging.getLogger(__name__)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError) as exc:
            logger.debug("Failed to reconfigure stdio stream encoding: %s", exc)


def _prepare_rich_object(obj: Any) -> Any:
    """Apply terminal RTL strategy to plain strings / Text, leave widgets intact."""
    if isinstance(obj, str):
        return prepare_display_text(obj) if contains_arabic_script(obj) else obj
    if isinstance(obj, Text):
        plain = obj.plain
        if contains_arabic_script(plain):
            prepared = prepare_display_text(plain)
            if prepared != plain:
                styled = Text(prepared)
                if obj.spans:
                    style = obj.spans[0].style
                    if style and all(s.style == style for s in obj.spans):
                        return Text(prepared, style=style)
                return styled
        return obj
    return obj


class PersianConsole(Console):
    """Rich Console that auto-prepares Arabic/Persian for the active strategy."""

    def print(self, *objects: Any, **kwargs: Any) -> None:  # type: ignore[override]
        prepared = tuple(_prepare_rich_object(o) for o in objects)
        super().print(*prepared, **kwargs)


@lru_cache(maxsize=4)
def get_console(*, plain: bool | None = None) -> Console:
    _configure_stdio()
    # One-shot: judge FA/EN/mixed/edge scenarios and cache strategy.
    resolve_display_strategy()
    if plain is None:
        plain = (os.environ.get("CHABOKAN_PLAIN") or "").strip() in {"1", "true", "yes"}
    return PersianConsole(
        theme=CHABOKAN_THEME,
        soft_wrap=True,
        emoji=not plain,
        highlight=not plain,
        force_terminal=None if not plain else False,
    )


def print_ui(message: str, *, style: str | None = None, plain: bool | None = None) -> None:
    """Print UI text with RTL strategy — never ASCII-mangles Persian."""
    console = get_console(plain=plain)
    console.print(prepare_display_text(message), style=style)
