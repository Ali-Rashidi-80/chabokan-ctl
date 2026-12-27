"""Build/runtime state detection for Chabokan container logs."""

from __future__ import annotations

import re

# Chabokan panel placeholder while Dockerfile builds
BUILD_PLACEHOLDER_RE = re.compile(
    r"dockerfile is building please wait|this may take a few minutes",
    re.IGNORECASE,
)

# Active docker build / container bootstrap signals (must not match settled runtime).
BUILD_IN_PROGRESS_RE = re.compile(
    r"|".join(
        (
            r"dockerfile is building please wait",
            r"this may take a few minutes",
            r"exporting to image",
            r"exporting layers",
            r"writing image sha256:",
            r"naming to docker\.io/",
            r"^#\d+\s+\[",  # #16 [stage-1 10/12] RUN ...
            r"^#\d+\s+RUN\b",
            r"^Step \d+/\d+",
            r"Building dependency tree",
            r"Reading state information",
            r"Waiting for PostgreSQL",
            r"⏳ DEBUG: Waiting for PostgreSQL",
            r"Updating crates\.io index",
            r"Compiling \S+ v\d",
            r"maturin build",
            r"pgbouncer-1\.",
            r"checking for .*libevent",
            r"ngx_brotli",
            r"Building C object",
            r"make.*modules",
            r"Running Database Migrations \(Alembic\)",
            r"Waiting for PostgreSQL stability",
            r"^>\s+\[\s*\]\s+Building",  # docker compose build output
            r"Successfully built .* still starting",  # rare
        )
    ),
    re.IGNORECASE | re.MULTILINE,
)

# When these appear in the recent tail, historical `#N` docker layers are stale.
RUNTIME_SETTLED_MARKERS: tuple[str, ...] = (
    "Application startup complete",
    "Ready in",
    "✓ Ready in",
    "Configuration complete; ready for start up",
    "start worker process",
    "start worker processes",
    "Uvicorn running on",
    "Starting granian",
    "Launching Granian ASGI server",
    "Listening at:",
    "GraphQL OK (HTTP 200)",
    "Bootstrap complete",
    "Bootstrap complete.",
    "Done, Your Service Is Ready",
    "Wait Shield: Starting Nginx",
    "Synthetic monitor completed ok=True",
    '"GET / HTTP/1.1" 200',
    "HTTP/1.1 200 OK",
    'HTTP/1.1" 200',
)

# Alias kept for older imports/tests
SETTLED_RUNTIME_MARKERS = RUNTIME_SETTLED_MARKERS

WP_BOOTSTRAP_MARKERS = (
    "Waiting for MySQL",
    "Upgrading ",
    "Installing ",
    "Ensuring WooCommerce",
    "Ensuring Persian",
    "Verifying GraphQL",
    "Ensuring rich blog",
    "Creating product categories",
    "mu-plugins s",
    "WordPress already installed",
)

TAIL_READY_LINES = 45
TAIL_BUILD_LINES = 60
TAIL_VERY_RECENT_LINES = 5
RECENT_RUNTIME_LINES = 20


def tail_text(text: str, n: int) -> str:
    lines = text.splitlines()
    if not lines:
        return ""
    return "\n".join(lines[-n:])


def is_build_placeholder_line(line: str) -> bool:
    return bool(BUILD_PLACEHOLDER_RE.search(line.strip()))


def is_wp_bootstrap_in_progress(text: str, *, tail_lines: int = 25) -> bool:
    """WordPress bootstrap scripts can run many minutes after Apache is up."""
    tail = tail_text(text, tail_lines)
    if not tail.strip():
        return False
    if "Bootstrap complete" in tail:
        return False
    if "GraphQL OK (HTTP 200)" in tail:
        return False
    return any(m in tail for m in WP_BOOTSTRAP_MARKERS)


def _recent_has_runtime_settled(text: str, *, recent_lines: int = RECENT_RUNTIME_LINES) -> bool:
    recent = tail_text(text, recent_lines)
    if not recent.strip():
        return False
    return any(marker in recent for marker in RUNTIME_SETTLED_MARKERS)


def is_build_in_progress(text: str, *, tail_lines: int = TAIL_BUILD_LINES) -> bool:
    """True when the **recent** log tail shows an active docker build or bootstrap.

    Stale BuildKit layer lines (`#19 exporting…`) that remain in the log buffer after
    nginx/Next/uvicorn have already started must NOT keep the wait loop stuck.
    """
    lines = text.splitlines()
    if not lines:
        return False

    if is_wp_bootstrap_in_progress(text):
        return True

    very_recent = "\n".join(lines[-min(TAIL_VERY_RECENT_LINES, len(lines)) :])
    recent = "\n".join(lines[-min(RECENT_RUNTIME_LINES, len(lines)) :])

    if BUILD_PLACEHOLDER_RE.search(very_recent):
        return True

    # Runtime already serving in the near tail → ignore older docker layer noise.
    if _recent_has_runtime_settled(text):
        # Only re-enter building if the *very* recent lines are purely build noise.
        if BUILD_IN_PROGRESS_RE.search(very_recent) and not any(
            m in very_recent for m in RUNTIME_SETTLED_MARKERS
        ):
            return True
        return False

    if recent.strip() and not BUILD_IN_PROGRESS_RE.search(recent):
        if any(m in recent for m in RUNTIME_SETTLED_MARKERS):
            return False

    tail = tail_text(text, tail_lines)
    if not tail.strip():
        return False
    if BUILD_PLACEHOLDER_RE.search(tail):
        return True
    return bool(BUILD_IN_PROGRESS_RE.search(tail))


def is_runtime_ready(
    text: str, *, ready_markers: tuple[str, ...], tail_lines: int = TAIL_READY_LINES
) -> bool:
    """Ready only when tail is not building AND contains a runtime ready marker."""
    if is_build_in_progress(text, tail_lines=tail_lines):
        return False
    tail = tail_text(text, tail_lines)
    if not tail.strip():
        return False
    return any(marker in tail for marker in ready_markers)


def is_docker_build_log_line(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if re.match(r"^#\d+\s", stripped):
        return True
    if re.match(r"^Step \d+/\d+", stripped, re.IGNORECASE):
        return True
    if "exporting to image" in stripped.lower() or "exporting layers" in stripped.lower():
        return True
    return False


def is_bootstrap_wait_line(line: str) -> bool:
    stripped = line.strip()
    return (
        "Waiting for PostgreSQL" in stripped
        or "Timeout='120s'" in stripped
        or "waiting for redis" in stripped.lower()
    )


def tail_looks_healthy(text: str, *, tail_lines: int = 35) -> bool:
    """Heuristic: service is serving traffic in the recent tail."""
    tail = tail_text(text, tail_lines)
    healthy_markers = (
        "Application startup complete",
        "Uvicorn running on",
        "Starting granian",
        "Launching Granian ASGI server",
        "Listening at:",
        "Configuration complete; ready for start up",
        "start worker process",
        "Ready in ",
        "✓ Ready in",
        "Synthetic monitor completed ok=True",
        "Backup created:",
        '"GET / HTTP/1.1" 200',
        "HTTP/1.1 200 OK",
        'HTTP/1.1" 200',
        "Bootstrap complete.",
        "GraphQL OK (HTTP 200)",
    )
    return any(m in tail for m in healthy_markers)
