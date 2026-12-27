"""Atomic safety matrix — one assertion cluster per critical invariant."""

from __future__ import annotations

from pathlib import Path

import pytest

from chabokan_ctl.cli.usage_assist import (
    build_usage_advice,
    is_usage_exception,
    prepare_argv,
)
from chabokan_ctl.core.config import (
    CRITICAL_API_PRESERVE_PREFIXES,
    _expand_preserve_for_root,
)
from chabokan_ctl.ftp.ftp_client import (
    HARD_PRESERVE_DIR_NAMES,
    FileFingerprint,
    FtpSyncClient,
    path_is_hard_preserved,
)
from chabokan_ctl.ship.pipeline import _local_path_for_remote

# ── A1: hard-preserve predicate ─────────────────────────────────────────────


@pytest.mark.parametrize(
    "path,expect",
    [
        ("app/static/uploads/x.pdf", True),
        ("static/uploads", True),
        ("app/logs/app.log", True),
        ("backups/b.sql", True),
        ("APP/LOGS/x", True),
        ("app/data/iran_locations.py", False),
        ("app/schemas/case.py", False),
        ("app/services/upload_helpers.py", False),
        ("app/logging_config.py", False),
    ],
)
def test_A1_hard_preserve_predicate(path: str, expect: bool) -> None:
    assert path_is_hard_preserved(path) is expect


def test_A1_hard_names_exact_set() -> None:
    assert HARD_PRESERVE_DIR_NAMES == frozenset({"uploads", "logs", "backups"})


# ── A2: DELE last-line defense ──────────────────────────────────────────────


def test_A2_ftp_delete_file_refuses_hard_paths() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp.retries = 1
    ftp._normalize_remote = lambda p: p.replace("\\", "/").lstrip("/")  # type: ignore[method-assign]
    deleted: list[str] = []

    class _Sock:
        def delete(self, path: str) -> None:
            deleted.append(path)

    ftp._ftp = _Sock()  # type: ignore[assignment]
    ftp._ftp_delete_file("app/static/uploads/secret.bin")
    ftp._ftp_delete_file("backups/x.sql")
    assert deleted == []


# ── A3: parent RMD fail-closed ──────────────────────────────────────────────


def test_A3_dir_has_hard_child_fail_closed_on_list_error() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp._normalize_remote = lambda p: p.replace("\\", "/").lstrip("/")  # type: ignore[method-assign]

    class _Sock:
        def mlsd(self, _d: str):
            raise OSError("boom")

        def nlst(self, _d: str):
            raise OSError("boom")

    ftp._ftp = _Sock()  # type: ignore[assignment]
    assert ftp._dir_has_hard_preserve_child("app/static") is True


def test_A3_dir_has_hard_child_detects_uploads() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp._normalize_remote = lambda p: p.replace("\\", "/").lstrip("/")  # type: ignore[method-assign]

    class _Sock:
        def mlsd(self, _d: str):
            return [("uploads", {"type": "dir"}), ("other.py", {"type": "file"})]

    ftp._ftp = _Sock()  # type: ignore[assignment]
    assert ftp._dir_has_hard_preserve_child("app/static") is True


# ── A4: skip never trusts ghost manifest ────────────────────────────────────


def test_A4_stale_manifest_missing_remote_not_skipped() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp._normalize_remote = lambda p: p  # type: ignore[method-assign]
    ftp._remote_size = lambda _p: None  # type: ignore[method-assign]
    local = FileFingerprint(size=1, mtime=1, md5="x")
    skip, reason = ftp.should_skip_upload(local, "app/a.py", {"app/a.py": {"md5": "x", "size": 1}})
    assert skip is False and reason == "missing_remote"


# ── A5: config always merges critical API paths ─────────────────────────────


def test_A5_critical_prefixes_always_include_data_dirs() -> None:
    text = " ".join(CRITICAL_API_PRESERVE_PREFIXES)
    for needle in ("uploads", "logs", "backups"):
        assert needle in text


def test_A5_expand_root_variants_atomic() -> None:
    out = _expand_preserve_for_root("app", ("static/uploads",))
    assert "static/uploads" in out and "app/static/uploads" in out


# ── A6: usage assist rewrite ────────────────────────────────────────────────


def test_A6_bare_clean_rewrites_exactly() -> None:
    r = prepare_argv(["ship", "all", "clean", "--preflight"])
    assert r.argv == ["ship", "all", "--clean", "--preflight"]


def test_A6_advice_panel_for_typo() -> None:
    a = build_usage_advice(
        ["ship", "all", "cleen"],
        message="Got unexpected extra argument(s) (cleen)",
    )
    assert any("--clean" in s for s in a.suggestions)


def test_A6_typer_vendored_usage_is_usage_exception() -> None:
    from typer._click.exceptions import UsageError

    assert is_usage_exception(UsageError("Got unexpected extra argument(s) (clean)"))


# ── A7: local↔remote path mapping for recovery ──────────────────────────────


def test_A7_local_path_for_remote_root_variants(tmp_path: Path) -> None:
    stage = tmp_path / "stage"
    (stage / "schemas").mkdir(parents=True)
    f = stage / "schemas" / "case.py"
    f.write_text("x", encoding="utf-8")
    assert _local_path_for_remote(stage, "app", "app/schemas/case.py") == f
    assert _local_path_for_remote(stage, "/", "schemas/case.py") == f


# ── A8: clean_remote_root simulation never deletes uploads ──────────────────


def test_A8_clean_simulation_skips_uploads_tree() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp.retries = 1
    ftp._normalize_remote = lambda p: p.replace("\\", "/").lstrip("/")  # type: ignore[method-assign]
    deleted: list[str] = []

    # Walk returns a code file + (incorrectly) an uploads file — delete must refuse uploads.
    ftp._walk_remote_tree = lambda *a, **k: (  # type: ignore[method-assign]
        ["app/main.py", "app/static/uploads/x.bin"],
        ["app/static", "app/static/uploads"],
    )
    ftp._dir_has_hard_preserve_child = lambda _d: True  # type: ignore[method-assign]

    class _Sock:
        def delete(self, path: str) -> None:
            deleted.append(path)

        def rmd(self, path: str) -> None:
            deleted.append(f"RMD:{path}")

    ftp._ftp = _Sock()  # type: ignore[assignment]

    n = ftp.clean_remote_root(preserve_prefixes=())
    assert "app/static/uploads/x.bin" not in deleted
    assert "RMD:app/static/uploads" not in deleted
    assert "app/main.py" in deleted
    assert n >= 1
