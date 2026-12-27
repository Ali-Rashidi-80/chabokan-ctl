"""Isolated mocked unit tests covering all 18 new Chabokan Hub OpenAPI v1 methods & safety guards."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from chabokan_ctl.cli import commands_hub as hub_cmd
from chabokan_ctl.core.api_client import ChabokanApiClient, ChabokanApiError


def _mock_resp(status: int = 200, payload: object = None) -> MagicMock:
    resp = MagicMock()
    resp.status_code = status
    body = {"ok": True} if payload is None else payload
    resp.text = json.dumps(body)
    resp.content = resp.text.encode("utf-8")
    resp.json.return_value = body
    return resp


def _client() -> ChabokanApiClient:
    return ChabokanApiClient(token="hub_test_token", base_urls=["https://hub.example/api/v1"])


def test_service_deploy_domain_and_resize(tmp_path: Path) -> None:
    archive = tmp_path / "bundle.zip"
    archive.write_bytes(b"PK\x03\x04dummy")
    c = _client()
    with patch.object(c.session, "request", return_value=_mock_resp(200, {"deployed": True})) as m:
        assert c.deploy_service("demo-rust-api", str(archive), options={"clean": True}) == {"deployed": True}
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/services/demo-rust-api/deploy/")
        assert json.loads(m.call_args.kwargs["data"]["options"]) == {"clean": True}
        assert "file" in m.call_args.kwargs["files"]

        c.connect_domain("demo-app", "Example.COM")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/services/demo-app/domain/")
        assert m.call_args.kwargs["json"] == {"domain_name": "example.com"}

        c.remove_domain("demo-app", "Example.COM")
        assert m.call_args.args == ("DELETE", "https://hub.example/api/v1/services/demo-app/domain/example.com/")

        resize_payload = {
            "cpu": 0.5,
            "ram": 0.5,
            "disk": 7,
            "backup_disk": 0,
            "backup_count": 0,
            "backup_cycle": "daily",
            "domain_count": 1,
            "email_count": 0,
            "checkout_type": "hourly",
        }
        c.resize_service("demo-rust-api", resize_payload)
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/services/demo-rust-api/resize/")
        assert m.call_args.kwargs["json"] == resize_payload


def test_service_validation_and_error_paths(tmp_path: Path) -> None:
    c = _client()
    with pytest.raises(FileNotFoundError):
        c.deploy_service("svc", str(tmp_path / "missing.zip"))
    with pytest.raises(ValueError, match="Invalid domain_name"):
        c.connect_domain("svc", "invalid")
    with pytest.raises(ValueError, match="missing required fields"):
        c.resize_service("svc", {"cpu": 1})
    with pytest.raises(ValueError, match="cpu >= 0.15"):
        c.resize_service(
            "svc",
            {
                "cpu": 0.1,
                "ram": 0.5,
                "disk": 5,
                "backup_disk": 0,
                "backup_count": 0,
                "backup_cycle": "daily",
                "domain_count": 1,
                "email_count": 0,
                "checkout_type": "hourly",
            },
        )
    with pytest.raises(ValueError, match="backup_disk >= 0"):
        c.resize_service(
            "svc",
            {
                "cpu": 0.5,
                "ram": 0.5,
                "disk": 5,
                "backup_disk": -1,
                "backup_count": 0,
                "backup_cycle": "daily",
                "domain_count": 1,
                "email_count": 0,
                "checkout_type": "hourly",
            },
        )
    with patch.object(c.session, "request", return_value=_mock_resp(400, {"error": "bad"})):
        with pytest.raises(ChabokanApiError, match="HTTP 400"):
            c.check_coupon("BAD")


def test_coupon_and_all_cloudserver_endpoints() -> None:
    c = _client()
    with patch.object(c.session, "request", return_value=_mock_resp(200, {"ok": True})) as m:
        c.check_coupon("SAVE10")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/coupons/check-coupon/")
        assert m.call_args.kwargs["json"] == {"code": "SAVE10"}

        c.list_cloud_servers()
        assert m.call_args.args == ("GET", "https://hub.example/api/v1/cloudservers/")

        c.list_cloud_providers()
        assert m.call_args.args == ("GET", "https://hub.example/api/v1/cloudservers/cloud/")

        c.list_cloud_locations("1")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/cloudservers/locations/")
        assert m.call_args.kwargs["json"] == {"cloud_id": "1"}

        c.list_cloud_plans("2")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/cloudservers/plans/")
        assert m.call_args.kwargs["json"] == {"cloud_location_id": "2"}

        c.list_cloud_os("3")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/cloudservers/os/")
        assert m.call_args.kwargs["json"] == {"cloud_plan_id": "3"}

        c.list_cloud_os_versions("3", "ubuntu")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/cloudservers/os/versions/")
        assert m.call_args.kwargs["json"] == {"cloud_plan_id": "3", "cloud_template_name": "ubuntu"}

        c.check_cloud_hostname("adl-node-1")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/cloudservers/name-check/")
        assert m.call_args.kwargs["json"] == {"hostname": "adl-node-1"}

        create_payload = {
            "cloud": "1",
            "cloud_location": "2",
            "cloud_plan": "3",
            "cloud_template": "ubuntu",
            "cloud_template_version": "24.04",
            "hostname": "adl-node-1",
            "wallet": "99",
        }
        c.create_cloud_server(create_payload)
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/cloudservers/create/")

        for act in ("start", "stop", "restart", "delete"):
            c.cloud_server_action(act, "42")
            assert m.call_args.args == ("POST", f"https://hub.example/api/v1/cloudservers/{act}/")
            assert m.call_args.kwargs["json"] == {"cloud_server_id": "42"}

        c.change_cloud_server_wallet("42", "99")
        assert m.call_args.args == ("POST", "https://hub.example/api/v1/cloudservers/change-wallet/")
        assert m.call_args.kwargs["json"] == {"cloud_server_id": "42", "wallet": "99"}


def test_mutating_cli_commands_refuse_without_yes() -> None:
    assert hub_cmd.cmd_deploy_api("rust_api", "x.zip", options_json=None, yes=False) == 2
    assert hub_cmd.cmd_domain_connect("web", "example.com", yes=False) == 2
    assert hub_cmd.cmd_domain_remove("web", "example.com", yes=False) == 2
    assert hub_cmd.cmd_service_resize("rust_api", {}, yes=False) == 2
    assert hub_cmd.cmd_vps_create({}, yes=False) == 2
    assert hub_cmd.cmd_vps_action("delete", "42", yes=False) == 2
    assert hub_cmd.cmd_vps_change_wallet("42", "1", yes=False) == 2


def test_unsupported_vps_action_rejected() -> None:
    c = _client()
    with pytest.raises(ValueError, match="unsupported cloud server action"):
        c.cloud_server_action("wipe", "1")
    with pytest.raises(ValueError, match="missing required fields"):
        c.create_cloud_server({"hostname": "only-host"})


def test_resolve_main_name_and_official_api_bases() -> None:
    from chabokan_ctl.core import config

    assert config.DEFAULT_API_BASE == "https://hub.chabokan.net/api/v1"
    assert config.FALLBACK_API_BASE == "https://hub.cloudiva.net/api/v1"
    resolved = hub_cmd._resolve_main_name("custom-main-name")
    assert resolved == "custom-main-name"
    # Must never raise AttributeError on ProjectConfig when resolving known keys.
    assert isinstance(hub_cmd._resolve_main_name("api"), str)
