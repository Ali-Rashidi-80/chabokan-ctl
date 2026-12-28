from __future__ import annotations

import ftplib
import hashlib
import io
import json
import logging
import os
import socket
import ssl
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from ..core.config import FtpTarget

logger = logging.getLogger(__name__)

DEPLOY_MANIFEST_NAME = ".chabokan-deploy-manifest.json"
# v2 adds optional remote ``mtime`` (MDTM) so warm ships skip RETR when FTP
# object is unchanged since the last proven sync.
DEPLOY_MANIFEST_VERSION = 2
# When remote manifest lacks an entry but size matches, hash small files via RETR.
HASH_VERIFY_MAX_BYTES = 2 * 1024 * 1024
# Mass-delete guard: ≥20 candidates and ≥50% of expected stage files.
ORPHAN_MASS_DELETE_MIN = 20
# Parallel local MD5 workers when staging large trees.
LOCAL_HASH_WORKERS = min(8, (os.cpu_count() or 4))
# Parallel FTP RETR workers for cold hash checks (separate connections).
RETR_WORKERS = max(1, min(8, int(os.environ.get("CHABOKAN_FTP_RETR_WORKERS", "4") or "4")))
# Parallel control-socket workers for STAT -l indexing and batched MDTM (zero PASV sockets).
INDEX_WORKERS = max(1, min(8, int(os.environ.get("CHABOKAN_FTP_INDEX_WORKERS", "6") or "6")))


def _parse_unix_list_line(line: str) -> tuple[str, bool, int | None] | None:
    """Parse one `STAT -l` / `LIST` line into (name, is_dir, size_or_none)."""
    s = line.strip()
    if not s or s.startswith(("213-", "213 ", "total ")):
        return None
    parts = s.split(None, 8)
    if len(parts) < 9:
        return None
    perm = parts[0]
    if len(perm) < 10 or perm[0] not in "-dlcbps":
        return None
    name = parts[8]
    if perm[0] == "l" and " -> " in name:
        name = name.split(" -> ", 1)[0]
    if name in {".", ".."} or not name:
        return None
    is_dir = perm[0] == "d"
    size: int | None = None
    if not is_dir:
        try:
            size = int(parts[4])
        except ValueError:
            size = None
    return name, is_dir, size


class OrphanPurgeAborted(RuntimeError):
    """Raised when orphan purge would delete most of the staged tree (likely a path bug)."""

    def __init__(
        self,
        *,
        candidates: int,
        expected: int,
        sample: list[str] | None = None,
    ) -> None:
        self.candidates = candidates
        self.expected = expected
        self.sample = list(sample or [])
        sample_txt = ", ".join(self.sample[:3]) if self.sample else "(none)"
        super().__init__(
            f"orphan purge aborted: would delete {candidates}/{expected} staged files "
            f"(sample: {sample_txt}). Likely remote path mismatch — use --force clean "
            f"only if intentional, or fix path normalization."
        )


@dataclass
class UploadStats:
    files: int = 0
    bytes: int = 0
    skipped: int = 0
    orphans_removed: int = 0
    hash_verified: int = 0
    uploaded_paths: list[str] = field(default_factory=list)
    # Paths proven this session (RETR / upload / manifest+mtime) — verify skips RETR.
    proven_paths: list[str] = field(default_factory=list)
    skip_reasons: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class FileFingerprint:
    size: int
    mtime: int
    md5: str
    # Remote MDTM at proof time (stored in deploy manifest for warm-ship fast path).
    remote_mtime: int | None = None


@dataclass(frozen=True)
class RemoteIndexEntry:
    size: int | None
    mtime: int | None


@dataclass
class UploadPlan:
    upload: list[str] = field(default_factory=list)
    skip: list[str] = field(default_factory=list)
    missing_remote: list[str] = field(default_factory=list)


def local_fingerprint(path: Path) -> FileFingerprint:
    stat = path.stat()
    digest = hashlib.md5(usedforsecurity=False)
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return FileFingerprint(size=stat.st_size, mtime=int(stat.st_mtime), md5=digest.hexdigest())


def _parse_mlsd_mtime(raw: str | None) -> int | None:
    if not raw:
        return None
    token = raw.strip()
    if len(token) < 14 or not token[:14].isdigit():
        return None
    try:
        dt = datetime.strptime(token[:14], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
    except ValueError:
        return None
    return int(dt.timestamp())


def manifest_entry_mtime_fresh(entry: dict[str, object] | None, remote_mtime: int | None) -> bool:
    """True when stored proof mtime still matches the live remote object."""
    if not entry or remote_mtime is None:
        return False
    try:
        stored = entry.get("mtime")
        if stored is None:
            return False
        return abs(int(str(stored)) - int(remote_mtime)) <= 2
    except (TypeError, ValueError):
        return False


def fingerprints_match(
    local: FileFingerprint,
    remote_size: int | None,
    remote_mtime: int | None,
) -> bool:
    if remote_size is None:
        return False
    if local.size != remote_size:
        return False
    if remote_mtime is None:
        return False
    return abs(local.mtime - remote_mtime) <= 2


def manifest_entry_matches(local: FileFingerprint, entry: dict[str, object] | None) -> bool:
    if not entry:
        return False
    try:
        remote_md5 = str(entry.get("md5") or "")
        size_raw = entry.get("size")
        remote_size = int(size_raw) if isinstance(size_raw, int | float | str) else -1
    except (TypeError, ValueError):
        return False
    return remote_md5 == local.md5 and remote_size == local.size


# Directory name segments that must NEVER be deleted by --clean / orphan purge,
# regardless of caller preserve_prefixes. Matches path parts exactly (case-insensitive).
HARD_PRESERVE_DIR_NAMES = frozenset(
    {
        "uploads",
        "backups",
        "logs",
    }
)


def path_is_hard_preserved(remote_path: str) -> bool:
    """True when any path segment is a hard-preserved data directory."""
    parts = [p for p in remote_path.replace("\\", "/").strip("/").lower().split("/") if p]
    return any(part in HARD_PRESERVE_DIR_NAMES for part in parts)


# Never purge deploy-critical paths during orphan purge (incremental sync).
PROTECTED_REMOTE_BASENAMES = frozenset(
    {
        "Dockerfile",
        "PACKAGE.txt",
        "docker-entrypoint.sh",
        "requirements-prod.txt",
        "requirements.txt",
        "start.sh",
        "pip.conf",
        "alembic.ini",
        "nginx.conf",
        "package.json",
        "package-lock.json",
        "index.html",
        "vite.config.ts",
        "tsconfig.json",
        "postcss.config.mjs",
        "00-wait-for-backend.sh",
        "01-api-upstream-watch.sh",
        "chabok.json",
        ".dockerignore",
        "chabokan-stealth.env",
        "main.py",
        "pnpm-lock.yaml",
        "Cargo.toml",
        "Cargo.lock",
        "pyproject.toml",
    }
)


_STDLIB_FTP_TLS = ftplib.FTP_TLS


class _SessionReuseFTP_TLS(ftplib.FTP_TLS):
    """FTP_TLS subclass reusing the control-channel TLS session for PROT P data sockets."""

    def ntransfercmd(
        self, cmd: str, rest: int | str | None = None
    ) -> tuple[socket.socket, int | None]:
        conn, size = ftplib.FTP.ntransfercmd(self, cmd, rest)
        if getattr(self, "_prot_p", False):
            session = self.sock.session if isinstance(self.sock, ssl.SSLSocket) else None
            conn = self.context.wrap_socket(conn, server_hostname=self.host, session=session)
        return conn, size


def _new_ftp_tls(context: ssl.SSLContext) -> ftplib.FTP_TLS:
    # Preserve monkeypatching of ftplib.FTP_TLS in unit tests while defaulting to session reuse.
    if ftplib.FTP_TLS is _STDLIB_FTP_TLS:
        return _SessionReuseFTP_TLS(context=context)
    return ftplib.FTP_TLS(context=context)


def _safe_close_ftp(ftp: ftplib.FTP | None) -> None:
    if ftp is None:
        return
    try:
        ftp.close()
    except Exception as exc:
        logger.debug("Ignoring FTP close error: %s", exc)


def _build_ftp_tls_context() -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if os.environ.get("CHABOKAN_FTP_TLS_INSECURE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }:
        logger.warning(
            "CHABOKAN_FTP_TLS_INSECURE enabled; disabling FTPS certificate verification."
        )
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _connect_tls_control(host: str, port: int = 21) -> ftplib.FTP_TLS:
    ftp_tls = _new_ftp_tls(_build_ftp_tls_context())
    try:
        ftp_tls.connect(host, port, timeout=120)
        ftp_tls.auth()
    except Exception:
        _safe_close_ftp(ftp_tls)
        raise
    return ftp_tls


def _login_and_prot_p(ftp_tls: ftplib.FTP_TLS, user: str, password: str) -> ftplib.FTP_TLS:
    try:
        ftp_tls.login(user, password)
        ftp_tls.prot_p()
    except Exception:
        _safe_close_ftp(ftp_tls)
        raise
    return ftp_tls


def _connect_plain_ftp(host: str, user: str, password: str, port: int = 21) -> ftplib.FTP:
    ftp = ftplib.FTP()
    try:
        ftp.connect(host, port, timeout=120)
        ftp.login(user, password)
    except Exception:
        _safe_close_ftp(ftp)
        raise
    return ftp


class FtpSyncClient:
    def __init__(self, target: FtpTarget, retries: int = 3) -> None:
        self.target = target
        self.retries = retries
        self._ftp: ftplib.FTP | None = None
        self._ensured_dirs: set[str] = set()

    def __enter__(self) -> FtpSyncClient:
        self.connect()
        return self

    def __exit__(self, *args: object) -> None:
        self.close()

    def connect(self) -> None:
        from ..core.project_config import _validate_ftp_tls

        proto = (getattr(self.target, "protocol", "ftp") or "ftp").strip().lower()
        if proto == "sftp":
            raise ValueError(
                "SFTP is not supported on Chabokan PaaS (SSH/SFTP port 22 is closed); "
                "use protocol='ftp' (or 'ftps' when AUTH TLS is supported)."
            )
        port = int(getattr(self.target, "port", 21) or 21)
        last_err: Exception | None = None
        env_tls = _validate_ftp_tls(
            os.environ.get("CHABOKAN_FTP_TLS", ""),
            service_key="env:CHABOKAN_FTP_TLS",
        )
        target_tls = (getattr(self.target, "tls_mode", "") or "").strip().lower()
        if proto == "ftps":
            if env_tls in {"off", "false", "0", "no"}:
                raise ValueError(
                    "ftp_protocol='ftps' requires TLS and cannot be downgraded by "
                    "CHABOKAN_FTP_TLS=off."
                )
            use_tls = env_tls or target_tls or "required"
        else:
            use_tls = env_tls or target_tls or "auto"
        for attempt in range(1, self.retries + 1):
            try:
                ftp: ftplib.FTP
                if use_tls in {"1", "true", "yes", "on", "required"}:
                    ftp_tls = _connect_tls_control(self.target.host, port=port)
                    ftp = _login_and_prot_p(ftp_tls, self.target.user, self.target.password)
                elif use_tls == "auto":
                    try:
                        ftp_tls = _connect_tls_control(self.target.host, port=port)
                    except ssl.SSLCertVerificationError:
                        raise
                    except Exception as tls_exc:
                        logger.warning(
                            "FTPS unavailable on %s:%s (%s); falling back to plaintext FTP "
                            "(set CHABOKAN_FTP_TLS=required to fail closed).",
                            self.target.host,
                            port,
                            tls_exc,
                        )
                        ftp = _connect_plain_ftp(
                            self.target.host, self.target.user, self.target.password, port=port
                        )
                    else:
                        ftp = _login_and_prot_p(ftp_tls, self.target.user, self.target.password)
                else:
                    ftp = _connect_plain_ftp(
                        self.target.host, self.target.user, self.target.password, port=port
                    )
                try:
                    ftp.set_pasv(True)
                    ftp.encoding = "utf-8"
                    try:
                        ftp.sendcmd("OPTS UTF8 ON")
                    except Exception as utf8_exc:
                        logger.debug("OPTS UTF8 ON skipped (%s): %s", self.target.host, utf8_exc)
                except Exception:
                    _safe_close_ftp(ftp)
                    raise
                self._ftp = ftp
                # Fresh control connection — dir cache may be stale after reconnect.
                self._ensured_dirs.clear()
                return
            except ssl.SSLCertVerificationError as exc:
                raise RuntimeError(
                    f"FTP TLS certificate verification failed ({self.target.host}): {exc}"
                ) from exc
            except Exception as exc:
                last_err = exc
                time.sleep(min(attempt * 2, 6))
        raise RuntimeError(f"FTP connect failed ({self.target.host}): {last_err}") from last_err

    def close(self) -> None:
        if self._ftp:
            try:
                self._ftp.quit()
            except Exception:
                try:
                    self._ftp.close()
                except Exception as exc:
                    logger.debug("Failed to cleanly close FTP connection: %s", exc)
            self._ftp = None

    @property
    def ftp(self) -> ftplib.FTP:
        if not self._ftp:
            raise RuntimeError("FTP not connected")
        return self._ftp

    def test_list(self) -> list[str]:
        return self.ftp.nlst()

    def list_remote_files(
        self,
        remote_root: str = "/",
        *,
        preserve_prefixes: tuple[str, ...] = (),
        skip_hard_preserve: bool = True,
    ) -> list[str]:
        """Public listing of remote files under ``remote_root``."""
        return self._list_remote_files(
            remote_root,
            preserve_prefixes=preserve_prefixes,
            skip_hard_preserve=skip_hard_preserve,
        )

    def download_bytes(self, remote_path: str, *, max_bytes: int | None = None) -> bytes | None:
        """Download a single remote file (None if missing / over max_bytes)."""
        return self._download_bytes(remote_path, max_bytes=max_bytes)

    def download_tree(
        self,
        remote_prefix: str,
        local_dir: Path,
        *,
        name_globs: tuple[str, ...] | None = None,
        max_file_bytes: int | None = 32 * 1024 * 1024,
        on_file: Callable[[str, Path, bool], None] | None = None,
    ) -> list[Path]:
        """Download files under ``remote_prefix`` into ``local_dir``.

        ``name_globs`` filters by basename (fnmatch), e.g. ``("*.log", "*.log.*")``.
        Returns local paths successfully written.
        """
        import fnmatch

        prefix = self._normalize_remote(remote_prefix).rstrip("/")
        local_dir.mkdir(parents=True, exist_ok=True)
        # Walk without preserve-skip so we can fetch log dirs that are preserved
        # from orphan purge (preserve skips walking during purge only).
        files, _dirs = self._walk_remote_tree(
            prefix or "/",
            preserve_prefixes=(),
            skip_hard_preserve=False,
        )
        saved: list[Path] = []
        for remote in files:
            norm = self._normalize_remote(remote)
            if prefix and not (norm == prefix or norm.startswith(f"{prefix}/")):
                continue
            base = norm.rsplit("/", 1)[-1]
            if name_globs and not any(fnmatch.fnmatch(base, g) for g in name_globs):
                continue
            rel = norm[len(prefix) + 1 :] if prefix and norm.startswith(f"{prefix}/") else base
            dest = local_dir / rel.replace("/", os.sep)
            dest.parent.mkdir(parents=True, exist_ok=True)
            payload = self._download_bytes(norm, max_bytes=max_file_bytes)
            ok = payload is not None
            if ok and payload is not None:
                dest.write_bytes(payload)
                saved.append(dest)
            if on_file:
                on_file(norm, dest, ok)
        return saved

    def _ensure_remote_dir(self, remote_dir: str) -> None:
        remote_dir = remote_dir.replace("\\", "/").strip("/")
        if not remote_dir:
            return
        if remote_dir in self._ensured_dirs:
            return
        parts = remote_dir.split("/")
        path = ""
        for part in parts:
            path = f"{path}/{part}" if path else part
            if path in self._ensured_dirs:
                continue
            try:
                self.ftp.cwd(f"/{path}")
            except ftplib.error_perm:
                self.ftp.mkd(f"/{path}")
                self.ftp.cwd(f"/{path}")
            self._ensured_dirs.add(path)
        self.ftp.cwd("/")
        self._ensured_dirs.add(remote_dir)

    def _normalize_remote(self, remote_path: str) -> str:
        """Canonical relative FTP path (no leading ``/``, no ``./`` segments).

        ``_walk_remote_tree`` starts at ``.`` when ``remote_root`` is ``/``, so
        listings historically became ``./alembic/env.py`` while the local
        manifest uses ``alembic/env.py``. Without collapsing ``.`` segments,
        orphan purge treats nearly every remote file as missing from the stage
        and deletes them — then verify recovers the same files (slow no-op).
        """
        path = remote_path.replace("\\", "/").strip()
        parts: list[str] = []
        for part in path.split("/"):
            if not part or part == ".":
                continue
            # Deploy trees must not contain ``..``; drop it rather than escape root.
            if part == "..":
                if parts:
                    parts.pop()
                continue
            parts.append(part)
        return "/".join(parts)

    def _manifest_remote_path(self, remote_root: str) -> str:
        root = self._normalize_remote(remote_root).rstrip("/")
        if root:
            return f"{root}/{DEPLOY_MANIFEST_NAME}"
        return DEPLOY_MANIFEST_NAME

    def _remote_size(self, remote_path: str) -> int | None:
        try:
            return self.ftp.size(self._normalize_remote(remote_path))
        except Exception:
            return None

    def _remote_mtime(self, remote_path: str) -> int | None:
        try:
            response = self.ftp.sendcmd(f"MDTM {self._normalize_remote(remote_path)}")
        except Exception:
            return None
        token = response.split()[-1]
        if len(token) < 14 or not token[:14].isdigit():
            return None
        try:
            dt = datetime.strptime(token[:14], "%Y%m%d%H%M%S").replace(tzinfo=UTC)
        except ValueError:
            return None
        return int(dt.timestamp())

    def _download_bytes(
        self,
        remote_path: str,
        *,
        max_bytes: int | None = None,
        known_size: int | None = None,
    ) -> bytes | None:
        remote_path = self._normalize_remote(remote_path)
        # Prefer MLSD/index size — avoids an extra SIZE RTT before every RETR.
        size = known_size if known_size is not None else self._remote_size(remote_path)
        if known_size is None and size is None:
            return None
        if max_bytes is not None and size is not None and size > max_bytes:
            return None
        buffer = io.BytesIO()
        try:
            self.ftp.retrbinary(f"RETR {remote_path}", buffer.write, blocksize=64 * 1024)
        except Exception:
            return None
        data = buffer.getvalue()
        if max_bytes is not None and len(data) > max_bytes:
            return None
        return data

    def remote_md5(
        self,
        remote_path: str,
        *,
        max_bytes: int = HASH_VERIFY_MAX_BYTES,
        known_size: int | None = None,
    ) -> str | None:
        payload = self._download_bytes(remote_path, max_bytes=max_bytes, known_size=known_size)
        if payload is None:
            return None
        return hashlib.md5(payload, usedforsecurity=False).hexdigest()

    def fetch_remote_manifest(self, remote_root: str = "/") -> dict[str, dict[str, object]]:
        manifest_path = self._manifest_remote_path(remote_root)
        payload = self._download_bytes(manifest_path, max_bytes=32 * 1024 * 1024)
        if payload is None:
            return {}
        try:
            data = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return {}
        if not isinstance(data, dict):
            return {}
        files = data.get("files")
        if not isinstance(files, dict):
            return {}
        out: dict[str, dict[str, object]] = {}
        for key, value in files.items():
            if isinstance(key, str) and isinstance(value, dict):
                out[self._normalize_remote(key)] = value
        return out

    def clear_remote_manifest(self, remote_root: str = "/") -> bool:
        """Delete the deploy manifest so skip logic cannot trust ghost entries."""
        manifest_path = self._manifest_remote_path(remote_root)
        try:
            self._ftp_delete_file(manifest_path)
            return True
        except Exception:
            return False

    def present_manifest_subset(
        self,
        manifest: dict[str, FileFingerprint],
        *,
        remote_index: dict[str, RemoteIndexEntry] | None = None,
    ) -> dict[str, FileFingerprint]:
        """Keep only entries whose remote object currently exists."""
        if remote_index is not None:
            return {
                path: fp
                for path, fp in manifest.items()
                if (ent := remote_index.get(path)) is not None and ent.size is not None
            }
        return {path: fp for path, fp in manifest.items() if self._remote_size(path) is not None}

    def store_remote_manifest(
        self,
        manifest: dict[str, FileFingerprint],
        remote_root: str = "/",
    ) -> None:
        manifest_path = self._manifest_remote_path(remote_root)
        files_payload: dict[str, dict[str, object]] = {}
        for path, fp in sorted(manifest.items()):
            entry: dict[str, object] = {"md5": fp.md5, "size": fp.size}
            if fp.remote_mtime is not None:
                entry["mtime"] = int(fp.remote_mtime)
            files_payload[path] = entry
        payload = {
            "version": DEPLOY_MANIFEST_VERSION,
            "generated_at": datetime.now(UTC).isoformat(),
            "files": files_payload,
        }
        remote_dir = os.path.dirname(manifest_path).strip("/")
        self._ensure_remote_dir(remote_dir)
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        for attempt in range(1, self.retries + 1):
            try:
                self.ftp.storbinary(f"STOR {manifest_path}", io.BytesIO(data), blocksize=64 * 1024)
                return
            except Exception:
                if attempt >= self.retries:
                    raise
                self.connect()
                time.sleep(attempt)

    def _build_remote_index_stat_parallel(
        self,
        root: str,
        preserve: tuple[str, ...],
        *,
        workers: int = INDEX_WORKERS,
    ) -> dict[str, RemoteIndexEntry] | None:
        """Fast control-socket BFS via `STAT -l` (zero PASV data sockets).

        On vsFTPd 3.0.5 (Chabokan), `MLSD` returns 500 while `STAT -l` runs
        ~16x faster per directory than `LIST` and ~100x faster than `NLST+SIZE+MDTM`.
        Returns None if `STAT -l` is unsupported so caller falls back cleanly.
        """
        import queue as _queue
        import threading as _threading

        use_abs = (root or "/").startswith("/")
        start_dir = root or "/"
        if use_abs and not start_dir.startswith("/"):
            start_dir = f"/{start_dir}"
        # Probe single STAT -l first on the existing control socket.
        try:
            probe_resp = self.ftp.sendcmd(f"STAT -l {start_dir}")
        except Exception:
            return None
        if not any(_parse_unix_list_line(ln) is not None for ln in probe_resp.splitlines()):
            # Empty dir or non-POSIX STAT response — confirm it actually returned 213.
            if not probe_resp.lstrip().startswith("213"):
                return None

        index: dict[str, RemoteIndexEntry] = {}
        dir_q: _queue.Queue[str] = _queue.Queue()
        visited: set[str] = {self._normalize_remote(start_dir) or "/"}
        lock = _threading.Lock()
        pending = 0
        stat_failed = False

        def _ingest(cur_dir: str, resp: str) -> None:
            nonlocal pending
            for ln in resp.splitlines():
                parsed = _parse_unix_list_line(ln)
                if parsed is None:
                    continue
                name, is_dir, size = parsed
                child = f"{cur_dir.rstrip('/')}/{name}" if cur_dir != "/" else f"/{name}"
                norm = self._normalize_remote(child)
                if self._is_preserved_path(norm, preserve):
                    continue
                if is_dir:
                    if norm not in visited:
                        visited.add(norm)
                        dir_q.put(f"/{norm}" if use_abs and not norm.startswith("/") else norm)
                        pending += 1
                else:
                    index[norm] = RemoteIndexEntry(size=size, mtime=None)

        with lock:
            _ingest(start_dir, probe_resp)

        if pending == 0:
            return index

        worker_n = max(1, min(workers, pending))
        extra_conns: list[FtpSyncClient] = []
        for _ in range(max(0, worker_n - 1)):
            c = FtpSyncClient(self.target, retries=self.retries)
            try:
                c.connect()
                extra_conns.append(c)
            except Exception as exc:
                logger.debug("STAT -l pool open stopped at %d/%d: %s", 1 + len(extra_conns), worker_n, exc)
                break
        conns: list[FtpSyncClient] = [self, *extra_conns]
        conn_pool: _queue.Queue[FtpSyncClient] = _queue.Queue()
        for c in conns:
            conn_pool.put(c)

        def _worker() -> None:
            nonlocal pending, stat_failed
            while True:
                with lock:
                    if pending == 0 or stat_failed:
                        return
                try:
                    d = dir_q.get(timeout=0.05)
                except _queue.Empty:
                    continue
                client = conn_pool.get()
                try:
                    resp = client.ftp.sendcmd(f"STAT -l {d}")
                    with lock:
                        _ingest(d, resp)
                except Exception as exc:
                    msg = str(exc)
                    if msg.startswith(("500", "502", "504")):
                        with lock:
                            stat_failed = True
                    else:
                        logger.debug("STAT -l skipped %s: %s", d, exc)
                finally:
                    conn_pool.put(client)
                    with lock:
                        pending -= 1

        try:
            with ThreadPoolExecutor(max_workers=len(conns)) as ex:
                futs = [ex.submit(_worker) for _ in range(len(conns))]
                for fut in as_completed(futs):
                    fut.result()
        finally:
            for c in extra_conns:
                try:
                    c.close()
                except Exception:
                    pass
        return None if stat_failed else index

    def parallel_remote_mdtm(
        self,
        remote_paths: list[str],
        *,
        workers: int = INDEX_WORKERS,
    ) -> dict[str, int | None]:
        """Batch-fetch exact second-level MDTM over pooled control sockets."""
        paths = [self._normalize_remote(p) for p in remote_paths]
        if not paths:
            return {}
        if len(paths) == 1:
            return {paths[0]: self._remote_mtime(paths[0])}
        worker_n = max(1, min(workers, len(paths)))
        chunks: list[list[str]] = [[] for _ in range(worker_n)]
        for i, p in enumerate(paths):
            chunks[i % worker_n].append(p)
        target = self.target
        retries = self.retries
        out: dict[str, int | None] = {}

        def _worker(chunk: list[str]) -> dict[str, int | None]:
            local_out: dict[str, int | None] = {}
            client = FtpSyncClient(target, retries=retries)
            try:
                client.connect()
                for p in chunk:
                    local_out[p] = client._remote_mtime(p)
            finally:
                client.close()
            return local_out

        try:
            with ThreadPoolExecutor(max_workers=worker_n) as pool:
                futs = [pool.submit(_worker, c) for c in chunks if c]
                for fut in as_completed(futs):
                    out.update(fut.result())
            return out
        except Exception as exc:
            logger.warning("Parallel MDTM (%d workers) failed (%s); falling back sequentially.", worker_n, exc)
            return {p: self._remote_mtime(p) for p in paths}

    def build_remote_index(
        self,
        remote_root: str = "/",
        *,
        preserve_prefixes: tuple[str, ...] = (),
    ) -> dict[str, RemoteIndexEntry]:
        """One fast walk → size/mtime map (`MLSD`, else parallel `STAT -l`, else `NLST`)."""
        root = self._normalize_remote(remote_root).rstrip("/")
        preserve = tuple(self._normalize_remote(p).rstrip("/") for p in preserve_prefixes)
        index: dict[str, RemoteIndexEntry] = {}
        mlsd_unsupported = False

        def walk(directory: str) -> None:
            nonlocal mlsd_unsupported
            norm_dir = self._normalize_remote(directory)
            if self._is_preserved_path(norm_dir, preserve):
                return
            if not mlsd_unsupported:
                try:
                    entries = list(self.ftp.mlsd(directory))
                except Exception as exc:
                    if str(exc).startswith(("500", "502", "504")):
                        mlsd_unsupported = True
                    else:
                        entries = None  # type: ignore[assignment]
                else:
                    for name, facts in entries:
                        if name in {".", ".."}:
                            continue
                        path = f"{directory.rstrip('/')}/{name}" if directory else name
                        norm = self._normalize_remote(path)
                        if self._is_preserved_path(norm, preserve):
                            continue
                        entry_type = (facts.get("type") or "file").lower()
                        if entry_type == "dir":
                            walk(norm)
                            continue
                        size_raw = facts.get("size")
                        try:
                            size = int(size_raw) if size_raw is not None else None
                        except (TypeError, ValueError):
                            size = None
                        mtime = _parse_mlsd_mtime(facts.get("modify"))
                        index[norm] = RemoteIndexEntry(size=size, mtime=mtime)
                    return
            if mlsd_unsupported:
                return
            # Transient single-dir MLSD error fallback: NLST + SIZE/MDTM.
            try:
                names = list(self.ftp.nlst(directory))
            except Exception:
                return
            for name in names:
                base = name.rsplit("/", 1)[-1]
                if base in {".", ".."}:
                    continue
                child = f"{directory.rstrip('/')}/{base}" if directory else base
                child_norm = self._normalize_remote(child)
                if self._is_preserved_path(child_norm, preserve):
                    continue
                size = self._remote_size(child_norm)
                if size is None:
                    walk(child_norm)
                else:
                    index[child_norm] = RemoteIndexEntry(
                        size=size, mtime=self._remote_mtime(child_norm)
                    )

        walk(root or ".")
        if mlsd_unsupported:
            stat_root = (f"/{root}" if remote_root.startswith("/") and root else (root or (remote_root if remote_root.startswith("/") else ".")))
            fast = self._build_remote_index_stat_parallel(stat_root, preserve)
            if fast is not None:
                index = fast
            else:
                def walk_nlst(directory: str) -> None:
                    norm_dir = self._normalize_remote(directory)
                    if self._is_preserved_path(norm_dir, preserve):
                        return
                    try:
                        names = list(self.ftp.nlst(directory))
                    except Exception:
                        return
                    for name in names:
                        base = name.rsplit("/", 1)[-1]
                        if base in {".", ".."}:
                            continue
                        child = f"{directory.rstrip('/')}/{base}" if directory else base
                        child_norm = self._normalize_remote(child)
                        if self._is_preserved_path(child_norm, preserve):
                            continue
                        size = self._remote_size(child_norm)
                        if size is None:
                            walk_nlst(child_norm)
                        else:
                            index[child_norm] = RemoteIndexEntry(
                                size=size, mtime=self._remote_mtime(child_norm)
                            )
                walk_nlst(root or ".")
        if root:
            prefix = f"{root}/"
            index = {p: meta for p, meta in index.items() if p == root or p.startswith(prefix)}
        return index

    def should_skip_upload(
        self,
        local_fp: FileFingerprint,
        remote_path: str,
        remote_manifest: dict[str, dict[str, object]] | None,
        *,
        force: bool = False,
        remote_index: dict[str, RemoteIndexEntry] | None = None,
    ) -> tuple[bool, str]:
        """Decide whether remote already has the same bytes.

        Correctness rules (no fake skip):
        1. Confirm remote object exists (SIZE / index).
        2. Size mismatch → upload.
        3. Manifest claims a *different* hash → upload (no RETR).
        4. Manifest matches **and** stored remote ``mtime`` still equals live
           MDTM/MLSD modify → skip (object unchanged since last proof).
        5. Manifest matches + size matches but no stored mtime yet → skip and
           stamp MLSD mtime (``manifest_stamp``). Safe because we only persist
           md5 after RETR/upload; size agreement + unchanged FTP object is enough
           to avoid re-downloading the whole tree every ship.
        6. Otherwise RETR-hash (or size+mtime for oversized files).
        """
        action, reason = self.classify_upload(
            local_fp,
            remote_path,
            remote_manifest,
            force=force,
            remote_index=remote_index,
        )
        if action == "skip":
            return True, reason
        if action == "upload":
            return False, reason
        # action == "retr" — prove now (caller may batch this instead).
        norm = self._normalize_remote(remote_path)
        indexed = remote_index.get(norm) if remote_index is not None else None
        remote_mtime = indexed.mtime if indexed else None
        remote_hash = self.remote_md5(norm)
        if remote_hash == local_fp.md5:
            return True, "retr_md5"
        if remote_hash is None and local_fp.size > HASH_VERIFY_MAX_BYTES:
            if remote_mtime is None:
                remote_mtime = self._remote_mtime(norm)
            if remote_mtime is not None and abs(int(local_fp.mtime) - int(remote_mtime)) <= 2:
                return True, "legacy_size_mtime"
            return False, "large_unverified"
        return False, "hash_mismatch"

    def classify_upload(
        self,
        local_fp: FileFingerprint,
        remote_path: str,
        remote_manifest: dict[str, dict[str, object]] | None,
        *,
        force: bool = False,
        remote_index: dict[str, RemoteIndexEntry] | None = None,
    ) -> tuple[str, str]:
        """Cheap classify: ``skip`` | ``upload`` | ``retr`` — never downloads."""
        if force:
            return "upload", "force"
        norm = self._normalize_remote(remote_path)
        indexed = remote_index.get(norm) if remote_index is not None else None
        if indexed is not None:
            remote_size = indexed.size
            remote_mtime = indexed.mtime
        else:
            remote_size = self._remote_size(norm)
            remote_mtime = None
        if remote_size is None:
            return "upload", "missing_remote"
        if remote_size != local_fp.size:
            return "upload", "size_mismatch"
        entry = remote_manifest.get(norm) if remote_manifest is not None else None
        if entry and not manifest_entry_matches(local_fp, entry):
            return "upload", "manifest_mismatch"
        if entry and manifest_entry_matches(local_fp, entry):
            if entry.get("mtime") is not None:
                if remote_mtime is None:
                    remote_mtime = self._remote_mtime(norm)
                if manifest_entry_mtime_fresh(entry, remote_mtime):
                    return "skip", "manifest_mtime"
                # Size+md5 claim match but FTP mtime moved → re-prove.
                return "retr", "mtime_drift"
            # Proven md5 already in manifest; size still matches — stamp mtime.
            return "skip", "manifest_stamp"
        if local_fp.size > HASH_VERIFY_MAX_BYTES:
            return "retr", "large_check"
        return "retr", "need_hash"

    def parallel_remote_md5(
        self,
        remote_paths: list[str],
        *,
        workers: int = RETR_WORKERS,
        known_sizes: dict[str, int | None] | None = None,
    ) -> dict[str, str | None]:
        """RETR-hash many files using separate FTP connections."""
        paths = [self._normalize_remote(p) for p in remote_paths]
        if not paths:
            return {}
        sizes = known_sizes or {}
        if len(paths) == 1:
            p0 = paths[0]
            return {p0: self.remote_md5(p0, known_size=sizes.get(p0))}
        worker_n = max(1, min(workers, len(paths)))
        chunks: list[list[str]] = [[] for _ in range(worker_n)]
        for i, path in enumerate(paths):
            chunks[i % worker_n].append(path)
        target = self.target
        retries = self.retries
        out: dict[str, str | None] = {}

        def _worker(chunk: list[str]) -> dict[str, str | None]:
            local_out: dict[str, str | None] = {}
            client = FtpSyncClient(target, retries=retries)
            try:
                client.connect()
                for path in chunk:
                    local_out[path] = client.remote_md5(path, known_size=sizes.get(path))
            finally:
                client.close()
            return local_out

        try:
            with ThreadPoolExecutor(max_workers=worker_n) as pool:
                futs = [pool.submit(_worker, c) for c in chunks if c]
                for fut in as_completed(futs):
                    out.update(fut.result())
            return out
        except Exception as exc:
            logger.warning(
                "Parallel FTP RETR (%d workers) failed (%s); falling back to single control connection.",
                worker_n,
                exc,
            )
            return {p: self.remote_md5(p, known_size=sizes.get(p)) for p in paths}

    def plan_uploads(
        self,
        manifest: dict[str, FileFingerprint],
        *,
        force: bool = False,
        remote_manifest: dict[str, dict[str, object]] | None = None,
    ) -> UploadPlan:
        plan = UploadPlan()
        for remote_path, local_fp in sorted(manifest.items()):
            skip, _reason = self.should_skip_upload(
                local_fp,
                remote_path,
                remote_manifest,
                force=force,
            )
            if skip:
                plan.skip.append(remote_path)
            else:
                remote_size = self._remote_size(remote_path)
                if remote_size is None:
                    plan.missing_remote.append(remote_path)
                plan.upload.append(remote_path)
        return plan

    def upload_file(
        self,
        local_path: Path,
        remote_path: str,
        *,
        skip_existing: bool = True,
        local_fp: FileFingerprint | None = None,
        remote_manifest: dict[str, dict[str, object]] | None = None,
        force: bool = False,
        remote_index: dict[str, RemoteIndexEntry] | None = None,
    ) -> bool:
        uploaded, _reason = self.upload_file_with_reason(
            local_path,
            remote_path,
            skip_existing=skip_existing,
            local_fp=local_fp,
            remote_manifest=remote_manifest,
            force=force,
            remote_index=remote_index,
        )
        return uploaded

    def upload_file_with_reason(
        self,
        local_path: Path,
        remote_path: str,
        *,
        skip_existing: bool = True,
        local_fp: FileFingerprint | None = None,
        remote_manifest: dict[str, dict[str, object]] | None = None,
        force: bool = False,
        remote_index: dict[str, RemoteIndexEntry] | None = None,
    ) -> tuple[bool, str]:
        """Like ``upload_file`` but returns ``(uploaded, reason)`` without double RETR."""
        remote_path = self._normalize_remote(remote_path)
        remote_dir = os.path.dirname(remote_path).strip("/")
        self._ensure_remote_dir(remote_dir)
        local_fp = local_fp or local_fingerprint(local_path)
        if skip_existing:
            skip, reason = self.should_skip_upload(
                local_fp,
                remote_path,
                remote_manifest,
                force=force,
                remote_index=remote_index,
            )
            if skip:
                return False, reason
        else:
            reason = "force" if force else "upload"
        for attempt in range(1, self.retries + 1):
            try:
                with local_path.open("rb") as handle:
                    self.ftp.storbinary(f"STOR {remote_path}", handle, blocksize=64 * 1024)
                return True, "uploaded"
            except Exception:
                if attempt >= self.retries:
                    raise
                self.connect()
                time.sleep(attempt)
        return False, "upload_failed"

    def collect_local_manifest(
        self,
        local_root: Path,
        remote_root: str = "/",
        skip_paths: tuple[str, ...] | None = None,
    ) -> dict[str, FileFingerprint]:
        local_root = local_root.resolve()
        skip = set(skip_paths or ())
        files: list[tuple[str, Path]] = []
        for path in sorted(local_root.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(local_root).as_posix()
            if rel in skip or path.name in skip:
                continue
            remote_path = self._normalize_remote(f"{remote_root.rstrip('/')}/{rel}")
            files.append((remote_path, path))
        if not files:
            return {}
        manifest: dict[str, FileFingerprint] = {}
        if len(files) < 24:
            for remote_path, path in files:
                manifest[remote_path] = local_fingerprint(path)
            return manifest
        with ThreadPoolExecutor(max_workers=LOCAL_HASH_WORKERS) as pool:
            futures = {
                pool.submit(local_fingerprint, path): remote_path for remote_path, path in files
            }
            for fut in as_completed(futures):
                manifest[futures[fut]] = fut.result()
        return manifest

    def verify_remote_manifest(
        self,
        manifest: dict[str, FileFingerprint],
        *,
        remote_manifest: dict[str, dict[str, object]] | None = None,
        size_only: bool = False,
        trust_remote_manifest: bool = False,
        already_proven: set[str] | frozenset[str] | None = None,
        remote_index: dict[str, RemoteIndexEntry] | None = None,
        on_progress: Callable[[int, int], None] | None = None,
    ) -> tuple[list[str], list[str]]:
        """Return (mismatches, missing).

        ``already_proven``: paths content-checked earlier in this ship — only
        cheap size checks (prefer ``remote_index``, no second RETR).
        """
        mismatches: list[str] = []
        missing: list[str] = []
        proven = already_proven or set()
        total = len(manifest)
        all_proven = bool(proven) and len(proven) >= len(manifest)
        for idx, (remote_path, local_fp) in enumerate(sorted(manifest.items()), start=1):
            if on_progress and not all_proven and (idx == 1 or idx % 100 == 0 or idx == total):
                on_progress(idx, total)
            elif on_progress and all_proven and idx == total:
                on_progress(total, total)
            indexed = remote_index.get(remote_path) if remote_index else None
            # Session-proven: trust classify/upload results; only catch index drift.
            if remote_path in proven or size_only:
                if indexed is not None and indexed.size is not None:
                    if indexed.size != local_fp.size:
                        mismatches.append(
                            f"{remote_path} size local={local_fp.size} remote={indexed.size}"
                        )
                elif remote_path not in proven:
                    remote_size = self._remote_size(remote_path)
                    if remote_size is None:
                        missing.append(remote_path)
                    elif remote_size != local_fp.size:
                        mismatches.append(
                            f"{remote_path} size local={local_fp.size} remote={remote_size}"
                        )
                continue
            if indexed is not None:
                remote_size = indexed.size
            else:
                remote_size = self._remote_size(remote_path)
            if remote_size is None:
                missing.append(remote_path)
                continue
            if local_fp.size != remote_size:
                mismatches.append(f"{remote_path} size local={local_fp.size} remote={remote_size}")
                continue
            if trust_remote_manifest:
                entry = (remote_manifest or {}).get(remote_path)
                if entry and manifest_entry_matches(local_fp, entry):
                    continue
            remote_hash = self.remote_md5(remote_path)
            if remote_hash is None and local_fp.size > HASH_VERIFY_MAX_BYTES:
                continue
            if remote_hash != local_fp.md5:
                mismatches.append(
                    f"{remote_path} md5 local={local_fp.md5} remote={remote_hash or 'unknown'}"
                )
                continue
        return mismatches, missing

    def upload_tree(
        self,
        local_root: Path,
        remote_root: str = "/",
        skip_existing: bool = True,
        skip_paths: tuple[str, ...] | None = None,
        on_file: Callable[[Path, str, bool], None] | None = None,
        *,
        force: bool = False,
        remote_manifest: dict[str, dict[str, object]] | None = None,
        write_manifest: bool = True,
        preserve_prefixes: tuple[str, ...] = (),
        remote_index: dict[str, RemoteIndexEntry] | None = None,
        local_manifest: dict[str, FileFingerprint] | None = None,
        on_progress: Callable[[str, int, int], None] | None = None,
    ) -> UploadStats:
        stats = UploadStats()
        # Reuse caller-provided fingerprints — avoid hashing the stage twice.
        manifest = local_manifest or self.collect_local_manifest(
            local_root, remote_root, skip_paths
        )
        if remote_manifest is None and skip_existing and not force:
            remote_manifest = self.fetch_remote_manifest(remote_root)
        # Keep a merge base so we don't RETR the deploy manifest again at end.
        prior_manifest_entries = dict(remote_manifest or {})
        if remote_index is None and skip_existing and not force:
            remote_index = self.build_remote_index(remote_root, preserve_prefixes=preserve_prefixes)
        local_root = local_root.resolve()
        skip = set(skip_paths or ())
        proven: dict[str, FileFingerprint] = {}
        items = [
            (
                path,
                self._normalize_remote(
                    f"{remote_root.rstrip('/')}/{path.relative_to(local_root).as_posix()}"
                ),
            )
            for path in sorted(local_root.rglob("*"))
            if path.is_file()
            and path.relative_to(local_root).as_posix() not in skip
            and path.name not in skip
        ]
        path_by_remote = {remote: local for local, remote in items}

        # ── Phase 0.5: batch MDTM when STAT -l left mtime=None ────────────
        if skip_existing and not force and remote_index is not None and remote_manifest:
            need_mdtm: list[str] = []
            for _path, remote_path in items:
                idx_e = remote_index.get(remote_path)
                if idx_e is None or idx_e.mtime is not None:
                    continue
                local_fp = manifest[remote_path]
                if idx_e.size != local_fp.size:
                    continue
                man_e = remote_manifest.get(remote_path)
                if man_e and man_e.get("mtime") is not None and manifest_entry_matches(local_fp, man_e):
                    need_mdtm.append(remote_path)
            if len(need_mdtm) > 1:
                mdtm_map = self.parallel_remote_mdtm(need_mdtm)
                for rp, mt in mdtm_map.items():
                    old = remote_index[rp]
                    remote_index[rp] = RemoteIndexEntry(size=old.size, mtime=mt)

        # ── Phase 1: cheap classify (no RETR) ─────────────────────────────
        to_upload: list[tuple[Path, str, FileFingerprint, str]] = []
        to_skip: list[tuple[str, FileFingerprint, str]] = []
        to_retr: list[tuple[Path, str, FileFingerprint]] = []
        for path, remote_path in items:
            local_fp = manifest[remote_path]
            if not skip_existing or force:
                to_upload.append((path, remote_path, local_fp, "force" if force else "upload"))
                continue
            action, reason = self.classify_upload(
                local_fp,
                remote_path,
                remote_manifest,
                force=False,
                remote_index=remote_index,
            )
            if action == "skip":
                to_skip.append((remote_path, local_fp, reason))
            elif action == "upload":
                to_upload.append((path, remote_path, local_fp, reason))
            else:
                to_retr.append((path, remote_path, local_fp))

        # ── Phase 2: parallel RETR only for unresolved files ──────────────
        if to_retr:
            if on_progress:
                on_progress("retr_batch", 0, len(to_retr))
            size_hint = {
                r: (remote_index[r].size if remote_index and r in remote_index else None)
                for _, r, _ in to_retr
            }
            hashes = self.parallel_remote_md5([r for _, r, _ in to_retr], known_sizes=size_hint)
            for path, remote_path, local_fp in to_retr:
                remote_hash = hashes.get(remote_path)
                indexed = remote_index.get(remote_path) if remote_index else None
                remote_mtime = indexed.mtime if indexed else None
                if remote_hash == local_fp.md5:
                    to_skip.append((remote_path, local_fp, "retr_md5"))
                elif remote_hash is None and local_fp.size > HASH_VERIFY_MAX_BYTES:
                    if remote_mtime is None:
                        remote_mtime = self._remote_mtime(remote_path)
                    if (
                        remote_mtime is not None
                        and abs(int(local_fp.mtime) - int(remote_mtime)) <= 2
                    ):
                        to_skip.append((remote_path, local_fp, "legacy_size_mtime"))
                    else:
                        to_upload.append((path, remote_path, local_fp, "large_unverified"))
                else:
                    to_upload.append((path, remote_path, local_fp, "hash_mismatch"))

        # ── Phase 3: record skips (stamp mtimes from index) ───────────────
        for remote_path, local_fp, reason in to_skip:
            stats.skipped += 1
            stats.skip_reasons[reason] = stats.skip_reasons.get(reason, 0) + 1
            if reason in {
                "retr_md5",
                "manifest_mtime",
                "manifest_stamp",
                "legacy_size_mtime",
            }:
                stats.hash_verified += 1
            rmtime = None
            if remote_index and remote_path in remote_index:
                rmtime = remote_index[remote_path].mtime
            if rmtime is None and remote_manifest:
                entry = remote_manifest.get(remote_path) or {}
                try:
                    raw = entry.get("mtime")
                    rmtime = int(str(raw)) if raw is not None else None
                except (TypeError, ValueError):
                    rmtime = None
            proven[remote_path] = FileFingerprint(
                size=local_fp.size,
                mtime=local_fp.mtime,
                md5=local_fp.md5,
                remote_mtime=rmtime,
            )
            local_path = path_by_remote.get(remote_path)
            if on_file and local_path is not None:
                on_file(local_path, remote_path, False)

        # ── Phase 4: upload changed / missing ─────────────────────────────
        total_up = len(to_upload)
        for idx, (path, remote_path, local_fp, _why) in enumerate(to_upload, start=1):
            if on_progress and (idx == 1 or idx % 25 == 0 or idx == total_up):
                on_progress("upload", idx, total_up)
            ok = self.upload_file(
                path,
                remote_path,
                skip_existing=False,
                local_fp=local_fp,
                force=True,
            )
            if ok:
                stats.files += 1
                stats.bytes += local_fp.size
                stats.uploaded_paths.append(remote_path)
                rmtime = self._remote_mtime(remote_path)
                proven[remote_path] = FileFingerprint(
                    size=local_fp.size,
                    mtime=local_fp.mtime,
                    md5=local_fp.md5,
                    remote_mtime=rmtime,
                )
                if remote_index is not None:
                    remote_index[remote_path] = RemoteIndexEntry(size=local_fp.size, mtime=rmtime)
            if on_file:
                on_file(path, remote_path, ok)

        stats.proven_paths = list(proven.keys())
        if write_manifest and proven:
            # Reuse in-memory prior entries — no second RETR of deploy manifest.
            prior = prior_manifest_entries
            merged: dict[str, FileFingerprint] = {}
            for key, entry in prior.items():
                try:
                    md5 = str(entry.get("md5") or "")
                    raw_sz = entry.get("size")
                    size = int(str(raw_sz)) if raw_sz is not None else -1
                    mt_raw = entry.get("mtime")
                    rmtime = int(str(mt_raw)) if mt_raw is not None else None
                except (TypeError, ValueError):
                    continue
                if not md5 or size < 0:
                    continue
                if key in proven:
                    continue
                if remote_index is not None:
                    if key not in remote_index or remote_index[key].size is None:
                        continue
                elif self._remote_size(key) is None:
                    continue
                merged[key] = FileFingerprint(size=size, mtime=0, md5=md5, remote_mtime=rmtime)
            merged.update(proven)
            # Prefer index over per-file SIZE (otherwise 1000+ RTT after every ship).
            to_store = (
                self.present_manifest_subset(merged, remote_index=remote_index)
                if remote_index is not None
                else self.present_manifest_subset(merged)
            )
            # Always keep just-proven paths even if index was stale before STOR.
            for path, fp in proven.items():
                to_store[path] = fp
            self.store_remote_manifest(to_store, remote_root)
        return stats

    def _is_preserved_path(
        self,
        norm: str,
        preserve: tuple[str, ...],
        *,
        skip_hard_preserve: bool = True,
    ) -> bool:
        if skip_hard_preserve and path_is_hard_preserved(norm):
            return True
        return any(norm == pref or norm.startswith(f"{pref}/") for pref in preserve)

    def _walk_remote_tree(
        self,
        remote_root: str,
        *,
        preserve_prefixes: tuple[str, ...] = (),
        skip_hard_preserve: bool = True,
    ) -> tuple[list[str], list[str]]:
        root = self._normalize_remote(remote_root).rstrip("/")
        preserve = tuple(self._normalize_remote(p).rstrip("/") for p in preserve_prefixes)
        files: list[str] = []
        dirs: list[str] = []

        def walk(directory: str) -> None:
            norm_dir = self._normalize_remote(directory)
            # Never descend into uploads/logs/backups (hard) or configured preserves
            # during sync/purge; read-only log downloads opt out with skip_hard_preserve=False.
            if self._is_preserved_path(
                norm_dir,
                preserve,
                skip_hard_preserve=skip_hard_preserve,
            ):
                return
            try:
                entries = list(self.ftp.mlsd(directory))
            except Exception:
                entries = []
                try:
                    for name in self.ftp.nlst(directory):
                        base = name.rsplit("/", 1)[-1]
                        if base in {".", ".."}:
                            continue
                        # NLST has no type — probe: SIZE works for files; dirs usually fail.
                        child = f"{directory.rstrip('/')}/{base}" if directory else base
                        child_norm = self._normalize_remote(child)
                        kind = "file"
                        if self._remote_size(child_norm) is None:
                            kind = "dir"
                        entries.append((base, {"type": kind}))
                except Exception:
                    return
            for name, facts in entries:
                if name in {".", ".."}:
                    continue
                path = f"{directory.rstrip('/')}/{name}" if directory else name
                norm = self._normalize_remote(path)
                if self._is_preserved_path(
                    norm,
                    preserve,
                    skip_hard_preserve=skip_hard_preserve,
                ):
                    continue
                entry_type = (facts.get("type") or "file").lower()
                if entry_type == "dir":
                    dirs.append(norm)
                    walk(norm)
                else:
                    files.append(norm)

        walk(root or ".")
        if root:
            prefix = f"{root}/"
            files = [p for p in files if p == root or p.startswith(prefix)]
            dirs = [p for p in dirs if p.startswith(prefix)]
        return files, dirs

    def purge_orphans(
        self,
        expected_remote_paths: set[str],
        remote_root: str = "/",
        preserve_prefixes: tuple[str, ...] | None = None,
        on_progress: Callable[[str, int], None] | None = None,
        *,
        allow_mass_delete: bool = False,
        remote_index: dict[str, RemoteIndexEntry] | None = None,
    ) -> int:
        """Delete remote files not present in the stage manifest.

        Prefer ``remote_index`` (already built via MLSD) to avoid a second full
        tree walk. Safety: if more than half of the expected tree would be
        deleted (≥20 candidates), abort unless ``allow_mass_delete``.
        """
        preserve = tuple(self._normalize_remote(p).rstrip("/") for p in (preserve_prefixes or ()))
        root = self._normalize_remote(remote_root).rstrip("/")
        expected = {self._normalize_remote(p) for p in expected_remote_paths}
        expected.add(self._manifest_remote_path(remote_root))
        candidates: list[str] = []
        if remote_index is not None:
            remote_files = list(remote_index.keys())
        else:
            remote_files = self._list_remote_files(root, preserve_prefixes=preserve)
        for remote_file in remote_files:
            norm = self._normalize_remote(remote_file)
            if not norm or norm in expected:
                continue
            base = norm.rsplit("/", 1)[-1]
            if base in PROTECTED_REMOTE_BASENAMES:
                continue
            if self._is_preserved_path(norm, preserve):
                continue
            # Never purge the deploy manifest via index key variants.
            if base == DEPLOY_MANIFEST_NAME:
                continue
            candidates.append(norm)

        if (
            not allow_mass_delete
            and expected
            and len(candidates) >= 20
            and len(candidates) * 2 >= len(expected)
        ):
            raise OrphanPurgeAborted(
                candidates=len(candidates),
                expected=len(expected),
                sample=candidates[:5],
            )

        removed = 0
        for norm in candidates:
            try:
                self._ftp_delete_file(norm)
                removed += 1
                if on_progress:
                    on_progress(norm, removed)
            except ftplib.error_perm as exc:
                logger.debug("Could not delete candidate file %s: %s", norm, exc)
        return removed

    def _list_remote_files(
        self,
        remote_root: str,
        *,
        preserve_prefixes: tuple[str, ...] = (),
        skip_hard_preserve: bool = True,
    ) -> list[str]:
        files, _dirs = self._walk_remote_tree(
            remote_root,
            preserve_prefixes=preserve_prefixes,
            skip_hard_preserve=skip_hard_preserve,
        )
        return files

    def _is_preserved_or_ancestor(self, norm: str, preserve: tuple[str, ...]) -> bool:
        if self._is_preserved_path(norm, preserve):
            return True
        for pref in preserve:
            if pref == norm or pref.startswith(f"{norm}/"):
                return True
        return False

    def _ftp_delete_file(self, remote_path: str) -> None:
        """Delete a single remote file; reconnect once on Chabokan 227 quirks.

        Atomic safety: hard-preserved paths are never sent to DELE.
        """
        norm = self._normalize_remote(remote_path)
        if path_is_hard_preserved(norm):
            return
        for attempt in range(1, self.retries + 1):
            try:
                self.ftp.delete(norm)
                return
            except ftplib.error_reply as exc:
                if "227 Entering Passive Mode" in str(exc) and attempt < self.retries:
                    self.connect()
                    continue
                raise
            except ftplib.error_perm:
                raise

    def _dir_has_hard_preserve_child(self, remote_dir: str) -> bool:
        """Fail-closed: True if listing fails or a hard-preserved child exists."""
        norm = self._normalize_remote(remote_dir)
        try:
            entries = list(self.ftp.mlsd(norm))
        except Exception:
            try:
                names = list(self.ftp.nlst(norm))
                entries = [
                    (n.rsplit("/", 1)[-1], {"type": "dir"})
                    for n in names
                    if n.rsplit("/", 1)[-1] not in {".", ".."}
                ]
            except Exception:
                return True
        for name, _facts in entries:
            if name in {".", ".."}:
                continue
            child = f"{norm.rstrip('/')}/{name}" if norm else name
            if name.lower() in HARD_PRESERVE_DIR_NAMES or path_is_hard_preserved(child):
                return True
        return False

    def clean_remote_root(
        self,
        keep_names: set[str] | None = None,
        *,
        remote_root: str = "/",
        preserve_prefixes: tuple[str, ...] | None = None,
    ) -> int:
        """Recursively remove remote tree (except preserved + hard data dirs).

        ``uploads`` / ``logs`` / ``backups`` / ``data`` path segments are never
        deleted, even if ``preserve_prefixes`` is empty or misconfigured.
        """
        keep = {self._normalize_remote(name) for name in (keep_names or set())}
        preserve = tuple(self._normalize_remote(p).rstrip("/") for p in (preserve_prefixes or ()))
        files, dirs = self._walk_remote_tree(remote_root, preserve_prefixes=preserve)
        removed = 0

        def _should_keep(path: str) -> bool:
            norm = self._normalize_remote(path)
            if norm in keep:
                return True
            # Absolute safety net — never wipe user data / runtime persistence.
            if path_is_hard_preserved(norm):
                return True
            if self._is_preserved_or_ancestor(norm, preserve):
                return True
            return False

        for remote_file in sorted(files, key=lambda p: p.count("/"), reverse=True):
            if _should_keep(remote_file):
                continue
            try:
                self._ftp_delete_file(remote_file)
                removed += 1
            except ftplib.error_perm as exc:
                logger.debug("Could not delete remote file %s: %s", remote_file, exc)

        for remote_dir in sorted(dirs, key=lambda p: p.count("/"), reverse=True):
            if _should_keep(remote_dir):
                continue
            # Never RMD a parent that still holds uploads/logs/backups (or unlistable).
            if self._dir_has_hard_preserve_child(remote_dir):
                continue
            try:
                self.ftp.rmd(remote_dir)
                removed += 1
            except ftplib.error_perm as exc:
                logger.debug("Could not remove remote directory %s: %s", remote_dir, exc)

        return removed

    def _rmtree(self, remote_path: str) -> None:
        """Recursive delete — never touches hard-preserved data directories."""
        remote_path = self._normalize_remote(remote_path)
        if path_is_hard_preserved(remote_path):
            return
        try:
            entries = list(self.ftp.mlsd(remote_path))
        except Exception:
            entries = []
            try:
                for name in self.ftp.nlst(remote_path):
                    base = name.rsplit("/", 1)[-1]
                    if base in {".", ".."}:
                        continue
                    entries.append((base, {"type": "file"}))
            except ftplib.error_perm:
                if not path_is_hard_preserved(remote_path):
                    self.ftp.rmd(remote_path)
                return
        for name, facts in entries:
            if name in {".", ".."}:
                continue
            entry = f"{remote_path.rstrip('/')}/{name}"
            if path_is_hard_preserved(entry):
                continue
            entry_type = (facts.get("type") or "file").lower()
            if entry_type == "dir":
                self._rmtree(entry)
            else:
                self.ftp.delete(entry)
        if path_is_hard_preserved(remote_path):
            return
        try:
            self.ftp.rmd(remote_path)
        except ftplib.error_perm as exc:
            logger.debug("Could not remove leaf directory %s: %s", remote_path, exc)
