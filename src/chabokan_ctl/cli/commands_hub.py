"""CLI command handlers for Chabokan Hub OpenAPI v1 domains, resize, Hub deploy, coupons, and VPS."""

from __future__ import annotations

import json
from typing import Any

from chabokan_ctl.core.api_client import ChabokanApiClient, ChabokanApiError
from chabokan_ctl.core.config import get_project_config
from chabokan_ctl.ui.console import get_console


def _resolve_main_name(name: str) -> str:
    import os

    try:
        for spec in get_project_config().services:
            if spec.key == name:
                env_val = os.environ.get(f"CHABOKAN_{spec.key.upper()}_SERVICE", "").strip()
                return env_val or spec.service_name
    except (OSError, KeyError, ValueError, RuntimeError):
        pass
    return name


def _emit(payload: Any) -> None:
    get_console().print(json.dumps(payload, ensure_ascii=False, indent=2))


def _require_yes(yes: bool, label: str) -> int | None:
    if yes:
        return None
    get_console().print(f"[red]Refusing {label} without --yes confirmation.[/red]")
    return 2


def _run_api(fn: Any) -> int:
    try:
        _emit(fn())
        return 0
    except (ChabokanApiError, FileNotFoundError, ValueError) as exc:
        get_console().print(f"[red]{exc}[/red]")
        return 1


def cmd_deploy_api(
    name: str,
    archive_path: str,
    *,
    options_json: str | None,
    yes: bool,
) -> int:
    err = _require_yes(yes, f"Hub API deploy on {name}")
    if err is not None:
        return err
    options: dict[str, Any] | None = None
    if options_json:
        try:
            parsed = json.loads(options_json)
            if not isinstance(parsed, dict):
                raise ValueError("--options must be a JSON object")
            options = parsed
        except ValueError as exc:
            get_console().print(f"[red]Invalid --options JSON: {exc}[/red]")
            return 2
    main_name = _resolve_main_name(name)
    return _run_api(lambda: ChabokanApiClient().deploy_service(main_name, archive_path, options=options))


def cmd_domain_connect(name: str, domain_name: str, *, yes: bool) -> int:
    err = _require_yes(yes, f"connecting domain {domain_name} on {name}")
    if err is not None:
        return err
    main_name = _resolve_main_name(name)
    return _run_api(lambda: ChabokanApiClient().connect_domain(main_name, domain_name))


def cmd_domain_remove(name: str, domain_name: str, *, yes: bool) -> int:
    err = _require_yes(yes, f"removing domain {domain_name} from {name}")
    if err is not None:
        return err
    main_name = _resolve_main_name(name)
    return _run_api(lambda: ChabokanApiClient().remove_domain(main_name, domain_name))


def cmd_service_resize(name: str, payload: dict[str, Any], *, yes: bool) -> int:
    err = _require_yes(yes, f"resizing {name} (billing impact)")
    if err is not None:
        return err
    main_name = _resolve_main_name(name)
    return _run_api(lambda: ChabokanApiClient().resize_service(main_name, payload))


def cmd_coupon_check(code: str) -> int:
    return _run_api(lambda: ChabokanApiClient().check_coupon(code))


def cmd_vps_list() -> int:
    return _run_api(lambda: ChabokanApiClient().list_cloud_servers())


def cmd_vps_providers() -> int:
    return _run_api(lambda: ChabokanApiClient().list_cloud_providers())


def cmd_vps_locations(cloud_id: str) -> int:
    return _run_api(lambda: ChabokanApiClient().list_cloud_locations(cloud_id))


def cmd_vps_plans(cloud_location_id: str) -> int:
    return _run_api(lambda: ChabokanApiClient().list_cloud_plans(cloud_location_id))


def cmd_vps_os(cloud_plan_id: str) -> int:
    return _run_api(lambda: ChabokanApiClient().list_cloud_os(cloud_plan_id))


def cmd_vps_os_versions(cloud_plan_id: str, cloud_template_name: str) -> int:
    return _run_api(lambda: ChabokanApiClient().list_cloud_os_versions(cloud_plan_id, cloud_template_name))


def cmd_vps_name_check(hostname: str) -> int:
    return _run_api(lambda: ChabokanApiClient().check_cloud_hostname(hostname))


def cmd_vps_create(payload: dict[str, Any], *, yes: bool) -> int:
    err = _require_yes(yes, "creating a paid cloud server")
    if err is not None:
        return err
    return _run_api(lambda: ChabokanApiClient().create_cloud_server(payload))


def cmd_vps_action(action: str, cloud_server_id: str, *, yes: bool) -> int:
    if action == "delete":
        err = _require_yes(yes, f"deleting cloud server {cloud_server_id}")
        if err is not None:
            return err
    return _run_api(lambda: ChabokanApiClient().cloud_server_action(action, cloud_server_id))


def cmd_vps_change_wallet(cloud_server_id: str, wallet: str, *, yes: bool) -> int:
    err = _require_yes(yes, f"changing billing wallet on cloud server {cloud_server_id}")
    if err is not None:
        return err
    return _run_api(lambda: ChabokanApiClient().change_cloud_server_wallet(cloud_server_id, wallet))
