"""Professional Tkinter result dialog — Persian-safe summary after CLI commands.

Features: copy-all / copy-errors / copy-logs, selectable text, Ctrl+C, toast feedback.
Uses only the stdlib ``tkinter`` stack (no extra deps).
"""

from __future__ import annotations

import logging
import os
import tkinter as tk
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from tkinter import font as tkfont
from tkinter import ttk
from typing import Any

from chabokan_ctl.ui.fonts import pick_mono_font, pick_ui_font

logger = logging.getLogger(__name__)

# Palette — cool slate + teal accent (not purple/cream AI defaults)
_BG = "#0f1419"
_BG_PANEL = "#1a222d"
_BG_CARD = "#232d3b"
_BG_ROW_A = "#1e2836"
_BG_ROW_B = "#243041"
_BORDER = "#334155"
_TEXT = "#e8eef7"
_TEXT_MUTED = "#94a3b8"
_ACCENT = "#14b8a6"
_OK = "#34d399"
_WARN = "#fbbf24"
_ERR = "#f87171"
_INFO = "#38bdf8"
_BTN_GHOST = "#2a3544"


@dataclass
class DialogIssue:
    severity: str  # error | warn | slow | info
    pattern: str
    suggestion: str
    line: str = ""


@dataclass
class DialogSection:
    title: str
    body: str = ""
    issues: list[DialogIssue] = field(default_factory=list)


@dataclass
class DialogResult:
    title: str
    subtitle: str = ""
    status: str = "ok"  # ok | warn | error
    status_label: str = ""
    metrics: list[tuple[str, str]] = field(default_factory=list)
    sections: list[DialogSection] = field(default_factory=list)
    footer: str = ""
    # Full text payloads for clipboard helpers
    raw_log: str = ""
    raw_report: str = ""


def gui_enabled(*, explicit: bool | None = None) -> bool:
    if explicit is not None:
        return explicit
    raw = (os.environ.get("CHABOKAN_GUI") or "auto").strip().lower()
    if raw in {"0", "false", "off", "no"}:
        return False
    if raw in {"1", "true", "on", "yes"}:
        return True
    if os.environ.get("CI") or os.environ.get("CHABOKAN_HEADLESS"):
        return False
    return os.name == "nt"


def _pick_font(root: tk.Tk, size: int, *, bold: bool = False) -> tkfont.Font:
    return pick_ui_font(root, size, bold=bold)


def _status_colors(status: str) -> tuple[str, str]:
    if status == "error":
        return _ERR, "#3f1d1d"
    if status == "warn":
        return _WARN, "#3f3210"
    return _OK, "#12352c"


def build_report_text(result: DialogResult) -> str:
    """Plain-text export of the full dialog (for clipboard / save)."""
    if result.raw_report.strip():
        return result.raw_report.strip() + "\n"
    lines: list[str] = [
        result.title,
        result.subtitle,
        f"status: {result.status_label or result.status}",
        f"generated: {datetime.now().isoformat(timespec='seconds')}",
        "",
    ]
    if result.metrics:
        lines.append("=== metrics ===")
        for label, value in result.metrics:
            lines.append(f"{label}: {value}")
        lines.append("")
    for section in result.sections:
        lines.append(f"=== {section.title} ===")
        if section.body:
            lines.append(section.body.rstrip())
            lines.append("")
        for issue in section.issues:
            lines.append(f"[{issue.severity}] {issue.pattern} | {issue.suggestion}\n  {issue.line}")
        lines.append("")
    if result.raw_log.strip():
        lines.append("=== raw log ===")
        lines.append(result.raw_log.rstrip())
        lines.append("")
    if result.footer:
        lines.append(result.footer)
    return "\n".join(lines).rstrip() + "\n"


def build_errors_text(result: DialogResult) -> str:
    lines: list[str] = [f"{result.title} — errors/warnings", ""]
    for section in result.sections:
        for issue in section.issues:
            if issue.severity not in {"error", "warn", "slow"}:
                continue
            lines.append(
                f"[{issue.severity}] {issue.pattern}\n" f"  {issue.suggestion}\n" f"  {issue.line}"
            )
    if len(lines) == 2:
        lines.append("(no errors/warnings)")
    return "\n".join(lines).rstrip() + "\n"


def build_logs_text(result: DialogResult) -> str:
    if result.raw_log.strip():
        return result.raw_log if result.raw_log.endswith("\n") else result.raw_log + "\n"
    chunks: list[str] = []
    for section in result.sections:
        if section.body.strip():
            chunks.append(f"--- {section.title} ---\n{section.body.rstrip()}\n")
        for issue in section.issues:
            if issue.line.strip():
                chunks.append(issue.line.rstrip())
    return ("\n".join(chunks).rstrip() + "\n") if chunks else "(no log text)\n"


def _clipboard_set(root: tk.Tk, text: str) -> None:
    root.clipboard_clear()
    root.clipboard_append(text)
    root.update_idletasks()


def _make_button(
    parent: tk.Misc,
    *,
    text: str,
    command: Any,
    font: tkfont.Font,
    primary: bool = False,
) -> tk.Button:
    if primary:
        return tk.Button(
            parent,
            text=text,
            font=font,
            fg=_BG,
            bg=_ACCENT,
            activebackground="#0d9488",
            activeforeground=_BG,
            relief="flat",
            padx=14,
            pady=7,
            cursor="hand2",
            command=command,  # type: ignore[arg-type]
        )
    return tk.Button(
        parent,
        text=text,
        font=font,
        fg=_TEXT,
        bg=_BTN_GHOST,
        activebackground="#3b4a5c",
        activeforeground=_TEXT,
        relief="flat",
        padx=12,
        pady=7,
        cursor="hand2",
        command=command,  # type: ignore[arg-type]
    )


def show_result_dialog(result: DialogResult, *, block: bool = True) -> None:
    """Open a responsive result window with clipboard actions."""
    from chabokan_ctl.ui.menu_app import install_result_menubar, show_command_menu

    root = tk.Tk()
    root.title(result.title)
    root.configure(bg=_BG)
    root.minsize(780, 520)

    sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
    w, h = max(780, int(sw * 0.74)), max(520, int(sh * 0.80))
    x, y = (sw - w) // 2, (sh - h) // 2
    root.geometry(f"{w}x{h}+{x}+{y}")

    font_title = _pick_font(root, 18, bold=True)
    font_sub = _pick_font(root, 11)
    font_body = _pick_font(root, 10)
    font_mono = pick_mono_font(root, 9)
    font_badge = _pick_font(root, 10, bold=True)
    font_metric = _pick_font(root, 12, bold=True)
    font_btn = _pick_font(root, 10, bold=True)

    toast_var = tk.StringVar(value="")
    nav_anchors: dict[str, tk.Misc] = {}

    def _toast(msg: str) -> None:
        toast_var.set(msg)
        root.after(2200, lambda: toast_var.set("") if toast_var.get() == msg else None)

    def _copy(text: str, label: str) -> None:
        try:
            _clipboard_set(root, text)
            _toast(f"✓ Copied · {label}")
        except Exception as exc:
            _toast(f"✗ Copy failed: {exc}")

    def copy_all() -> None:
        _copy(build_report_text(result), "full report")

    def copy_errors() -> None:
        _copy(build_errors_text(result), "errors and warnings")

    def copy_logs() -> None:
        _copy(build_logs_text(result), "log text")

    def copy_selection() -> None:
        try:
            widget = root.focus_get()
            if widget is None:
                copy_all()
                return
            if isinstance(widget, tk.Text | tk.Entry):
                try:
                    sel = widget.selection_get()
                except tk.TclError:
                    sel = ""
                if sel:
                    _copy(sel, "selection")
                    return
            copy_all()
        except Exception:
            copy_all()

    # —— Header ——
    header = tk.Frame(root, bg=_BG_PANEL)
    header.pack(fill="x")
    nav_anchors["top"] = header
    tk.Frame(root, bg=_ACCENT, height=3).pack(fill="x")

    head_inner = tk.Frame(header, bg=_BG_PANEL)
    head_inner.pack(fill="x", padx=24, pady=16)

    left = tk.Frame(head_inner, bg=_BG_PANEL)
    left.pack(side="left", fill="both", expand=True)
    tk.Label(
        left,
        text=result.title,
        font=font_title,
        fg=_TEXT,
        bg=_BG_PANEL,
        anchor="e",
        justify="right",
    ).pack(fill="x")
    if result.subtitle:
        tk.Label(
            left,
            text=result.subtitle,
            font=font_sub,
            fg=_TEXT_MUTED,
            bg=_BG_PANEL,
            anchor="e",
            justify="right",
        ).pack(fill="x", pady=(4, 0))

    badge_fg, badge_bg = _status_colors(result.status)
    badge_text = result.status_label or {
        "ok": "OK",
        "warn": "WARN",
        "error": "ERROR",
    }.get(result.status, result.status.upper())
    tk.Label(
        head_inner,
        text=f"  {badge_text}  ",
        font=font_badge,
        fg=badge_fg,
        bg=badge_bg,
        padx=12,
        pady=8,
    ).pack(side="right", padx=(16, 0))

    # —— Action bar (copy tools) ——
    # NOTE: Frame() constructor must NOT get pady=(a,b) tuples — Tcl error
    # "bad screen distance". Use pack(..., padx=/pady=) instead.
    actions = tk.Frame(root, bg=_BG)
    actions.pack(fill="x", padx=20, pady=10)
    btn_row = tk.Frame(actions, bg=_BG)
    btn_row.pack(fill="x")

    _make_button(btn_row, text="📋 Copy all", command=copy_all, font=font_btn, primary=True).pack(
        side="right", padx=4
    )
    _make_button(btn_row, text="⚠ Copy errors", command=copy_errors, font=font_btn).pack(
        side="right", padx=4
    )
    _make_button(btn_row, text="📄 Copy logs", command=copy_logs, font=font_btn).pack(
        side="right", padx=4
    )
    _make_button(btn_row, text="✂ Selection", command=copy_selection, font=font_btn).pack(
        side="right", padx=4
    )

    tk.Label(
        actions,
        textvariable=toast_var,
        font=font_badge,
        fg=_ACCENT,
        bg=_BG,
        anchor="w",
    ).pack(fill="x", pady=8)

    hint = tk.Label(
        actions,
        text="Menu: File/Edit/Navigate/Commands/Help · F1 command menu · Ctrl+C · Ctrl+Shift+C/E/L · Esc",
        font=font_sub,
        fg=_TEXT_MUTED,
        bg=_BG,
        anchor="e",
    )
    hint.pack(fill="x", pady=4)

    nav_bar = tk.Frame(root, bg=_BG)
    nav_bar.pack(fill="x", padx=20, pady=2)
    tk.Label(
        nav_bar,
        text="Quick nav:",
        font=font_sub,
        fg=_TEXT_MUTED,
        bg=_BG,
        anchor="e",
    ).pack(side="right", padx=6)

    # —— Metrics ——
    if result.metrics:
        metrics = tk.Frame(root, bg=_BG)
        metrics.pack(fill="x", padx=20, pady=8)
        for i, (label, value) in enumerate(result.metrics):
            card = tk.Frame(
                metrics,
                bg=_BG_CARD,
                highlightbackground=_BORDER,
                highlightthickness=1,
            )
            card.pack(side="left", fill="both", expand=True, padx=4 if i else 0)
            inner = tk.Frame(card, bg=_BG_CARD)
            inner.pack(fill="both", expand=True, padx=14, pady=10)
            tk.Label(
                inner, text=label, font=font_sub, fg=_TEXT_MUTED, bg=_BG_CARD, anchor="e"
            ).pack(fill="x")
            tk.Label(inner, text=value, font=font_metric, fg=_ACCENT, bg=_BG_CARD, anchor="e").pack(
                fill="x", pady=2
            )

    # —— Scrollable body ——
    body_wrap = tk.Frame(root, bg=_BG)
    body_wrap.pack(fill="both", expand=True, padx=20, pady=8)

    canvas = tk.Canvas(body_wrap, bg=_BG, highlightthickness=0, bd=0)
    scrollbar = ttk.Scrollbar(body_wrap, orient="vertical", command=canvas.yview)
    scroll_inner = tk.Frame(canvas, bg=_BG)
    scroll_inner.bind(
        "<Configure>",
        lambda e: canvas.configure(scrollregion=canvas.bbox("all")),
    )
    canvas_window = canvas.create_window((0, 0), window=scroll_inner, anchor="nw")
    canvas.configure(yscrollcommand=scrollbar.set)

    def _on_canvas_configure(event: tk.Event) -> None:
        canvas.itemconfigure(canvas_window, width=event.width)

    canvas.bind("<Configure>", _on_canvas_configure)
    canvas.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    def _on_mousewheel(event: tk.Event) -> None:
        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

    canvas.bind_all("<MouseWheel>", _on_mousewheel)

    sev_color = {"error": _ERR, "warn": _WARN, "slow": "#c084fc", "info": _INFO}

    def _selectable_text(
        parent: tk.Misc, text: str, *, height: int = 6, mono: bool = False
    ) -> tk.Text:
        box = tk.Text(
            parent,
            height=height,
            wrap="word",
            font=font_mono if mono else font_body,
            fg=_TEXT if not mono else _TEXT_MUTED,
            bg=_BG_CARD,
            insertbackground=_ACCENT,
            selectbackground=_ACCENT,
            selectforeground=_BG,
            relief="flat",
            padx=10,
            pady=8,
            highlightthickness=1,
            highlightbackground=_BORDER,
            highlightcolor=_ACCENT,
        )
        box.insert("1.0", text)
        box.configure(state="normal")  # keep selectable/copyable
        box.bind("<Control-a>", lambda e: (box.tag_add("sel", "1.0", "end"), "break"))
        return box

    for section in result.sections:
        sec_outer = tk.Frame(
            scroll_inner,
            bg=_BG_PANEL,
            highlightbackground=_BORDER,
            highlightthickness=1,
        )
        sec_outer.pack(fill="x", pady=6)
        title_l = section.title.lower()
        if "finding" in title_l:
            nav_anchors["findings"] = sec_outer
        if "tail" in title_l:
            nav_anchors["tail"] = sec_outer
        sec = tk.Frame(sec_outer, bg=_BG_PANEL)
        sec.pack(fill="x", padx=16, pady=14)

        title_row = tk.Frame(sec, bg=_BG_PANEL)
        title_row.pack(fill="x")
        tk.Label(
            title_row,
            text=section.title,
            font=_pick_font(root, 12, bold=True),
            fg=_TEXT,
            bg=_BG_PANEL,
            anchor="e",
        ).pack(side="right", fill="x", expand=True)

        section_payload = section.body
        if section.issues:
            section_payload = (section.body + "\n\n" if section.body else "") + "\n".join(
                f"[{i.severity}] {i.pattern} | {i.suggestion}\n  {i.line}" for i in section.issues
            )

        def _copy_section(payload: str = section_payload, title: str = section.title) -> None:
            _copy(payload, title)

        _make_button(
            title_row,
            text="Copy section",
            command=_copy_section,
            font=font_btn,
        ).pack(side="left")

        if section.body:
            body_box = _selectable_text(
                sec,
                section.body,
                height=min(12, max(3, section.body.count("\n") + 1)),
                mono=True,
            )
            body_box.pack(fill="x", pady=8)

        if section.issues:
            head_row = tk.Frame(sec, bg=_BG_CARD)
            head_row.pack(fill="x", pady=10)
            for col in ("Copy", "Line", "Suggestion", "Pattern", "Kind"):
                tk.Label(
                    head_row,
                    text=col,
                    font=font_badge,
                    fg=_TEXT_MUTED,
                    bg=_BG_CARD,
                    anchor="e",
                    padx=8,
                    pady=6,
                ).pack(side="right", fill="x", expand=(col in {"Line", "Suggestion"}))

            for idx, issue in enumerate(section.issues):
                bg = _BG_ROW_A if idx % 2 == 0 else _BG_ROW_B
                row = tk.Frame(sec, bg=bg)
                row.pack(fill="x")
                color = sev_color.get(issue.severity, _TEXT)

                def _copy_issue(iss: DialogIssue = issue) -> None:
                    _copy(
                        f"[{iss.severity}] {iss.pattern}\n{iss.suggestion}\n{iss.line}\n",
                        "finding",
                    )

                tk.Button(
                    row,
                    text="⧉",
                    font=font_btn,
                    fg=_ACCENT,
                    bg=bg,
                    activebackground=_BTN_GHOST,
                    relief="flat",
                    width=3,
                    cursor="hand2",
                    command=_copy_issue,
                ).pack(side="right", padx=2)

                tk.Label(
                    row,
                    text=issue.severity.upper(),
                    font=font_badge,
                    fg=color,
                    bg=bg,
                    width=8,
                    anchor="center",
                    padx=6,
                    pady=6,
                ).pack(side="right")
                tk.Label(
                    row,
                    text=issue.pattern,
                    font=font_body,
                    fg=_ACCENT,
                    bg=bg,
                    width=14,
                    anchor="e",
                    padx=6,
                ).pack(side="right")
                tk.Label(
                    row,
                    text=issue.suggestion,
                    font=font_body,
                    fg=_TEXT,
                    bg=bg,
                    anchor="e",
                    justify="right",
                    wraplength=220,
                    padx=6,
                ).pack(side="right", fill="x", expand=True)

                line_box = tk.Text(
                    row,
                    height=2,
                    width=36,
                    wrap="word",
                    font=font_mono,
                    fg=_TEXT_MUTED,
                    bg=bg,
                    relief="flat",
                    padx=6,
                    pady=4,
                    highlightthickness=0,
                )
                line_box.insert("1.0", issue.line[:500])
                line_box.pack(side="right", fill="x", expand=True, padx=4, pady=4)

    if result.raw_log.strip():
        log_outer = tk.Frame(
            scroll_inner,
            bg=_BG_PANEL,
            highlightbackground=_BORDER,
            highlightthickness=1,
        )
        log_outer.pack(fill="x", pady=6)
        nav_anchors["raw"] = log_outer
        log_sec = tk.Frame(log_outer, bg=_BG_PANEL)
        log_sec.pack(fill="x", padx=16, pady=14)
        log_title = tk.Frame(log_sec, bg=_BG_PANEL)
        log_title.pack(fill="x")
        tk.Label(
            log_title,
            text="Raw log (selectable / copyable)",
            font=_pick_font(root, 12, bold=True),
            fg=_TEXT,
            bg=_BG_PANEL,
            anchor="e",
        ).pack(side="right", fill="x", expand=True)
        _make_button(
            log_title, text="Copy full log", command=copy_logs, font=font_btn, primary=True
        ).pack(side="left")
        log_box = _selectable_text(
            log_sec,
            result.raw_log[-12000:],
            height=16,
            mono=True,
        )
        log_box.pack(fill="both", expand=True, pady=8)

    # —— Footer ——
    footer = tk.Frame(root, bg=_BG_PANEL)
    footer.pack(fill="x", side="bottom")
    nav_anchors["bottom"] = footer
    tk.Frame(footer, bg=_BORDER, height=1).pack(fill="x")
    foot_inner = tk.Frame(footer, bg=_BG_PANEL)
    foot_inner.pack(fill="x", padx=20, pady=12)
    if result.footer:
        tk.Label(
            foot_inner,
            text=result.footer,
            font=font_sub,
            fg=_TEXT_MUTED,
            bg=_BG_PANEL,
            anchor="e",
            justify="right",
        ).pack(side="left", fill="x", expand=True)

    def _close() -> None:
        try:
            canvas.unbind_all("<MouseWheel>")
        except tk.TclError as exc:
            logger.debug("Failed unbinding MouseWheel: %s", exc)
        root.destroy()

    def _goto(anchor: str) -> None:
        if anchor == "top":
            canvas.yview_moveto(0)
            return
        if anchor == "bottom":
            canvas.yview_moveto(1)
            return
        widget = nav_anchors.get(anchor)
        if widget is None:
            return
        try:
            root.update_idletasks()
            y = float(widget.winfo_y())
            total = float(scroll_inner.winfo_height() or 1)
            canvas.yview_moveto(max(0.0, min(1.0, y / total)))
        except (tk.TclError, ValueError) as exc:
            logger.debug("Anchor scroll navigation failed for '%s': %s", anchor, exc)

    for key, label in (
        ("top", "↑ Top"),
        ("findings", "Findings"),
        ("tail", "Tail"),
        ("raw", "Raw log"),
        ("bottom", "↓ Bottom"),
    ):
        if key not in nav_anchors and key not in {"top", "bottom"}:
            continue
        _make_button(
            nav_bar,
            text=label,
            command=lambda a=key: _goto(a),
            font=font_btn,
        ).pack(side="right", padx=3)

    _make_button(
        nav_bar,
        text="F1 Commands",
        command=lambda: show_command_menu(parent=root, block=False),
        font=font_btn,
        primary=True,
    ).pack(side="left", padx=4)

    _make_button(foot_inner, text="Close", command=_close, font=font_btn, primary=True).pack(
        side="right", padx=8
    )
    _make_button(foot_inner, text="📋 Copy all", command=copy_all, font=font_btn).pack(
        side="right", padx=4
    )
    _make_button(
        foot_inner,
        text="Command menu",
        command=lambda: show_command_menu(parent=root, block=False),
        font=font_btn,
    ).pack(side="right", padx=4)

    install_result_menubar(
        root,
        on_copy_all=copy_all,
        on_copy_errors=copy_errors,
        on_copy_logs=copy_logs,
        on_copy_selection=copy_selection,
        on_goto=_goto,
        on_close=_close,
    )

    root.bind("<Escape>", lambda _e: _close())
    root.bind("<Control-c>", lambda _e: (copy_selection(), "break"))
    root.bind("<Control-C>", lambda _e: (copy_selection(), "break"))
    root.bind("<Control-Shift-C>", lambda _e: (copy_all(), "break"))
    root.bind("<Control-Shift-E>", lambda _e: (copy_errors(), "break"))
    root.bind("<Control-Shift-L>", lambda _e: (copy_logs(), "break"))
    root.bind("<Home>", lambda _e: (_goto("top"), "break"))
    root.bind("<End>", lambda _e: (_goto("bottom"), "break"))
    root.protocol("WM_DELETE_WINDOW", _close)

    root.lift()
    root.attributes("-topmost", True)
    root.after(200, lambda: root.attributes("-topmost", False))
    root.focus_force()

    if block:
        root.mainloop()
    else:
        root.update()


def dialog_from_file_log_result(result: object) -> DialogResult:
    """Build DialogResult from ``FileLogPullResult``."""
    error = getattr(result, "error", None)
    audit = getattr(result, "audit", None)
    label = getattr(result, "label", "Service")
    remote = getattr(result, "remote_dir", "")
    local = getattr(result, "local_dir", "")
    files = getattr(result, "files", []) or []
    raw_log = ""
    if audit is not None:
        raw_log = str(getattr(audit, "raw", "") or "")
        if not raw_log:
            raw_log = str(getattr(audit, "tail_preview", "") or "")

    if error:
        return DialogResult(
            title="File logs",
            subtitle=f"{label} · {remote}",
            status="error",
            status_label="ERROR",
            metrics=[("Service", label), ("Path", remote), ("Status", "Failed")],
            sections=[DialogSection(title="Error message", body=str(error))],
            footer=str(local),
            raw_log=str(error),
        )

    err_n = len(getattr(audit, "errors", []) or [])
    warn_n = len(getattr(audit, "warnings", []) or [])
    slow_n = len(getattr(audit, "slowness", []) or [])
    lines = getattr(audit, "line_count", 0)
    status = "error" if err_n else ("warn" if warn_n or slow_n else "ok")

    issues: list[DialogIssue] = []
    for issue in (getattr(audit, "errors", []) or [])[:40]:
        issues.append(
            DialogIssue(
                severity=issue.severity,
                pattern=issue.pattern,
                suggestion=issue.suggestion,
                line=issue.line,
            )
        )
    for issue in (getattr(audit, "warnings", []) or [])[:40]:
        issues.append(
            DialogIssue(
                severity=issue.severity,
                pattern=issue.pattern,
                suggestion=issue.suggestion,
                line=issue.line,
            )
        )
    for issue in (getattr(audit, "slowness", []) or [])[:20]:
        issues.append(
            DialogIssue(
                severity=issue.severity,
                pattern=issue.pattern,
                suggestion=issue.suggestion,
                line=issue.line,
            )
        )

    return DialogResult(
        title="File logs",
        subtitle=f"{label} · persistent server files",
        status=status,
        metrics=[
            ("Lines", f"{lines:,}"),
            ("Errors", str(err_n)),
            ("Warnings", str(warn_n)),
            ("Slow", str(slow_n)),
            ("Files", str(len(files))),
        ],
        sections=[
            DialogSection(
                title="Findings",
                body=f"remote: {remote}",
                issues=issues,
            ),
            DialogSection(
                title="Tail",
                body=(getattr(audit, "tail_preview", "") or "")[-2000:],
            ),
        ],
        footer=f"Saved locally: {local}",
        raw_log=raw_log,
    )


def dialog_from_doctor(
    *,
    service_label: str,
    hub_ready: bool | None,
    hub_issues: Sequence[object] | None,
    file_result: object | None,
    health_ok: bool,
) -> DialogResult:
    metrics = [
        ("Service", service_label),
        ("Hub ready", "yes" if hub_ready else ("—" if hub_ready is None else "no")),
        ("HTTP", "OK" if health_ok else "FAIL"),
    ]
    sections: list[DialogSection] = []
    status = "ok"
    raw_parts: list[str] = []
    if hub_issues:
        issues = [
            DialogIssue(
                severity=getattr(i, "severity", "info"),
                pattern=getattr(i, "pattern", ""),
                suggestion=getattr(i, "suggestion", ""),
                line=getattr(i, "line", ""),
            )
            for i in hub_issues
        ]
        if any(i.severity == "error" for i in issues):
            status = "error"
        elif issues:
            status = "warn"
        sections.append(DialogSection(title="Hub logs (container)", issues=issues))
        raw_parts.extend(i.line for i in issues if i.line)
    if file_result is not None:
        fr = dialog_from_file_log_result(file_result)
        if fr.status == "error":
            status = "error"
        elif fr.status == "warn" and status == "ok":
            status = "warn"
        sections.extend(fr.sections)
        metrics.extend(fr.metrics[:3])
        if fr.raw_log:
            raw_parts.append(fr.raw_log)
    if not health_ok and status == "ok":
        status = "warn"
    return DialogResult(
        title="Doctor",
        subtitle=service_label,
        status=status,
        metrics=metrics,
        sections=sections or [DialogSection(title="Result", body="Nothing recorded.")],
        footer="Chabokan CTL · summary",
        raw_log="\n".join(raw_parts),
    )
