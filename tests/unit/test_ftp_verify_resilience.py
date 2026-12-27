"""FTP skip/verify resilience — stale manifest must not hide missing remotes."""

from __future__ import annotations

import ftplib
import logging
import socket
import ssl
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from chabokan_ctl.core.config import FtpTarget
from chabokan_ctl.ftp.ftp_client import FileFingerprint, FtpSyncClient
from chabokan_ctl.ship.pipeline import (
    _local_path_for_remote,
    _recover_missing_remote_files,
    render_ftp_verify_failure_advice,
)


def _fp(size: int = 10, md5: str = "abc") -> FileFingerprint:
    return FileFingerprint(size=size, mtime=1, md5=md5)


class _FakeFtp(FtpSyncClient):
    """Minimal stand-in: skip real FTP connect."""

    def __init__(self) -> None:
        # Bypass FtpSyncClient.__init__ network setup
        self.retries = 1
        self._sizes: dict[str, int | None] = {}
        self._hashes: dict[str, str] = {}
        self.deleted: list[str] = []
        self.stored_manifests: list[dict[str, FileFingerprint]] = []
        self.uploaded: list[str] = []

    def _normalize_remote(self, remote_path: str) -> str:  # type: ignore[override]
        return remote_path.replace("\\", "/").lstrip("/") or "/"

    def _remote_size(self, remote_path: str) -> int | None:  # type: ignore[override]
        key = self._normalize_remote(remote_path)
        return self._sizes.get(key)

    def remote_md5(self, remote_path: str, max_bytes: int = 0) -> str | None:  # type: ignore[override]
        return self._hashes.get(self._normalize_remote(remote_path))

    def _ftp_delete_file(self, remote_path: str) -> None:  # type: ignore[override]
        self.deleted.append(remote_path)

    def store_remote_manifest(  # type: ignore[override]
        self, manifest: dict[str, FileFingerprint], remote_root: str = "/"
    ) -> None:
        self.stored_manifests.append(dict(manifest))

    def upload_file(  # type: ignore[override]
        self,
        local_path: Path,
        remote_path: str,
        *,
        skip_existing: bool = True,
        local_fp: FileFingerprint | None = None,
        remote_manifest: dict[str, dict[str, object]] | None = None,
        force: bool = False,
    ) -> bool:
        self.uploaded.append(remote_path)
        fp = local_fp or _fp(size=local_path.stat().st_size)
        self._sizes[self._normalize_remote(remote_path)] = fp.size
        self._hashes[self._normalize_remote(remote_path)] = fp.md5
        return True


def test_verify_does_not_trust_self_authored_manifest() -> None:
    """Verify must RETR even when remote manifest claims a perfect match."""
    ftp = _FakeFtp()
    local = _fp(size=10, md5="newbytes")
    ftp._sizes["app/a.py"] = 10
    ftp._hashes["app/a.py"] = "oldbytes"
    remote_manifest = {"app/a.py": {"md5": "newbytes", "size": 10}}
    mismatches, missing = ftp.verify_remote_manifest(
        {"app/a.py": local},
        remote_manifest=remote_manifest,
        trust_remote_manifest=False,
    )
    assert missing == []
    assert len(mismatches) == 1
    assert "app/a.py" in mismatches[0]


def test_verify_legacy_trust_manifest_opt_in() -> None:
    ftp = _FakeFtp()
    local = _fp(size=10, md5="claimed")
    ftp._sizes["app/a.py"] = 10
    ftp._hashes["app/a.py"] = "actual_different"
    remote_manifest = {"app/a.py": {"md5": "claimed", "size": 10}}
    mismatches, missing = ftp.verify_remote_manifest(
        {"app/a.py": local},
        remote_manifest=remote_manifest,
        trust_remote_manifest=True,
    )
    assert missing == []
    assert mismatches == []


def test_should_skip_never_trusts_stale_manifest_when_remote_missing() -> None:
    ftp = _FakeFtp()
    local = _fp(size=42, md5="same")
    remote_manifest = {
        "app/schemas/case.py": {"md5": "same", "size": 42},
    }
    # File listed in manifest but gone from FTP (classic --clean ghost)
    ftp._sizes["app/schemas/case.py"] = None
    skip, reason = ftp.should_skip_upload(local, "app/schemas/case.py", remote_manifest)
    assert skip is False
    assert reason == "missing_remote"


def test_should_skip_manifest_stamp_without_retr() -> None:
    """Proven md5+size in manifest (no mtime) stamps skip — no RETR download."""
    ftp = _FakeFtp()
    local = _fp(size=42, md5="same")
    ftp._sizes["app/x.py"] = 42
    ftp._hashes["app/x.py"] = "SHOULD_NOT_BE_READ"
    remote_manifest = {"app/x.py": {"md5": "same", "size": 42}}
    skip, reason = ftp.should_skip_upload(local, "app/x.py", remote_manifest)
    assert skip is True
    assert reason == "manifest_stamp"


def test_classify_needs_retr_without_manifest() -> None:
    ftp = _FakeFtp()
    local = _fp(size=42, md5="x")
    ftp._sizes["app/x.py"] = 42
    action, reason = ftp.classify_upload(local, "app/x.py", None)
    assert action == "retr"
    assert reason == "need_hash"


def test_should_skip_manifest_mtime_warm_path() -> None:
    """Proven manifest + unchanged remote MDTM → skip without RETR."""
    ftp = _FakeFtp()
    local = _fp(size=42, md5="same")
    ftp._sizes["app/x.py"] = 42
    ftp._hashes["app/x.py"] = "SHOULD_NOT_BE_CALLED"
    ftp._mtimes = {"app/x.py": 1_700_000_000}

    def _mtime(path: str) -> int | None:
        return ftp._mtimes.get(ftp._normalize_remote(path))

    ftp._remote_mtime = _mtime  # type: ignore[method-assign]
    remote_manifest = {"app/x.py": {"md5": "same", "size": 42, "mtime": 1_700_000_000}}
    skip, reason = ftp.should_skip_upload(local, "app/x.py", remote_manifest)
    assert skip is True
    assert reason == "manifest_mtime"


def test_should_skip_lying_manifest_caught_on_mtime_drift() -> None:
    """Same-size replace changes MDTM → retr → hash mismatch → upload."""
    ftp = _FakeFtp()
    local = _fp(size=42, md5="localhash")
    ftp._sizes["app/x.py"] = 42
    ftp._hashes["app/x.py"] = "oldremote"
    ftp._mtimes = {"app/x.py": 99}
    ftp._remote_mtime = lambda p: ftp._mtimes.get(ftp._normalize_remote(p))  # type: ignore[method-assign]
    remote_manifest = {
        "app/x.py": {"md5": "localhash", "size": 42, "mtime": 1},
    }
    skip, reason = ftp.should_skip_upload(local, "app/x.py", remote_manifest)
    assert skip is False
    assert reason == "hash_mismatch"


def test_manifest_stamp_trusts_proven_md5_without_retr() -> None:
    """Tradeoff: without mtime, matching proven md5+size skips (no live RETR)."""
    ftp = _FakeFtp()
    local = _fp(size=42, md5="localhash")
    ftp._sizes["app/x.py"] = 42
    ftp._hashes["app/x.py"] = "actually_different"
    remote_manifest = {"app/x.py": {"md5": "localhash", "size": 42}}
    skip, reason = ftp.should_skip_upload(local, "app/x.py", remote_manifest)
    assert skip is True
    assert reason == "manifest_stamp"


def test_should_skip_manifest_mismatch_fast_upload() -> None:
    ftp = _FakeFtp()
    local = _fp(size=42, md5="new")
    ftp._sizes["app/x.py"] = 42
    remote_manifest = {"app/x.py": {"md5": "old", "size": 42}}
    skip, reason = ftp.should_skip_upload(local, "app/x.py", remote_manifest)
    assert skip is False
    assert reason == "manifest_mismatch"


def test_verify_skips_retr_for_already_proven() -> None:
    ftp = _FakeFtp()
    local = _fp(size=10, md5="x")
    ftp._sizes["app/a.py"] = 10
    ftp._hashes["app/a.py"] = "different"
    mismatches, missing = ftp.verify_remote_manifest(
        {"app/a.py": local},
        already_proven={"app/a.py"},
    )
    assert mismatches == []
    assert missing == []


def test_should_skip_size_mismatch_even_if_manifest_says_ok() -> None:
    ftp = _FakeFtp()
    local = _fp(size=42, md5="same")
    ftp._sizes["app/x.py"] = 99
    remote_manifest = {"app/x.py": {"md5": "same", "size": 42}}
    skip, reason = ftp.should_skip_upload(local, "app/x.py", remote_manifest)
    assert skip is False
    assert reason == "size_mismatch"


def test_large_file_without_mtime_not_skipped_blindly() -> None:
    from chabokan_ctl.ftp.ftp_client import HASH_VERIFY_MAX_BYTES

    ftp = _FakeFtp()
    big = HASH_VERIFY_MAX_BYTES + 10
    local = _fp(size=big, md5="x")
    ftp._sizes["app/big.bin"] = big
    ftp._hashes["app/big.bin"] = None  # type: ignore[assignment]
    ftp._remote_mtime = lambda _p: None  # type: ignore[method-assign]
    ftp.remote_md5 = lambda _p, max_bytes=0: None  # type: ignore[method-assign]
    skip, reason = ftp.should_skip_upload(local, "app/big.bin", None)
    assert skip is False
    assert reason == "large_unverified"


def test_present_manifest_subset_drops_missing() -> None:
    ftp = _FakeFtp()
    ftp._sizes["a"] = 1
    ftp._sizes["b"] = None
    subset = ftp.present_manifest_subset({"a": _fp(1, "a"), "b": _fp(2, "b")})
    assert list(subset) == ["a"]


def test_clear_remote_manifest() -> None:
    ftp = _FakeFtp()
    assert ftp.clear_remote_manifest("/") is True
    assert ftp.deleted


def test_local_path_for_remote(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    (stage / "app" / "schemas").mkdir(parents=True)
    f = stage / "app" / "schemas" / "case.py"
    f.write_text("x", encoding="utf-8")
    found = _local_path_for_remote(stage, "/", "app/schemas/case.py")
    assert found == f
    assert _local_path_for_remote(stage, "/", "nope.py") is None

    # remote_root=app with stage mirroring under root prefix
    nested = stage / "app" / "main.py"
    nested.write_text("y", encoding="utf-8")
    assert _local_path_for_remote(stage, "app", "app/main.py") == nested

    # remote_root=app with stage files relative to remote root
    flat_stage = tmp_path / "flat"
    flat_stage.mkdir()
    flat = flat_stage / "main.py"
    flat.write_text("z", encoding="utf-8")
    assert _local_path_for_remote(flat_stage, "app", "app/main.py") == flat


def test_recover_missing_uploads(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    stage = tmp_path / "stage"
    (stage / "app").mkdir(parents=True)
    local = stage / "app" / "missing.py"
    local.write_text("hello", encoding="utf-8")
    ftp = _FakeFtp()
    manifest = {
        "app/missing.py": _fp(size=5, md5="x"),
        "app/ghost.py": _fp(size=1, md5="y"),
    }
    n = _recover_missing_remote_files(
        ftp,
        stage=stage,
        remote_root="/",
        missing=["app/missing.py", "app/ghost.py"],
        manifest=manifest,
    )
    assert n == 1
    assert ftp.uploaded == ["app/missing.py"]
    assert ftp.stored_manifests
    out = capsys.readouterr().out
    assert "Recovering" in out or "recover" in out.lower()


def test_render_ftp_verify_advice_lists_files(
    capsys: pytest.CaptureFixture[str],
) -> None:
    render_ftp_verify_failure_advice(
        service_label="FastAPI Backend",
        service_key="api",
        missing=["app/a.py", "app/b.py"],
        mismatches=["app/c.py md5 local=1 remote=2"],
        cleaned=True,
        recovered=3,
    )
    text = capsys.readouterr().out
    assert "app/a.py" in text
    assert "--force" in text
    assert "clean" in text.lower() or "پاک" in text


def test_deploy_one_staging_failure_is_soft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from chabokan_ctl.ship import pipeline as pipe

    target = SimpleNamespace(
        key="web",
        label="React Frontend",
        service_name="example-web",
        ftp=SimpleNamespace(remote_root="/", skip_paths=(), preserve_prefixes=()),
    )

    def boom(_key: str) -> Path:
        raise RuntimeError("staging failed for web (exit 1):\nbuild error")

    monkeypatch.setattr(pipe, "stage_service", boom)
    result = pipe.deploy_one(target, client=SimpleNamespace())  # type: ignore[arg-type]
    assert result["ok"] is False
    assert result["skip_reason"] == "staging_failed"
    assert "staging failed" in result["error"]


def test_ftp_connect_tls_required_uses_verified_context_and_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_contexts: list[ssl.SSLContext | None] = []

    class _FailingTls(ftplib.FTP_TLS):
        def __init__(self, *args: object, context: ssl.SSLContext | None = None, **kwargs: object):
            captured_contexts.append(context)
            super().__init__(*args, context=context, **kwargs)  # type: ignore[arg-type]

        def connect(self, *args: object, **kwargs: object) -> str:
            raise OSError("tls handshake refused")

    monkeypatch.setenv("CHABOKAN_FTP_TLS", "required")
    monkeypatch.delenv("CHABOKAN_FTP_TLS_INSECURE", raising=False)
    target = FtpTarget(host="ftp.example", user="u", password="p")
    client = FtpSyncClient(target, retries=1)

    with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP_TLS", _FailingTls):
        with patch("chabokan_ctl.ftp.ftp_client.time.sleep"):
            with pytest.raises(RuntimeError, match="FTP connect failed"):
                client.connect()

    assert len(captured_contexts) == 1
    assert captured_contexts[0] is not None
    assert captured_contexts[0].verify_mode == ssl.CERT_REQUIRED


def test_ftp_connect_auto_warns_before_plaintext_fallback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    events: list[str] = []

    class _FailingTls(ftplib.FTP_TLS):
        def connect(self, *args: object, **kwargs: object) -> str:
            events.append("tls")
            raise ssl.SSLError("no explicit tls")

    class _PlainFtp:
        def connect(self, *args: object, **kwargs: object) -> str:
            events.append("plain")
            return "220 ok"

        def login(self, *args: object, **kwargs: object) -> str:
            return "230 ok"

        def set_pasv(self, *args: object, **kwargs: object) -> None:
            return None

    monkeypatch.setenv("CHABOKAN_FTP_TLS", "auto")
    monkeypatch.delenv("CHABOKAN_FTP_TLS_INSECURE", raising=False)
    client = FtpSyncClient(FtpTarget(host="ftp.example", user="u", password="p"), retries=1)

    with caplog.at_level(logging.WARNING, logger="chabokan_ctl.ftp.ftp_client"):
        with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP_TLS", _FailingTls):
            with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP", _PlainFtp):
                client.connect()

    assert events == ["tls", "plain"]
    assert "falling back to plaintext FTP" in caplog.text


def test_ftp_tls_insecure_opt_in_disables_cert_verification_with_warning(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    from chabokan_ctl.ftp.ftp_client import _build_ftp_tls_context

    monkeypatch.setenv("CHABOKAN_FTP_TLS_INSECURE", "1")
    with caplog.at_level(logging.WARNING, logger="chabokan_ctl.ftp.ftp_client"):
        ctx = _build_ftp_tls_context()

    assert ctx.check_hostname is False
    assert ctx.verify_mode == ssl.CERT_NONE
    assert "CHABOKAN_FTP_TLS_INSECURE" in caplog.text


def test_ftp_connect_auto_fails_closed_on_cert_verification_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class _UntrustedCertTls(ftplib.FTP_TLS):
        def connect(self, *args: object, **kwargs: object) -> str:
            events.append("tls_connect")
            return "220 ready"

        def auth(self) -> str:
            events.append("tls_auth")
            raise ssl.SSLCertVerificationError("certificate verify failed")

        def close(self) -> None:
            events.append("tls_close")

    class _UnexpectedPlain:
        def __init__(self, *args: object, **kwargs: object) -> None:
            events.append("plain_init")

    monkeypatch.setenv("CHABOKAN_FTP_TLS", "auto")
    monkeypatch.delenv("CHABOKAN_FTP_TLS_INSECURE", raising=False)
    client = FtpSyncClient(FtpTarget(host="ftp.example", user="u", password="p"), retries=2)

    with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP_TLS", _UntrustedCertTls):
        with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP", _UnexpectedPlain):
            with pytest.raises(RuntimeError, match="FTP TLS certificate verification failed"):
                client.connect()

    assert events == ["tls_connect", "tls_auth", "tls_close"]


def test_ftp_connect_auto_does_not_fallback_after_login_on_prot_p_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class _ProtPFailTls(ftplib.FTP_TLS):
        def connect(self, *args: object, **kwargs: object) -> str:
            events.append("tls_connect")
            return "220 ready"

        def auth(self) -> str:
            events.append("tls_auth")
            return "234 AUTH TLS OK"

        def login(self, *args: object, **kwargs: object) -> str:
            events.append("tls_login")
            return "230 logged in"

        def prot_p(self) -> str:
            events.append("tls_prot_p")
            raise ftplib.error_perm("536 PROT level unsupported")

        def close(self) -> None:
            events.append("tls_close")

    class _UnexpectedPlain:
        def __init__(self, *args: object, **kwargs: object) -> None:
            events.append("plain_init")

    monkeypatch.setenv("CHABOKAN_FTP_TLS", "auto")
    monkeypatch.delenv("CHABOKAN_FTP_TLS_INSECURE", raising=False)
    client = FtpSyncClient(FtpTarget(host="ftp.example", user="u", password="p"), retries=1)

    with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP_TLS", _ProtPFailTls):
        with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP", _UnexpectedPlain):
            with patch("chabokan_ctl.ftp.ftp_client.time.sleep"):
                with pytest.raises(RuntimeError, match="FTP connect failed"):
                    client.connect()

    assert events == ["tls_connect", "tls_auth", "tls_login", "tls_prot_p", "tls_close"]


def test_ftp_connect_required_closes_socket_on_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    events: list[str] = []

    class _AuthFailTls(ftplib.FTP_TLS):
        def connect(self, *args: object, **kwargs: object) -> str:
            events.append("connect")
            return "220 ready"

        def auth(self) -> str:
            events.append("auth")
            raise OSError("auth rejected")

        def close(self) -> None:
            events.append("close")

    monkeypatch.setenv("CHABOKAN_FTP_TLS", "required")
    monkeypatch.delenv("CHABOKAN_FTP_TLS_INSECURE", raising=False)
    client = FtpSyncClient(FtpTarget(host="ftp.example", user="u", password="p"), retries=1)

    with patch("chabokan_ctl.ftp.ftp_client.ftplib.FTP_TLS", _AuthFailTls):
        with patch("chabokan_ctl.ftp.ftp_client.time.sleep"):
            with pytest.raises(RuntimeError, match="FTP connect failed"):
                client.connect()

    assert events == ["connect", "auth", "close"]


def test_session_reuse_ftp_tls_forwards_control_session() -> None:
    from chabokan_ctl.ftp.ftp_client import _SessionReuseFTP_TLS

    sentinel_session = object()
    wrapped_data = MagicMock(spec=ssl.SSLSocket)
    raw_data = MagicMock(spec=socket.socket)
    ctrl_sock = MagicMock(spec=ssl.SSLSocket)
    ctrl_sock.session = sentinel_session
    ctx = MagicMock(spec=ssl.SSLContext)
    ctx.wrap_socket.return_value = wrapped_data

    ftp_tls = _SessionReuseFTP_TLS(context=ctx)
    ftp_tls._prot_p = True  # type: ignore[attr-defined]
    ftp_tls.host = "ftp.example"
    ftp_tls.sock = ctrl_sock

    with patch(
        "chabokan_ctl.ftp.ftp_client.ftplib.FTP.ntransfercmd",
        return_value=(raw_data, 128),
    ):
        conn, size = ftp_tls.ntransfercmd("LIST")

    assert conn is wrapped_data
    assert size == 128
    ctx.wrap_socket.assert_called_once_with(
        raw_data,
        server_hostname="ftp.example",
        session=sentinel_session,
    )
