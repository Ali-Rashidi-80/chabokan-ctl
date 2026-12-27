from __future__ import annotations

import json
import logging
import random
import time
from typing import Any

import requests

from .config import api_base_urls, api_token

logger = logging.getLogger(__name__)

DEFAULT_CONNECT_TIMEOUT_S = 10.0
DEFAULT_READ_TIMEOUT_S = 60.0
MAX_TRANSIENT_ATTEMPTS = 2


class ChabokanApiError(RuntimeError):
    pass


class ChabokanApiClient:
    def __init__(self, token: str | None = None, base_urls: list[str] | None = None) -> None:
        self.token = token or api_token()
        self.base_urls = base_urls or api_base_urls()
        self.session = requests.Session()
        self.session.trust_env = False
        scheme = "Bearer" if self.token.startswith("hub_") else "Token"
        self.session.headers.update({"Authorization": f"{scheme} {self.token}"})
        self._active_base: str | None = None

    def _request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        errors: list[str] = []
        timeout = kwargs.pop("timeout", (DEFAULT_CONNECT_TIMEOUT_S, DEFAULT_READ_TIMEOUT_S))
        for base in self.base_urls:
            url = f"{base}/{path.lstrip('/')}"
            for attempt in range(1, MAX_TRANSIENT_ATTEMPTS + 1):
                try:
                    resp = self.session.request(method, url, timeout=timeout, **kwargs)
                except requests.RequestException as exc:
                    errors.append(f"{base} (attempt {attempt}): {exc}")
                    if attempt < MAX_TRANSIENT_ATTEMPTS:
                        time.sleep((0.4 * attempt) + random.uniform(0.05, 0.25))
                        continue
                    break
                if resp.status_code == 401:
                    raise ChabokanApiError("API token unauthorized (401). Regenerate token in panel.")
                # 4xx client errors (except 429) are non-retryable — return immediately.
                if 400 <= resp.status_code < 500 and resp.status_code != 429:
                    self._active_base = base
                    return resp
                if resp.status_code == 429 or resp.status_code >= 500:
                    errors.append(f"{base}: HTTP {resp.status_code}")
                    if attempt < MAX_TRANSIENT_ATTEMPTS:
                        time.sleep((0.5 * attempt) + random.uniform(0.05, 0.35))
                        continue
                    # Move to fallback host if available; return last response on final host.
                    if base != self.base_urls[-1]:
                        break
                self._active_base = base
                return resp
        raise ChabokanApiError("All API hosts failed: " + "; ".join(errors))

    def account_info(self) -> dict[str, Any]:
        resp = self._request("GET", "/accounts/info/")
        if resp.status_code >= 400:
            raise ChabokanApiError(f"account info failed: HTTP {resp.status_code}")
        return resp.json() if resp.content else {}

    def list_wallets(self) -> list[dict[str, Any]]:
        resp = self._request("GET", "/wallets/")
        if resp.status_code >= 400:
            raise ChabokanApiError(f"list wallets failed: HTTP {resp.status_code}")
        payload = resp.json()
        if isinstance(payload, dict) and "wallets" in payload:
            return payload["wallets"]
        if isinstance(payload, list):
            return payload
        return []

    def list_services(self) -> list[dict[str, Any]]:
        resp = self._request("GET", "/services/")
        if resp.status_code >= 400:
            raise ChabokanApiError(f"list services failed: HTTP {resp.status_code}")
        payload = resp.json()
        if isinstance(payload, dict) and "services" in payload:
            return payload["services"]
        if isinstance(payload, list):
            return payload
        return []

    def get_service(self, main_name: str) -> dict[str, Any] | None:
        for svc in self.list_services():
            if svc.get("main_name") == main_name:
                return svc
        return None

    def service_action(self, main_name: str, action: str) -> str:
        allowed = {"start", "stop", "restart", "logs"}
        if action not in allowed:
            raise ValueError(f"unsupported action: {action}")
        resp = self._request("GET", f"/services/{main_name}/{action}/")
        if resp.status_code >= 400:
            body = resp.text[:500]
            raise ChabokanApiError(f"{action} {main_name} failed: HTTP {resp.status_code} {body}")
        if action == "logs":
            text = resp.text or ""
            try:
                payload = json.loads(text)
                if isinstance(payload, dict) and "logs" in payload:
                    return str(payload["logs"])
            except json.JSONDecodeError:
                logger.debug("Service logs response is plain text, returning verbatim")
            return text
        try:
            return json.dumps(resp.json(), ensure_ascii=False, indent=2)
        except Exception as exc:
            logger.debug("Failed parsing response as json in service_action: %s", exc)
            return resp.text or "OK"

    def _json_or_raise(self, resp: requests.Response, label: str) -> Any:
        if resp.status_code >= 400:
            body = (resp.text or "")[:500]
            raise ChabokanApiError(f"{label} failed: HTTP {resp.status_code} {body}")
        if not resp.content:
            return {"ok": True}
        try:
            return resp.json()
        except json.JSONDecodeError:
            return {"raw": resp.text}

    # --- Services (official Hub OpenAPI v1) ---

    def deploy_service(
        self,
        main_name: str,
        archive_path: str,
        *,
        options: dict[str, Any] | None = None,
        timeout: tuple[float, float] = (15.0, 300.0),
    ) -> Any:
        """POST /services/{main_name}/deploy/ (multipart/form-data: file, optional options JSON)."""
        from pathlib import Path

        path = Path(archive_path)
        if not path.is_file():
            raise FileNotFoundError(f"Deploy archive not found: {path}")
        data: dict[str, str] = {}
        if options is not None:
            data["options"] = json.dumps(options, ensure_ascii=False)
        with path.open("rb") as fh:
            files = {"file": (path.name, fh, "application/zip")}
            resp = self._request(
                "POST",
                f"/services/{main_name}/deploy/",
                files=files,
                data=data,
                timeout=timeout,
            )
        return self._json_or_raise(resp, f"deploy {main_name}")

    def connect_domain(self, main_name: str, domain_name: str) -> Any:
        """POST /services/{main_name}/domain/."""
        clean = domain_name.strip().lower()
        if not clean or "." not in clean:
            raise ValueError(f"Invalid domain_name: {domain_name!r}")
        resp = self._request(
            "POST",
            f"/services/{main_name}/domain/",
            json={"domain_name": clean},
        )
        return self._json_or_raise(resp, f"connect domain {clean} on {main_name}")

    def remove_domain(self, main_name: str, domain_name: str) -> Any:
        """DELETE /services/{main_name}/domain/{domain_name}/."""
        clean = domain_name.strip().lower()
        if not clean:
            raise ValueError("domain_name is required")
        resp = self._request("DELETE", f"/services/{main_name}/domain/{clean}/")
        return self._json_or_raise(resp, f"remove domain {clean} on {main_name}")

    def resize_service(self, main_name: str, payload: dict[str, Any]) -> Any:
        """POST /services/{main_name}/resize/."""
        required = {
            "cpu",
            "ram",
            "disk",
            "backup_disk",
            "backup_count",
            "backup_cycle",
            "domain_count",
            "email_count",
            "checkout_type",
        }
        missing = sorted(required - set(payload.keys()))
        if missing:
            raise ValueError(f"resize_service missing required fields: {missing}")
        if float(payload["cpu"]) < 0.15 or float(payload["ram"]) < 0.15:
            raise ValueError("resize_service requires cpu >= 0.15 and ram >= 0.15")
        if float(payload["disk"]) < 1:
            raise ValueError("resize_service requires disk >= 1")
        for int_key in ("backup_disk", "backup_count", "domain_count", "email_count"):
            if int(payload[int_key]) < 0:
                raise ValueError(f"resize_service requires {int_key} >= 0")
        resp = self._request("POST", f"/services/{main_name}/resize/", json=payload)
        return self._json_or_raise(resp, f"resize {main_name}")

    # --- Coupons ---

    def check_coupon(self, code: str) -> Any:
        """POST /coupons/check-coupon/."""
        clean = code.strip()
        if not clean:
            raise ValueError("coupon code is required")
        resp = self._request("POST", "/coupons/check-coupon/", json={"code": clean})
        return self._json_or_raise(resp, "check coupon")

    # --- Cloud Servers / VPS (official Hub OpenAPI v1) ---

    def list_cloud_servers(self) -> Any:
        """GET /cloudservers/."""
        return self._json_or_raise(self._request("GET", "/cloudservers/"), "list cloud servers")

    def list_cloud_providers(self) -> Any:
        """GET /cloudservers/cloud/."""
        return self._json_or_raise(self._request("GET", "/cloudservers/cloud/"), "list cloud providers")

    def list_cloud_locations(self, cloud_id: int | str) -> Any:
        """POST /cloudservers/locations/."""
        resp = self._request("POST", "/cloudservers/locations/", json={"cloud_id": cloud_id})
        return self._json_or_raise(resp, "list cloud locations")

    def list_cloud_plans(self, cloud_location_id: int | str) -> Any:
        """POST /cloudservers/plans/."""
        resp = self._request(
            "POST", "/cloudservers/plans/", json={"cloud_location_id": cloud_location_id}
        )
        return self._json_or_raise(resp, "list cloud plans")

    def list_cloud_os(self, cloud_plan_id: int | str) -> Any:
        """POST /cloudservers/os/."""
        resp = self._request("POST", "/cloudservers/os/", json={"cloud_plan_id": cloud_plan_id})
        return self._json_or_raise(resp, "list cloud os")

    def list_cloud_os_versions(self, cloud_plan_id: int | str, cloud_template_name: str) -> Any:
        """POST /cloudservers/os/versions/."""
        resp = self._request(
            "POST",
            "/cloudservers/os/versions/",
            json={
                "cloud_plan_id": cloud_plan_id,
                "cloud_template_name": cloud_template_name,
            },
        )
        return self._json_or_raise(resp, "list cloud os versions")

    def check_cloud_hostname(self, hostname: str) -> Any:
        """POST /cloudservers/name-check/."""
        clean = hostname.strip()
        if not clean:
            raise ValueError("hostname is required")
        resp = self._request("POST", "/cloudservers/name-check/", json={"hostname": clean})
        return self._json_or_raise(resp, "check cloud hostname")

    def create_cloud_server(self, payload: dict[str, Any]) -> Any:
        """POST /cloudservers/create/."""
        required = {
            "cloud",
            "cloud_location",
            "cloud_plan",
            "cloud_template",
            "cloud_template_version",
            "hostname",
            "wallet",
        }
        missing = sorted(required - set(payload.keys()))
        if missing:
            raise ValueError(f"create_cloud_server missing required fields: {missing}")
        resp = self._request("POST", "/cloudservers/create/", json=payload)
        return self._json_or_raise(resp, "create cloud server")

    def cloud_server_action(self, action: str, cloud_server_id: int | str) -> Any:
        """POST /cloudservers/{start|stop|restart|delete}/."""
        allowed = {"start", "stop", "restart", "delete"}
        if action not in allowed:
            raise ValueError(f"unsupported cloud server action: {action}")
        resp = self._request(
            "POST",
            f"/cloudservers/{action}/",
            json={"cloud_server_id": cloud_server_id},
        )
        return self._json_or_raise(resp, f"cloud server {action} {cloud_server_id}")

    def change_cloud_server_wallet(self, cloud_server_id: int | str, wallet: int | str) -> Any:
        """POST /cloudservers/change-wallet/."""
        resp = self._request(
            "POST",
            "/cloudservers/change-wallet/",
            json={"cloud_server_id": cloud_server_id, "wallet": wallet},
        )
        return self._json_or_raise(resp, f"change wallet for cloud server {cloud_server_id}")
