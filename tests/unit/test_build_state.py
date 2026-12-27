from __future__ import annotations

from chabokan_ctl.logs.build_state import (
    is_build_in_progress,
    is_runtime_ready,
    is_wp_bootstrap_in_progress,
    tail_looks_healthy,
)
from chabokan_ctl.logs.logs_analysis import analyze_logs, analyze_logs_predeploy
from chabokan_ctl.platform.platform_profiles import all_ready_markers


def test_build_in_progress_detects_dockerfile_layers() -> None:
    raw = "\n".join(
        [
            "old log from previous run",
            "some unrelated noise",
            "#28 exporting to image",
            "#28 writing image sha256:abc done",
        ]
    )
    assert is_build_in_progress(raw)
    assert not is_runtime_ready(raw, ready_markers=all_ready_markers())


def test_runtime_ready_requires_tail_marker_not_history() -> None:
    raw = "\n".join(
        [
            "historical Application startup complete",
            "historical Uvicorn running on http://0.0.0.0:8000",
            "#16 [stage-1 10/12] RUN pip install -r requirements.txt",
            "Dockerfile is building please wait",
        ]
    )
    assert is_build_in_progress(raw)
    assert not is_runtime_ready(raw, ready_markers=all_ready_markers())


def test_predeploy_ignores_historical_errors_when_tail_healthy() -> None:
    lines = ["Uvicorn running on http://0.0.0.0:8000"] * 400
    lines.extend(
        [
            "pydantic_core._pydantic_core.ValidationError: 1 validation error for CaseResponse",
            "RuntimeError: unable to perform operation on <TCPTransport closed=True",
            "2026-07-15 08:12:32 - INFO - app.services.backup_service - Backup created:",
            "Application startup complete",
        ]
    )
    audit = analyze_logs_predeploy("\n".join(lines))
    assert audit.ready
    assert not audit.errors


def test_predeploy_skips_dockerfile_bootstrap_slowness() -> None:
    raw = "\n".join(
        [
            "#11 RUN rm -f /etc/apt/sources.list.d/debian.sources",
            "⏳ DEBUG: Waiting for PostgreSQL. Timeout='120s'",
            "Application startup complete",
            "Uvicorn running on http://0.0.0.0:8000",
        ]
    )
    audit = analyze_logs_predeploy(raw)
    assert not any(i.severity == "slow" for i in audit.slowness)


def test_analyze_logs_not_ready_during_build() -> None:
    raw = "Dockerfile is building please wait\nthis may take a few minutes"
    audit = analyze_logs(raw)
    assert not audit.ready


def test_settled_nextjs_not_building_when_docker_lines_are_stale() -> None:
    raw = "\n".join(
        [
            "#28 exporting to image",
            "#28 exporting layers 2.2s done",
            "#28 writing image sha256:abc 0.0s done",
            "#28 naming to docker.io/library/example-nextjs 0.1s done",
            "#28 DONE 2.3s",
            "[2026-07-15 13:43:59]    ▲ Next.js 15.5.18",
            "[2026-07-15 13:43:59]  ✓ Starting...",
            "[2026-07-15 13:43:59]  ✓ Ready in 692ms",
        ]
    )
    assert not is_build_in_progress(raw)
    assert is_runtime_ready(raw, ready_markers=all_ready_markers())


def test_nginx_runtime_not_stuck_on_stale_buildkit_layers() -> None:
    """Chabokan keeps `#19 exporting…` in the buffer after nginx workers start."""
    workers = [f"2026/07/16 11:37:07  1#1: start worker process {n}" for n in range(38, 70)]
    raw = "\n".join(
        [
            "#18 COPY --from=builder /app/dist /usr/share/nginx/html",
            "#18 DONE 3.2s",
            "#19 exporting to image",
            "#19 exporting layers",
            "#19 exporting layers 0.8s done",
            "#19 writing image sha256:e7750e49a85fc179d367f92d43934ae4d7af8cf6fce80bdff052f952f0cba3ba 0.0s done",
            "#19 naming to docker.io/library/example-web 0.0s done",
            "#19 DONE 0.9s",
            "/docker-entrypoint.sh: Configuration complete; ready for start up",
            *workers,
            '203.0.113.10 - - [16/Jul/2026:11:39:54 +0000] "GET / HTTP/1.1" 200 7470 "-" "python-httpx/0.28.1"',
        ]
    )
    assert not is_build_in_progress(raw)
    assert is_runtime_ready(raw, ready_markers=all_ready_markers())
    assert tail_looks_healthy(raw)
    assert analyze_logs(raw).ready


def test_nginx_workers_alone_override_stale_export_layers() -> None:
    """Flood of worker lines can push 'Configuration complete' out of a tiny window."""
    workers = [f"1#1: start worker process {n}" for n in range(1, 35)]
    raw = "\n".join(
        [
            "#19 exporting layers",
            "#19 naming to docker.io/library/example-web 0.0s done",
            *workers,
        ]
    )
    assert not is_build_in_progress(raw)
    assert is_runtime_ready(raw, ready_markers=all_ready_markers())


def test_wp_bootstrap_in_progress_until_graphql_ok() -> None:
    raw = "\n".join(
        [
            "apache2-foreground",
            "Upgrading woocommerce from /tmp/vendor/woocommerce.9.3.3.zip",
            "Activating 'woocommerce'...",
        ]
    )
    assert is_wp_bootstrap_in_progress(raw)
    assert is_build_in_progress(raw)
    assert not is_runtime_ready(raw, ready_markers=all_ready_markers())

    done = raw + "\nGraphQL OK (HTTP 200)\nBootstrap complete."
    assert not is_wp_bootstrap_in_progress(done)
    assert not is_build_in_progress(done)
    assert is_runtime_ready(done, ready_markers=all_ready_markers())
