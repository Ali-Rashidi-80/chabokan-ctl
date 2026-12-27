from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock

from chabokan_ctl.core.config import ServiceTarget
from chabokan_ctl.ship.pipeline import capture_predeploy_audit, deploy_one


def _fake_target() -> ServiceTarget:
    return ServiceTarget(
        key="api",
        label="FastAPI Backend",
        service_name="example-api",
        public_url="https://example.test",
        egress_ip=None,
        ftp=MagicMock(),
    )


def test_capture_predeploy_audit_saves_artifacts(tmp_path: Path) -> None:
    client = MagicMock()
    client.service_action.return_value = (
        "2026-07-15 - WARNING - HTTPException [GET /api/v1/users/]:\n"
        "Uvicorn running on http://0.0.0.0:8000"
    )
    meta = capture_predeploy_audit(client, _fake_target(), log_dir=tmp_path)
    assert meta["ok"] is True
    assert meta["warn_count"] >= 1
    assert Path(meta["log_path"]).is_file()
    assert Path(meta["meta_path"]).is_file()
    client.service_action.assert_called_once_with("example-api", "logs")


def test_deploy_one_runs_predeploy_before_restart(monkeypatch, tmp_path: Path) -> None:
    target = _fake_target()
    client = MagicMock()
    order: list[str] = []

    def _capture(_client, _target, *, log_dir=None):
        order.append("predeploy")
        return {"ok": True, "error_count": 0, "warn_count": 0, "slow_count": 0}

    def _restart(_name, action):
        order.append(action)

    monkeypatch.setattr("chabokan_ctl.ship.pipeline.capture_predeploy_audit", _capture)
    monkeypatch.setattr("chabokan_ctl.ship.pipeline.stage_service", lambda _k: tmp_path / "stage")
    monkeypatch.setattr("chabokan_ctl.ship.pipeline.cleanup_stage", lambda _p: None)
    client.service_action.side_effect = _restart

    ftp_ctx = MagicMock()
    ftp_ctx.__enter__.return_value = ftp_ctx
    ftp_ctx.__exit__.return_value = False
    ftp_ctx.collect_local_manifest.return_value = {"a": MagicMock()}
    ftp_ctx.upload_tree.return_value = MagicMock(
        files=1,
        skipped=0,
        bytes=10,
        hash_verified=1,
        orphans_removed=0,
        uploaded_paths=["app/main.py"],
    )
    ftp_ctx.fetch_remote_manifest.return_value = {}
    ftp_ctx.verify_remote_manifest.return_value = ([], [])
    monkeypatch.setattr("chabokan_ctl.ship.pipeline.FtpSyncClient", lambda _ftp: ftp_ctx)

    deploy_one(target, client, wait=False)

    assert order[0] == "predeploy"
    assert "restart" in order
