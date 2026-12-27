"""Orphan purge must not treat ``./path`` listings as missing from the stage."""

from __future__ import annotations

import pytest

from chabokan_ctl.ftp.ftp_client import (
    FtpSyncClient,
    OrphanPurgeAborted,
)


def test_normalize_remote_strips_dot_slash_segments() -> None:
    ftp = object.__new__(FtpSyncClient)
    assert ftp._normalize_remote("./alembic/env.py") == "alembic/env.py"
    assert ftp._normalize_remote("/alembic/env.py") == "alembic/env.py"
    assert ftp._normalize_remote(".\\alembic\\env.py") == "alembic/env.py"
    assert ftp._normalize_remote("alembic/./versions/x.py") == "alembic/versions/x.py"
    assert ftp._normalize_remote(".") == ""
    assert ftp._normalize_remote("/") == ""
    assert ftp._normalize_remote("./") == ""


def test_purge_orphans_matches_dot_prefixed_remote_listing() -> None:
    """Regression: walk(root or '.') produced ``./file`` while manifest has ``file``."""
    ftp = object.__new__(FtpSyncClient)
    ftp.retries = 1
    deleted: list[str] = []

    ftp._list_remote_files = lambda *a, **k: [  # type: ignore[method-assign]
        "./alembic/env.py",
        "./app/main.py",
        "./gone_for_real.py",
    ]
    ftp._ftp_delete_file = lambda p: deleted.append(p)  # type: ignore[method-assign]
    ftp._is_preserved_path = lambda *_a, **_k: False  # type: ignore[method-assign]
    ftp._manifest_remote_path = lambda *_a, **_k: ".chabokan-deploy-manifest.json"  # type: ignore[method-assign]

    expected = {
        "alembic/env.py",
        "app/main.py",
        ".chabokan-deploy-manifest.json",
    }
    removed = ftp.purge_orphans(expected, remote_root="/", preserve_prefixes=())
    assert removed == 1
    assert deleted == ["gone_for_real.py"]


def test_purge_orphans_aborts_mass_delete_path_mismatch() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp.retries = 1
    deleted: list[str] = []

    # Simulate the pre-fix bug: every remote path has a ``./`` that never matches.
    remote = [f"./f{i}.py" for i in range(40)]
    expected = {f"f{i}.py" for i in range(40)}
    # Intentionally use a broken normalizer so candidates stay mismatched.
    ftp._normalize_remote = lambda p: p.replace("\\", "/").lstrip("/")  # type: ignore[method-assign]
    ftp._list_remote_files = lambda *a, **k: remote  # type: ignore[method-assign]
    ftp._ftp_delete_file = lambda p: deleted.append(p)  # type: ignore[method-assign]
    ftp._is_preserved_path = lambda *_a, **_k: False  # type: ignore[method-assign]
    ftp._manifest_remote_path = lambda *_a, **_k: ".chabokan-deploy-manifest.json"  # type: ignore[method-assign]

    with pytest.raises(OrphanPurgeAborted) as excinfo:
        ftp.purge_orphans(expected, remote_root="/", preserve_prefixes=())
    assert excinfo.value.candidates >= 20
    assert deleted == []


def test_purge_orphans_allow_mass_delete_override() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp.retries = 1
    deleted: list[str] = []

    remote = [f"./old{i}.py" for i in range(25)]
    expected = {f"new{i}.py" for i in range(25)}
    ftp._list_remote_files = lambda *a, **k: remote  # type: ignore[method-assign]
    ftp._ftp_delete_file = lambda p: deleted.append(p)  # type: ignore[method-assign]
    ftp._is_preserved_path = lambda *_a, **_k: False  # type: ignore[method-assign]
    ftp._manifest_remote_path = lambda *_a, **_k: ".chabokan-deploy-manifest.json"  # type: ignore[method-assign]

    removed = ftp.purge_orphans(
        expected,
        remote_root="/",
        preserve_prefixes=(),
        allow_mass_delete=True,
    )
    assert removed == 25
    assert len(deleted) == 25
