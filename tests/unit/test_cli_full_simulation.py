"""100% CLI coverage via ultra-realistic offline simulation (no production I/O)."""

from __future__ import annotations

import re

import pytest
from rich.console import Console

from chabokan_ctl.ui.stylekit import CHABOKAN_THEME

from .sim_harness import all_cmd_specs, install_sim_world

_LEAK_RE = re.compile(
    r"\[(?:/?error|/?warn|/?build|/?success|/?meta|/?bold)\]",
    re.IGNORECASE,
)

# Commands that may legitimately return non-zero in the sim (warnings / incomplete).
_ALLOW_NONZERO = {
    "doctor",  # hub logs include slow-warning patterns in some stacks
}


@pytest.fixture()
def world(tmp_path, monkeypatch):
    return install_sim_world(monkeypatch, tmp_path, force_upload=True)


def test_every_cli_command_runs_offline(world, monkeypatch, capsys) -> None:
    """Invoke every cmd_* surface against the fake Chabokan world."""
    from . import sim_harness as harness

    clean_log = (
        "INFO:     Uvicorn running on http://0.0.0.0:8000\n"
        "INFO:     Application startup complete\n"
    )

    orig = harness.FakeApiClient.service_action

    def _clean_logs(self, main_name: str, action: str) -> str:
        self.world.actions.append((main_name, action))
        if action == "logs":
            if "web" in main_name:
                return harness.READY_WEB_LOG
            if "wp" in main_name:
                return orig(self, main_name, action)
            return clean_log
        if action == "restart":
            self.world.restarts.append(main_name)
        return '{"ok": true}'

    monkeypatch.setattr(harness.FakeApiClient, "service_action", _clean_logs)

    results: dict[str, int] = {}
    for name, runner in all_cmd_specs(world):
        if name == "ship-via-main":
            continue
        rc = runner()
        results[name] = rc
        if name in _ALLOW_NONZERO:
            assert rc in (0, 1), f"{name} unexpected rc={rc}"
        else:
            assert rc == 0, f"{name} failed with rc={rc}"

    required = {
        "rtl-probe",
        "login",
        "services-list",
        "service-logs",
        "service-restart",
        "ftp-test",
        "ftp-sync-dry",
        "ftp-sync",
        "cost",
        "monitor",
        "doctor",
        "file-logs",
        "menu-headless",
        "preflight",
        "stacks",
        "predeploy-audit",
        "ship",
        "deploy",
        "status",
        "env-hints",
        "panel-env",
        "credentials-fetch",
        "connectivity",
        "package",
    }
    missing = required - set(results)
    assert not missing, f"missing command coverage: {sorted(missing)}"

    assert any(a[1] == "restart" for a in world.actions) or world.restarts
    assert world.subprocess_calls, "package/panel-env/connectivity must hit fake subprocess"

    out = capsys.readouterr().out + capsys.readouterr().err
    leaks = _LEAK_RE.findall(out)
    assert not leaks, f"markup leaked in CLI output: {sorted(set(leaks))}"


def test_ship_and_deploy_change_and_noop_paths(tmp_path, monkeypatch, capsys) -> None:
    """Ship with content change (restart) and noop (skip restart) — both offline."""
    chg = tmp_path / "chg"
    chg.mkdir()
    world = install_sim_world(monkeypatch, chg, force_upload=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_ship(
        world.ns(
            service="api",
            clean=False,
            force=False,
            force_restart=False,
            no_purge_orphans=False,
            no_wait=True,
            wait_timeout=30,
            no_health_wait=True,
            health_timeout=30,
            no_connectivity=True,
            preflight=True,
            relay_api=False,
            no_relay_auto=True,
            gui=False,
        )
    )
    assert rc == 0
    assert world.restarts or any(a[1] == "restart" for a in world.actions)

    noop = tmp_path / "noop"
    noop.mkdir()
    world2 = install_sim_world(monkeypatch, noop, force_upload=False)
    rc2 = cmd.cmd_ship(
        world2.ns(
            service="api",
            clean=False,
            force=False,
            force_restart=False,
            no_purge_orphans=False,
            no_wait=True,
            wait_timeout=30,
            no_health_wait=True,
            health_timeout=30,
            no_connectivity=True,
            preflight=False,
            relay_api=False,
            no_relay_auto=True,
            gui=False,
        )
    )
    assert rc2 == 0


def test_main_entry_ship_offline(tmp_path, monkeypatch) -> None:
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True)
    from chabokan_ctl.cli.app import main

    # --no-gui is a root callback option (before the subcommand).
    rc = main(
        [
            "--no-gui",
            "ship",
            "api",
            "--no-wait",
            "--no-health-wait",
            "--no-connectivity",
        ]
    )
    assert rc == 0
    assert world.restarts or any(a[1] == "restart" for a in world.actions)


def test_main_entry_all_top_level_help_and_version() -> None:
    from chabokan_ctl.cli.app import main

    assert main(["--help"]) == 0
    assert main(["--version"]) == 0


@pytest.mark.parametrize(
    "argv",
    [
        ["status"],
        ["cost"],
        ["monitor"],
        ["preflight"],
        ["stacks"],
        ["services", "list"],
        ["ftp", "test", "all"],
        ["doctor", "all", "--source", "hub"],
        ["--no-gui", "menu"],
        ["rtl-probe"],
        ["env-hints"],
        ["connectivity"],
        ["package", "api", "--no-zip"],
        ["predeploy-audit", "all"],
        ["credentials", "fetch", "sim-wp"],
        ["panel-env"],
        ["file-logs", "api"],
        ["ftp", "sync", "api", "--dry-run"],
        ["deploy", "api", "--dry-run"],
        ["service", "logs", "api", "--tail", "10"],
        ["--no-gui", "ship", "all", "--no-wait", "--no-health-wait", "--no-connectivity"],
        ["coupon", "check", "TEST"],
        ["deploy-api", "api", "missing.zip"],
        ["domain", "connect", "web", "example.com"],
        ["domain", "remove", "web", "example.com"],
        ["services", "resize", "api", "--cpu", "0.5", "--ram", "0.5", "--disk", "5", "--backup-disk", "0", "--backup-count", "0", "--backup-cycle", "daily", "--domain-count", "1", "--email-count", "0", "--checkout-type", "hourly"],
        ["vps", "list"],
        ["vps", "providers"],
        ["vps", "locations", "1"],
        ["vps", "plans", "1"],
        ["vps", "os", "1"],
        ["vps", "os-versions", "1", "ubuntu"],
        ["vps", "name-check", "test-host"],
        ["vps", "create", "--cloud", "1", "--location", "1", "--plan", "1", "--os", "ubuntu", "--os-version", "24.04", "--hostname", "test-host", "--wallet", "1"],
        ["vps", "action", "delete", "1"],
        ["vps", "change-wallet", "1", "1"],
    ],
)
def test_main_argv_matrix_offline(tmp_path, monkeypatch, argv) -> None:
    install_sim_world(monkeypatch, tmp_path, force_upload=True)
    import json
    from unittest.mock import MagicMock

    from chabokan_ctl.core.api_client import ChabokanApiClient

    def _fake_request(self, method, path, **kwargs):
        r = MagicMock()
        r.status_code = 200
        r.text = json.dumps({"ok": True, "path": path})
        r.content = r.text.encode("utf-8")
        r.json.return_value = {"ok": True, "path": path}
        return r

    monkeypatch.setattr(ChabokanApiClient, "_request", _fake_request)
    from chabokan_ctl.cli.app import main

    rc = main(list(argv))
    assert rc in (0, 1, 2), f"argv={argv} rc={rc}"


def test_simulation_covers_every_registered_cli_command() -> None:
    """Guard: if a new Typer command is added, simulation matrix must include it."""
    from chabokan_ctl.cli.app import app

    names: set[str] = set()
    for cmd in app.registered_commands or []:
        if cmd.name:
            names.add(cmd.name)
    for group in app.registered_groups or []:
        gname = group.name or ""
        for cmd in group.typer_instance.registered_commands or []:
            if cmd.name:
                names.add(f"{gname} {cmd.name}" if gname else cmd.name)

    covered = {
        "connectivity",
        "cost",
        "deploy",
        "doctor",
        "env-hints",
        "file-logs",
        "login",
        "menu",
        "monitor",
        "package",
        "panel-env",
        "predeploy-audit",
        "preflight",
        "rtl-probe",
        "service",
        "ship",
        "stacks",
        "status",
        "services list",
        "ftp test",
        "ftp sync",
        "credentials fetch",
        "coupon check",
        "deploy-api",
        "domain connect",
        "domain remove",
        "services resize",
        "vps action",
        "vps change-wallet",
        "vps create",
        "vps list",
        "vps locations",
        "vps name-check",
        "vps os",
        "vps os-versions",
        "vps plans",
        "vps providers",
    }
    missing = names - covered
    assert not missing, f"new CLI commands lack offline simulation coverage: {sorted(missing)}"


def test_render_surfaces_under_sim_data(world) -> None:
    """Dashboard renderables with sim billing/wallets — no markup leaks."""
    from chabokan_ctl.billing.billing import summarize_services, wallet_display_name
    from chabokan_ctl.ship.pipeline import (
        _render_runway_panel,
        _render_wallet_table,
        _summarize_predeploy_audits,
        render_cost_table,
        render_predeploy_ship_summary,
    )

    client = __import__(
        "chabokan_ctl.cli.commands", fromlist=["ChabokanApiClient"]
    ).ChabokanApiClient()
    services = client.list_services()
    billing = summarize_services(services, name_prefix="sim")
    wallets = client.list_wallets()
    assert wallet_display_name(wallets[0]["name"]) == "Primary"

    c = Console(
        theme=CHABOKAN_THEME,
        force_terminal=True,
        width=100,
        record=True,
        legacy_windows=False,
    )
    c.print(render_cost_table(billing))
    c.print(_render_wallet_table(wallets))
    runway = _render_runway_panel(wallets, billing)
    assert runway is not None
    c.print(runway)
    summary = _summarize_predeploy_audits(
        [{"label": "API", "service": "sim-api", "predeploy_audit_skipped": True}]
    )
    c.print(render_predeploy_ship_summary(summary))
    text = c.export_text()
    assert not _LEAK_RE.search(text)
    assert "Primary" in text
    assert "skipped" in text.lower()
