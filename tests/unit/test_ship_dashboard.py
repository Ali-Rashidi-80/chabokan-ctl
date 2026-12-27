from __future__ import annotations

from chabokan_ctl.ship.pipeline import _render_deploy_recap_table, _summarize_predeploy_audits


def test_summarize_predeploy_audits_aggregates() -> None:
    deploys = [
        {
            "label": "API",
            "service": "example-api",
            "predeploy_audit": {"ok": True, "error_count": 0, "warn_count": 2, "slow_count": 1},
        },
        {
            "label": "Web",
            "service": "example-web",
            "predeploy_audit": {"ok": True, "error_count": 1, "warn_count": 0, "slow_count": 0},
        },
    ]
    summary = _summarize_predeploy_audits(deploys)
    assert summary["total_errors"] == 1
    assert summary["total_warnings"] == 2
    assert summary["total_slow"] == 1
    assert summary["fetched"] == 2
    assert summary["skipped"] == 0
    assert len(summary["services"]) == 2


def test_summarize_marks_skipped_audits() -> None:
    summary = _summarize_predeploy_audits(
        [
            {"label": "API", "service": "a", "predeploy_audit_skipped": True},
            {
                "label": "Web",
                "service": "w",
                "predeploy_audit": {"ok": True, "error_count": 0, "warn_count": 0, "slow_count": 0},
            },
        ]
    )
    assert summary["skipped"] == 1
    assert summary["fetched"] == 1


def test_deploy_recap_table_includes_ftp_and_health() -> None:
    deploys = [
        {
            "label": "FastAPI Backend",
            "service": "example-api",
            "ftp": {"files": 2, "skipped": 329},
            "restarted": True,
            "predeploy_audit": {"error_count": 0, "warn_count": 0, "slow_count": 0},
            "logs": {"ready": True},
            "health": [{"name": "API health", "ok": True, "status": 200}],
        }
    ]
    table = _render_deploy_recap_table(deploys)
    assert table.row_count == 1


def test_deploy_recap_shows_skipped_predeploy() -> None:
    from rich.console import Console

    from chabokan_ctl.ui.stylekit import CHABOKAN_THEME

    deploys = [
        {
            "label": "Web",
            "service": "example-web",
            "ftp": {"files": 0, "skipped": 10},
            "restart_skipped": True,
            "skip_reason": "no_ftp_changes",
            "predeploy_audit_skipped": True,
            "logs": {},
            "health": [],
        }
    ]
    table = _render_deploy_recap_table(deploys)
    c = Console(
        theme=CHABOKAN_THEME, force_terminal=True, width=120, record=True, legacy_windows=False
    )
    c.print(table)
    assert "skipped" in c.export_text().lower()
