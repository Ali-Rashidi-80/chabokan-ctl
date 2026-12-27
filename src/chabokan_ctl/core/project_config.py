"""Project-agnostic Chabokan deploy configuration (YAML + env)."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

try:
    import yaml
except ImportError:  # pragma: no cover - optional for minimal installs
    yaml = None  # type: ignore[assignment]

from .paths import detect_repo_root

REPO_ROOT = detect_repo_root(Path(__file__))

# Generic defaults — never bake a customer project name into the toolkit.
_DEFAULT_PREFIX = "app"
_DEFAULT_ENV_CANDIDATES = (
    Path(".env.chabokan"),
    Path("chabokan.env"),
    Path(".env.production"),
)


_VALID_FTP_PROTOCOLS = frozenset({"ftp", "ftps"})
_VALID_FTP_TLS_MODES = frozenset(
    {"", "auto", "required", "off", "true", "false", "1", "0", "yes", "no", "on"}
)


def _validate_ftp_protocol(raw: str, *, service_key: str) -> str:
    proto = (raw or "ftp").strip().lower() or "ftp"
    if proto == "sftp":
        raise ValueError(
            f"Service '{service_key}' configures ftp_protocol='sftp', but SFTP is not "
            "supported on Chabokan PaaS (SSH/SFTP port 22 is closed). Use 'ftp' (or 'ftps' "
            "with a server supporting AUTH TLS)."
        )
    if proto not in _VALID_FTP_PROTOCOLS:
        raise ValueError(
            f"Service '{service_key}' has unsupported ftp_protocol={proto!r}; expected 'ftp' or 'ftps'."
        )
    return proto


def _validate_ftp_tls(raw: str, *, service_key: str) -> str:
    mode = (raw or "").strip().lower()
    if mode not in _VALID_FTP_TLS_MODES:
        raise ValueError(
            f"Service '{service_key}' has invalid ftp_tls={mode!r}; expected auto|required|off."
        )
    return mode


@dataclass(frozen=True)
class ProjectServiceSpec:
    key: str
    label: str
    service_name: str
    public_url: str = ""
    ftp_host: str = ""
    ftp_user: str = ""
    ftp_pass: str = ""
    ftp_port: int = 21
    ftp_remote_root: str = "/"
    ftp_skip_paths: tuple[str, ...] = ()
    ftp_preserve_prefixes: tuple[str, ...] = ()
    ftp_protocol: str = "ftp"
    ftp_tls: str = ""
    source_dir: str = ""
    stage_command: str = ""
    build_wait_timeout: int | None = None
    egress_ip: str = ""
    stack: str = ""
    health_probes: tuple[Any, ...] = ()


def ascii_project_label(text: str) -> str:
    """Strip Arabic/Persian script from project labels for English-only CLI chrome."""
    import re

    cleaned = re.sub(
        r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF\uFB50-\uFDFF\uFE70-\uFEFF]+",
        "",
        text,
    )
    cleaned = re.sub(r"\s*[—–\-]+\s*", " - ", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" -")
    return cleaned or "Project"


@dataclass(frozen=True)
class ProjectConfig:
    """Reusable across repos — override via ``chabokan.project.yaml`` or env."""

    name: str = "default"
    display_name: str = "Project"
    project_prefix: str = _DEFAULT_PREFIX
    env_file: Path = field(default_factory=lambda: REPO_ROOT / ".env.chabokan")
    api_base: str = "https://hub.chabokan.net/fa/api/v1"
    api_fallback: str = "https://apihub2.chabokan.net/fa/api/v1"
    services: tuple[ProjectServiceSpec, ...] = field(default_factory=tuple)
    benign_log_patterns: tuple[str, ...] = field(default_factory=tuple)

    @property
    def display_name_en(self) -> str:
        """English-safe label for CLI / Rich chrome (no Persian glyphs)."""
        return ascii_project_label(self.display_name)

    def service_keys(self) -> tuple[str, ...]:
        return tuple(s.key for s in self.services)

    def filter_main_name(self, main_name: str) -> bool:
        return main_name.startswith(self.project_prefix)


def _env(key: str, default: str = "") -> str:
    return os.environ.get(key, default).strip()


def _load_yaml(path: Path) -> dict:
    if not path.is_file():
        return {}
    if yaml is None:
        raise RuntimeError("PyYAML required for chabokan.project.yaml — pip install pyyaml")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def _resolve_default_env_file(root: Path, doc: dict[str, Any]) -> Path:
    project_raw = doc.get("project")
    project_block: dict[str, Any] = project_raw if isinstance(project_raw, dict) else {}
    raw = (
        _env("CHABOKAN_ENV_FILE")
        or str(doc.get("env_file") or "")
        or str(project_block.get("production_env") or "")
        or str(project_block.get("env_file") or "")
    )
    if raw:
        path = Path(raw)
        return path if path.is_absolute() else (root / path)
    for rel in _DEFAULT_ENV_CANDIDATES:
        candidate = root / rel
        if candidate.is_file():
            return candidate
    return root / _DEFAULT_ENV_CANDIDATES[0]


def load_project_config(
    repo_root: Path | None = None,
    yaml_name: str = "chabokan.project.yaml",
) -> ProjectConfig:
    """Load project profile from YAML + env.

    Services are taken **only** from ``services:`` in YAML (or empty).
    No customer-specific service names are hard-coded in the toolkit.
    """
    root = repo_root or REPO_ROOT
    yaml_path = root / yaml_name
    doc = _load_yaml(yaml_path)

    prefix = _env("CHABOKAN_PROJECT_PREFIX") or str(doc.get("project_prefix") or _DEFAULT_PREFIX)
    display = _env("CHABOKAN_PROJECT_DISPLAY") or str(doc.get("display_name") or "Project")
    name = str(doc.get("name") or prefix)

    def svc(key: str, block: dict[str, Any]) -> ProjectServiceSpec:
        env_upper = key.upper()
        from ..platform.platform_profiles import parse_health_probes, resolve_stack

        label = str(block.get("label") or key.replace("_", " ").title())
        default_service = f"{prefix}-{key}"
        stack_raw = str(block.get("stack") or _env(f"CHABOKAN_{env_upper}_STACK", ""))
        stack = resolve_stack(key, stack_raw or None)
        health = parse_health_probes(block.get("health"), service_key=key)
        proto_raw = _env(
            f"CHABOKAN_{env_upper}_FTP_PROTOCOL",
            str(block.get("ftp_protocol", "ftp")),
        )
        tls_raw = _env(
            f"CHABOKAN_{env_upper}_FTP_TLS",
            str(block.get("ftp_tls", "")),
        )
        ftp_protocol = _validate_ftp_protocol(proto_raw, service_key=key)
        ftp_tls = _validate_ftp_tls(tls_raw, service_key=key)
        if ftp_protocol == "ftps" and not ftp_tls:
            ftp_tls = "required"
        return ProjectServiceSpec(
            key=key,
            label=label,
            service_name=_env(
                f"CHABOKAN_{env_upper}_SERVICE",
                str(block.get("service_name") or default_service),
            ),
            public_url=_env(
                f"CHABOKAN_{env_upper}_URL",
                str(block.get("public_url", "")),
            ),
            ftp_host=_env(
                f"CHABOKAN_{env_upper}_FTP_HOST",
                str(block.get("ftp_host", "")),
            ),
            ftp_user=_env(
                f"CHABOKAN_{env_upper}_FTP_USER",
                str(block.get("ftp_user", "")),
            ),
            ftp_pass=_env(
                f"CHABOKAN_{env_upper}_FTP_PASS",
                str(block.get("ftp_pass", "")),
            ),
            ftp_port=int(
                _env(f"CHABOKAN_{env_upper}_FTP_PORT", str(block.get("ftp_port", "21") or "21"))
            ),
            ftp_remote_root=str(block.get("ftp_remote_root", "/")),
            ftp_skip_paths=tuple(block.get("ftp_skip_paths", ())),
            ftp_preserve_prefixes=tuple(block.get("ftp_preserve_prefixes", ())),
            ftp_protocol=ftp_protocol,
            ftp_tls=ftp_tls,
            source_dir=str(block.get("source_dir", "") or ""),
            stage_command=str(block.get("stage_command", "") or ""),
            build_wait_timeout=(
                int(block["build_wait_timeout"])
                if block.get("build_wait_timeout") is not None
                else None
            ),
            egress_ip=_env(
                f"CHABOKAN_{env_upper}_EGRESS_IP",
                str(block.get("egress_ip", "")),
            ),
            stack=stack,
            health_probes=health,
        )

    services_doc = doc.get("services")
    services: tuple[ProjectServiceSpec, ...] = ()
    if isinstance(services_doc, dict) and services_doc:
        built: list[ProjectServiceSpec] = []
        for key, block in services_doc.items():
            if not isinstance(block, dict):
                block = {}
            built.append(svc(str(key), block))
        services = tuple(built)

    env_file = _resolve_default_env_file(root, doc)
    raw_benign = doc.get("benign_log_patterns") or ()
    benign_patterns = (
        tuple(str(p).strip() for p in raw_benign if str(p).strip())
        if isinstance(raw_benign, list | tuple)
        else ()
    )

    return ProjectConfig(
        name=name,
        display_name=display,
        project_prefix=prefix,
        env_file=env_file,
        api_base=_env(
            "CHABOKAN_HUB_API_URL",
            str(doc.get("api_base", ProjectConfig.api_base)),
        ),
        api_fallback=str(doc.get("api_fallback", ProjectConfig.api_fallback)),
        services=services,
        benign_log_patterns=benign_patterns,
    )
