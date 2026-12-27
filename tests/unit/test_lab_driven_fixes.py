"""Offline lab: discover UX/exit bugs, then assert they stay fixed in real code."""

from __future__ import annotations

from pathlib import Path

from .sim_harness import install_sim_world

SRC = Path(__file__).resolve().parents[2] / "src" / "chabokan_ctl"


def test_lab_main_exit_code_nonzero_on_ship_fail(tmp_path, monkeypatch) -> None:
    """Lab finding (already fixed once): main() must not swallow non-zero exits."""
    install_sim_world(monkeypatch, tmp_path, force_upload=True)
    from chabokan_ctl.cli import app as app_mod
    from chabokan_ctl.cli.app import main

    def _fail_ship(*_a, **_k):
        return 1

    monkeypatch.setattr(app_mod.cmd, "cmd_ship", _fail_ship)
    monkeypatch.setattr(app_mod, "_load_env", lambda _c: None)
    assert main(["--no-gui", "ship", "api", "--no-connectivity"]) == 1


def test_lab_ship_complete_uses_stylekit_not_ad_hoc_panel() -> None:
    """Lab finding: Ship complete should use finish_banner/make_panel, not raw Panel.fit."""
    text = (SRC / "cli" / "commands.py").read_text(encoding="utf-8")
    ship = text[text.find("def cmd_ship") : text.find("def cmd_deploy")]
    assert "Ship complete" in ship
    # Prefer finish_banner or make_panel — forbid lone Panel.fit title=Ship complete
    assert 'title="Ship complete"' not in ship and "title='Ship complete'" not in ship


def test_lab_deploy_uses_section_rule_not_raw_bold_rule() -> None:
    text = (SRC / "cli" / "commands.py").read_text(encoding="utf-8")
    deploy = text[text.find("def cmd_deploy") : text.find("def stats_hint")]
    assert 'console.rule(f"[bold]Deploy' not in deploy
    assert "section_rule" in deploy or "emit.rule" in deploy


def test_lab_service_action_uses_emit_for_ok_fail() -> None:
    text = (SRC / "cli" / "commands.py").read_text(encoding="utf-8")
    block = text[text.find("def cmd_service_action") : text.find("def cmd_ftp_test")]
    assert "[green]{args.action} OK[/green]" not in block
    assert "emit.ok" in block or "finish_banner" in block


def test_lab_predeploy_skipped_copy_via_sim(tmp_path, monkeypatch, capsys) -> None:
    """Lab finding: noop ship must say skipped, not clean."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=False)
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
            preflight=False,
            relay_api=False,
            no_relay_auto=True,
            gui=False,
        )
    )
    assert rc == 0
    out = capsys.readouterr().out.lower()
    assert "skipped" in out
    assert "audits clean" not in out


def test_lab_doctor_nonzero_when_warnings(tmp_path, monkeypatch, capsys) -> None:
    """Lab finding: doctor must surface issues and exit non-zero for warn/error logs."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True)
    from chabokan_ctl.cli import commands as cmd
    from tests.unit import sim_harness as harness

    # Inject a clear error-severity line the analyzer treats as actionable.
    def _noisy(self, main_name: str, action: str) -> str:
        self.world.actions.append((main_name, action))
        if action == "logs":
            return (
                "ERROR: ModuleNotFoundError: No module named 'missingpkg'\n"
                "Uvicorn running on http://0.0.0.0:8000\n"
            )
        return '{"ok": true}'

    monkeypatch.setattr(harness.FakeApiClient, "service_action", _noisy)
    rc = cmd.cmd_doctor(world.ns(service="api", source="hub", remote_dir=None, gui=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "Doctor found issues" in out or "found issues" in out.lower()


def _ship_ns(world, **extra):
    base = dict(
        service="api",
        clean=False,
        force=False,
        force_restart=False,
        no_purge_orphans=False,
        no_wait=False,
        wait_timeout=30,
        no_health_wait=False,
        health_timeout=5,
        no_connectivity=True,
        preflight=False,
        relay_api=False,
        no_relay_auto=True,
        gui=False,
    )
    base.update(extra)
    return world.ns(**base)


def test_lab_staging_fail_exits_nonzero(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: staging crash must fail the step, show guide, exit 1."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, stage_fail=True)
    from chabokan_ctl.cli import commands as cmd
    from chabokan_ctl.cli.app import main

    rc = cmd.cmd_ship(_ship_ns(world, no_health_wait=True, no_wait=True))
    out = capsys.readouterr().out
    assert rc == 1
    assert "Staging guide" in out or "Staging failed" in out
    assert "simulated staging failure" in out.lower() or "vite build failed" in out.lower()

    main_rc = main(
        ["--no-gui", "ship", "api", "--no-connectivity", "--no-wait", "--no-health-wait"]
    )
    assert main_rc == 1


def test_lab_ftp_fail_exits_nonzero(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: FTP connect timeout must show Deploy guide and exit 1."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, ftp_fail=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_ship(_ship_ns(world, no_health_wait=True, no_wait=True))
    out = capsys.readouterr().out
    assert rc == 1
    assert "Deploy guide" in out or "Deploy failed" in out
    assert "ftp" in out.lower()


def test_lab_health_timeout_marks_step_not_ok(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: health wait timeout must flip step.ok and show timeout copy.

    Previously all_ok could go False while tree still showed the deploy as OK.
    """
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, health_fail=True)
    from chabokan_ctl.cli import commands as cmd
    from chabokan_ctl.ship import pipeline

    report = pipeline.run_ship(
        ["api"],
        wait=True,
        wait_timeout=30,
        health_wait=True,
        health_timeout=5,
        force_restart=True,
    )
    assert report["all_ok"] is False
    step = report["deploys"][0]
    assert step.get("ok") is False
    assert step.get("health_wait_ok") is False
    assert "health wait timed out" in str(step.get("error") or "").lower()

    rc = cmd.cmd_ship(_ship_ns(world, force_restart=True))
    out = capsys.readouterr().out
    assert rc == 1
    assert "health wait timed out" in out.lower() or "timeout" in out.lower()


def test_lab_orphan_purge_abort_stays_visible(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: mass-delete guard aborts purge but deploy continues.

    Bug found: abort was silent in report (orphans=0 looked like a clean tree).
    """
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, orphan_purge_abort=True)
    from chabokan_ctl.cli import commands as cmd
    from chabokan_ctl.ship import pipeline

    report = pipeline.run_ship(
        ["api"],
        wait=False,
        health_wait=False,
        force_restart=False,
    )
    step = report["deploys"][0]
    assert step.get("ok") is True
    assert step.get("orphan_purge_aborted") is True
    assert (step.get("ftp") or {}).get("orphan_purge_aborted") is True

    rc = cmd.cmd_ship(_ship_ns(world, no_wait=True, no_health_wait=True))
    out = capsys.readouterr().out
    assert rc == 0
    assert "orphan purge skipped" in out.lower() or "purge aborted" in out.lower()
    assert "[yellow]" not in out


def test_lab_preflight_fail_blocks_ship(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: failed preflight must abort ship before deploy (rc=1)."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, ftp_fail=True)
    from chabokan_ctl.cli import commands as cmd

    pre_rc = cmd.cmd_preflight(world.ns(service="api"))
    pre_out = capsys.readouterr().out
    assert pre_rc == 1
    assert "preflight fail" in pre_out.lower() or "preflight failed" in pre_out.lower()

    ship_rc = cmd.cmd_ship(_ship_ns(world, preflight=True, no_wait=True, no_health_wait=True))
    ship_out = capsys.readouterr().out
    assert ship_rc == 1
    assert "ship aborted" in ship_out.lower()
    # Must not reach a successful ship completion after abort.
    assert "staging failed" not in ship_out.lower()


def test_lab_preflight_api_fail(tmp_path, monkeypatch, capsys) -> None:
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, api_fail=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_preflight(world.ns(service="api"))
    out = capsys.readouterr().out
    assert rc == 1
    assert "api token" in out.lower() or "unauthorized" in out.lower()


def test_lab_preflight_health_fail(tmp_path, monkeypatch, capsys) -> None:
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, health_fail=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_preflight(world.ns(service="api"))
    out = capsys.readouterr().out
    assert rc == 1
    assert "http" in out.lower()
    assert "fail" in out.lower()


def test_lab_ftp_verify_recoverable(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: missing remote heals via forced re-upload; ship succeeds."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, verify_fail_once=True)
    from chabokan_ctl.cli import commands as cmd
    from chabokan_ctl.ship import pipeline

    report = pipeline.run_ship(["api"], wait=False, health_wait=False)
    step = report["deploys"][0]
    assert step.get("ok") is True
    assert (step.get("ftp_verify") or {}).get("ok") is True
    assert int((step.get("ftp_verify") or {}).get("recovered") or 0) >= 1

    rc = cmd.cmd_ship(_ship_ns(world, no_wait=True, no_health_wait=True))
    out = capsys.readouterr().out
    assert rc == 0
    assert "auto-recovered" in out.lower() or "recover" in out.lower()
    assert "[red]" not in out
    assert "[yellow]Recovering" not in out


def test_lab_ftp_verify_hard_fail_blocks_restart(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: persistent hash mismatch fails deploy and blocks restart."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, verify_fail_hard=True)
    from chabokan_ctl.cli import commands as cmd
    from chabokan_ctl.ship import pipeline

    report = pipeline.run_ship(["api"], wait=False, health_wait=False)
    step = report["deploys"][0]
    assert step.get("ok") is False
    assert step.get("skip_reason") == "ftp_verify_failed"
    assert (step.get("ftp_verify") or {}).get("ok") is False
    assert step.get("restarted") is False

    rc = cmd.cmd_ship(_ship_ns(world, no_wait=True, no_health_wait=True))
    out = capsys.readouterr().out
    assert rc == 1
    assert "ftp verify" in out.lower() or "verify fail" in out.lower()
    assert "restart blocked" in out.lower()
    assert "FTP verify guide" in out or "verify guide" in out.lower()


def test_lab_connectivity_stealth_502_ok(tmp_path, monkeypatch, capsys) -> None:
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_connectivity(world.ns())
    out = capsys.readouterr().out
    assert rc == 0
    assert "502" in out
    assert "stealth" in out.lower()
    assert "fail" not in out.lower() or "failed: 0" in out.lower()


def test_lab_connectivity_fail_fails_ship(tmp_path, monkeypatch, capsys) -> None:
    """Successful deploy must still surface connectivity failure exit code."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, connectivity_fail=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_ship(_ship_ns(world, no_wait=True, no_health_wait=True, no_connectivity=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "connectivity" in out.lower() or "failed: 1" in out.lower()


def test_lab_stealth_502_shown_in_health_recap(tmp_path, monkeypatch, capsys) -> None:
    """Stealth 502 must render as OK with note — not as a bare failure code."""
    install_sim_world(monkeypatch, tmp_path, force_upload=True)
    from chabokan_ctl.ship import pipeline

    report = pipeline.run_ship(
        ["api"], wait=True, wait_timeout=30, health_wait=True, health_timeout=5, force_restart=True
    )
    assert report["all_ok"] is True
    step = report["deploys"][0]
    health = step.get("health") or []
    stealth = [h for h in health if h.get("status") == 502]
    assert stealth, "expected stealth 502 probe row"
    assert all(h.get("ok") for h in stealth)

    pipeline.render_ship_completion_dashboard(report)
    out = capsys.readouterr().out
    assert "stealth" in out.lower() or "502" in out


def test_lab_build_wait_timeout_fails_ship(tmp_path, monkeypatch, capsys) -> None:
    """Hard-fail lab: sticky building logs + bad HTTP must fail with build timeout."""
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, build_fail=True)
    from chabokan_ctl.cli import commands as cmd
    from chabokan_ctl.ship import pipeline

    report = pipeline.run_ship(
        ["api"],
        wait=True,
        wait_timeout=30,
        health_wait=False,
        force_restart=True,
    )
    assert report["all_ok"] is False
    step = report["deploys"][0]
    assert step.get("ok") is False
    assert step.get("skip_reason") == "build_wait_timeout"
    assert "build wait timed out" in str(step.get("error") or "").lower()
    assert (step.get("logs") or {}).get("ready") is False

    rc = cmd.cmd_ship(
        _ship_ns(
            world,
            no_wait=False,
            wait_timeout=30,
            no_health_wait=True,
            force_restart=True,
        )
    )
    out = capsys.readouterr().out
    assert rc == 1
    assert "build wait timed out" in out.lower()
    assert "[yellow]Build wait timeout" not in out


def test_lab_doctor_source_both_file_logs_fail(tmp_path, monkeypatch, capsys) -> None:
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, file_logs_fail=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_doctor(world.ns(service="api", source="both", remote_dir=None, gui=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "file logs" in out.lower()
    assert "Doctor found issues" in out


def test_lab_doctor_source_both_file_log_errors(tmp_path, monkeypatch, capsys) -> None:
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, file_logs_errors=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_doctor(world.ns(service="api", source="both", remote_dir=None, gui=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "file logs" in out.lower()
    assert "error" in out.lower()


def test_lab_file_logs_fail_exits_nonzero(tmp_path, monkeypatch, capsys) -> None:
    world = install_sim_world(monkeypatch, tmp_path, force_upload=True, file_logs_fail=True)
    from chabokan_ctl.cli import commands as cmd

    rc = cmd.cmd_file_logs(world.ns(service="api", remote_dir=None, gui=False))
    out = capsys.readouterr().out
    assert rc == 1
    assert "file logs" in out.lower()
    assert "found issues" in out.lower() or "failed" in out.lower()
    assert "magenta" not in out.lower()
