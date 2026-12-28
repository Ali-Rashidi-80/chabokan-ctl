"""Tests for fast STAT -l parallel FTP indexing and UNIX line parsing."""

from __future__ import annotations

from chabokan_ctl.ftp.ftp_client import FtpSyncClient, _parse_unix_list_line


def test_parse_unix_list_line_variants() -> None:
    assert _parse_unix_list_line("213-Status follows:") is None
    assert _parse_unix_list_line("213 End of status") is None
    assert _parse_unix_list_line("total 32") is None
    assert _parse_unix_list_line("drwxrwxrwx    5 11550    11550        4096 Dec 10 18:42 .") is None
    assert _parse_unix_list_line("drwxrwxrwx    5 11550    11550        4096 Dec 10 18:42 ..") is None
    assert _parse_unix_list_line(
        "-rwxrwxrwx    1 11087    11087       23714 Dec 28 10:31 00-wait-for-backend.sh"
    ) == ("00-wait-for-backend.sh", False, 23714)
    assert _parse_unix_list_line(
        "drwxr-xr-x    2 11087    11087        4096 Dec 28 10:31 my assets"
    ) == ("my assets", True, None)
    assert _parse_unix_list_line(
        "lrwxrwxrwx    1 11087    11087          11 Dec 28 10:31 current -> release-1"
    ) == ("current", False, 11)


def test_build_remote_index_falls_back_to_stat_on_500_mlsd() -> None:
    ftp = object.__new__(FtpSyncClient)
    ftp._normalize_remote = lambda p: p.replace("\\", "/").lstrip("/")  # type: ignore[method-assign]
    ftp._is_preserved_path = lambda p, pref: any(p == x or p.startswith(f"{x}/") for x in pref)  # type: ignore[method-assign]
    ftp.target = None  # type: ignore[assignment]
    ftp.retries = 1

    class _FakeSock:
        def mlsd(self, _d: str):
            raise RuntimeError("500 Unknown command.")

        def sendcmd(self, cmd: str) -> str:
            if cmd == "STAT -l /":
                return "\n".join(
                    [
                        "213-Status follows:",
                        "drwxrwxrwx 2 1 1 4096 Dec 28 10:00 .",
                        "-rw-r--r-- 1 1 1 123 Dec 28 10:00 index.html",
                        "drwxr-xr-x 2 1 1 4096 Dec 28 10:00 logs",
                        "213 End",
                    ]
                )
            raise AssertionError(f"unexpected cmd: {cmd}")

    ftp._ftp = _FakeSock()  # type: ignore[assignment]
    idx = ftp.build_remote_index("/", preserve_prefixes=("logs",))
    assert list(idx.keys()) == ["index.html"]
    assert idx["index.html"].size == 123
    assert idx["index.html"].mtime is None
