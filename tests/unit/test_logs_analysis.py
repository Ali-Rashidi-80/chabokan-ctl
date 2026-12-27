from __future__ import annotations

from chabokan_ctl.logs.log_display import sanitize_log_line
from chabokan_ctl.logs.logs_analysis import analyze_logs_predeploy


def test_analyze_logs_predeploy_finds_http_warning() -> None:
    raw = "\n".join(
        [
            "2026-07-15 07:20:08,141 - WARNING - app.core.error_handlers - HTTPException [GET /api/v1/users/]:",
            "Listening at: http://0.0.0.0:8000",
        ]
    )
    audit = analyze_logs_predeploy(raw)
    assert audit.ready
    assert any(i.pattern == "http_exception" for i in audit.warnings)
    assert not audit.errors


def test_analyze_logs_predeploy_finds_slowness() -> None:
    raw = "worker sync took 12.3s to complete\nUvicorn running on http://0.0.0.0:8000"
    audit = analyze_logs_predeploy(raw)
    assert any(i.severity == "slow" for i in audit.issues)


def test_sanitize_log_line_redacts_jwt() -> None:
    token = "eyJhbGciOiJIUzI1NiJ9.abc.def"
    line = f"GET /ws?token={token} HTTP/1.1"
    sanitized = sanitize_log_line(line)
    assert token not in sanitized
    assert "redacted" in sanitized


def test_predeploy_benign_postgres_noise_ignored() -> None:
    raw = 'database "nellie" does not exist\nUvicorn running on http://0.0.0.0:8000'
    audit = analyze_logs_predeploy(raw)
    assert not audit.errors


def test_predeploy_ignores_security_probe_and_stealth_block() -> None:
    raw = "\n".join(
        [
            "2026-01-01 00:00:00,000 - WARNING - app.core.pentest_logging - security_probe type=stealth_block status=502 GET /api/v1/health ip=203.0.113.1 — API stealth gate blocked anonymous request",
            "2026-01-01 00:00:01,000 - WARNING - app.core.pentest_logging - security_probe type=rate_limit status=429 POST /api/v1/auth/login ip=203.0.113.2 — Rate limit exceeded",
            "Uvicorn running on http://0.0.0.0:8000",
        ]
    )
    audit = analyze_logs_predeploy(raw)
    assert not audit.warnings
    assert not audit.has_actionable


def test_predeploy_ignores_login_validation_error() -> None:
    raw = "\n".join(
        [
            "2026-01-01 00:00:00,000 - WARNING - [corr:1] - app.core.error_handlers - ❌ Validation Error [POST /api/v1/auth/login]: [{'loc': ('body', 'username'), 'msg': 'Field required'}] - IP: 127.0.0.1",
            "Uvicorn running on http://0.0.0.0:8000",
        ]
    )
    audit = analyze_logs_predeploy(raw)
    assert not audit.warnings
    assert not audit.has_actionable


def test_predeploy_ignores_granian_client_close_info_lines() -> None:
    raw = "\n".join(
        [
            '[2026-12-04 09:52:09] [INFO] ASGI transport error: "Closed(..)"',
            '[2026-12-02 16:47:31] [INFO] Failed to close websocket with error Io(Os { code: 32, kind: BrokenPipe, message: "Broken pipe" })',
            "Listening at: http://0.0.0.0:80",
        ]
    )
    audit = analyze_logs_predeploy(raw)
    assert audit.ready
    assert not audit.errors
    assert not audit.warnings
