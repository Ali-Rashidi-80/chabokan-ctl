from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field

from ..platform.platform_profiles import (
    STACK_READY_MARKERS,
    all_ready_markers,
    issue_rules_for_stacks,
)
from .build_state import (
    is_bootstrap_wait_line,
    is_build_in_progress,
    is_docker_build_log_line,
    is_runtime_ready,
    tail_looks_healthy,
    tail_text,
)

logger = logging.getLogger(__name__)


@dataclass
class LogIssue:
    severity: str  # error | warn | info
    pattern: str
    line: str
    suggestion: str
    key: str = ""


@dataclass
class LogAnalysis:
    raw: str
    success: bool
    ready: bool
    issues: list[LogIssue] = field(default_factory=list)
    aborted_on_error: bool = False
    timed_out: bool = False

    @property
    def has_errors(self) -> bool:
        return any(i.severity == "error" for i in self.issues)


READY_MARKERS = all_ready_markers(tuple(STACK_READY_MARKERS.keys()))

# Benign log lines that match broad ERROR/FATAL rules but are not actionable failures.
# Project-specific extra regexes belong in chabokan.project.yaml (`benign_log_patterns`).
BENIGN_LINE_PATTERNS: tuple[str, ...] = (
    r'database "[^"]+" does not exist',
    r"the database system is shutting down",
    r"skipping \d+ .* purge",
    r"logical replication launcher.*exit code 1",
    r'column "[^"]+" does not exist',
    r"connection to client lost",
    r"could not send data to client: Broken pipe",
    r"unable to perform operation on <TCPTransport closed=True",
    r"Slow request POST /api/v\d+/auth/",
    r"upstream timed out \(110: Connection timed out\)",
    r"connect\(\) failed \(111: Connection refused\) while connecting to upstream",
    r"upstream server temporarily disabled",
    r"No plugins installed",
    r"WebSocket rejected:",
    r"deprecated",
    r"security_probe type=",
    r"Slow sync file manifest scan:",
    r"Manifest network error",
    r"Download error \(Attempt",
    r"TransferEncodingError",
    r"HTTPException \[POST /api/v\d+/auth/login\]",
    r"Validation Error \[POST /api/v\d+/auth/login\]",
    r"\[INFO\] ASGI transport error: \"Closed",
    r"\[INFO\] Failed to close websocket with error",
)

ISSUE_RULES: list[tuple[str, str, str, str]] = [
    (
        r"Could not connect to deb\.debian\.org",
        "error",
        "debian_mirror",
        "apt timed out on deb.debian.org — use a mirror in the Dockerfile",
    ),
    (
        r"Failed to fetch http://deb\.debian\.org",
        "error",
        "debian_mirror",
        "Debian mirror failed during build",
    ),
    (r"npm ERR!", "error", "npm_install", "pnpm/npm install failed — check registry or lockfile"),
    (
        r"ModuleNotFoundError",
        "error",
        "python_import",
        "Python module not found — check requirements.txt",
    ),
    (
        r"lightningcss minify",
        "error",
        "vite_css",
        "Vite CSS minify — set cssMinify: esbuild in vite.config or fix @import order",
    ),
    (
        r"@import must precede",
        "error",
        "postcss_import",
        "CSS @import order — import tailwind.css separately from index.css",
    ),
    (
        r"Build failed with \d+ error",
        "error",
        "vite_build",
        "Vite build failed — inspect npm run build log",
    ),
    (r"ERROR:", "error", "generic_error", "Build/runtime error — inspect full log"),
    (
        r"error: failed to solve",
        "error",
        "docker_build",
        "Docker build failed — check Dockerfile or context",
    ),
    (r"exit code [1-9]", "error", "nonzero_exit", "Process exited with non-zero code"),
    (r"FATAL", "error", "fatal", "Critical service error"),
    (
        r"unbound variable",
        "error",
        "entrypoint_bash",
        "docker-entrypoint.sh — use sed with single quotes (not double quotes with $_SERVER)",
    ),
    (
        r"Repairing broken wp-config",
        "info",
        "wp_config_repair",
        "entrypoint is repairing wp-config",
    ),
    (r"502 Bad Gateway", "warn", "bad_gateway", "nginx 502 — container not up yet or crashed"),
    (
        r"WordPress database error",
        "error",
        "wp_db",
        "WordPress cannot reach MySQL — set WORDPRESS_DB_* in the panel",
    ),
    (r"Access denied for user", "error", "mysql_auth", "MySQL user/password is wrong"),
    (
        r"Field required \[type=missing",
        "error",
        "missing_env",
        "Chabokan panel env vars not set — chabokan env-hints",
    ),
    (
        r"password authentication failed for user",
        "error",
        "postgres_auth",
        "Wrong POSTGRES_USER or POSTGRES_PASSWORD — use postgres not postgresql",
    ),
    (
        r'Role "postgresql" does not exist',
        "error",
        "postgres_role",
        "Role postgresql does not exist — POSTGRES_USER=postgres",
    ),
    (
        r"Stealth gate unlock failed",
        "warn",
        "stealth_gate",
        "API gate secret missing or mismatched in env/sync-agent",
    ),
    (
        r"npm error code ETIMEDOUT",
        "error",
        "npm_timeout",
        "npm registry timed out on build host — use offline vendor/pnpm.tgz",
    ),
    (
        r"HTTPException \[",
        "warn",
        "http_exception",
        "HTTP request rejected — check endpoint or auth",
    ),
    (
        r" - WARNING - ",
        "warn",
        "python_warning",
        "Runtime warning — inspect the line details",
    ),
]

_ISSUE_RULES_STACK = issue_rules_for_stacks(tuple(STACK_READY_MARKERS.keys()))
_seen_issue: set[str] = {r[2] for r in ISSUE_RULES}
for _rule in _ISSUE_RULES_STACK:
    if _rule[2] not in _seen_issue:
        ISSUE_RULES.append(_rule)
        _seen_issue.add(_rule[2])

SLOWNESS_RULES: list[tuple[str, str, str, str]] = [
    (
        r"timeout|timed out|ETIMEDOUT|DeadlineExceeded",
        "slow",
        "timeout",
        "Network or service timeout — check latency or upstream",
    ),
    (
        r"\btook \d+(\.\d+)?\s*(s|ms|sec|seconds)\b",
        "slow",
        "duration",
        "Slow operation — duration recorded in the log",
    ),
    (
        r"slow query|high latency|degraded|performance warning",
        "slow",
        "perf",
        "Possible slowness — check query or resources",
    ),
    (
        r"Build wait|still building|please wait",
        "slow",
        "build_wait",
        "Build or bootstrap still running",
    ),
]

PREDEPLOY_SCAN_RULES: list[tuple[str, str, str, str]] = ISSUE_RULES + SLOWNESS_RULES


def parse_logs_payload(payload: str) -> str:
    try:
        data = json.loads(payload)
        if isinstance(data, dict):
            if "logs" in data:
                return str(data["logs"])
            if data.get("success") and "logs" not in data:
                return json.dumps(data, ensure_ascii=False, indent=2)
        return payload
    except json.JSONDecodeError:
        return payload


_BUILDKIT_FATAL_RE = re.compile(
    r"ERROR:|failed to solve|did not complete successfully|exit code:?\s*[1-9]|"
    r"error\[E\d{4}\]:|error: could not compile|fatal error:|CMake Error|make(?:\[\d+\])?: \*\*\*",
    re.IGNORECASE,
)


def _strip_buildkit_prefix(line: str) -> str:
    return re.sub(r"^#\d+\s+(?:\d+(?:\.\d+)?\s+)?", "", line.strip())


def _extra_benign_patterns() -> tuple[str, ...]:
    import os

    extra: list[str] = []
    try:
        from ..core.config import get_project_config

        extra.extend(get_project_config().benign_log_patterns)
    except Exception as exc:
        logger.debug("Project benign patterns unavailable: %s", exc)
    env_raw = os.environ.get("CHABOKAN_BENIGN_LOG_PATTERNS", "").strip()
    if env_raw:
        extra.extend(p.strip() for p in env_raw.split(";;") if p.strip())
    return tuple(extra)


def _is_benign_line(line: str) -> bool:
    for pat in (*BENIGN_LINE_PATTERNS, *_extra_benign_patterns()):
        try:
            if re.search(pat, line, re.IGNORECASE):
                return True
        except re.error as exc:
            logger.debug("Skipping invalid benign pattern %r: %s", pat, exc)
    return False


def _should_skip_predeploy_line(line: str, *, allow_buildkit_fatal: bool = False) -> bool:
    stripped = line.strip()
    if not stripped or _is_benign_line(stripped):
        return True
    if is_bootstrap_wait_line(stripped):
        return True
    if is_docker_build_log_line(stripped):
        if allow_buildkit_fatal and _BUILDKIT_FATAL_RE.search(stripped):
            return False
        return True
    return False


def _scope_active_error_lines(error_scope: str) -> list[str]:
    """Keep lines after the latest build-start or image-export boundary."""
    lines = error_scope.splitlines()
    if not lines:
        return []
    last_boundary = -1
    for idx, line in enumerate(lines):
        lower = line.lower()
        if "dockerfile is building please wait" in lower or "naming to docker.io/" in lower:
            last_boundary = idx
    if last_boundary != -1 and last_boundary + 1 < len(lines):
        lines = lines[last_boundary + 1 :]
    return lines


def analyze_logs(text: str, *, tail_error_scan: int = 80, tail_ready_scan: int = 45) -> LogAnalysis:
    raw = parse_logs_payload(text)
    build_in_progress = is_build_in_progress(raw)
    ready = is_runtime_ready(raw, ready_markers=READY_MARKERS, tail_lines=tail_ready_scan)
    issues: list[LogIssue] = []
    seen: set[str] = set()
    error_scope = tail_text(raw, tail_error_scan)
    for line in _scope_active_error_lines(error_scope):
        stripped = line.strip()
        if _should_skip_predeploy_line(stripped, allow_buildkit_fatal=True):
            continue
        candidate = (
            _strip_buildkit_prefix(stripped) if is_docker_build_log_line(stripped) else stripped
        )
        for pattern, severity, key, suggestion in ISSUE_RULES:
            if key in seen:
                continue
            if re.search(pattern, candidate, re.IGNORECASE):
                issues.append(LogIssue(severity, pattern, stripped[:240], suggestion, key=key))
                seen.add(key)
    success = ready and not any(i.severity == "error" for i in issues)
    if not build_in_progress and tail_looks_healthy(raw):
        issues = [i for i in issues if i.pattern != r"502 Bad Gateway"]
        success = ready and not any(i.severity == "error" for i in issues)
    return LogAnalysis(raw=raw, success=success, ready=ready, issues=issues)


@dataclass
class PredeployAudit:
    raw: str
    line_count: int
    ready: bool
    issues: list[LogIssue] = field(default_factory=list)
    tail_preview: str = ""

    @property
    def errors(self) -> list[LogIssue]:
        return [i for i in self.issues if i.severity == "error"]

    @property
    def warnings(self) -> list[LogIssue]:
        return [i for i in self.issues if i.severity == "warn"]

    @property
    def slowness(self) -> list[LogIssue]:
        return [i for i in self.issues if i.severity == "slow"]

    @property
    def has_actionable(self) -> bool:
        return bool(self.errors or self.warnings or self.slowness)


def analyze_logs_predeploy(
    text: str,
    *,
    max_scan_lines: int = 3000,
    runtime_scan_lines: int = 120,
    max_hits_per_key: int = 5,
    tail_preview_lines: int = 20,
) -> PredeployAudit:
    """Pre-restart scan — focuses on **recent** runtime issues, not historical build noise."""
    raw = parse_logs_payload(text)
    lines = raw.splitlines()
    build_in_progress = is_build_in_progress(raw)
    ready = is_runtime_ready(raw, ready_markers=READY_MARKERS)
    healthy_tail = tail_looks_healthy(raw)

    if build_in_progress:
        scan_lines = lines[-80:]
    elif healthy_tail:
        scan_lines = lines[-runtime_scan_lines:]
    else:
        capped = lines[-max_scan_lines:] if len(lines) > max_scan_lines else lines
        scan_lines = capped[-runtime_scan_lines:]

    issues: list[LogIssue] = []
    hits_by_key: dict[str, int] = {}

    for line in scan_lines:
        stripped = line.strip()
        if _should_skip_predeploy_line(stripped):
            continue
        for pattern, severity, key, suggestion in PREDEPLOY_SCAN_RULES:
            count = hits_by_key.get(key, 0)
            if count >= max_hits_per_key:
                continue
            if severity == "slow" and healthy_tail and key == "timeout":
                if "upstream timed out" in stripped or is_docker_build_log_line(stripped):
                    continue
            if severity == "error" and healthy_tail and key == "generic_error":
                if (
                    "ValidationError" in stripped
                    or "RuntimeError: unable to perform operation" in stripped
                ):
                    continue
            if re.search(pattern, stripped, re.IGNORECASE):
                issues.append(LogIssue(severity, key, stripped[:280], suggestion, key=key))
                hits_by_key[key] = count + 1
                break

    tail_raw = "\n".join(lines[-tail_preview_lines:]) if lines else ""
    if tail_preview_lines:
        from .log_display import collapse_build_placeholders

        tail_preview = collapse_build_placeholders(tail_raw)
    else:
        tail_preview = tail_raw

    return PredeployAudit(
        raw=raw,
        line_count=len(lines),
        ready=ready,
        issues=issues,
        tail_preview=tail_preview,
    )


def tail_lines(text: str, n: int = 40, *, dedupe_placeholders: bool = False) -> str:
    lines = parse_logs_payload(text).splitlines()
    tail = "\n".join(lines[-n:])
    if dedupe_placeholders:
        from .log_display import collapse_build_placeholders

        return collapse_build_placeholders(tail)
    return tail
