"""Smoke-render every major Rich surface — assert no leaked markup tags."""

from __future__ import annotations

import re

from rich.console import Console

from chabokan_ctl.logs.log_display import render_predeploy_audit
from chabokan_ctl.logs.logs_analysis import LogIssue, PredeployAudit
from chabokan_ctl.ship.pipeline import (
    _render_deploy_recap_table,
    _render_layer_status_table,
    _render_postdeploy_issues_table,
    _render_runway_panel,
    _render_wallet_table,
    _summarize_predeploy_audits,
    render_cost_table,
    render_predeploy_ship_summary,
    render_ship_completion_dashboard,
)
from chabokan_ctl.ui.command_catalog import COMMANDS
from chabokan_ctl.ui.live_ship import build_wait_renderable
from chabokan_ctl.ui.menu_cards import render_menu_card
from chabokan_ctl.ui.stylekit import (
    CHABOKAN_THEME,
    banner,
    count_summary,
    finish_banner,
    get_emit,
    line_text,
    make_panel,
    make_progress,
    make_table,
    section_rule,
)

# Tags that must never appear as literal chrome after render.
_LEAK_RE = re.compile(
    r"\[(?:/?error|/?warn|/?build|/?success|/?meta|/?bold|/?dim|/?green|/?red|/?yellow|/?cyan|/?magenta)\]",
    re.IGNORECASE,
)


def _console() -> Console:
    return Console(
        theme=CHABOKAN_THEME,
        force_terminal=True,
        width=100,
        record=True,
        legacy_windows=False,
        color_system=None,
    )


def _assert_clean(console: Console, *, label: str) -> str:
    text = console.export_text()
    leaks = _LEAK_RE.findall(text)
    assert not leaks, f"{label}: leaked markup {leaks!r}\n---\n{text}\n---"
    return text


def test_stylekit_surfaces_no_markup_leak() -> None:
    c = _console()
    c.print(section_rule("Smoke", "Smoke"))
    c.print(banner("عنوان", "Smoke banner", detail="meta line"))
    c.print(line_text("ok line", kind="ok", en="OK line"))
    c.print(line_text("warn line", kind="warn", en="Warn line"))
    c.print(line_text("err line", kind="error", en="Error line"))
    c.print(count_summary(errors=1, warnings=2, slow=3))
    c.print(
        make_panel(
            "Body [error]1[/error] [warn]2[/warn] [build]3[/build] [bold]x[/bold]",
            title_fa="Panel",
            title_en="Panel",
            kind="warn",
            fit=True,
        )
    )
    c.print(finish_banner(True, "تمام", "Done", hint_text="next step"))
    c.print(finish_banner(False, "شکست", "Failed"))
    table = make_table(
        "T",
        [("A", {}), ("B", {"justify": "right"})],
        title_en="Table",
    )
    table.add_row("[success]OK[/success]", "[error]FAIL[/error]")
    c.print(table)
    emit = get_emit(c)
    emit.ok("ok", en="ok")
    emit.warn("warn", en="warn")
    emit.error("err", en="err")
    emit.step("step", en="step")
    emit.dim("dim detail")
    progress = make_progress(c, transient=True, show_eta=False)
    with progress:
        task = progress.add_task("upload", total=10)
        progress.update(task, advance=10)
    _assert_clean(c, label="stylekit")


def test_ship_dashboard_surfaces_no_markup_leak() -> None:
    c = _console()
    deploys = [
        {
            "label": "FastAPI Backend",
            "service": "example-api",
            "ok": True,
            "ftp": {"files": 2, "skipped": 10},
            "restarted": True,
            "predeploy_audit": {
                "ok": True,
                "error_count": 0,
                "warn_count": 5,
                "slow_count": 0,
            },
            "logs": {
                "ready": True,
                "issues": [
                    {
                        "severity": "warn",
                        "pattern": "python_warning",
                        "suggestion": "inspect",
                        "line": "Slow sync…",
                    }
                ],
            },
            "health": [{"name": "API health", "ok": True, "status": 200}],
        },
        {
            "label": "React Frontend",
            "service": "example-web",
            "ok": True,
            "ftp": {"files": 0, "skipped": 100},
            "restart_skipped": True,
            "skip_reason": "no_ftp_changes",
            "predeploy_audit_skipped": True,
            "logs": {},
            "health": [],
        },
    ]
    summary = _summarize_predeploy_audits(deploys)
    assert summary["skipped"] == 1
    assert summary["fetched"] == 1
    assert summary["total_warnings"] == 5

    c.print(_render_deploy_recap_table(deploys))
    c.print(render_predeploy_ship_summary(summary))
    post = _render_postdeploy_issues_table(deploys)
    assert post is not None
    c.print(post)
    billing = {
        "services": [
            {
                "main_name": "example-api",
                "platform": "docker",
                "status": "on",
                "ram": 1.0,
                "cpu": 0.5,
                "disk": 2.0,
                "hourly": 100,
                "daily": 2400,
                "monthly_30": 72000,
                "yearly_365": 876000,
            }
        ],
        "totals": {
            "hourly": 100,
            "daily": 2400,
            "monthly_30": 72000,
            "yearly_365": 876000,
        },
    }
    c.print(render_cost_table(billing))
    wallets = [{"name": "اصلی", "amount": 1_000_000}]
    c.print(_render_wallet_table(wallets))
    runway = _render_runway_panel(wallets, billing)
    assert runway is not None
    c.print(runway)
    c.print(_render_layer_status_table(deploys, billing))
    c.print(finish_banner(True, "Ship complete", "Ship complete", hint_text="Report: x.json"))
    text = _assert_clean(c, label="ship-dashboard")
    assert "Primary" in text
    assert "اصلی" not in text
    assert "skipped" in text.lower() or "5 warnings" in text


def test_predeploy_all_skipped_copy() -> None:
    c = _console()
    summary = _summarize_predeploy_audits(
        [
            {
                "label": "API",
                "service": "a",
                "predeploy_audit_skipped": True,
            },
            {
                "label": "Web",
                "service": "w",
                "predeploy_audit_skipped": True,
            },
        ]
    )
    assert summary["skipped"] == 2
    assert summary["fetched"] == 0
    c.print(render_predeploy_ship_summary(summary))
    text = _assert_clean(c, label="predeploy-skipped")
    assert "skipped" in text.lower()
    assert "clean" not in text.lower()


def test_log_audit_and_wait_surfaces() -> None:
    c = _console()
    audit = PredeployAudit(
        raw="line1\nWARNING slow\n",
        line_count=2,
        ready=True,
        issues=[
            LogIssue("warn", "python_warning", "WARNING slow", "inspect"),
        ],
        tail_preview="tail line",
    )
    render_predeploy_audit(
        audit,
        service_name="example-api",
        label="FastAPI Backend",
        console=c,
    )
    c.print(
        build_wait_renderable(
            service_name="example-api",
            poll=3,
            elapsed=12,
            state="building",
            stable="1/3",
            http="0/3",
        )
    )
    _assert_clean(c, label="logs-wait")


def test_menu_cards_render_catalog() -> None:
    c = _console()
    assert COMMANDS
    for entry in COMMANDS[:8]:
        c.print(render_menu_card(entry, console=c))
    _assert_clean(c, label="menu-cards")


def test_ship_completion_dashboard_prints(monkeypatch) -> None:
    """Full dashboard path — inject record console."""
    from chabokan_ctl.ship import pipeline as pipe

    c = _console()
    monkeypatch.setattr(pipe, "console", c)
    monkeypatch.setattr(pipe, "emit", get_emit(c))
    monkeypatch.setattr(
        pipe,
        "build_service_targets",
        lambda: {
            "api": type(
                "T",
                (),
                {
                    "key": "api",
                    "label": "API",
                    "service_name": "example-api",
                },
            )()
        },
    )
    monkeypatch.setattr(pipe, "check_service_health", lambda _t: [])
    report = {
        "billing": {
            "services": [
                {
                    "main_name": "example-api",
                    "platform": "docker",
                    "status": "on",
                    "ram": 1,
                    "cpu": 1,
                    "disk": 1,
                    "hourly": 10,
                    "daily": 240,
                    "monthly_30": 7200,
                    "yearly_365": 87600,
                }
            ],
            "totals": {
                "hourly": 10,
                "daily": 240,
                "monthly_30": 7200,
                "yearly_365": 87600,
            },
        },
        "wallets": [{"name": "اصلی", "amount": 5000}],
        "deploys": [
            {
                "label": "API",
                "service": "example-api",
                "ok": True,
                "restarted": False,
                "skip_reason": "no_ftp_changes",
                "ftp": {"files": 0, "skipped": 1},
                "predeploy_audit_skipped": True,
                "logs": {},
                "health": [{"name": "API", "ok": True}],
            }
        ],
        "predeploy_summary": _summarize_predeploy_audits(
            [
                {
                    "label": "API",
                    "service": "example-api",
                    "predeploy_audit_skipped": True,
                }
            ]
        ),
    }
    render_ship_completion_dashboard(report)
    text = _assert_clean(c, label="completion-dashboard")
    assert "Primary" in text
    assert "skipped" in text.lower()
