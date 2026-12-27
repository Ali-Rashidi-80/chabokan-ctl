"""Persistent file-log helpers (no network)."""

from __future__ import annotations

from pathlib import Path

from chabokan_ctl.logs.file_logs import concat_log_files, default_remote_log_dir
from chabokan_ctl.logs.logs_analysis import analyze_logs_predeploy


def test_default_remote_log_dir_api() -> None:
    class T:
        key = "api"

    assert default_remote_log_dir(T()) == "logs"  # type: ignore[arg-type]


def test_concat_rotations_oldest_first(tmp_path: Path) -> None:
    (tmp_path / "server.log.2").write_text("OLD2 ERROR: boom2\n", encoding="utf-8")
    (tmp_path / "server.log.1").write_text("OLD1 WARNING - slow\n", encoding="utf-8")
    (tmp_path / "server.log").write_text(
        "NEW Uvicorn running on http://0.0.0.0:8000\n", encoding="utf-8"
    )
    text = concat_log_files(
        [
            tmp_path / "server.log",
            tmp_path / "server.log.1",
            tmp_path / "server.log.2",
        ]
    )
    assert text.index("OLD2") < text.index("OLD1") < text.index("NEW")
    audit = analyze_logs_predeploy(text)
    assert audit.line_count >= 3
    assert any(i.severity == "error" for i in audit.issues) or any(
        "ERROR" in i.line for i in audit.issues
    )


def test_concat_respects_max_bytes(tmp_path: Path) -> None:
    big = tmp_path / "server.log"
    big.write_bytes(b"x" * 5000)
    text = concat_log_files([big], max_total_bytes=1000)
    assert len(text.encode("utf-8")) < 2000


def test_list_remote_files_skips_logs_by_default_but_allows_read_opt_out() -> None:
    from chabokan_ctl.ftp.ftp_client import FtpSyncClient

    ftp = object.__new__(FtpSyncClient)
    ftp._ftp = None

    class FakeFtp:
        def mlsd(self, directory: str):
            if directory == "logs":
                return [("server.log", {"type": "file"}), ("critical", {"type": "dir"})]
            if directory == "logs/critical":
                return [("issues.json", {"type": "file"})]
            return []

    ftp._ftp = FakeFtp()  # type: ignore[assignment]
    assert ftp.list_remote_files("logs") == []
    assert ftp.list_remote_files("logs", skip_hard_preserve=False) == [
        "logs/server.log",
        "logs/critical/issues.json",
    ]
