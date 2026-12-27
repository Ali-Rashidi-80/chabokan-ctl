"""Typer + rich-click entrypoint for Chabokan CTL v2."""

from __future__ import annotations

import os
import sys
from pathlib import Path
from types import SimpleNamespace

import rich_click as click
import typer

from chabokan_ctl import __version__
from chabokan_ctl.cli import commands as cmd
from chabokan_ctl.cli import commands_hub as hub_cmd
from chabokan_ctl.cli.usage_assist import (
    build_usage_advice,
    is_usage_exception,
    prepare_argv,
    render_rewrite_notices,
    render_usage_advice,
    usage_exception_message,
)
from chabokan_ctl.core.config import DEFAULT_ENV_FILE, get_project_config, load_env_file
from chabokan_ctl.ui.console import get_console
from chabokan_ctl.ui.trace import install_tracebacks


def help_bi(fa: str, en: str) -> str:
    """CLI ``--help`` label: English only.

    Mixed FA/EN in Click/rich-click columns still triggers BiDi wrap that orphans
    box borders on Windows Terminal / Cursor. ``fa`` is kept for call-site
    documentation / historical compatibility; only ``en`` is shown.
    """
    _ = fa
    return en


click.rich_click.USE_RICH_MARKUP = True
click.rich_click.SHOW_ARGUMENTS = True
click.rich_click.GROUP_ARGUMENTS_OPTIONS = True

app = typer.Typer(
    name="chabokan",
    help=help_bi(
        "Chabokan deploy control",
        "Chabokan deploy control (FTP + API)",
    ),
    no_args_is_help=True,
    rich_markup_mode="rich",
    # Usage mistakes are handled by usage_assist — no scary stack traces.
    pretty_exceptions_enable=False,
    pretty_exceptions_show_locals=False,
    context_settings={"help_option_names": ["-h", "--help"]},
)

services_app = typer.Typer(help=help_bi("Service operations", "Service operations"))
domain_app = typer.Typer(help=help_bi("Domain operations", "Domain operations"))
vps_app = typer.Typer(help=help_bi("Cloud server (VPS) operations", "Cloud server (VPS) operations"))
coupon_app = typer.Typer(help=help_bi("Coupon checks", "Coupon checks"))
ftp_app = typer.Typer(help=help_bi("FTP operations", "FTP operations"))
credentials_app = typer.Typer(help=help_bi("Credentials", "Credentials"))
app.add_typer(services_app, name="services")
app.add_typer(domain_app, name="domain")
app.add_typer(vps_app, name="vps")
app.add_typer(coupon_app, name="coupon")
app.add_typer(ftp_app, name="ftp")
app.add_typer(credentials_app, name="credentials")

_STATE: dict[str, object] = {
    "env_file": str(DEFAULT_ENV_FILE),
    "plain": False,
    "json": False,
    "verbose": False,
}


def _ns(**kwargs: object) -> SimpleNamespace:
    base = {
        "env_file": _STATE["env_file"],
        "plain": _STATE["plain"],
        "json_mode": _STATE["json"],
        "verbose": _STATE["verbose"],
    }
    base.update(kwargs)
    return SimpleNamespace(**base)


_OPTIONAL_ENV_COMMANDS = frozenset({"login", "stacks", "env-hints", "panel-env", "package"})


def _load_env(command: str) -> int | None:
    env_path = Path(str(_STATE["env_file"]))
    try:
        load_env_file(env_path)
    except FileNotFoundError as exc:
        if command not in _OPTIONAL_ENV_COMMANDS:
            get_console().print(f"[red]{exc}[/red]")
            return 1
    return None


def _version_callback(value: bool) -> None:
    if value:
        get_console().print(f"chabokan {__version__}")
        raise typer.Exit(0)


@app.callback()
def global_options(
    env_file: str = typer.Option(
        str(DEFAULT_ENV_FILE),
        "--env-file",
        help="Path to production.env",
    ),
    plain: bool = typer.Option(
        False, "--plain", help="Disable emoji/highlight for plain terminals"
    ),
    json_mode: bool = typer.Option(False, "--json", help="Prefer machine-readable output"),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Verbose logging"),
    rtl: str | None = typer.Option(
        None,
        "--rtl",
        help="RTL probe strategy: auto|shaped|visual|on|off (sets CHABOKAN_RTL)",
    ),
    gui: bool | None = typer.Option(
        None,
        "--gui/--no-gui",
        help="Show Tkinter result dialog (default: auto on Windows)",
    ),
    version: bool | None = typer.Option(
        None,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show version and exit",
    ),
) -> None:
    _STATE["env_file"] = env_file
    _STATE["plain"] = plain
    _STATE["json"] = json_mode
    _STATE["verbose"] = verbose
    _STATE["gui"] = gui
    _ = version
    if plain:
        os.environ["CHABOKAN_PLAIN"] = "1"
    if rtl:
        os.environ["CHABOKAN_RTL"] = rtl.strip().lower()
    if gui is True:
        os.environ["CHABOKAN_GUI"] = "1"
    elif gui is False:
        os.environ["CHABOKAN_GUI"] = "0"
    get_console.cache_clear()
    install_tracebacks()


@app.command("login", help=help_bi("Save Chabokan API token", "Save Chabokan API token"))
def login(
    token: str = typer.Option(..., "--token", "-t", help="Chabokan API token"),
) -> None:
    err = _load_env("login")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_login(_ns(token=token, env_file=_STATE["env_file"])))


@services_app.command("list", help=help_bi("List services", "List services"))
def services_list(
    project_only: bool = typer.Option(True, "--project-only/--all"),
) -> None:
    err = _load_env("services")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_services_list(_ns(project_only=project_only)))


@app.command("service", help=help_bi("Service actions", "Service actions"))
def service(
    action: str = typer.Argument(..., help="start|stop|restart|logs"),
    name: str = typer.Argument(..., help="service key (from chabokan.project.yaml) or main_name"),
    tail: int = typer.Option(40, "--tail"),
    watch: bool = typer.Option(False, "--watch"),
    interval: int = typer.Option(10, "--interval"),
) -> None:
    err = _load_env("service")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(
        cmd.cmd_service_action(
            _ns(action=action, name=name, tail=tail, watch=watch, interval=interval)
        )
    )


@ftp_app.command("test", help=help_bi("FTP connectivity test", "FTP connectivity test"))
def ftp_test(service: str = typer.Argument("all")) -> None:
    err = _load_env("ftp")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_ftp_test(_ns(service=service)))


@ftp_app.command("sync", help=help_bi("FTP sync upload", "FTP sync upload"))
def ftp_sync(
    service: str = typer.Argument("all"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    clean: bool = typer.Option(False, "--clean"),
    force: bool = typer.Option(False, "--force"),
    no_purge_orphans: bool = typer.Option(False, "--no-purge-orphans"),
) -> None:
    err = _load_env("ftp")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(
        cmd.cmd_ftp_sync(
            _ns(
                service=service,
                dry_run=dry_run,
                clean=clean,
                force=force,
                no_purge_orphans=no_purge_orphans,
            )
        )
    )


@app.command("deploy", help=help_bi("Controlled deploy", "Controlled deploy"))
def deploy(
    service: str = typer.Argument("all"),
    dry_run: bool = typer.Option(False, "--dry-run"),
    clean: bool = typer.Option(False, "--clean"),
    force: bool = typer.Option(False, "--force"),
    force_restart: bool = typer.Option(False, "--force-restart"),
    no_purge_orphans: bool = typer.Option(False, "--no-purge-orphans"),
    skip_restart: bool = typer.Option(False, "--skip-restart"),
    wait: bool = typer.Option(False, "--wait"),
    wait_timeout: int | None = typer.Option(None, "--wait-timeout"),
) -> None:
    err = _load_env("deploy")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(
        cmd.cmd_deploy(
            _ns(
                service=service,
                dry_run=dry_run,
                clean=clean,
                force=force,
                force_restart=force_restart,
                no_purge_orphans=no_purge_orphans,
                skip_restart=skip_restart,
                wait=wait,
                wait_timeout=wait_timeout,
            )
        )
    )


@app.command("ship", help=help_bi("Full ship pipeline", "Full ship pipeline"))
def ship(
    service: str = typer.Argument("all"),
    clean: bool = typer.Option(False, "--clean"),
    force: bool = typer.Option(False, "--force"),
    force_restart: bool = typer.Option(False, "--force-restart"),
    no_purge_orphans: bool = typer.Option(False, "--no-purge-orphans"),
    no_wait: bool = typer.Option(False, "--no-wait"),
    wait_timeout: int | None = typer.Option(None, "--wait-timeout"),
    no_health_wait: bool = typer.Option(False, "--no-health-wait"),
    health_timeout: int = typer.Option(600, "--health-timeout"),
    no_connectivity: bool = typer.Option(False, "--no-connectivity"),
    preflight: bool = typer.Option(False, "--preflight"),
    relay_api: bool = typer.Option(False, "--relay-api", help="Use API FTP relay when available"),
    no_relay_auto: bool = typer.Option(
        False, "--no-relay-auto", help="Disable automatic API FTP relay"
    ),
) -> None:
    err = _load_env("ship")
    if err:
        raise typer.Exit(err)
    # Optional relay kwargs — used only when a relay module is installed
    ns = _ns(
        service=service,
        clean=clean,
        force=force,
        force_restart=force_restart,
        no_purge_orphans=no_purge_orphans,
        no_wait=no_wait,
        wait_timeout=wait_timeout,
        no_health_wait=no_health_wait,
        health_timeout=health_timeout,
        no_connectivity=no_connectivity,
        preflight=preflight,
        relay_api=relay_api,
        no_relay_auto=no_relay_auto,
        gui=_STATE.get("gui"),
    )
    raise typer.Exit(cmd.cmd_ship(ns))


@app.command("preflight", help=help_bi("Pre-ship readiness checks", "Pre-ship readiness checks"))
def preflight(service: str = typer.Argument("all")) -> None:
    err = _load_env("preflight")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_preflight(_ns(service=service)))


@app.command("stacks", help=help_bi("Stack profiles", "Stack profiles"))
def stacks(coverage: bool = typer.Option(False, "--coverage")) -> None:
    err = _load_env("stacks")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_stacks(_ns(coverage=coverage)))


@app.command("predeploy-audit", help=help_bi("Pre-deploy log audit", "Pre-deploy log audit"))
def predeploy_audit(service: str = typer.Argument("all")) -> None:
    err = _load_env("predeploy-audit")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_predeploy_audit(_ns(service=service)))


@app.command("cost", help=help_bi("Service cost", "Service cost"))
def cost() -> None:
    err = _load_env("cost")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_cost(_ns()))


@app.command("monitor", help=help_bi("Cost & health monitor", "Cost & health monitor"))
def monitor() -> None:
    err = _load_env("monitor")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_monitor(_ns()))


@app.command("doctor", help=help_bi("Service health doctor", "Service health doctor"))
def doctor(
    service: str = typer.Argument("all"),
    source: str = typer.Option(
        "auto",
        "--source",
        help="Log source: auto|hub|files|both (auto=hub + api file logs)",
    ),
    remote_dir: str | None = typer.Option(
        None,
        "--remote-dir",
        help="FTP path for file logs (default: app/logs for api)",
    ),
) -> None:
    err = _load_env("doctor")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(
        cmd.cmd_doctor(
            _ns(
                service=service,
                source=source,
                remote_dir=remote_dir,
                gui=_STATE.get("gui"),
            )
        )
    )


@app.command("file-logs")
def file_logs(
    service: str = typer.Argument(
        "",
        help="Service key (default: api if configured, else all)",
    ),
    remote_dir: str | None = typer.Option(
        None,
        "--remote-dir",
        help="FTP remote log directory (default: logs/)",
    ),
) -> None:
    """Download and analyze persistent server log files via FTP (not Hub stream)."""
    err = _load_env("file-logs")
    if err:
        raise typer.Exit(err)
    chosen = service.strip()
    if not chosen:
        keys = get_project_config().service_keys()
        chosen = "api" if "api" in keys else (keys[0] if keys else "api")
    raise typer.Exit(
        cmd.cmd_file_logs(_ns(service=chosen, remote_dir=remote_dir, gui=_STATE.get("gui")))
    )


@app.command("menu")
def menu(
    query: str = typer.Argument(
        "",
        help=help_bi("Filter commands by keyword", "Filter commands by keyword"),
    ),
    no_gui: bool = typer.Option(
        False,
        "--no-gui",
        help="Print catalog to terminal (also: chabokan --no-gui menu)",
    ),
    plain: bool = typer.Option(False, "--plain", help="Plain terminal catalog (no GUI)"),
) -> None:
    """Interactive command menu with help, suggestions, and copy."""
    gui_flag = False if no_gui else _STATE.get("gui")
    plain_flag = bool(plain or _STATE.get("plain"))
    raise typer.Exit(cmd.cmd_menu(_ns(query=query, gui=gui_flag, plain=plain_flag)))


@app.command("env-hints", help=help_bi("Environment key hints", "Environment key hints"))
def env_hints(section: str | None = typer.Option(None, "--section")) -> None:
    err = _load_env("env-hints")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_env_hints(_ns(section=section)))


@app.command(
    "panel-env", help=help_bi("Chabokan panel env template", "Chabokan panel env template")
)
def panel_env() -> None:
    err = _load_env("panel-env")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_panel_env(_ns()))


@app.command("status", help=help_bi("Project status", "Project status"))
def status() -> None:
    err = _load_env("status")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_status(_ns()))


@app.command("connectivity", help=help_bi("Network probes", "Network probes"))
def connectivity() -> None:
    err = _load_env("connectivity")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_connectivity(_ns()))


@app.command("rtl-probe")
def rtl_probe(
    json_out: bool = typer.Option(
        False,
        "--json-out",
        help="Machine-readable judgment payload",
    ),
) -> None:
    """Judge Persian terminal display (arabic-reshaper + python-bidi + strategy)."""
    raise typer.Exit(
        cmd.cmd_rtl_probe(
            _ns(
                json_out=json_out or _STATE.get("json"),
                gui=_STATE.get("gui"),
            )
        )
    )


@credentials_app.command(
    "fetch",
    help=help_bi("Fetch bootstrap credentials", "Fetch bootstrap credentials"),
)
def credentials_fetch(
    name: str = typer.Argument(
        "",
        help="Hub service name or project key (or set CHABOKAN_WP_SERVICE)",
    ),
    show_secrets: bool = typer.Option(
        False,
        "--show-secrets",
        help="Print full secret values (default: redacted)",
    ),
) -> None:
    err = _load_env("credentials")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_credentials_fetch(_ns(name=name or None, show_secrets=show_secrets)))


@services_app.command("resize", help=help_bi("Resize service resources", "Resize service resources"))
def services_resize(
    name: str = typer.Argument(..., help="service key or main_name"),
    cpu: float = typer.Option(..., "--cpu"),
    ram: float = typer.Option(..., "--ram"),
    disk: float = typer.Option(..., "--disk"),
    backup_disk: int = typer.Option(..., "--backup-disk"),
    backup_count: int = typer.Option(..., "--backup-count"),
    backup_cycle: str = typer.Option(..., "--backup-cycle"),
    domain_count: int = typer.Option(..., "--domain-count"),
    email_count: int = typer.Option(..., "--email-count"),
    checkout_type: str = typer.Option(..., "--checkout-type"),
    bandwidth: float | None = typer.Option(None, "--bandwidth"),
    new_due_date: str | None = typer.Option(None, "--new-due-date"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    err = _load_env("services")
    if err:
        raise typer.Exit(err)
    payload: dict[str, object] = {
        "cpu": cpu,
        "ram": ram,
        "disk": disk,
        "backup_disk": backup_disk,
        "backup_count": backup_count,
        "backup_cycle": backup_cycle,
        "domain_count": domain_count,
        "email_count": email_count,
        "checkout_type": checkout_type,
    }
    if bandwidth is not None:
        payload["bandwidth"] = bandwidth
    if new_due_date is not None:
        payload["new_due_date"] = new_due_date
    raise typer.Exit(hub_cmd.cmd_service_resize(name, payload, yes=yes))


@app.command("deploy-api", help=help_bi("Hub API zip deploy", "Hub API zip deploy"))
def deploy_api(
    name: str = typer.Argument(..., help="service key or main_name"),
    archive: str = typer.Argument(..., help="path to zip archive"),
    options: str | None = typer.Option(None, "--options", help="optional JSON object string"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    err = _load_env("deploy")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_deploy_api(name, archive, options_json=options, yes=yes))


@domain_app.command("connect", help=help_bi("Connect domain", "Connect domain"))
def domain_connect(
    name: str = typer.Argument(..., help="service key or main_name"),
    domain_name: str = typer.Argument(...),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    err = _load_env("domain")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_domain_connect(name, domain_name, yes=yes))


@domain_app.command("remove", help=help_bi("Remove domain", "Remove domain"))
def domain_remove(
    name: str = typer.Argument(..., help="service key or main_name"),
    domain_name: str = typer.Argument(...),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    err = _load_env("domain")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_domain_remove(name, domain_name, yes=yes))


@coupon_app.command("check", help=help_bi("Check coupon code", "Check coupon code"))
def coupon_check(code: str = typer.Argument(...)) -> None:
    err = _load_env("coupon")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_coupon_check(code))


@vps_app.command("list", help=help_bi("List cloud servers", "List cloud servers"))
def vps_list() -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_list())


@vps_app.command("providers", help=help_bi("List cloud providers", "List cloud providers"))
def vps_providers() -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_providers())


@vps_app.command("locations", help=help_bi("List cloud locations", "List cloud locations"))
def vps_locations(cloud_id: str = typer.Argument(...)) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_locations(cloud_id))


@vps_app.command("plans", help=help_bi("List cloud plans", "List cloud plans"))
def vps_plans(cloud_location_id: str = typer.Argument(...)) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_plans(cloud_location_id))


@vps_app.command("os", help=help_bi("List operating systems", "List operating systems"))
def vps_os(cloud_plan_id: str = typer.Argument(...)) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_os(cloud_plan_id))


@vps_app.command("os-versions", help=help_bi("List OS versions", "List OS versions"))
def vps_os_versions(
    cloud_plan_id: str = typer.Argument(...),
    cloud_template_name: str = typer.Argument(...),
) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_os_versions(cloud_plan_id, cloud_template_name))


@vps_app.command("name-check", help=help_bi("Check hostname availability", "Check hostname availability"))
def vps_name_check(hostname: str = typer.Argument(...)) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_name_check(hostname))


@vps_app.command("create", help=help_bi("Create cloud server", "Create cloud server"))
def vps_create(
    cloud: str = typer.Option(..., "--cloud"),
    cloud_location: str = typer.Option(..., "--location"),
    cloud_plan: str = typer.Option(..., "--plan"),
    cloud_template: str = typer.Option(..., "--os"),
    cloud_template_version: str = typer.Option(..., "--os-version"),
    hostname: str = typer.Option(..., "--hostname"),
    wallet: str = typer.Option(..., "--wallet"),
    checkout_type: str | None = typer.Option(None, "--checkout-type"),
    accept_cloud_description: bool = typer.Option(False, "--accept-cloud-description"),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    payload: dict[str, object] = {
        "cloud": cloud,
        "cloud_location": cloud_location,
        "cloud_plan": cloud_plan,
        "cloud_template": cloud_template,
        "cloud_template_version": cloud_template_version,
        "hostname": hostname,
        "wallet": wallet,
        "accept_cloud_description": accept_cloud_description,
    }
    if checkout_type is not None:
        payload["checkout_type"] = checkout_type
    raise typer.Exit(hub_cmd.cmd_vps_create(payload, yes=yes))


@vps_app.command("action", help=help_bi("VPS power/delete action", "VPS power/delete action"))
def vps_action(
    action: str = typer.Argument(..., help="start|stop|restart|delete"),
    cloud_server_id: str = typer.Argument(...),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_action(action, cloud_server_id, yes=yes))


@vps_app.command("change-wallet", help=help_bi("Change VPS billing wallet", "Change VPS billing wallet"))
def vps_change_wallet(
    cloud_server_id: str = typer.Argument(...),
    wallet: str = typer.Argument(...),
    yes: bool = typer.Option(False, "--yes"),
) -> None:
    err = _load_env("vps")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(hub_cmd.cmd_vps_change_wallet(cloud_server_id, wallet, yes=yes))


@app.command("package", help=help_bi("Local package only", "Local package only"))
def package(
    service: str = typer.Argument("all"),
    no_zip: bool = typer.Option(False, "--no-zip"),
) -> None:
    err = _load_env("package")
    if err:
        raise typer.Exit(err)
    raise typer.Exit(cmd.cmd_package(_ns(service=service, no_zip=no_zip)))


def main(argv: list[str] | None = None) -> int:
    cmd._configure_stdio()
    info = getattr(app, "info", None)
    if info is not None:
        try:
            project = get_project_config()
            info.help = f"{project.display_name_en} — Chabokan control (FTP + API)"
        except (OSError, KeyError, ValueError, RuntimeError):
            info.help = "Chabokan control (FTP + API)"

    raw = list(argv) if argv is not None else list(sys.argv[1:])
    rewrite = prepare_argv(raw)
    if rewrite.notices:
        render_rewrite_notices(rewrite.notices)

    try:
        # standalone_mode=False → Click returns exit codes instead of sys.exit().
        # Commands raise typer.Exit(n) which becomes the return value here.
        result = app(args=list(rewrite.argv), standalone_mode=False)
        if result is None:
            return 0
        return int(result)
    except typer.Exit as exc:
        code = exc.exit_code
        return 0 if code is None else int(code)
    except SystemExit as exc:
        code = exc.code
        if code is None:
            return 0
        return int(code) if isinstance(code, int) else 1
    except BaseException as exc:
        if is_usage_exception(exc):
            advice = build_usage_advice(
                rewrite.argv,
                message=usage_exception_message(exc),
                exc=exc,
            )
            render_usage_advice(advice)
            return int(getattr(exc, "exit_code", 2) or 2)
        # Non-usage failures: keep rich traceback for real bugs
        if isinstance(exc, Exception):
            get_console().print_exception()
            return 1
        raise


if __name__ == "__main__":
    raise SystemExit(main())
