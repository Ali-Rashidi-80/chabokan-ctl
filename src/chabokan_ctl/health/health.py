from __future__ import annotations

import contextlib
import logging
import os
import re
import ssl
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from ..core.config import REPO_ROOT, ServiceTarget, load_env_file
from ..platform.platform_profiles import HealthProbeSpec

logger = logging.getLogger(__name__)

# Preflight/ship probes often hit flaky Iranian ISP / CDN edges; one timeout must not abort ship.
_DEFAULT_ATTEMPTS = 4
_DEFAULT_BACKOFF_SEC = (0.5, 1.2, 2.5)
_USER_AGENT = "chabokan-ctl/health (+https://hub.chabokan.net)"
_STDLIB_URLOPEN = urllib.request.urlopen


class _HttpOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Restrict HTTP redirects strictly to http:// and https:// targets."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        resolved = urllib.parse.urljoin(req.full_url, newurl)
        scheme = urllib.parse.urlsplit(resolved).scheme.lower()
        if scheme not in ("http", "https"):
            raise urllib.error.URLError(f"unsupported redirect URL scheme: {scheme}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _open_http_url(
    req: urllib.request.Request,
    *,
    timeout: int,
    context: ssl.SSLContext | None = None,
) -> Any:
    if urllib.request.urlopen is not _STDLIB_URLOPEN:
        if context is not None:
            return urllib.request.urlopen(req, timeout=timeout, context=context)  # nosec B310
        return urllib.request.urlopen(req, timeout=timeout)  # nosec B310
    handlers: list[urllib.request.BaseHandler] = [_HttpOnlyRedirectHandler()]
    if context is not None:
        handlers.append(urllib.request.HTTPSHandler(context=context))
    opener = urllib.request.build_opener(*handlers)
    return opener.open(req, timeout=timeout)


@dataclass
class HealthResult:
    name: str
    url: str
    status: int | None
    ok: bool
    note: str = ""


def _resolve_probe_header_secret(env_name: str) -> str:
    """Resolve optional health-probe secret from env or configured env files (never logged)."""
    direct = os.environ.get(env_name, "").strip()
    if direct:
        return direct
    extra_files = [
        p.strip()
        for p in os.environ.get("CHABOKAN_PROBE_ENV_FILES", "").split(os.pathsep)
        if p.strip()
    ]
    for rel in (".env.chabokan", "chabokan.env", ".env.production", *extra_files):
        cand_path = Path(rel) if Path(rel).is_absolute() else (REPO_ROOT / rel)
        if cand_path.is_file():
            val = load_env_file(cand_path).get(env_name, "").strip()
            if val:
                return val
    return ""


def _fetch(
    url: str,
    method: str = "GET",
    timeout: int = 20,
    body: bytes | None = None,
    extra_headers: dict[str, str] | None = None,
) -> tuple[int | None, str]:
    if not url.lower().startswith(("http://", "https://")):
        return None, "unsupported URL scheme"
    ctx = ssl.create_default_context()
    headers = {
        "User-Agent": _USER_AGENT,
        "Accept": "*/*",
    }
    if extra_headers:
        headers.update(extra_headers)
    if body:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with _open_http_url(req, timeout=timeout, context=ctx) as resp:
            with contextlib.suppress(OSError):
                resp.read(65536)
            return resp.status, ""
    except urllib.error.HTTPError as exc:
        with contextlib.suppress(OSError):
            exc.read(65536)
        return exc.code, str(exc.reason)
    except (ssl.SSLError, ConnectionResetError, urllib.error.URLError) as exc:
        is_conn_reset = (
            isinstance(exc, ConnectionResetError)
            or (
                isinstance(exc, urllib.error.URLError)
                and isinstance(
                    getattr(exc, "reason", None),
                    ConnectionResetError | ConnectionRefusedError | ssl.SSLError,
                )
            )
            or "10054" in str(exc)
        )
        if is_conn_reset:
            # Short sleep and immediate retry once before declaring failure
            time.sleep(0.4)
            try:
                with _open_http_url(req, timeout=timeout, context=ctx) as resp_retry:
                    with contextlib.suppress(OSError):
                        resp_retry.read(65536)
                    return resp_retry.status, ""
            except urllib.error.HTTPError as exc_retry:
                with contextlib.suppress(OSError):
                    exc_retry.read(65536)
                return exc_retry.code, str(exc_retry.reason)
            except (urllib.error.URLError, ssl.SSLError, OSError) as exc_retry_err:
                logger.debug("HTTPS probe retry failed, checking HTTP fallback: %s", exc_retry_err)

        if (isinstance(exc, ssl.SSLError) or is_conn_reset) and url.lower().startswith("https://"):
            http_url = re.sub(r"^https://", "http://", url, count=1, flags=re.IGNORECASE)
            try:
                req_http = urllib.request.Request(
                    http_url, data=body, method=method, headers=headers
                )
                with _open_http_url(req_http, timeout=timeout) as resp:
                    with contextlib.suppress(OSError):
                        resp.read(65536)
                    return resp.status, "HTTPS reset/unavailable; HTTP used"
            except urllib.error.HTTPError as exc2:
                with contextlib.suppress(OSError):
                    exc2.read(65536)
                return exc2.code, "HTTPS reset/unavailable; HTTP used"
            except (urllib.error.URLError, ssl.SSLError, OSError) as exc_http_err:
                logger.debug("HTTP fallback probe failed: %s", exc_http_err)
        return None, f"{type(exc).__name__}: {exc}"
    except Exception as exc:
        return None, f"{type(exc).__name__}: {exc}"


def _probe_ok(code: int | None, probe: HealthProbeSpec) -> bool:
    if code is None:
        return False
    if code in probe.ok_codes:
        return True
    if probe.stealth and code in {502, 503}:
        return True
    return 200 <= code < 400


def _should_retry(code: int | None, ok: bool) -> bool:
    """Retry only transient failures (no response or gateway blips before stealth settle)."""
    if ok:
        return False
    if code is None:
        return True
    # Cold start / proxy blip — next attempt often succeeds or lands in stealth ok_codes.
    return code in {502, 503, 504}


def _run_probe(
    base: str,
    probe: HealthProbeSpec,
    *,
    attempts: int = _DEFAULT_ATTEMPTS,
    backoff_sec: tuple[float, ...] = _DEFAULT_BACKOFF_SEC,
) -> HealthResult:
    path = probe.path if probe.path.startswith("/") else f"/{probe.path}"
    url = f"{base.rstrip('/')}{path}"
    extra_headers: dict[str, str] | None = None
    if probe.auth_header_env:
        secret = _resolve_probe_header_secret(probe.auth_header_env)
        if not secret:
            return HealthResult(
                name=probe.name,
                url=url,
                status=None,
                ok=True,
                note=f"skipped ({probe.auth_header_env} not set locally)",
            )
        extra_headers = {probe.auth_header_name: secret}
    code: int | None = None
    note = ""
    ok = False
    tries = max(1, attempts)
    for i in range(tries):
        if extra_headers:
            code, note = _fetch(
                url, method=probe.method, body=probe.body, extra_headers=extra_headers
            )
        else:
            code, note = _fetch(url, method=probe.method, body=probe.body)
        ok = _probe_ok(code, probe)
        if ok or i >= tries - 1 or not _should_retry(code, ok):
            break
        delay = backoff_sec[min(i, len(backoff_sec) - 1)]
        time.sleep(delay)
    stealth_note = ""
    if probe.stealth and code in {502, 503}:
        stealth_note = f"stealth {code} expected"
    if not ok and tries > 1 and code is None:
        note = (note or "no response") + f" (after {tries} attempts)"
    return HealthResult(
        name=probe.name,
        url=url,
        status=code,
        ok=ok,
        note=note or stealth_note,
    )


def check_service_health(target: ServiceTarget) -> list[HealthResult]:
    probes = target.health_probes
    if not probes:
        from ..platform.platform_profiles import DEFAULT_HEALTH_BY_KEY

        probes = DEFAULT_HEALTH_BY_KEY.get(target.key, ())
    if not probes:
        probes = (HealthProbeSpec("HTTP root", "/"),)
    base = (target.public_url or "").strip().rstrip("/")
    if not base.lower().startswith(("http://", "https://")):
        return [
            HealthResult(
                probes[0].name,
                base or "(none)",
                None,
                False,
                note="no public URL",
            )
        ]
    if len(probes) == 1:
        return [_run_probe(base, probes[0])]
    with ThreadPoolExecutor(max_workers=min(8, len(probes))) as pool:
        return list(pool.map(lambda p: _run_probe(base, p), probes))


def _is_starting_result(result: HealthResult, starting_codes: frozenset[int | None]) -> bool:
    if result.ok:
        return True
    if result.status in starting_codes:
        return True
    if result.status is None:
        return True
    return False


def wait_for_health(
    target: ServiceTarget,
    *,
    timeout_sec: int = 600,
    interval_sec: int = 10,
    stable_polls: int = 3,
    initial_grace_sec: int = 15,
    starting_codes: frozenset[int | None] | None = None,
    on_poll: Callable[[int, list[HealthResult]], None] | None = None,
) -> tuple[bool, list[HealthResult]]:
    """Wait until probes are stable OK for ``stable_polls`` consecutive polls."""
    starting = starting_codes if starting_codes is not None else frozenset({502, 503, 0, None})
    if initial_grace_sec > 0:
        time.sleep(initial_grace_sec)
    deadline = time.time() + timeout_sec
    last: list[HealthResult] = []
    poll = 0
    consecutive_ok = 0
    while time.time() < deadline:
        poll += 1
        last = check_service_health(target)
        if on_poll:
            on_poll(poll, last)
        all_ok = bool(last) and all(r.ok for r in last)
        warming = bool(last) and all(_is_starting_result(r, starting) for r in last)
        if all_ok:
            consecutive_ok += 1
        elif warming:
            consecutive_ok = 0
        else:
            consecutive_ok = 0
        if consecutive_ok >= stable_polls:
            return True, last
        time.sleep(interval_sec)
    return False, last
