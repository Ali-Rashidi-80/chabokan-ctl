"""Unit tests for resilient HTTP health probes."""

from __future__ import annotations

from unittest.mock import patch

from chabokan_ctl.core.config import FtpTarget, ServiceTarget
from chabokan_ctl.health.health import (
    _probe_ok,
    _run_probe,
    _should_retry,
    check_service_health,
)
from chabokan_ctl.platform.platform_profiles import HealthProbeSpec


def _target(*probes: HealthProbeSpec) -> ServiceTarget:
    return ServiceTarget(
        key="web",
        label="Frontend",
        service_name="example-web",
        public_url="https://www.example.com",
        ftp=FtpTarget(host="ftp.example", user="u", password="p"),
        health_probes=probes,
    )


def test_probe_ok_stealth_accepts_502() -> None:
    probe = HealthProbeSpec(
        "API health",
        "/api/health",
        stealth=True,
        ok_codes=frozenset({200, 502, 503}),
    )
    assert _probe_ok(502, probe) is True
    assert _probe_ok(None, probe) is False


def test_should_retry_only_transient() -> None:
    assert _should_retry(None, False) is True
    assert _should_retry(502, False) is True
    assert _should_retry(404, False) is False
    assert _should_retry(200, True) is False


def test_run_probe_retries_until_ok() -> None:
    probe = HealthProbeSpec("Web home", "/")
    calls = {"n": 0}

    def fake_fetch(url: str, method: str = "GET", timeout: int = 20, body=None):
        calls["n"] += 1
        if calls["n"] < 3:
            return None, "TimeoutError: timed out"
        return 200, ""

    with patch("chabokan_ctl.health.health._fetch", side_effect=fake_fetch):
        with patch("chabokan_ctl.health.health.time.sleep"):
            result = _run_probe("https://www.example.com", probe, attempts=3)

    assert result.ok is True
    assert result.status == 200
    assert calls["n"] == 3


def test_run_probe_does_not_retry_hard_404() -> None:
    probe = HealthProbeSpec("Web home", "/")
    calls = {"n": 0}

    def fake_fetch(url: str, method: str = "GET", timeout: int = 20, body=None):
        calls["n"] += 1
        return 404, "Not Found"

    with patch("chabokan_ctl.health.health._fetch", side_effect=fake_fetch):
        with patch("chabokan_ctl.health.health.time.sleep") as sleep:
            result = _run_probe("https://www.example.com", probe, attempts=3)

    assert result.ok is False
    assert result.status == 404
    assert calls["n"] == 1
    sleep.assert_not_called()


def test_check_service_health_parallel_web_probes() -> None:
    target = _target(
        HealthProbeSpec("Web health", "/health"),
        HealthProbeSpec("Web home", "/"),
    )

    def fake_fetch(url: str, method: str = "GET", timeout: int = 20, body=None):
        return 200, ""

    with patch("chabokan_ctl.health.health._fetch", side_effect=fake_fetch):
        results = check_service_health(target)

    assert len(results) == 2
    assert all(r.ok for r in results)


def test_fetch_recovers_from_transient_connection_reset() -> None:
    import urllib.error

    from chabokan_ctl.health.health import _fetch

    calls = {"n": 0}

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, *args):
            return b'{"status":"ok"}'

    def fake_urlopen(req, timeout=20, context=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise urllib.error.URLError(ConnectionResetError(10054, "Connection reset by peer"))
        return FakeResp()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        with patch("chabokan_ctl.health.health.time.sleep"):
            status, note = _fetch("https://api.example.com/api/ready")

    assert status == 200
    assert note == ""
    assert calls["n"] == 2


def test_fetch_rejects_non_http_url_schemes() -> None:
    from chabokan_ctl.health.health import _fetch

    with patch("urllib.request.urlopen") as urlopen_mock:
        assert _fetch("file:///etc/passwd") == (None, "unsupported URL scheme")
        assert _fetch("ftp://example.com/archive.tar.gz") == (None, "unsupported URL scheme")
        urlopen_mock.assert_not_called()


def test_fetch_blocks_redirect_to_non_http_scheme() -> None:
    import urllib.error
    import urllib.request

    from chabokan_ctl.health.health import _HttpOnlyRedirectHandler

    handler = _HttpOnlyRedirectHandler()
    req = urllib.request.Request("https://api.example.com/ready")
    try:
        handler.redirect_request(req, None, 302, "Found", {}, "ftp://evil.example/a")
    except urllib.error.URLError as exc:
        assert "unsupported redirect URL scheme" in str(exc)
    else:
        raise AssertionError("Expected URLError for ftp:// redirect")


def test_fetch_uppercase_https_falls_back_to_http() -> None:
    import ssl

    from chabokan_ctl.health.health import _fetch

    seen_urls: list[str] = []

    class FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, *args):
            return b"ok"

    def fake_urlopen(req, timeout=20, context=None):
        seen_urls.append(req.full_url)
        if req.full_url.lower().startswith("https://"):
            raise ssl.SSLError("tls error")
        return FakeResp()

    with patch("urllib.request.urlopen", side_effect=fake_urlopen):
        status, note = _fetch("HTTPS://api.example.com/ready")

    assert status == 200
    assert "HTTP used" in note
    assert seen_urls == ["HTTPS://api.example.com/ready", "http://api.example.com/ready"]
