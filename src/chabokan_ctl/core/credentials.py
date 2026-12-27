"""Extract bootstrap credentials from Chabokan service logs and local env cache.

Marker formats are configurable via env for multi-project use:

* ``CHABOKAN_CRED_MARKER_APP`` (default ``WP_APP_PASSWORD``)
* ``CHABOKAN_CRED_MARKER_WOO_KEY`` / ``_WOO_SECRET`` / ``_ADMIN``
* ``CHABOKAN_CREDENTIALS_FILE`` — optional local env cache path
* ``CHABOKAN_WP_SERVICE`` — default Hub service name for ``credentials fetch``
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path

from ..logs.logs_analysis import parse_logs_payload
from .api_client import ChabokanApiClient
from .config import DEFAULT_ENV_FILE, REPO_ROOT, load_env_file


def _marker(name: str, default: str) -> str:
    return (os.environ.get(name) or default).strip() or default


def _local_credentials_paths() -> tuple[Path, ...]:
    custom = (os.environ.get("CHABOKAN_CREDENTIALS_FILE") or "").strip()
    paths: list[Path] = []
    if custom:
        paths.append(Path(custom))
    paths.append(REPO_ROOT / "bootstrap-credentials.env")
    paths.append(DEFAULT_ENV_FILE)
    return tuple(paths)


@dataclass
class BootstrapCredentials:
    wp_app_password: str = ""
    woo_consumer_key: str = ""
    woo_consumer_secret: str = ""
    admin_password: str = ""

    @property
    def complete(self) -> bool:
        return bool(self.wp_app_password and self.woo_consumer_key and self.woo_consumer_secret)


def parse_credentials(text: str) -> BootstrapCredentials:
    """Parse ``##MARKER##value##`` style bootstrap markers from log text."""
    creds = BootstrapCredentials()
    app = _marker("CHABOKAN_CRED_MARKER_APP", "WP_APP_PASSWORD")
    woo_key = _marker("CHABOKAN_CRED_MARKER_WOO_KEY", "WOO_CONSUMER_KEY")
    woo_secret = _marker("CHABOKAN_CRED_MARKER_WOO_SECRET", "WOO_CONSUMER_SECRET")
    admin = _marker("CHABOKAN_CRED_MARKER_ADMIN", "WP_ADMIN_PASSWORD")

    def pick(marker: str) -> str:
        m = re.search(rf"##{re.escape(marker)}##([^#]+)##", text)
        return m.group(1).strip() if m else ""

    creds.wp_app_password = pick(app)
    creds.woo_consumer_key = pick(woo_key)
    creds.woo_consumer_secret = pick(woo_secret)
    creds.admin_password = pick(admin)
    return creds


def _merge_credentials(
    primary: BootstrapCredentials, fallback: BootstrapCredentials
) -> BootstrapCredentials:
    return BootstrapCredentials(
        wp_app_password=primary.wp_app_password or fallback.wp_app_password,
        woo_consumer_key=primary.woo_consumer_key or fallback.woo_consumer_key,
        woo_consumer_secret=primary.woo_consumer_secret or fallback.woo_consumer_secret,
        admin_password=primary.admin_password or fallback.admin_password,
    )


def load_local_credentials(*paths: Path) -> BootstrapCredentials:
    """Read WP/Woo keys from gitignored env files when log markers are truncated."""
    creds = BootstrapCredentials()
    for path in paths:
        if not path.is_file():
            continue
        env = load_env_file(path)
        creds.wp_app_password = creds.wp_app_password or env.get("WP_APP_PASSWORD", "")
        creds.woo_consumer_key = creds.woo_consumer_key or env.get("WOO_CONSUMER_KEY", "")
        creds.woo_consumer_secret = creds.woo_consumer_secret or env.get("WOO_CONSUMER_SECRET", "")
        creds.admin_password = creds.admin_password or env.get("WP_ADMIN_PASSWORD", "")
    return creds


def redact_secret(value: str, *, show: bool = False) -> str:
    """Mask secrets for display unless ``show`` is true."""
    if show or not value:
        return value or ""
    if len(value) <= 4:
        return "****"
    return f"{value[:2]}…{value[-2:]} ({len(value)} chars)"


def fetch_remote_credentials(service_name: str | None = None) -> BootstrapCredentials:
    name = (service_name or os.environ.get("CHABOKAN_WP_SERVICE") or "").strip()
    if not name:
        raise ValueError(
            "credentials fetch requires a Hub service name " "(argument or CHABOKAN_WP_SERVICE)"
        )
    client = ChabokanApiClient()
    raw = client.service_action(name, "logs")
    remote = parse_credentials(parse_logs_payload(raw))
    if remote.complete:
        return remote
    local = load_local_credentials(*_local_credentials_paths())
    return _merge_credentials(remote, local)


# Back-compat alias (no longer points at a customer path by default).
LOCAL_CREDENTIALS_FILE = _local_credentials_paths()[0]
