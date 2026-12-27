"""Stack-aware ready markers, issue rules, and health probes for Chabokan containers.

Maps Chabokan official service types (docs.chabokan.net) to deploy-toolkit profiles.
FTP + Hub API deploy mechanics are identical across services; this module adds
**log intelligence** and **health defaults** per runtime.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

# Chabokan official service types → toolkit stack id (docs.chabokan.net homepage)
CHABOKAN_OFFICIAL_SERVICES: dict[str, str] = {
    "Laravel": "php-laravel",
    "Django": "python-django",
    "Docker": "docker-custom",
    "NodeJs": "node-express",
    "PHP": "php-generic",
    "Python": "python-fastapi",
    "Wordpress": "php-wordpress",
    "Flutter": "flutter-web",
    "NextJs": "node-next",
    "NuxtJs": "node-nuxt",
    "NestJs": "node-nest",
    "React": "node-react",
    "Flask": "python-flask",
    "ASP.Net Core": "dotnet",
    "Streamlit": "python-streamlit",
    "PostgreSQL": "database-postgres",
    "Mysql": "database-mysql",
    "MariaDB": "database-mysql",
    "Redis": "database-redis",
    "MongoDB": "database-mongodb",
    "SQL Server": "database-mssql",
    "Minio (S3)": "minio-s3",
    "Odoo": "odoo",
    "Matomo": "php-generic",
    "Gitlab Runner": "docker-custom",
}

UNIVERSAL_READY_MARKERS: tuple[str, ...] = (
    "Done, Your Service Is Ready",
    "Configuration complete; ready for start up",
    "naming to docker.io",
    "Successfully built",
    "Successfully tagged",
    "Container started",
    "Service is running",
    "Health check passed",
    '"GET / HTTP/1.1" 200',
    "HTTP/1.1 200 OK",
    "200 OK",
)

STACK_READY_MARKERS: dict[str, tuple[str, ...]] = {
    "python-fastapi": (
        "Uvicorn running on",
        "Starting granian",
        "Launching Granian ASGI server",
        "Listening at: http://0.0.0.0:8000",
        "Listening at: http://0.0.0.0",
        "Booting worker with pid",
        "Application startup complete",
        "Started server process",
        "Gunicorn",
        "Hypercorn",
    ),
    "python-django": (
        "Starting development server at",
        "Django version",
        "Booting worker with pid",
        "Gunicorn",
        "Listening at:",
    ),
    "python-flask": (
        "Running on http://",
        "Serving Flask app",
        "Werkzeug",
    ),
    "python-streamlit": (
        "You can now view your Streamlit app",
        "Network URL:",
        "Local URL:",
        "streamlit run",
        "Streamlit app",
    ),
    "node-next": (
        "Ready in",
        "started server on",
        "Local:",
        "next start",
        "▲ Next.js",
    ),
    "node-react": (
        "webpack compiled",
        "Compiled successfully",
        "Serving!",
        "vite v",
        "Local:",
    ),
    "node-express": (
        "Express server listening",
        "listening on port",
        "Server running on port",
    ),
    "node-nuxt": (
        "Nuxt",
        "Listening on",
        "Nitro server built",
        "Nuxt CLI",
    ),
    "node-nest": (
        "Nest application successfully started",
        "Mapped {/",
        "NestFactory",
        "Starting Nest application",
    ),
    "flutter-web": (
        "flutter build web",
        "Compiling lib/main.dart",
        "Built build/web",
        "Serving web at",
        "Flutter run key commands",
        "web-server",
        "dart compile js",
    ),
    "php-wordpress": (
        "apache2-foreground",
        "AH00163: Apache",
        "WordPress ready",
        "GraphQL OK (HTTP 200)",
        "Bootstrap complete",
        "Repairing broken wp-config",
    ),
    "php-laravel": (
        "Laravel development server started",
        "php artisan serve",
        "Octane",
        "FrankenPHP",
    ),
    "php-generic": (
        "apache2-foreground",
        "php-fpm",
        "AH00163: Apache",
    ),
    "java-spring": (
        "Started Application in",
        "Tomcat started on port",
        "JVM running for",
        "Spring Boot",
        "Undertow started",
    ),
    "go": (
        "Listening and serving HTTP on",
        "starting server",
        "Server started",
    ),
    "ruby-rails": (
        "Puma starting in cluster mode",
        "Listening on",
        "Use Ctrl-C to stop",
        "Rails",
    ),
    "dotnet": (
        "Now listening on:",
        "Application started",
        "Hosting environment:",
        "Content root path:",
    ),
    "rust": (
        "Actix runtime found",
        "Rocket has launched",
        "listening on 0.0.0.0",
        "listening on",
        "Listening on",
        "Server listening",
        "Server running on",
        "axum",
    ),
    "nginx-static": (
        "nginx: configuration file",
        "start worker process",
    ),
    "docker-custom": (
        "ENTRYPOINT",
        "CMD [",
        "Build complete",
        "Step ",
    ),
    "database-postgres": (
        "database system is ready to accept connections",
        "PostgreSQL init process complete",
        "ready to accept connections",
    ),
    "database-mysql": (
        "mysqld: ready for connections",
        "MySQL init process done",
        "ready for start up",
    ),
    "database-redis": (
        "Ready to accept connections",
        "Redis is loading",
        "The server is now ready",
    ),
    "database-mongodb": (
        "Waiting for connections",
        "MongoDB starting",
    ),
    "database-mssql": (
        "SQL Server is now ready for client connections",
        "Recovery is complete",
    ),
    "minio-s3": (
        "MinIO Object Storage Server",
        "API:",
        "Console:",
    ),
    "odoo": (
        "odoo.service.server",
        "HTTP service (werkzeug)",
        "Odoo version",
    ),
    "generic": (
        "Bootstrap complete",
        "Database is ready!",
        "Ready to accept connections",
        "Server initialized for",
    ),
}

DEFAULT_STACK_BY_KEY: dict[str, str] = {
    "api": "python-fastapi",
    "web": "nginx-static",
    "wp": "php-wordpress",
    "mobile": "flutter-web",
    "flutter": "flutter-web",
    "backend": "python-fastapi",
    "rust_api": "rust",
    "frontend": "nginx-static",
    "worker": "generic",
    "db": "database-postgres",
    "redis": "database-redis",
    "minio": "minio-s3",
}

STACK_ISSUE_RULES: dict[str, list[tuple[str, str, str, str]]] = {
    "python-fastapi": [
        (r"PydanticValidationError", "error", "pydantic", "Validation error — check schema or env"),
        (
            r"sqlalchemy\.exc\.",
            "error",
            "sqlalchemy",
            "SQLAlchemy error — DB migration or connection",
        ),
    ],
    "python-django": [
        (r"django\.db\.utils\.", "error", "django_db", "Django DB error — migrate or credentials"),
        (r"ImproperlyConfigured", "error", "django_config", "Django settings are incomplete"),
    ],
    "python-streamlit": [
        (r"StreamlitAPIException", "error", "streamlit", "Streamlit API error — script or deps"),
    ],
    "node-next": [
        (
            r"Error: Cannot find module",
            "error",
            "node_module",
            "Node module not found — lockfile/install",
        ),
        (r"ECONNREFUSED", "error", "node_conn", "Node ECONNREFUSED — upstream or env"),
    ],
    "node-nest": [
        (
            r"Nest can't resolve dependencies",
            "error",
            "nest_di",
            "NestJS DI failed — providers/imports",
        ),
    ],
    "node-nuxt": [
        (r"Nuxt build error", "error", "nuxt_build", "Nuxt build failed — nuxt.config or deps"),
    ],
    "flutter-web": [
        (r"Error: Compilation failed", "error", "dart_compile", "Dart/Flutter compile failed"),
        (
            r"MissingPluginException",
            "error",
            "flutter_plugin",
            "Flutter plugin missing — web build config",
        ),
        (r"pub get failed", "error", "pub_get", "flutter pub get failed — pubspec/deps"),
    ],
    "php-wordpress": [
        (r"PHP Fatal error", "error", "php_fatal", "PHP Fatal — plugin/theme or PHP version"),
        (r"Allowed memory size", "error", "php_memory", "PHP memory limit — wp-config or panel"),
    ],
    "php-laravel": [
        (r"SQLSTATE\[", "error", "laravel_sql", "Laravel SQL — check .env DB_*"),
    ],
    "java-spring": [
        (r"APPLICATION FAILED TO START", "error", "spring_boot", "Spring Boot startup failed"),
        (r"BeanCreationException", "error", "spring_bean", "Spring bean wiring failed"),
    ],
    "go": [
        (r"panic:", "error", "go_panic", "Go panic — inspect stack trace"),
    ],
    "ruby-rails": [
        (r"ActiveRecord::", "error", "rails_ar", "Rails ActiveRecord error"),
    ],
    "dotnet": [
        (r"Unhandled exception", "error", "dotnet_exc", ".NET unhandled exception"),
    ],
    "rust": [
        (r"thread '.*' panicked at", "error", "rust_panic", "Rust runtime panic — inspect stack trace"),
        (
            r"Address already in use|Permission denied \(os error 13\)",
            "error",
            "rust_bind",
            "Rust bind failed — verify bind port or cap_net_bind_service",
        ),
    ],
    "docker-custom": [
        (
            r"failed to solve",
            "error",
            "dockerfile",
            "Dockerfile build failed — context or base image",
        ),
    ],
    "database-postgres": [
        (r"FATAL:.*password authentication failed", "error", "pg_auth", "PostgreSQL auth failed"),
    ],
    "database-mysql": [
        (r"Access denied for user", "error", "mysql_auth", "MySQL auth failed"),
    ],
}

UNIVERSAL_ISSUE_EXTRA: list[tuple[str, str, str, str]] = [
    (r"composer install", "error", "composer", "Composer install failed — PHP dependencies"),
    (r"gradle build", "error", "gradle", "Gradle build failed"),
    (r"mvn .* BUILD FAILURE", "error", "maven", "Maven build failed"),
    (
        r"error: could not compile|error\[E\d{4}\]:|cargo (?:build|test) .*failed",
        "error",
        "cargo",
        "Rust cargo build/test failed",
    ),
    (
        r"CMake Error|make(?:\[\d+\])?: \*\*\* .*Error \d+",
        "error",
        "cmake_make",
        "Native C/CMake build step failed (e.g. ngx_brotli or PgBouncer)",
    ),
    (
        r"Embedded PgBouncer exited unexpectedly|Embedded PgBouncer did not become ready",
        "error",
        "pgbouncer_boot",
        "Embedded PgBouncer failed to start — check POSTGRES_* / DIRECT_POSTGRES_* and PGBOUNCER_* settings",
    ),
    (
        r"Refusing production PostgreSQL host|Missing required production environment variable",
        "error",
        "prod_guard_boot",
        "Production safety guard rejected startup env — check managed DB/Redis panel variables",
    ),
    (r"gem install", "error", "gem", "Ruby gem install failed"),
    (r"yarn run .* error", "error", "yarn", "Yarn script failed"),
    (r"pnpm .* ERR_", "error", "pnpm", "pnpm script failed"),
    (r"flutter pub get", "error", "flutter_deps", "Flutter dependencies failed"),
    (r"OutOfMemoryError", "error", "jvm_oom", "JVM out of memory — increase panel RAM"),
    (r"SIGKILL", "warn", "sigkill", "Process killed — likely OOM or panel limit"),
    (r"MemoryError", "error", "py_memory", "Python MemoryError — not enough RAM"),
]


@dataclass(frozen=True)
class HealthProbeSpec:
    name: str
    path: str
    method: str = "GET"
    body: bytes | None = None
    stealth: bool = False
    ok_codes: frozenset[int] = frozenset({200})
    auth_header_env: str | None = None
    auth_header_name: str = "X-Gate-Secret"


DEFAULT_HEALTH_BY_KEY: dict[str, tuple[HealthProbeSpec, ...]] = {
    "wp": (
        HealthProbeSpec("WP REST", "/wp-json", "GET"),
        HealthProbeSpec(
            "WP GraphQL",
            "/graphql/",
            "POST",
            body=b'{"query":"{ generalSettings { title } }"}',
        ),
    ),
    "api": (
        HealthProbeSpec(
            "API ready",
            "/api/ready",
            stealth=True,
            ok_codes=frozenset({200, 502, 503}),
        ),
        HealthProbeSpec(
            "API health info",
            "/api/health",
            stealth=True,
            ok_codes=frozenset({200, 502, 503}),
        ),
    ),
    "web": (
        # nginx local probe — not /api/health (that proxies API and may 502 under stealth)
        HealthProbeSpec("Web health", "/health"),
        HealthProbeSpec("Web home", "/"),
    ),
    "flutter": (
        HealthProbeSpec("Flutter home", "/"),
        HealthProbeSpec("Flutter health", "/health"),
    ),
    "mobile": (HealthProbeSpec("Flutter home", "/"),),
    "backend": (
        HealthProbeSpec(
            "Backend health", "/health", stealth=True, ok_codes=frozenset({200, 502, 503})
        ),
        HealthProbeSpec(
            "Backend health alt", "/api/health", stealth=True, ok_codes=frozenset({200, 502, 503})
        ),
    ),
    "frontend": (
        HealthProbeSpec("Frontend home", "/"),
        HealthProbeSpec("Frontend health", "/health"),
    ),
    "worker": (HealthProbeSpec("Worker health", "/health"),),
    "rust_api": (
        HealthProbeSpec(
            "Rust health",
            "/health",
            ok_codes=frozenset({200}),
        ),
        HealthProbeSpec(
            "Rust gated health",
            "/rust/health",
            auth_header_env="API_GATE_SECRET",
            auth_header_name="X-Gate-Secret",
            ok_codes=frozenset({200}),
        ),
    ),
    "minio": (HealthProbeSpec("MinIO live", "/minio/health/live"),),
}


def resolve_stack(service_key: str, stack: str | None = None) -> str:
    if stack and stack in STACK_READY_MARKERS:
        return stack
    return DEFAULT_STACK_BY_KEY.get(service_key, "generic")


def ready_markers_for_stack(stack: str) -> tuple[str, ...]:
    markers: list[str] = list(UNIVERSAL_READY_MARKERS)
    markers.extend(STACK_READY_MARKERS.get(stack, STACK_READY_MARKERS["generic"]))
    markers.extend(
        (
            "Bootstrap complete",
            "Backend startup lock released",
            "Synthetic monitor initialized",
            "Production failover write lock cleared",
            "Catalog bootstrap",
        )
    )
    seen: set[str] = set()
    out: list[str] = []
    for m in markers:
        if m not in seen:
            seen.add(m)
            out.append(m)
    return tuple(out)


def all_ready_markers(stacks: tuple[str, ...] | None = None) -> tuple[str, ...]:
    if not stacks:
        stacks = tuple(STACK_READY_MARKERS.keys())
    seen: set[str] = set()
    out: list[str] = []
    for stack in stacks:
        for m in ready_markers_for_stack(stack):
            if m not in seen:
                seen.add(m)
                out.append(m)
    return tuple(out)


def issue_rules_for_stacks(stacks: tuple[str, ...]) -> list[tuple[str, str, str, str]]:
    rules: list[tuple[str, str, str, str]] = list(UNIVERSAL_ISSUE_EXTRA)
    seen_keys: set[str] = {r[2] for r in rules}
    for stack in stacks:
        for rule in STACK_ISSUE_RULES.get(stack, ()):
            if rule[2] not in seen_keys:
                rules.append(rule)
                seen_keys.add(rule[2])
    return rules


def parse_health_probes(raw: Any, *, service_key: str) -> tuple[HealthProbeSpec, ...]:
    if not raw:
        return DEFAULT_HEALTH_BY_KEY.get(service_key, (HealthProbeSpec("HTTP root", "/"),))
    if not isinstance(raw, list):
        return DEFAULT_HEALTH_BY_KEY.get(service_key, (HealthProbeSpec("HTTP root", "/"),))
    probes: list[HealthProbeSpec] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        path = str(item.get("path") or "/")
        name = str(item.get("name") or path)
        method = str(item.get("method") or "GET").upper()
        body = item.get("body")
        body_bytes = body.encode("utf-8") if isinstance(body, str) else None
        stealth = bool(item.get("stealth", False))
        ok_raw = item.get("ok_codes") or ([200, 502, 503] if stealth else [200])
        ok_codes = frozenset(int(c) for c in ok_raw)
        auth_header_env = str(item.get("auth_header_env") or "").strip() or None
        auth_header_name = str(item.get("auth_header_name") or "X-Gate-Secret").strip() or "X-Gate-Secret"
        probes.append(
            HealthProbeSpec(
                name=name,
                path=path,
                method=method,
                body=body_bytes,
                stealth=stealth,
                ok_codes=ok_codes,
                auth_header_env=auth_header_env,
                auth_header_name=auth_header_name,
            )
        )
    return (
        tuple(probes)
        if probes
        else DEFAULT_HEALTH_BY_KEY.get(service_key, (HealthProbeSpec("HTTP root", "/"),))
    )


def profile_catalog() -> dict[str, Any]:
    official_mapped = sum(
        1
        for name in CHABOKAN_OFFICIAL_SERVICES
        if CHABOKAN_OFFICIAL_SERVICES[name] in STACK_READY_MARKERS
    )
    return {
        "stacks": len(STACK_READY_MARKERS),
        "chabokan_official_services": len(CHABOKAN_OFFICIAL_SERVICES),
        "chabokan_official_mapped": official_mapped,
        "chabokan_coverage_pct": round(
            100 * official_mapped / max(len(CHABOKAN_OFFICIAL_SERVICES), 1), 1
        ),
        "universal_ready_markers": len(UNIVERSAL_READY_MARKERS),
        "stack_ready_marker_total": sum(len(v) for v in STACK_READY_MARKERS.values()),
        "stack_issue_rule_sets": len(STACK_ISSUE_RULES),
        "default_health_keys": len(DEFAULT_HEALTH_BY_KEY),
    }


def coverage_matrix() -> list[dict[str, str]]:
    """Rows for README / `stacks --coverage` — official Chabokan → toolkit stack."""
    rows: list[dict[str, str]] = []
    for official, stack_id in sorted(CHABOKAN_OFFICIAL_SERVICES.items()):
        rows.append(
            {
                "chabokan_service": official,
                "stack_id": stack_id,
                "ready_markers": str(len(STACK_READY_MARKERS.get(stack_id, ()))),
                "issue_rules": str(len(STACK_ISSUE_RULES.get(stack_id, ()))),
                "ftp_deploy": "yes",
            }
        )
    return rows
