from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from ..platform.platform_profiles import HealthProbeSpec
from .paths import detect_repo_root
from .project_config import ProjectConfig, load_project_config

REPO_ROOT = detect_repo_root(Path(__file__))


def _default_env_file() -> Path:
    """Prefer configured project env_file; fall back to common candidates."""
    try:
        return load_project_config().env_file
    except Exception:
        for rel in (
            Path(".env.chabokan"),
            Path("chabokan.env"),
        ):
            candidate = REPO_ROOT / rel
            if candidate.is_file():
                return candidate
        return REPO_ROOT / ".env.chabokan"


DEFAULT_ENV_FILE = _default_env_file()
DEFAULT_API_BASE = "https://hub.chabokan.net/api/v1"
FALLBACK_API_BASE = "https://hub.cloudiva.net/api/v1"

# Cached project profile (``chabokan.project.yaml`` + env overrides).
_project: ProjectConfig | None = None


def get_project_config() -> ProjectConfig:
    global _project
    if _project is None:
        _project = load_project_config()
    return _project


@dataclass(frozen=True)
class FtpTarget:
    host: str
    user: str
    password: str
    remote_root: str = "/"
    skip_paths: tuple[str, ...] = ()
    preserve_prefixes: tuple[str, ...] = ()
    protocol: str = "ftp"
    tls_mode: str = ""
    port: int = 21


@dataclass(frozen=True)
class ServiceTarget:
    key: str
    label: str
    service_name: str
    public_url: str
    ftp: FtpTarget
    egress_ip: str = ""
    stack: str = "generic"
    health_probes: tuple[HealthProbeSpec, ...] = ()
    build_wait_timeout: int | None = None


def load_env_file(path: Path | None = None) -> dict[str, str]:
    env_path = path or DEFAULT_ENV_FILE
    if not env_path.is_file():
        raise FileNotFoundError(
            f"Missing {env_path}. Copy .env.chabokan.example to .env.chabokan and fill secrets."
        )
    data: dict[str, str] = {}
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        data[key.strip()] = value.strip()
    for key, value in data.items():
        os.environ.setdefault(key, value)
    return data


def _get(env: dict[str, str], key: str, default: str = "") -> str:
    return env.get(key, os.environ.get(key, default))


# Always preserved on API (and merged into every clean/purge). Path variants cover
# remote_root="" / "app" / nested stage layouts. Hard safety also lives in ftp_client.
CRITICAL_API_PRESERVE_PREFIXES: tuple[str, ...] = (
    "static/uploads",
    "app/static/uploads",
    "app/app/static/uploads",
    "logs",
    "app/logs",
    "backups",
    "app/backups",
)


def _expand_preserve_for_root(remote_root: str, prefixes: tuple[str, ...]) -> tuple[str, ...]:
    """Deduped preserve list, plus ``{remote_root}/{prefix}`` variants."""
    root = remote_root.replace("\\", "/").strip("/")
    ordered: list[str] = []
    seen: set[str] = set()

    def _add(raw: str) -> None:
        p = raw.replace("\\", "/").lstrip("/").replace("//", "/")
        if not p or p in seen:
            return
        seen.add(p)
        ordered.append(p)

    for pref in prefixes:
        _add(pref)
        if root and pref.replace("\\", "/").lstrip("/") not in {root, f"{root}"}:
            rel = pref.replace("\\", "/").lstrip("/")
            if not rel.startswith(f"{root}/"):
                _add(f"{root}/{rel}")
    return tuple(ordered)


def build_service_targets(env: dict[str, str] | None = None) -> dict[str, ServiceTarget]:
    env = env or load_env_file()
    project = get_project_config()
    out: dict[str, ServiceTarget] = {}
    for spec in project.services:
        skip = spec.ftp_skip_paths
        preserve = spec.ftp_preserve_prefixes
        # PACKAGE.txt is metadata — skip by default for every service (YAML can override).
        if not skip:
            skip = ("PACKAGE.txt",)
        remote = spec.ftp_remote_root
        if spec.key == "api":
            # Always merge critical data dirs — YAML cannot remove uploads/logs/backups.
            preserve = _expand_preserve_for_root(
                remote,
                tuple(preserve) + CRITICAL_API_PRESERVE_PREFIXES,
            )
        else:
            preserve = _expand_preserve_for_root(remote, tuple(preserve))
        proto = (
            _get(env, f"CHABOKAN_{spec.key.upper()}_FTP_PROTOCOL", spec.ftp_protocol)
            .strip()
            .lower()
            or "ftp"
        )
        if proto == "sftp":
            raise ValueError(
                f"Service '{spec.key}' requested SFTP, which is disabled/unsupported on "
                "Chabokan PaaS (SSH/SFTP port 22 is closed). Use ftp_protocol: ftp."
            )
        tls_mode = _get(env, f"CHABOKAN_{spec.key.upper()}_FTP_TLS", spec.ftp_tls).strip().lower()
        if proto == "ftps":
            if tls_mode in {"off", "false", "0", "no"}:
                raise ValueError(
                    f"Service '{spec.key}' sets ftp_protocol='ftps' which requires TLS; "
                    "cannot disable TLS with ftp_tls='off'."
                )
            if not tls_mode:
                tls_mode = "required"
        ftp_port_raw = (
            _get(env, f"CHABOKAN_{spec.key.upper()}_FTP_PORT", str(spec.ftp_port or 21)).strip()
            or "21"
        )
        ftp_port = int(ftp_port_raw)
        out[spec.key] = ServiceTarget(
            key=spec.key,
            label=spec.label,
            service_name=_get(env, f"CHABOKAN_{spec.key.upper()}_SERVICE", spec.service_name),
            public_url=_get(env, f"CHABOKAN_{spec.key.upper()}_URL", spec.public_url),
            ftp=FtpTarget(
                host=_get(env, f"CHABOKAN_{spec.key.upper()}_FTP_HOST", spec.ftp_host),
                user=_get(env, f"CHABOKAN_{spec.key.upper()}_FTP_USER", spec.ftp_user),
                password=_get(env, f"CHABOKAN_{spec.key.upper()}_FTP_PASS", spec.ftp_pass),
                remote_root=remote,
                skip_paths=skip,
                preserve_prefixes=preserve,
                protocol=proto,
                tls_mode=tls_mode,
                port=ftp_port,
            ),
            egress_ip=_get(env, f"CHABOKAN_{spec.key.upper()}_EGRESS_IP", spec.egress_ip),
            stack=spec.stack,
            health_probes=spec.health_probes,
            build_wait_timeout=spec.build_wait_timeout,
        )
    return out


def api_token(env: dict[str, str] | None = None) -> str:
    env = env or load_env_file()
    token = _get(env, "CHABOKAN_API_TOKEN")
    if not token:
        raise ValueError(
            "CHABOKAN_API_TOKEN is missing. Set it in production.env or run: "
            "chabokan login --token <token>"
        )
    return token


def api_base_urls(env: dict[str, str] | None = None) -> list[str]:
    env = env or load_env_file()
    project = get_project_config()
    primary = _get(env, "CHABOKAN_HUB_API_URL", project.api_base).rstrip("/")
    fallback = project.api_fallback.rstrip("/")
    return [primary, fallback]
