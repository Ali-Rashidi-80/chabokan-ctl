"""Live ship / build wait dashboard helpers."""

from __future__ import annotations

from rich.console import Group
from rich.live import Live
from rich.padding import Padding
from rich.text import Text

from .console import get_console
from .stylekit import (
    GLYPH_BULLET,
    bi,
    make_live,
    make_panel,
    make_wait_spinner,
    meta_bits,
    t,
)


def build_wait_renderable(
    *,
    service_name: str,
    poll: int,
    elapsed: int,
    state: str,
    stable: str,
    http: str,
) -> object:
    hint_line = Text()
    hint_line.append(f"{GLYPH_BULLET} ", style="meta")
    hint_line.append(
        t(bi("Waiting for stable build", "Waiting for stable build")),
        style="hint",
    )
    body = Group(
        Padding(make_wait_spinner(service_name), (0, 1, 0, 1)),
        Padding(
            meta_bits(
                f"poll {poll}",
                f"{elapsed}s",
                f"state={state}",
                f"stable={stable}",
                f"http={http}",
            ),
            (1, 2, 0, 2),
        ),
        Padding(hint_line, (1, 2, 0, 2)),
    )
    return make_panel(
        body,
        title_fa="Build wait",
        title_en="Build wait",
        kind="info",
    )


def live_context(*, plain: bool = False) -> Live:
    console = get_console(plain=plain)
    return make_live(console, transient=True, fps=12)
