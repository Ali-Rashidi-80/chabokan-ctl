"""Chabokan CTL visual chrome — theme, typography, motion, emit helpers.

Design intent (terminal-safe, teal/slate — not purple):
* Consistent bilingual labels with editorial spacing (· — …)
* Semantic styles via Theme names (not ad-hoc colors)
* One Progress / Live / Panel / Table factory for all surfaces
* Line emitters for ok / warn / error / step / dim with aligned glyphs
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any

from rich import box
from rich.align import Align
from rich.console import Console, Group, RenderableType
from rich.live import Live
from rich.padding import Padding
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)
from rich.rule import Rule
from rich.spinner import Spinner
from rich.table import Table
from rich.text import Text
from rich.theme import Theme
from rich.tree import Tree

from .rtl import anchor_ltr_paragraph, bilingual, prepare_display_text

# ── Palette tokens (truecolor where supported; falls back cleanly) ──────────
_TEAL = "#14b8a6"
_TEAL_DIM = "#0f766e"
_SLATE = "#94a3b8"
_INK = "#e2e8f0"
_OK = "#34d399"
_WARN = "#fbbf24"
_ERR = "#f87171"
_INFO = "#38bdf8"
_BUILD = "#2dd4bf"

CHABOKAN_THEME = Theme(
    {
        # Semantic
        "info": f"{_INFO}",
        "success": f"bold {_OK}",
        "warn": f"bold {_WARN}",
        "error": f"bold {_ERR}",
        "build": f"bold {_BUILD}",
        "http": f"{_INFO}",
        "dimx": "dim",
        "title": f"bold {_INK}",
        "subtitle": f"italic {_SLATE}",
        "label.fa": f"bold {_INK}",
        "label.en": f"dim italic {_SLATE}",
        "glyph.ok": f"bold {_OK}",
        "glyph.warn": f"bold {_WARN}",
        "glyph.err": f"bold {_ERR}",
        "glyph.step": f"{_TEAL}",
        "glyph.info": f"{_INFO}",
        "rule.section": f"bold {_TEAL}",
        "rule.subtle": f"dim {_TEAL_DIM}",
        "panel.border": _TEAL,
        "panel.border.ok": _OK,
        "panel.border.warn": _WARN,
        "panel.border.err": _ERR,
        "table.header": f"bold {_TEAL}",
        "table.key": "cyan",
        "hint": f"dim italic {_SLATE}",
        "path": f"bold {_INFO}",
        "meta": f"dim {_SLATE}",
        # Progress bar theme hooks
        "bar.back": "grey23",
        "bar.complete": _TEAL,
        "bar.finished": _OK,
        "bar.pulse": _TEAL_DIM,
        "progress.description": f"{_INK}",
        "progress.percentage": f"bold {_TEAL}",
        "progress.elapsed": f"dim {_SLATE}",
        "progress.remaining": f"dim {_SLATE}",
    }
)

# Editorial glyphs (stable across CP437-safe fallbacks via Rich unicode)
GLYPH_OK = "✓"
GLYPH_WARN = "⚠"
GLYPH_ERR = "✗"
GLYPH_STEP = "→"
GLYPH_INFO = "•"
GLYPH_WAIT = "…"
GLYPH_BULLET = "·"

BOX_DEFAULT = box.ROUNDED
BOX_SIMPLE = box.SIMPLE_HEAVY
SPINNER_WORK = "dots12"
SPINNER_WAIT = "line"
SPINNER_PULSE = "arc"

PAD_PANEL = (1, 2)  # vertical, horizontal — breathing room inside panels
PAD_INLINE = (0, 2)


def t(text: str) -> str:
    """Prepare UI text for tables/panels (logical + LRM only for box chrome)."""
    prepared = prepare_display_text(text)
    return anchor_ltr_paragraph(prepared)


def bi(fa: str, en: str) -> str:
    """English UI label via bilingual(fa, en) — always returns English."""
    return bilingual(fa.strip(), en.strip())


def as_renderable(body: RenderableType | str) -> RenderableType:
    """Turn a string into a Rich renderable — honor markup, never leak tags."""
    if not isinstance(body, str):
        return body
    # Markup-looking strings must use from_markup (Text() would show raw tags).
    if "[" in body and "]" in body:
        try:
            return Text.from_markup(body)
        except Exception:
            return Text(body)
    return Text(t(body))


def chip(label: str, value: int | str, *, style: str = "meta") -> Text:
    """Compact ``label=value`` chip for summary lines."""
    out = Text()
    out.append(f"{label}=", style="dim")
    out.append(str(value), style=style)
    return out


def count_summary(*, errors: int = 0, warnings: int = 0, slow: int = 0) -> Text:
    """Styled error/warn/slow summary (never raw markup strings)."""
    out = Text()
    out.append(str(errors), style="error" if errors else "success")
    out.append(" errors", style="meta")
    out.append(" · ", style="meta")
    out.append(str(warnings), style="warn" if warnings else "success")
    out.append(" warnings", style="meta")
    out.append(" · ", style="meta")
    out.append(str(slow), style="build" if slow else "success")
    out.append(" slow", style="meta")
    return out


def status_glyph(kind: str) -> tuple[str, str]:
    """Return (glyph, style_name) for a semantic kind."""
    k = (kind or "info").strip().lower()
    if k in {"ok", "success", "pass", "green"}:
        return GLYPH_OK, "glyph.ok"
    if k in {"warn", "warning", "yellow", "slow"}:
        return GLYPH_WARN, "glyph.warn"
    if k in {"error", "err", "fail", "red"}:
        return GLYPH_ERR, "glyph.err"
    if k in {"step", "work", "build"}:
        return GLYPH_STEP, "glyph.step"
    return GLYPH_INFO, "glyph.info"


def line_text(
    message: str,
    *,
    kind: str = "info",
    en: str | None = None,
    indent: int = 0,
) -> Text:
    """Build a single aligned status line with glyph + bilingual body."""
    glyph, style = status_glyph(kind)
    body = bi(message, en) if en else message
    body = t(body)
    pad = " " * max(0, indent)
    text = Text(f"{pad}{glyph} ", style=style)
    text.append(body, style="title" if kind in {"ok", "success"} else None)
    return text


def section_rule(fa: str, en: str | None = None, *, style: str = "rule.section") -> Rule:
    title = t(bi(fa, en) if en else fa)
    return Rule(title, style=style, align="center")


def subtle_rule(title: str = "") -> Rule:
    return Rule(t(title) if title else "", style="rule.subtle", align="center")


def hint(text: str) -> Text:
    return Text(t(text), style="hint")


def meta_bits(*parts: str) -> Text:
    """Compact meta row: a · b · c with dim separators."""
    out = Text()
    for i, part in enumerate(parts):
        if i:
            out.append(f"  {GLYPH_BULLET}  ", style="meta")
        out.append(t(str(part)), style="meta")
    return out


def make_panel(
    body: RenderableType | str,
    *,
    title_fa: str,
    title_en: str = "",
    kind: str = "info",
    fit: bool = False,
    subtitle: str = "",
) -> Panel:
    border = {
        "ok": "panel.border.ok",
        "success": "panel.border.ok",
        "warn": "panel.border.warn",
        "warning": "panel.border.warn",
        "error": "panel.border.err",
        "err": "panel.border.err",
        "fail": "panel.border.err",
    }.get(kind, "panel.border")
    title = t(bi(title_fa, title_en) if title_en else title_fa)
    content: RenderableType = as_renderable(body)
    if subtitle:
        content = Group(content, Padding(hint(subtitle), (1, 0, 0, 0)))
    kwargs: dict[str, Any] = {
        "title": title,
        "border_style": border,
        "box": BOX_DEFAULT,
        "padding": PAD_PANEL,
        "expand": not fit,
    }
    if fit:
        return Panel.fit(content, **{k: v for k, v in kwargs.items() if k != "expand"})
    return Panel(content, **kwargs)


def make_table(
    title_fa: str,
    columns: Sequence[tuple[str, dict[str, Any] | None]],
    *,
    title_en: str = "",
    box_style: box.Box = BOX_DEFAULT,
    show_footer: bool = False,
    expand: bool = False,
    zebra: bool = True,
) -> Table:
    title = t(bi(title_fa, title_en) if title_en else title_fa)
    table = Table(
        title=title,
        title_style="title",
        header_style="table.header",
        box=box_style,
        show_header=True,
        show_footer=show_footer,
        expand=expand,
        pad_edge=True,
        padding=(0, 1),
        collapse_padding=False,
        show_lines=False,
        row_styles=["none", "dim"] if zebra else ["none"],
    )
    for name, opts in columns:
        opts = dict(opts or {})
        table.add_column(t(name), **opts)
    return table


def make_kv_table(title: str, rows: list[tuple[str, str]]) -> Table:
    table = make_table(
        title,
        [
            (bi("Key", "Key"), {"style": "table.key", "no_wrap": True}),
            (bi("Value", "Value"), {"overflow": "fold", "ratio": 2}),
        ],
        box_style=BOX_SIMPLE,
    )
    for k, v in rows:
        table.add_row(t(k), t(v))
    return table


def make_progress(
    console: Console,
    *,
    transient: bool = False,
    show_eta: bool = True,
    spinner: str = SPINNER_WORK,
) -> Progress:
    cols: list[Any] = [
        SpinnerColumn(spinner, style="build", finished_text=f"[success]{GLYPH_OK}[/success]"),
        TextColumn("[progress.description]{task.description}", justify="left"),
        BarColumn(
            bar_width=32,
            style="bar.back",
            complete_style="bar.complete",
            finished_style="bar.finished",
            pulse_style="bar.pulse",
        ),
        TaskProgressColumn(),
        MofNCompleteColumn(),
        TimeElapsedColumn(),
    ]
    if show_eta:
        cols.append(TimeRemainingColumn())
    return Progress(
        *cols,
        console=console,
        expand=True,
        transient=transient,
        refresh_per_second=12,
    )


def make_wait_spinner(text: str, *, spinner: str = SPINNER_WAIT) -> Spinner:
    return Spinner(spinner, text=t(text), style="build")


def make_live(console: Console, *, transient: bool = True, fps: float = 12) -> Live:
    """Live dashboard — 12 fps for smoother spinner/pulse on modern terminals."""
    return Live(
        Group(),
        console=console,
        refresh_per_second=fps,
        transient=transient,
        vertical_overflow="ellipsis",
    )


def banner(fa: str, en: str, *, detail: str = "") -> Group:
    """Top-of-command composition: rule + title + optional meta."""
    parts: list[RenderableType] = [
        section_rule(fa, en),
        Align.center(Text(t(bi(fa, en)), style="title")),
    ]
    if detail:
        parts.append(Align.center(hint(detail)))
    parts.append(Text(""))
    return Group(*parts)


def finish_banner(ok: bool, fa: str, en: str, *, hint_text: str = "") -> Panel:
    kind = "ok" if ok else "error"
    glyph, _ = status_glyph(kind)
    body = Text(f"{glyph} ", style=status_glyph(kind)[1])
    body.append(t(bi(fa, en)))
    return make_panel(
        body, title_fa="Result", title_en="Result", kind=kind, fit=True, subtitle=hint_text
    )


class Emit:
    """Line-oriented emitter bound to a Console (RTL-aware)."""

    def __init__(self, console: Console) -> None:
        self.console = console

    def _print(self, renderable: RenderableType) -> None:
        self.console.print(renderable)

    def blank(self, n: int = 1) -> None:
        for _ in range(max(0, n)):
            self.console.print()

    def rule(self, fa: str, en: str | None = None) -> None:
        self._print(section_rule(fa, en))

    def ok(self, message: str, *, en: str | None = None, indent: int = 0) -> None:
        self._print(line_text(message, kind="ok", en=en, indent=indent))

    def warn(self, message: str, *, en: str | None = None, indent: int = 0) -> None:
        self._print(line_text(message, kind="warn", en=en, indent=indent))

    def error(self, message: str, *, en: str | None = None, indent: int = 0) -> None:
        self._print(line_text(message, kind="error", en=en, indent=indent))

    def info(self, message: str, *, en: str | None = None, indent: int = 0) -> None:
        self._print(line_text(message, kind="info", en=en, indent=indent))

    def step(self, message: str, *, en: str | None = None, indent: int = 2) -> None:
        self._print(line_text(message, kind="step", en=en, indent=indent))

    def dim(self, message: str, *, indent: int = 2) -> None:
        pad = " " * indent
        self.console.print(Text(f"{pad}{GLYPH_BULLET} {t(message)}", style="meta"))

    def path(self, label: str, path: str) -> None:
        text = Text(f"  {GLYPH_STEP} ", style="glyph.step")
        text.append(t(label) + " ", style="meta")
        text.append(t(path), style="path")
        self._print(text)

    def meta(self, *parts: str) -> None:
        self._print(Padding(meta_bits(*parts), (0, 2)))

    def panel(
        self,
        body: RenderableType | str,
        *,
        title_fa: str,
        title_en: str = "",
        kind: str = "info",
        fit: bool = False,
        subtitle: str = "",
    ) -> None:
        self._print(
            make_panel(
                body,
                title_fa=title_fa,
                title_en=title_en,
                kind=kind,
                fit=fit,
                subtitle=subtitle,
            )
        )

    def tree(self, title: str, items: Iterable[str]) -> None:
        tree = Tree(Text(t(title), style="title"))
        for item in items:
            tree.add(Text(t(item), style="meta"))
        self._print(Padding(tree, (0, 1)))


def get_emit(console: Console | None = None) -> Emit:
    if console is None:
        from .console import get_console

        console = get_console()
    return Emit(console)
