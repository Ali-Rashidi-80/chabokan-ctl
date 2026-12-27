"""Pull and analyze persistent remote log directories (not Hub container streams)."""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from rich.console import Console, Group
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from ..core.config import REPO_ROOT, ServiceTarget
from ..ftp.ftp_client import FtpSyncClient
from .log_display import sanitize_log_line
from .logs_analysis import PredeployAudit, analyze_logs_predeploy

# Default remote path relative to FTP root.
# On Chabokan API the stage root is /app → durable files are FTP ``logs/``.
DEFAULT_REMOTE_LOG_DIRS: dict[str, str] = {
    "api": "logs",
    "web": "logs",
    "wp": "logs",
}

# Tried in order when --remote-dir is omitted (first with files wins).
REMOTE_LOG_DIR_CANDIDATES: dict[str, tuple[str, ...]] = {
    "api": ("logs", "app/logs"),
    "web": ("logs",),
    "wp": ("logs", "wp-content/uploads"),
}

DEFAULT_LOG_GLOBS: tuple[str, ...] = (
    "server.log",
    "server.log.*",
    "operations.log",
    "operations.log.*",
    "app.log",
    "app.log.*",
    "*.log",
    "*.log.*",
)


@dataclass
class FileLogPullResult:
    service_key: str
    label: str
    remote_dir: str
    local_dir: Path
    files: list[Path] = field(default_factory=list)
    audit: PredeployAudit | None = None
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and self.audit is not None


def default_remote_log_dir(target: ServiceTarget) -> str:
    return DEFAULT_REMOTE_LOG_DIRS.get(target.key, "logs")


def _sort_log_paths(paths: list[Path]) -> list[Path]:
    """Prefer current log then numbered rotations (server.log, server.log.1, …)."""

    def key(p: Path) -> tuple[str, int]:
        name = p.name
        m = re.match(r"^(.*\.log)(?:\.(\d+))?$", name, re.IGNORECASE)
        if not m:
            return (name, 0)
        base, num = m.group(1), m.group(2)
        return (base, int(num) if num else -1)

    return sorted(paths, key=key)


def concat_log_files(
    paths: list[Path],
    *,
    max_total_bytes: int = 12 * 1024 * 1024,
    encoding: str = "utf-8",
) -> str:
    """Concatenate rotated logs (oldest rotation first) capped by size."""
    ordered = _sort_log_paths(list(paths))
    # Rotations: .N are older; current (.log) newest — scan oldest→newest for history.
    # sort key puts .log at -1, then .1, .2… → reverse so .N… then current.
    by_base: dict[str, list[Path]] = {}
    for p in ordered:
        base = re.sub(r"\.\d+$", "", p.name)
        by_base.setdefault(base, []).append(p)
    chunks: list[str] = []
    total = 0
    for base in sorted(by_base):
        group = by_base[base]

        # Highest rotation number first (oldest), then current file last.
        def rot_key(path: Path) -> int:
            m = re.search(r"\.(\d+)$", path.name)
            return int(m.group(1)) if m else -1

        for path in sorted(group, key=rot_key, reverse=True):
            try:
                data = path.read_bytes()
            except OSError:
                continue
            if total >= max_total_bytes:
                break
            if total + len(data) > max_total_bytes:
                data = data[-(max_total_bytes - total) :]
            try:
                text = data.decode(encoding, errors="replace")
            except Exception:
                text = data.decode("latin-1", errors="replace")
            chunks.append(f"\n===== {path.name} =====\n{text}")
            total += len(data)
    return "".join(chunks)


def resolve_remote_log_dirs(target: ServiceTarget, remote_dir: str | None) -> list[str]:
    if remote_dir:
        return [remote_dir.strip().strip("/")]
    return list(REMOTE_LOG_DIR_CANDIDATES.get(target.key, (default_remote_log_dir(target),)))


def pull_remote_log_dir(
    target: ServiceTarget,
    *,
    remote_dir: str | None = None,
    local_dir: Path | None = None,
    name_globs: tuple[str, ...] = DEFAULT_LOG_GLOBS,
    max_file_bytes: int = 32 * 1024 * 1024,
    console: Console | None = None,
) -> FileLogPullResult:
    """FTP-download persistent log directory for a service."""
    out = console or Console()
    candidates = resolve_remote_log_dirs(target, remote_dir)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = local_dir or (REPO_ROOT / ".qa-audit-logs" / f"file-logs-{target.key}-{stamp}")
    result = FileLogPullResult(
        service_key=target.key,
        label=target.label,
        remote_dir=candidates[0],
        local_dir=dest,
    )
    try:
        with FtpSyncClient(target.ftp) as ftp:

            def _on(remote_path: str, local_path: Path, ok: bool) -> None:
                mark = "OK" if ok else "SKIP"
                out.print(f"  [dim]FTP {mark}[/dim] {remote_path} → {local_path.name}")

            saved: list[Path] = []
            chosen = candidates[0]
            for remote in candidates:
                probe = [
                    p
                    for p in ftp.list_remote_files(remote, skip_hard_preserve=False)
                    if any(fnmatch.fnmatch(p.rsplit("/", 1)[-1], g) for g in name_globs)
                ]
                if not probe and remote != candidates[-1]:
                    out.print(f"  [dim]no logs at[/dim] {remote} — trying next…")
                    continue
                chosen = remote
                saved = ftp.download_tree(
                    remote,
                    dest,
                    name_globs=name_globs,
                    max_file_bytes=max_file_bytes,
                    on_file=_on,
                )
                break
        result.remote_dir = chosen
        result.files = saved
        if not saved:
            result.error = f"no log files under FTP candidates {candidates!r}"
            return result
        text = concat_log_files(saved)
        result.audit = analyze_logs_predeploy(
            text,
            max_scan_lines=8000,
            runtime_scan_lines=400,
            max_hits_per_key=8,
            tail_preview_lines=30,
        )
    except Exception as exc:
        result.error = str(exc)
    return result


def render_file_log_audit(result: FileLogPullResult, *, console: Console | None = None) -> None:
    """Rich report for persistent file-log analysis."""
    from ..ui.stylekit import PAD_PANEL, count_summary, make_panel

    out = console or Console()
    if result.error:
        out.print(
            make_panel(
                Text.from_markup(f"[error]{result.error}[/error]\nremote={result.remote_dir}"),
                title_fa=f"File logs · {result.label}",
                title_en=f"File logs · {result.label}",
                kind="error",
                fit=True,
            )
        )
        return
    audit = result.audit
    assert audit is not None
    err_n = len(audit.errors)
    warn_n = len(audit.warnings)
    slow_n = len(audit.slowness)
    files_txt = ", ".join(p.name for p in result.files[:12])
    if len(result.files) > 12:
        files_txt += f" … (+{len(result.files) - 12})"
    head = Text()
    head.append(str(result.label), style="bold")
    head.append(" · persistent server files\n", style="meta")
    head.append("remote: ", style="meta")
    head.append(str(result.remote_dir), style="path")
    head.append(" · local: ", style="meta")
    head.append(str(result.local_dir), style="meta")
    head.append(f"\nFiles: {len(result.files)} ({files_txt})\n", style="meta")
    head.append(f"Lines: {audit.line_count:,} · ", style="meta")
    head.append_text(count_summary(errors=err_n, warnings=warn_n, slow=slow_n))
    kind = "error" if err_n else ("warn" if warn_n or slow_n else "ok")
    out.print(
        make_panel(
            head,
            title_fa="File log audit",
            title_en="File log audit",
            kind=kind,
        )
    )
    blocks: list[Any] = []
    for title, items, style in (
        ("Errors", audit.errors, "error"),
        ("Warnings", audit.warnings, "warn"),
        ("Slow / timeout", audit.slowness, "build"),
    ):
        if not items:
            continue
        table = Table(
            title=title,
            title_style="title",
            border_style=style,
            show_header=True,
            header_style="table.header",
            pad_edge=True,
            padding=(0, 1),
        )
        table.add_column("Pattern", style="cyan", max_width=18)
        table.add_column("Suggestion", max_width=36)
        table.add_column("Line", overflow="fold")
        for issue in items[:20]:
            table.add_row(
                issue.pattern,
                issue.suggestion,
                sanitize_log_line(issue.line, max_len=180),
            )
        blocks.append(table)
    if blocks:
        out.print(Group(*blocks))
    if audit.tail_preview.strip():
        tail = "\n".join(
            sanitize_log_line(line, max_len=200) for line in audit.tail_preview.splitlines()[-16:]
        )
        out.print(
            Panel(
                Text(tail, style="meta"),
                title="Log file tail",
                border_style="meta",
                padding=PAD_PANEL,
            )
        )


def analyze_service_file_logs(
    target: ServiceTarget,
    *,
    remote_dir: str | None = None,
    console: Console | None = None,
    show_gui: bool | None = None,
) -> FileLogPullResult:
    """Pull + analyze + render persistent logs for one service."""
    from ..ui.stylekit import section_rule

    out = console or Console()
    out.print(section_rule(f"File logs · {target.label}", f"File logs · {target.label}"))
    result = pull_remote_log_dir(target, remote_dir=remote_dir, console=out)
    render_file_log_audit(result, console=out)
    try:
        from ..ui.result_dialog import (
            dialog_from_file_log_result,
            gui_enabled,
            show_result_dialog,
        )

        if gui_enabled(explicit=show_gui):
            show_result_dialog(dialog_from_file_log_result(result))
    except Exception as exc:  # pragma: no cover — GUI optional
        out.print(f"  [dim]GUI dialog skipped:[/dim] {exc}")
    return result
