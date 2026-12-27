from __future__ import annotations

import hashlib
import re

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ..ui.stylekit import PAD_PANEL, count_summary, make_panel
from .build_state import BUILD_PLACEHOLDER_RE
from .logs_analysis import PredeployAudit, tail_lines

JWT_TOKEN_RE = re.compile(r"eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+")
QUERY_SECRET_RE = re.compile(
    r"(token=|password=|secret=|api_key=)([^\s&\"']+)",
    re.IGNORECASE,
)


def is_build_placeholder(text: str) -> bool:
    stripped = text.strip()
    if not stripped:
        return False
    return bool(BUILD_PLACEHOLDER_RE.search(stripped))


def sanitize_log_line(text: str, *, max_len: int = 280) -> str:
    """Redact secrets/tokens and clamp length for safe terminal output."""
    redacted = JWT_TOKEN_RE.sub("eyJ…[redacted]", text)
    redacted = QUERY_SECRET_RE.sub(r"\1[redacted]", redacted)
    if len(redacted) > max_len:
        return redacted[: max_len - 1] + "…"
    return redacted


def collapse_build_placeholders(text: str) -> str:
    """Collapse consecutive identical build-wait placeholder lines in a log block."""
    lines = text.splitlines()
    out: list[str] = []
    last_placeholder: str | None = None
    for line in lines:
        stripped = line.strip()
        if stripped and is_build_placeholder(stripped):
            if stripped == last_placeholder:
                continue
            last_placeholder = stripped
            out.append(line)
            continue
        last_placeholder = None
        out.append(line)
    return "\n".join(out)


def _safe_print(console: Console, renderable) -> None:
    """Print Rich renderables without ASCII-mangling Persian UI text."""
    try:
        console.print(renderable)
    except UnicodeEncodeError:
        # Last resort for broken pipes — keep unicode via backslashreplace, not '?' wipe.
        console.print(str(renderable).encode("utf-8", "backslashreplace").decode("utf-8"))


def _severity_style(severity: str) -> tuple[str, str]:
    styles = {
        "error": ("error", "ERR"),
        "warn": ("warn", "WARN"),
        "slow": ("build", "SLOW"),
        "info": ("info", "INFO"),
    }
    return styles.get(severity, ("meta", severity.upper()))


def _issues_table(title: str, issues: list, border_style: str) -> Table | None:
    if not issues:
        return None
    table = Table(
        title=title,
        title_style="title",
        show_header=True,
        header_style="table.header",
        border_style=border_style,
        expand=True,
        pad_edge=True,
        padding=(0, 1),
    )
    table.add_column("Kind", width=6, no_wrap=True)
    table.add_column("Pattern", width=16, no_wrap=True)
    table.add_column("Suggestion", ratio=2)
    table.add_column("Line", ratio=3, overflow="fold")
    for issue in issues:
        color, badge = _severity_style(issue.severity)
        table.add_row(
            Text(badge, style=color),
            issue.pattern,
            issue.suggestion,
            sanitize_log_line(issue.line, max_len=220),
        )
    return table


def render_predeploy_audit(
    audit: PredeployAudit,
    *,
    service_name: str,
    label: str,
    console: Console | None = None,
) -> None:
    """Rich pre-restart log report — errors, warnings, slowness, tail preview."""
    out = console or Console()
    err_n = len(audit.errors)
    warn_n = len(audit.warnings)
    slow_n = len(audit.slowness)

    head = Text()
    head.append(str(label), style="bold")
    head.append(" · ", style="meta")
    head.append(str(service_name), style="meta")
    head.append("\n")
    head.append(f"Lines: {audit.line_count:,}", style="meta")
    head.append(" · ", style="meta")
    if audit.has_actionable:
        head.append_text(count_summary(errors=err_n, warnings=warn_n, slow=slow_n))
        kind = "error" if audit.errors else "warn"
    else:
        head.append("no errors, warnings, or slowness", style="success")
        kind = "ok"
    head.append(" · ", style="meta")
    head.append("status: ", style="meta")
    head.append("ready" if audit.ready else "not ready", style="success" if audit.ready else "warn")

    _safe_print(
        out,
        make_panel(
            head,
            title_fa="Pre-deploy log audit (before restart)",
            title_en="Pre-deploy log audit (before restart)",
            kind=kind,
        ),
    )

    blocks: list = []
    for section_title, items, style in (
        ("Errors", audit.errors, "error"),
        ("Warnings", audit.warnings, "warn"),
        ("Slow / timeout", audit.slowness, "build"),
    ):
        table = _issues_table(section_title, items, style)
        if table:
            blocks.append(table)

    if blocks:
        _safe_print(out, Group(*blocks))

    if audit.tail_preview.strip():
        tail = "\n".join(
            sanitize_log_line(line, max_len=200) for line in audit.tail_preview.splitlines()[-12:]
        )
        _safe_print(
            out,
            Panel(
                Text(tail, style="meta"),
                title="Container tail (before restart)",
                border_style="meta",
                padding=PAD_PANEL,
            ),
        )


class LogTailTracker:
    """Track remote log tails and only surface changes (avoids duplicate poll spam)."""

    def __init__(self) -> None:
        self._last_tail_hash: str | None = None
        self._last_placeholder: str | None = None
        self._stable_placeholder_polls = 0

    def reset(self) -> None:
        self._last_tail_hash = None
        self._last_placeholder = None
        self._stable_placeholder_polls = 0

    def tail_changed(self, raw: str, *, n: int = 5) -> tuple[bool, str]:
        tail = tail_lines(raw, n).strip()
        if not tail:
            return False, ""

        if is_build_placeholder(tail):
            if tail == self._last_placeholder:
                self._stable_placeholder_polls += 1
                return False, tail
            self._last_placeholder = tail
            self._stable_placeholder_polls = 0
            self._last_tail_hash = None
            return True, tail

        digest = hashlib.sha256(tail.encode("utf-8", errors="replace")).hexdigest()
        if digest == self._last_tail_hash:
            return False, tail
        self._last_tail_hash = digest
        self._last_placeholder = None
        self._stable_placeholder_polls = 0
        return True, tail

    def heartbeat_due(self, poll: int, *, every: int = 6) -> bool:
        """Emit a heartbeat when the tail is unchanged for several polls."""
        return poll > 1 and poll % every == 0
