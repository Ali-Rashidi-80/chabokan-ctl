"""Regression tests ensuring cmd_service_action fails on API success=false."""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from chabokan_ctl.cli import commands


def test_service_action_returns_nonzero_when_api_reports_success_false() -> None:
    payload = json.dumps(
        {"success": False, "data": {"code": 567, "message": "cannot stop service"}}
    )
    fake_client = MagicMock()
    fake_client.service_action.return_value = payload
    args = SimpleNamespace(name="demo-minio", action="stop", tail=50, watch=False, interval=5)

    with (
        patch.object(commands, "build_service_targets", return_value={}),
        patch.object(commands, "ChabokanApiClient", return_value=fake_client),
        patch.object(commands.emit, "error") as mock_err,
        patch.object(commands.emit, "ok") as mock_ok,
    ):
        rc = commands.cmd_service_action(args)

    assert rc == 1
    mock_err.assert_called_once()
    assert "code 567" in mock_err.call_args.args[0]
    mock_ok.assert_not_called()


def test_service_action_returns_zero_when_api_reports_success_true() -> None:
    payload = json.dumps({"success": True, "data": {"status": "stopped"}})
    fake_client = MagicMock()
    fake_client.service_action.return_value = payload
    args = SimpleNamespace(name="demo-app", action="stop", tail=50, watch=False, interval=5)

    with (
        patch.object(commands, "build_service_targets", return_value={}),
        patch.object(commands, "ChabokanApiClient", return_value=fake_client),
        patch.object(commands.emit, "ok") as mock_ok,
    ):
        rc = commands.cmd_service_action(args)

    assert rc == 0
    mock_ok.assert_called_once()
