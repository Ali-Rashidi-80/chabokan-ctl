"""Tkinter dialog builders + clipboard text helpers (headless)."""

from __future__ import annotations

from chabokan_ctl.ui.result_dialog import (
    DialogIssue,
    DialogResult,
    DialogSection,
    build_errors_text,
    build_logs_text,
    build_report_text,
    dialog_from_file_log_result,
    gui_enabled,
)


def test_gui_disabled_in_ci(monkeypatch) -> None:
    monkeypatch.setenv("CI", "1")
    monkeypatch.delenv("CHABOKAN_GUI", raising=False)
    assert gui_enabled() is False


def test_dialog_from_file_log_error() -> None:
    class R:
        error = "no log files"
        audit = None
        label = "API"
        remote_dir = "logs"
        local_dir = "/tmp/x"
        files = []

    d = dialog_from_file_log_result(R())
    assert d.status == "error"
    assert "no log files" in d.sections[0].body


def test_clipboard_builders_include_issues() -> None:
    d = DialogResult(
        title="t",
        status="error",
        metrics=[("خطوط", "10")],
        sections=[
            DialogSection(
                title="یافته‌ها",
                body="remote: logs",
                issues=[
                    DialogIssue(
                        "error",
                        "generic_error",
                        "ببینید",
                        "ValidationError CaseResponse",
                    )
                ],
            )
        ],
        raw_log="line1\nline2\n",
        footer="path",
    )
    report = build_report_text(d)
    assert "ValidationError" in report
    assert "generic_error" in report
    errors = build_errors_text(d)
    assert "[error]" in errors
    logs = build_logs_text(d)
    assert "line1" in logs
