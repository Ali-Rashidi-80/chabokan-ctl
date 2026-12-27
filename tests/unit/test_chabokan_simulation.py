"""Deep simulation tests — sample container logs per Chabokan stack."""

from __future__ import annotations

import pytest

from chabokan_ctl.logs_analysis import analyze_logs, analyze_logs_predeploy
from chabokan_ctl.platform_profiles import (
    CHABOKAN_OFFICIAL_SERVICES,
    STACK_READY_MARKERS,
    coverage_matrix,
    profile_catalog,
    ready_markers_for_stack,
    resolve_stack,
)

# Realistic log tails per Chabokan service type
SAMPLE_LOGS: dict[str, str] = {
    "python-fastapi": "Uvicorn running on http://0.0.0.0:8000\nApplication startup complete",
    "python-django": "Django version 4.2\nStarting development server at http://0.0.0.0:8000/",
    "python-flask": "Serving Flask app 'app'\nRunning on http://127.0.0.1:5000",
    "python-streamlit": "You can now view your Streamlit app in your browser.\nNetwork URL: http://0.0.0.0:8501",
    "node-next": "▲ Next.js 14.2.0\nReady in 2.1s\nstarted server on 0.0.0.0:3000",
    "node-react": "vite v5.0.0\nCompiled successfully",
    "node-express": "Express server listening on port 3000",
    "node-nuxt": "Nuxt CLI\nListening on http://0.0.0.0:3000",
    "node-nest": "NestFactory\nNest application successfully started\nMapped {/api, GET} route",
    "flutter-web": "flutter build web\nBuilt build/web\nServing web at http://0.0.0.0:8080",
    "php-wordpress": "apache2-foreground\nWordPress ready",
    "php-laravel": "Laravel development server started: http://0.0.0.0:8000",
    "php-generic": "apache2-foreground\nphp-fpm: ready to handle connections",
    "java-spring": "Started Application in 3.5 seconds\nTomcat started on port 8080",
    "go": "Listening and serving HTTP on :8080",
    "ruby-rails": "Puma starting in cluster mode...\nListening on tcp://0.0.0.0:3000",
    "dotnet": "Now listening on: http://0.0.0.0:5000\nApplication started.",
    "rust": "Rocket has launched from http://0.0.0.0:8000",
    "nginx-static": (
        "/docker-entrypoint.sh: Configuration complete; ready for start up\n"
        "1#1: start worker process 38\n"
        '203.0.113.10 - - [16/Jul/2026:11:39:54 +0000] "GET / HTTP/1.1" 200 7470'
    ),
    "docker-custom": "Successfully built abc123\nContainer started",
    "database-postgres": "database system is ready to accept connections",
    "database-mysql": "mysqld: ready for connections",
    "database-redis": "Ready to accept connections",
    "database-mongodb": "Waiting for connections",
    "database-mssql": "SQL Server is now ready for client connections",
    "minio-s3": "MinIO Object Storage Server\nAPI: http://0.0.0.0:9000",
    "odoo": "HTTP service (werkzeug) running on 0.0.0.0:8069",
    "generic": "Bootstrap complete\nServer initialized for e2e",
}

ERROR_LOGS: dict[str, str] = {
    "flutter-web": "Error: Compilation failed.\nMissingPluginException(No implementation found for method)",
    "node-nest": "Nest can't resolve dependencies of the AppService",
    "java-spring": "APPLICATION FAILED TO START\nBeanCreationException",
    "database-postgres": "FATAL: password authentication failed for user postgres",
}


@pytest.mark.parametrize("stack_id", sorted(SAMPLE_LOGS.keys()))
def test_analyze_logs_ready_for_each_stack(stack_id: str) -> None:
    audit = analyze_logs(SAMPLE_LOGS[stack_id])
    assert audit.ready, f"expected ready for stack {stack_id}"


@pytest.mark.parametrize("stack_id", sorted(ERROR_LOGS.keys()))
def test_predeploy_detects_stack_errors(stack_id: str) -> None:
    audit = analyze_logs_predeploy(ERROR_LOGS[stack_id])
    assert audit.errors, f"expected errors for {stack_id}"


def test_chabokan_official_services_all_map_to_known_stack() -> None:
    for official, stack_id in CHABOKAN_OFFICIAL_SERVICES.items():
        assert stack_id in STACK_READY_MARKERS, f"{official} → unknown stack {stack_id}"


def test_coverage_matrix_complete() -> None:
    rows = coverage_matrix()
    assert len(rows) == len(CHABOKAN_OFFICIAL_SERVICES)
    assert all(r["ftp_deploy"] == "yes" for r in rows)


def test_profile_catalog_full_coverage() -> None:
    stats = profile_catalog()
    assert stats["chabokan_coverage_pct"] == 100.0
    assert stats["stacks"] >= 25


def test_flutter_stack_resolves() -> None:
    assert resolve_stack("mobile", None) == "flutter-web"
    assert resolve_stack("api", "flutter-web") == "flutter-web"
    markers = ready_markers_for_stack("flutter-web")
    assert any("flutter" in m.lower() for m in markers)


def test_build_in_progress_not_ready() -> None:
    raw = "Dockerfile is building please wait\nthis may take a few minutes"
    audit = analyze_logs(raw)
    assert not audit.ready


def test_predeploy_http_warning_not_fatal() -> None:
    raw = "WARNING - HTTPException [GET /api/v1/users/]:\nUvicorn running on http://0.0.0.0:8000"
    audit = analyze_logs_predeploy(raw)
    assert audit.ready
    assert audit.warnings
    assert not audit.errors
