from __future__ import annotations

from chabokan_ctl.ftp.restart_policy import content_upload_paths, restart_skip_reason
from chabokan_ctl.ship.pipeline import should_restart_after_ftp


def test_should_restart_when_files_uploaded() -> None:
    assert should_restart_after_ftp(uploaded_files=3) is True
    assert should_restart_after_ftp(uploaded_paths=["src/app.js", "index.html"]) is True


def test_should_not_restart_when_nothing_changed() -> None:
    assert (
        should_restart_after_ftp(
            uploaded_files=0,
            orphans_removed=0,
            cleaned_entries=0,
        )
        is False
    )
    assert should_restart_after_ftp(uploaded_paths=[]) is False


def test_should_restart_when_orphans_removed() -> None:
    assert should_restart_after_ftp(uploaded_files=0, orphans_removed=2) is True


def test_force_restart_overrides_no_changes() -> None:
    assert (
        should_restart_after_ftp(
            uploaded_files=0,
            orphans_removed=0,
            force_restart=True,
        )
        is True
    )


def test_should_restart_when_cleaned_entries() -> None:
    assert should_restart_after_ftp(uploaded_files=0, cleaned_entries=3) is True


def test_metadata_only_upload_does_not_restart() -> None:
    paths = ["PACKAGE.txt", "app/.chabokan-deploy-manifest.json"]
    assert should_restart_after_ftp(uploaded_paths=paths) is False
    assert restart_skip_reason(uploaded_paths=paths) == "metadata_only"
    assert content_upload_paths(paths) == []


def test_mixed_content_and_metadata_restarts() -> None:
    paths = ["PACKAGE.txt", "src/main.tsx"]
    assert should_restart_after_ftp(uploaded_paths=paths) is True
    assert content_upload_paths(paths) == ["src/main.tsx"]


def test_wait_for_build_completes_when_health_confirmed() -> None:
    from unittest.mock import MagicMock, patch

    from chabokan_ctl.core.config import FtpTarget, ServiceTarget
    from chabokan_ctl.ship.pipeline import wait_for_build

    target = ServiceTarget(
        key="api",
        label="FastAPI Backend",
        service_name="test-api",
        public_url="https://api.example.com",
        ftp=FtpTarget(host="ftp.example", user="u", password="p"),
    )
    client = MagicMock()
    # Return a log tail containing ready markers
    client.service_action.return_value = (
        "Application startup complete\nSynthetic monitor completed ok=True"
    )

    with patch(
        "chabokan_ctl.ship.pipeline.wait_for_health", return_value=(True, [])
    ) as mock_health:
        with patch("chabokan_ctl.ship.pipeline.time.sleep"):
            analysis = wait_for_build(
                client,
                "test-api",
                timeout_sec=30,
                poll_sec=1,
                stable_polls=2,
                health_target=target,
            )

    assert analysis.ready is True
    assert mock_health.call_count == 1
    # Verify timeout_sec passed to wait_for_health is bounded (<= 25s), never 180s
    _, kwargs = mock_health.call_args
    assert kwargs["timeout_sec"] <= 25
    assert kwargs["stable_polls"] == 1


def test_wait_for_build_marks_aborted_on_error_distinct_from_timeout() -> None:
    from unittest.mock import MagicMock, patch

    from chabokan_ctl.ship.pipeline import wait_for_build

    client = MagicMock()
    client.service_action.return_value = (
        "ERROR: failed to solve: docker.arvancloud.ir/library/rust:1.88-bookworm"
    )

    with patch("chabokan_ctl.ship.pipeline.time.sleep"):
        analysis = wait_for_build(
            client,
            "test-api",
            timeout_sec=120,
            poll_sec=1,
            stable_polls=2,
        )

    assert analysis.ready is False
    assert analysis.has_errors is True
    assert analysis.aborted_on_error is True
    assert analysis.timed_out is False


def test_analyze_logs_ignores_stale_build_error_before_settled_boot() -> None:
    from chabokan_ctl.logs.logs_analysis import analyze_logs

    raw = "\n".join(
        [
            "#3 ERROR: unexpected status from HEAD request to https://mirror2.chabokan.net/v2/library/node/manifests/20-alpine: 503 Service Unavailable",
            "ERROR: failed to solve: mirror2.chabokan.net/library/node:20-alpine: 503 Service Unavailable",
            "#25 naming to docker.io/library/demo-app done",
            "Dockerfile is building please wait, This may take a few minutes .....",
            "/docker-entrypoint.sh: Configuration complete; ready for start up",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 72",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 73",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 74",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 75",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 76",
        ]
    )
    analysis = analyze_logs(raw)
    assert analysis.ready is True
    assert analysis.has_errors is False
    assert analysis.success is True
    assert analysis.issues == []


def test_analyze_logs_detects_build_failure_followed_by_old_container_rollback() -> None:
    from chabokan_ctl.logs.logs_analysis import analyze_logs

    raw = "\n".join(
        [
            "Dockerfile is building please wait, This may take a few minutes .....",
            "#3 ERROR: unexpected status from HEAD request to https://mirror2.chabokan.net/v2/library/node/manifests/20-alpine: 503 Service Unavailable",
            "ERROR: failed to solve: mirror2.chabokan.net/library/node:20-alpine: 503 Service Unavailable",
            "/docker-entrypoint.sh: Configuration complete; ready for start up",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 72",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 73",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 74",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 75",
            "2026/12/01 20:33:59 [notice] 1#1: start worker process 76",
        ]
    )
    analysis = analyze_logs(raw)
    assert analysis.has_errors is True
    assert analysis.success is False
