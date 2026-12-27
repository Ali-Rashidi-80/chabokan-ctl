"""Critical remote dirs (uploads/logs/backups) must survive --clean always."""

from __future__ import annotations

from chabokan_ctl.core.config import (
    CRITICAL_API_PRESERVE_PREFIXES,
    _expand_preserve_for_root,
    build_service_targets,
)
from chabokan_ctl.ftp.ftp_client import (
    HARD_PRESERVE_DIR_NAMES,
    FtpSyncClient,
    path_is_hard_preserved,
)


def test_path_is_hard_preserved_uploads_logs_backups() -> None:
    assert path_is_hard_preserved("app/static/uploads/doc.pdf")
    assert path_is_hard_preserved("app/logs/app.log")
    assert path_is_hard_preserved("backups/x.sql.enc")
    assert path_is_hard_preserved("backups/x.sql.gz.enc")
    assert path_is_hard_preserved("UPLOADS/x")  # case-insensitive
    assert not path_is_hard_preserved("app/data/iran_locations.py")
    assert not path_is_hard_preserved("app/schemas/case.py")
    assert not path_is_hard_preserved("app/services/upload_helpers.py")


def test_hard_preserve_dir_names() -> None:
    assert HARD_PRESERVE_DIR_NAMES == frozenset({"uploads", "backups", "logs"})


def test_is_preserved_path_hard_even_without_config() -> None:
    ftp = object.__new__(FtpSyncClient)
    assert ftp._is_preserved_path("app/static/uploads/a.png", ()) is True
    assert ftp._is_preserved_path("app/main.py", ()) is False


def test_clean_should_keep_hard_paths_via_should_keep_logic() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp.retries = 1
    # Exercise the same predicates clean_remote_root uses
    assert path_is_hard_preserved("app/static/uploads/x")
    assert ftp._is_preserved_or_ancestor("app/static/uploads", ())
    assert ftp._is_preserved_or_ancestor("app/static", ("app/static/uploads",))


def test_expand_preserve_adds_remote_root_variants() -> None:
    out = _expand_preserve_for_root("app", ("static/uploads", "logs"))
    assert "static/uploads" in out
    assert "app/static/uploads" in out
    assert "logs" in out
    assert "app/logs" in out


def test_critical_api_prefixes_include_uploads() -> None:
    joined = " ".join(CRITICAL_API_PRESERVE_PREFIXES)
    assert "uploads" in joined
    assert "logs" in joined
    assert "backups" in joined


def test_rmtree_skips_hard_preserved_roots() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp._normalize_remote = lambda p: p.replace("\\", "/").lstrip("/")  # type: ignore[method-assign]
    # Early return before any FTP call — would explode if hard-preserve failed.
    ftp._rmtree("app/static/uploads")
    ftp._rmtree("backups")
    ftp._rmtree("app/logs")


def test_should_skip_no_manifest_requires_hash_for_small_files() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp.retries = 1
    local = type("FP", (), {"size": 10, "md5": "abc", "mtime": 1})()
    sizes = {"a.py": 10}
    hashes: dict[str, str | None] = {"a.py": "abc"}

    ftp._normalize_remote = lambda p: p  # type: ignore[method-assign]
    ftp._remote_size = lambda p: sizes.get(p)  # type: ignore[method-assign]
    ftp.remote_md5 = lambda p, max_bytes=0: hashes.get(p)  # type: ignore[method-assign]

    skip, reason = ftp.should_skip_upload(local, "a.py", None)  # type: ignore[arg-type]
    assert skip is True
    assert reason == "retr_md5"

    hashes["a.py"] = "other"
    skip, reason = ftp.should_skip_upload(local, "a.py", None)  # type: ignore[arg-type]
    assert skip is False
    assert reason == "hash_mismatch"


def test_build_service_targets_api_always_preserves_uploads(
    monkeypatch,
) -> None:
    monkeypatch.setattr(
        "chabokan_ctl.core.config.load_env_file",
        lambda path=None: {
            "CHABOKAN_API_TOKEN": "x",
            "CHABOKAN_API_FTP_HOST": "h",
            "CHABOKAN_API_FTP_USER": "u",
            "CHABOKAN_API_FTP_PASS": "p",
            "CHABOKAN_WEB_FTP_HOST": "h",
            "CHABOKAN_WEB_FTP_USER": "u",
            "CHABOKAN_WEB_FTP_PASS": "p",
        },
    )
    targets = build_service_targets()
    api = targets["api"]
    prefs = " ".join(api.ftp.preserve_prefixes).lower()
    assert "uploads" in prefs
    assert "logs" in prefs
    assert "backups" in prefs
