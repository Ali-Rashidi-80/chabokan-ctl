"""Unit tests for Rust/Granian log markers, SFTP guard, ftp_tls=off, and global repo root detection."""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import patch

import pytest

from chabokan_ctl.core.config import FtpTarget
from chabokan_ctl.core.paths import detect_repo_root
from chabokan_ctl.core.project_config import load_project_config
from chabokan_ctl.ftp.ftp_client import FtpSyncClient, path_is_hard_preserved
from chabokan_ctl.logs.build_state import is_build_in_progress, is_runtime_ready
from chabokan_ctl.logs.logs_analysis import analyze_logs
from chabokan_ctl.platform.platform_profiles import all_ready_markers, ready_markers_for_stack
from chabokan_ctl.ship.pipeline import wait_for_build


def test_sftp_rejected_in_project_config_and_ftp_client(tmp_path: Path) -> None:
    (tmp_path / "chabokan.project.yaml").write_text(
        """
name: demo
project_prefix: demo
services:
  api:
    label: API
    service_name: demo-api
    ftp_protocol: sftp
""",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="SFTP is not supported"):
        load_project_config(repo_root=tmp_path)

    client = FtpSyncClient(
        FtpTarget(host="ftp.example", user="u", password="p", protocol="sftp"),
        retries=1,
    )
    with pytest.raises(ValueError, match="SFTP is not supported"):
        client.connect()


def test_ftp_tls_off_skips_auth_tls_and_warns_nothing(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    events: list[str] = []

    class _UnexpectedTls:
        def __init__(self, *args: object, **kwargs: object) -> None:
            events.append("tls_init")

    class _PlainFtp:
        def connect(self, *args: object, **kwargs: object) -> str:
            events.append("plain_connect")
            return "220 ok"

        def login(self, *args: object, **kwargs: object) -> str:
            events.append("plain_login")
            return "230 ok"

        def set_pasv(self, *args: object, **kwargs: object) -> None:
            events.append("plain_pasv")

    monkeypatch.delenv("CHABOKAN_FTP_TLS", raising=False)
    target = FtpTarget(host="ftp.example", user="u", password="p", protocol="ftp", tls_mode="off")
    client = FtpSyncClient(target, retries=1)

    with caplog.at_level(logging.WARNING, logger="chabokan_ctl.ftp.ftp_client"):
        with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP_TLS", _UnexpectedTls):
            with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP", _PlainFtp):
                client.connect()

    assert events == ["plain_connect", "plain_login", "plain_pasv"]
    assert "falling back" not in caplog.text


def test_ftps_protocol_enforces_tls(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("CHABOKAN_FTP_TLS", raising=False)
    monkeypatch.delenv("CHABOKAN_FTP_TLS_INSECURE", raising=False)

    class _FailingTls:
        def __init__(self, *args: object, **kwargs: object) -> None:
            pass

        def connect(self, *args: object, **kwargs: object) -> str:
            raise OSError("tls refused")

    client = FtpSyncClient(
        FtpTarget(host="ftp.example", user="u", password="p", protocol="ftps"),
        retries=1,
    )
    with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP_TLS", _FailingTls):
        with pytest.raises(RuntimeError, match="FTP connect failed"):
            client.connect()


def test_rust_build_lines_not_false_positive_and_granian_ready() -> None:
    in_progress = "\n".join(
        [
            "#12 [rustbuilder 5/8] RUN cargo test --release && cargo build --release",
            "Updating crates.io index",
            "   Compiling demo-edge-rs v0.1.0 (/src/demo_edge_rs)",
        ]
    )
    assert is_build_in_progress(in_progress)
    assert not is_runtime_ready(in_progress, ready_markers=all_ready_markers())

    pgb_only = "\n".join(
        [
            "Embedded PgBouncer (PgBouncer 1.24.1) listening on 127.0.0.1:6432",
            "Running Database Migrations (Alembic)...",
        ]
    )
    assert not is_runtime_ready(pgb_only, ready_markers=ready_markers_for_stack("python-fastapi"))
    assert not is_runtime_ready(
        "Embedded PgBouncer (PgBouncer 1.24.1) listening on 127.0.0.1:6432",
        ready_markers=ready_markers_for_stack("python-fastapi"),
    )

    settled = "\n".join(
        [
            "#12 [rustbuilder 5/8] RUN cargo test --release && cargo build --release",
            "Embedded PgBouncer (PgBouncer 1.24.1) listening on 127.0.0.1:6432",
            "Launching Granian ASGI server (2 workers, loop=uvloop, port=80)...",
            "[INFO] Starting granian (main PID: 42)",
            "[INFO] Listening at: http://0.0.0.0:80",
        ]
    )
    analysis = analyze_logs(settled)
    assert analysis.ready is True
    assert not analysis.has_errors

    failed_buildkit_cargo = "\n".join(
        [
            "#12 42.1 error[E0425]: cannot find value `foo` in this scope",
            '#12 ERROR: process "/bin/sh -c cargo build --release" did not complete successfully: exit code: 101',
        ]
    )
    failed_analysis = analyze_logs(failed_buildkit_cargo)
    assert failed_analysis.has_errors
    assert any(i.key == "cargo" for i in failed_analysis.issues)

    class _FakeClient:
        def service_action(self, _name: str, _action: str) -> str:
            return failed_buildkit_cargo

    with patch("chabokan_ctl.ship.pipeline.time.sleep"):
        res = wait_for_build(_FakeClient(), "demo-api", timeout_sec=60, poll_sec=1)  # type: ignore[arg-type]
    assert res.has_errors and not res.ready


def test_ftp_tls_typo_rejected_and_ftps_cannot_downgrade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHABOKAN_FTP_TLS", "requried")
    client = FtpSyncClient(
        FtpTarget(host="ftp.example", user="u", password="p", protocol="ftp"),
        retries=1,
    )
    with pytest.raises(ValueError, match="invalid ftp_tls"):
        client.connect()

    monkeypatch.setenv("CHABOKAN_FTP_TLS", "off")
    ftps_client = FtpSyncClient(
        FtpTarget(host="ftp.example", user="u", password="p", protocol="ftps"),
        retries=1,
    )
    with pytest.raises(ValueError, match="requires TLS"):
        ftps_client.connect()


def test_app_data_source_not_hard_preserved() -> None:
    assert not path_is_hard_preserved("app/data/iran_locations.py")
    assert path_is_hard_preserved("app/static/uploads/a.png")


def test_detect_repo_root_honors_env_and_cwd(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    empty_dir = tmp_path / "brand-new-empty-dir"
    empty_dir.mkdir()
    monkeypatch.delenv("CHABOKAN_REPO_ROOT", raising=False)
    monkeypatch.chdir(empty_dir)
    assert detect_repo_root() == empty_dir.resolve()

    proj_dir = tmp_path / "worldwide-proj"
    proj_dir.mkdir()
    (proj_dir / "chabokan.project.yaml").write_text("name: worldwide\n", encoding="utf-8")

    monkeypatch.setenv("CHABOKAN_REPO_ROOT", str(proj_dir))
    assert detect_repo_root() == proj_dir.resolve()

    monkeypatch.delenv("CHABOKAN_REPO_ROOT", raising=False)
    monkeypatch.chdir(proj_dir)
    assert detect_repo_root() == proj_dir.resolve()


def test_generic_benign_log_patterns_and_pgbouncer_boot_abort(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import chabokan_ctl.core.config as cfg_mod

    (tmp_path / "chabokan.project.yaml").write_text(
        """
name: worldwide
project_prefix: worldwide
benign_log_patterns:
  - "Slow request GET /api/v1/custom-heavy/"
services:
  app:
    label: App
    service_name: worldwide-app
    stack: rust
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("CHABOKAN_REPO_ROOT", str(tmp_path))
    cfg_mod.REPO_ROOT = tmp_path
    cfg_mod._project = load_project_config(repo_root=tmp_path)
    try:
        from chabokan_ctl.logs.logs_analysis import analyze_logs_predeploy

        audit = analyze_logs_predeploy(
            "\n".join(
                [
                    'FATAL:  database "any_customer_db" does not exist',
                    "Slow request GET /api/v1/custom-heavy/ took 2.1s",
                    "Server running on http://0.0.0.0:8088",
                ]
            )
        )
        assert not audit.errors
        assert not audit.slowness
    finally:
        cfg_mod._project = None

    boot_fail = analyze_logs("❌ Embedded PgBouncer exited unexpectedly.")
    assert any(i.key == "pgbouncer_boot" for i in boot_fail.issues)

    guard_fail = analyze_logs("❌ Refusing production PostgreSQL host '127.0.0.1'.")
    assert any(i.key == "prod_guard_boot" for i in guard_fail.issues)
    assert build_parser_has_cli_flags()


def build_parser_has_cli_flags() -> bool:
    from chabokan_ctl.cli.commands import build_parser

    parser = build_parser()
    parsed = parser.parse_args(["ship", "api", "--relay-api", "--preflight"])
    return bool(parsed.relay_api and parsed.preflight)


def test_rust_api_stack_and_managed_ftpless_service_skip(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from types import SimpleNamespace

    from chabokan_ctl.cli import commands as cli_cmds
    from chabokan_ctl.core import config as cfg_mod
    from chabokan_ctl.platform.platform_profiles import issue_rules_for_stacks, resolve_stack

    assert resolve_stack("rust_api", None) == "rust"
    assert any(r[2] == "rust_panic" for r in issue_rules_for_stacks(("rust",)))
    assert any("Server listening" in m for m in ready_markers_for_stack("rust"))

    (tmp_path / "chabokan.project.yaml").write_text(
        """
name: demo
project_prefix: demo
services:
  minio:
    label: Managed MinIO
    service_name: demo-minio
    stack: minio-s3
    public_url: https://minio.example.invalid
    health:
      - name: MinIO live
        path: /minio/health/live
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("CHABOKAN_REPO_ROOT", str(tmp_path))
    cfg_mod.REPO_ROOT = tmp_path
    cfg_mod._project = load_project_config(repo_root=tmp_path)
    try:
        targets = cfg_mod.build_service_targets({"CHABOKAN_MINIO_URL": "https://minio.example.invalid"})
        assert "minio" in targets
        assert targets["minio"].ftp.host == ""
        with patch.object(cli_cmds, "build_service_targets", return_value=targets):
            assert cli_cmds.cmd_ftp_test(SimpleNamespace(service="minio")) == 0
            assert cli_cmds.cmd_ftp_sync(SimpleNamespace(service="minio", dry_run=True, clean=False)) == 0
        from chabokan_ctl.ship import pipeline as pipe_mod

        class _FakeClient:
            def account_info(self) -> dict:
                return {"ok": True}

            def service_action(self, svc: str, action: str) -> str:
                return "MinIO Object Storage Server"

        with (
            patch.object(pipe_mod, "build_service_targets", return_value=targets),
            patch.object(pipe_mod, "ChabokanApiClient", return_value=_FakeClient()),
            patch.object(pipe_mod, "check_service_health", return_value=[SimpleNamespace(name="MinIO live", ok=True, status=200, note="")]),
        ):
            pref = pipe_mod.run_preflight(["minio"])
            assert pref["all_ok"] is True
            dep = pipe_mod.deploy_one(targets["minio"], _FakeClient())
            assert dep["ok"] is True
            assert dep["skip_reason"] == "managed_no_ftp"
    finally:
        cfg_mod._project = None
