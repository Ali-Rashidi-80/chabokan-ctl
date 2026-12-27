"""Pretty tracebacks for the CTL CLI."""

from __future__ import annotations

from rich.traceback import install as install_rich_traceback


def install_tracebacks(*, show_locals: bool = False) -> None:
    install_rich_traceback(show_locals=show_locals, width=120, extra_lines=2)
