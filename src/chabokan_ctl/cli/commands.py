from __future__ import annotations

import argparse
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

from rich import box
from rich.panel import Panel
from rich.table import Table

from chabokan_ctl import __version__
from chabokan_ctl.billing.billing import format_toman, summarize_services
from chabokan_ctl.core.api_client import ChabokanApiClient, ChabokanApiError
from chabokan_ctl.core.config import (
    DEFAULT_ENV_FILE,
    REPO_ROOT,
    ServiceTarget,
    build_service_targets,
    get_project_config,
    load_env_file,
)
from chabokan_ctl.core.credentials import fetch_remote_credentials, redact_secret
from chabokan_ctl.ftp.ftp_client import FtpSyncClient, OrphanPurgeAborted
from chabokan_ctl.health.health import check_service_health
from chabokan_ctl.logs.logs_analysis import analyze_logs, tail_lines
from chabokan_ctl.ship.pipeline import (
    deploy_one,
    render_cost_table,
    render_monitor_dashboard,
    render_ship_completion_dashboard,
    run_predeploy_audit_all,
    run_preflight,
    run_ship,
)
from chabokan_ctl.ship.staging import cleanup_stage, stage_service
from chabokan_ctl.ui.console import get_console, print_ui
from chabokan_ctl.ui.stylekit import (
    finish_banner,
    get_emit,
    make_panel,
    make_progress,
    make_table,
    section_rule,
)

logger = logging.getLogger(__name__)
_STDLIB_SUBPROCESS_RUN = subprocess.run

console = get_console()
emit = get_emit(console)


def _configure_stdio() -> None:
    """Windows consoles often use cp1252; keep Unicode help/output working."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is None:
            continue
        try:
            reconfigure(encoding="utf-8", errors="replace")
        except (OSError, ValueError) as exc:
            logger.debug("Failed to reconfigure stdio stream encoding: %s", exc)


def _safe_print(text: str) -> None:
    print_ui(text)


def cmd_rtl_probe(args: Any) -> int:
    """Print / judge Persian display pipeline for the current terminal."""
    import json
    import os

    from chabokan_ctl.ui.rtl import format_rtl_probe_report, judge_rtl_pipeline

    report = judge_rtl_pipeline()
    if bool(getattr(args, "json_out", False)):
        from chabokan_ctl.ui.rtl import detect_rtl_terminal_extension, rank_host_strategies

        ranks = rank_host_strategies(modern_bidi_host=report.modern_bidi_host)
        payload = {
            "ok": report.ok,
            "mode": report.mode,
            "strategy": report.strategy,
            "modern_bidi_host": report.modern_bidi_host,
            "stdout_tty": report.stdout_tty,
            "reshaper_available": report.reshaper_available,
            "bidi_available": report.bidi_available,
            "rtl_terminal_extension": detect_rtl_terminal_extension(),
            "best": {
                "id": ranks[0].id,
                "score": ranks[0].score,
                "verdict": ranks[0].verdict,
                "why": ranks[0].why,
            },
            "ranked": [
                {"id": r.id, "score": r.score, "verdict": r.verdict, "why": r.why} for r in ranks
            ],
            "scenario_pass": sum(1 for v in report.scenario_verdicts if v.ok),
            "scenario_fail": sum(1 for v in report.scenario_verdicts if not v.ok),
            "scenarios": [
                {
                    "kind": v.kind.value,
                    "ok": v.ok,
                    "notes": list(v.notes),
                }
                for v in report.scenario_verdicts
            ],
            "judgments": list(report.judgments),
            "samples": [
                {
                    "name": s.name,
                    "logical": s.logical,
                    "shaped": s.shaped,
                    "visual": s.visual,
                    "active": s.active,
                }
                for s in report.samples
            ],
        }
        # Raw JSON — do not run through PersianConsole (would reshape samples).
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        return 0 if report.ok else 1

    # Human report must show logical vs shaped vs visual side-by-side unaltered.
    sys.stdout.write(format_rtl_probe_report(report) + "\n")
    try:
        import tkinter as tk

        from chabokan_ctl.ui.fonts import describe_font_choice

        root = tk.Tk()
        root.withdraw()
        sys.stdout.write(f"fonts: {describe_font_choice(root)}\n")
        root.destroy()
    except Exception as exc:
        sys.stdout.write(f"fonts: (Tk unavailable: {exc})\n")

    from chabokan_ctl.ui.result_dialog import gui_enabled

    show_gui = getattr(args, "gui", None)
    # JSON / headless: never block on Tk compare window.
    if not bool(getattr(args, "json_out", False)) and gui_enabled(
        explicit=show_gui if show_gui is not None else False
    ):
        try:
            from chabokan_ctl.ui.rtl_judge_gui import show_strategy_compare_dialog

            show_strategy_compare_dialog(block=True)
        except Exception as exc:
            sys.stdout.write(f"gui-judge: skipped ({exc})\n")

    # Also emit the *active* strategy line via normal UI path for live eyeballing.
    os.environ.setdefault("CHABOKAN_RTL", report.mode)
    print_ui("active preview: restart skipped — metadata only")
    return 0 if report.ok else 1


def _project_service_names() -> tuple[str, ...]:
    return tuple(s.service_name for s in get_project_config().services)


def _resolve_services(keys: list[str], targets: dict[str, ServiceTarget]) -> list[ServiceTarget]:
    out: list[ServiceTarget] = []
    available = ", ".join([*sorted(targets.keys()), "all"])
    for key in keys:
        if key in targets:
            out.append(targets[key])
        else:
            raise SystemExit(f"Unknown service key '{key}'. Available: {available}")
    return out


def _keys_from_arg(value: str, targets: dict[str, ServiceTarget] | None = None) -> list[str]:
    if value == "all":
        if targets:
            return list(targets.keys())
        keys = get_project_config().service_keys()
        return list(keys) if keys else ["api", "web"]
    return [value]


def cmd_login(args: Any) -> int:
    env_path = Path(args.env_file)
    token = args.token.strip()
    if not token:
        console.print("[red]Token is required[/red]")
        return 1
    lines: list[str] = []
    if env_path.is_file():
        lines = env_path.read_text(encoding="utf-8").splitlines()
    updated = False
    new_lines: list[str] = []
    for line in lines:
        if line.startswith("CHABOKAN_API_TOKEN="):
            new_lines.append(f"CHABOKAN_API_TOKEN={token}")
            updated = True
        else:
            new_lines.append(line)
    if not updated:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        new_lines.append(f"CHABOKAN_API_TOKEN={token}")
    env_path.parent.mkdir(parents=True, exist_ok=True)
    env_path.write_text("\n".join(new_lines) + "\n", encoding="utf-8")
    console.print(
        Panel.fit(
            f"API token saved to [cyan]{env_path}[/cyan]",
            title="Chabokan login",
            border_style="green",
        )
    )
    return 0


def cmd_services_list(args: Any) -> int:
    client = ChabokanApiClient()
    services = client.list_services()
    if args.project_only:
        prefix = get_project_config().project_prefix
        services = [s for s in services if str(s.get("main_name", "")).startswith(prefix)]
    table = Table(title="Chabokan services", box=box.ROUNDED)
    table.add_column("main_name", style="cyan")
    table.add_column("platform")
    table.add_column("status")
    table.add_column("ram")
    table.add_column("cpu")
    table.add_column("disk")
    table.add_column("Toman/hour", justify="right")
    table.add_column("Type")
    for svc in services:
        platform = (svc.get("platform") or {}).get("name", "")
        table.add_row(
            str(svc.get("main_name", "")),
            platform,
            str(svc.get("status", "")),
            str(svc.get("ram", "")),
            str(svc.get("cpu", "")),
            str(svc.get("disk", "")),
            format_toman(int(svc.get("checkout_price") or 0)),
            str(svc.get("checkout_type", "")),
        )
    console.print(table)
    return 0


def cmd_service_action(args: Any) -> int:
    targets = build_service_targets()
    name = args.name
    if name in targets:
        name = targets[name].service_name
    client = ChabokanApiClient()
    try:
        result = client.service_action(name, args.action)
    except ChabokanApiError as exc:
        emit.error(str(exc))
        return 1
    if args.action == "logs":
        analysis = analyze_logs(result)
        console.print(
            make_panel(
                tail_lines(result, args.tail, dedupe_placeholders=True),
                title_fa=f"Logs: {name}",
                title_en=f"Logs: {name}",
                kind="warn" if analysis.issues else "ok",
            )
        )
        if analysis.issues:
            itable = make_table(
                "Issues detected",
                [
                    ("Severity", {"width": 10}),
                    ("Suggestion", {"ratio": 2}),
                ],
                title_en="Issues detected",
            )
            for issue in analysis.issues:
                style = "error" if issue.severity == "error" else "warn"
                itable.add_row(f"[{style}]{issue.severity}[/{style}]", issue.suggestion)
            console.print(itable)
        if args.watch:
            return cmd_logs_watch_name(name, args.interval)
    else:
        api_failed = False
        api_err_msg = ""
        if result.strip():
            try:
                import json as _json

                parsed = _json.loads(result)
            except Exception:
                parsed = None
            if isinstance(parsed, dict) and parsed.get("success") is False:
                api_failed = True
                data_obj = parsed.get("data")
                if isinstance(data_obj, dict):
                    api_err_msg = str(data_obj.get("message") or data_obj.get("detail") or "")
                    code = data_obj.get("code")
                    if code is not None:
                        api_err_msg = f"code {code}: {api_err_msg}".strip(": ")
                if not api_err_msg:
                    api_err_msg = str(parsed.get("message") or parsed.get("detail") or result[:300])
        if api_failed:
            emit.error(f"{args.action} failed — {name} ({api_err_msg})")
            if result.strip():
                emit.dim(result[:500])
            return 1
        emit.ok(f"{args.action} OK — {name}")
        if result.strip():
            emit.dim(result[:500])
    return 0


def cmd_ftp_test(args: Any) -> int:
    targets = build_service_targets()
    selected = _resolve_services(_keys_from_arg(args.service, targets), targets)
    ok = True
    for target in selected:
        if not target.ftp.host:
            emit.dim(f"Skip FTP {target.label} (managed service without FTP host)")
            continue
        try:
            with FtpSyncClient(target.ftp) as ftp:
                entries = ftp.test_list()
            emit.ok(f"FTP {target.label} → {target.ftp.host} ({len(entries)} entries)")
        except Exception as exc:
            ok = False
            emit.error(f"FTP {target.label} → {exc}")
    console.print(
        finish_banner(
            ok,
            "FTP checks passed" if ok else "FTP checks failed",
            "FTP checks passed" if ok else "FTP checks failed",
        )
    )
    return 0 if ok else 1


def cmd_ftp_sync(args: Any) -> int:
    targets = build_service_targets()
    selected = _resolve_services(_keys_from_arg(args.service, targets), targets)
    ok = True
    for target in selected:
        if not target.ftp.host:
            emit.dim(f"Skip FTP sync {target.label} (managed service without FTP host)")
            continue
        try:
            stage = stage_service(target.key)
            console.print(
                Panel.fit(
                    f"{target.label} → {target.ftp.host}\nStage: {stage}",
                    title="FTP sync",
                )
            )
            if args.dry_run:
                files = list(stage.rglob("*"))
                file_count = sum(1 for p in files if p.is_file())
                size_mb = sum(p.stat().st_size for p in files if p.is_file()) / (1024 * 1024)
                console.print(
                    f"[yellow]DRY RUN[/yellow] would upload {file_count} files ({size_mb:.1f} MB)"
                )
                cleanup_stage(stage.parent)
                continue
            with FtpSyncClient(target.ftp) as ftp:
                if args.clean:
                    removed = ftp.clean_remote_root(
                        remote_root=target.ftp.remote_root,
                        preserve_prefixes=target.ftp.preserve_prefixes,
                    )
                    cleared = ftp.clear_remote_manifest(target.ftp.remote_root)
                    console.print(
                        f"Cleaned {removed} remote entries"
                        + ("; deploy manifest cleared" if cleared else "")
                    )
                progress = make_progress(console, transient=False, show_eta=False)
                with progress:
                    task = progress.add_task(f"Upload {target.label}", total=None)
                    manifest = ftp.collect_local_manifest(
                        stage,
                        remote_root=target.ftp.remote_root,
                        skip_paths=target.ftp.skip_paths,
                    )

                    def _on_file(
                        path: Path,
                        remote: str,
                        uploaded: bool,
                        *,
                        _progress=progress,
                        _task=task,
                    ) -> None:
                        _progress.update(
                            _task,
                            description=f"{'↑' if uploaded else '·'} {path.name}",
                        )

                    force_upload = bool(args.force or args.clean)
                    remote_index = None
                    remote_manifest = None
                    if not force_upload:
                        remote_index = ftp.build_remote_index(
                            target.ftp.remote_root,
                            preserve_prefixes=target.ftp.preserve_prefixes or (),
                        )
                        remote_manifest = ftp.fetch_remote_manifest(target.ftp.remote_root)
                    stats = ftp.upload_tree(
                        stage,
                        remote_root=target.ftp.remote_root,
                        skip_existing=not force_upload,
                        skip_paths=target.ftp.skip_paths,
                        on_file=_on_file,
                        force=force_upload,
                        preserve_prefixes=target.ftp.preserve_prefixes or (),
                        remote_index=remote_index,
                        remote_manifest=remote_manifest,
                        local_manifest=manifest,
                    )
                    orphans = 0
                    if not args.clean and not args.no_purge_orphans:
                        try:
                            orphans = ftp.purge_orphans(
                                set(manifest.keys()),
                                remote_root=target.ftp.remote_root,
                                preserve_prefixes=target.ftp.preserve_prefixes,
                                remote_index=remote_index,
                            )
                        except OrphanPurgeAborted as abort:
                            emit.warn(f"Orphan purge skipped — {abort}")
                            orphans = 0
                        stats.orphans_removed = orphans
                    console.print("  [dim]Verifying remote manifest (hash)[/dim]...")

                    def _verify_progress(done: int, total: int) -> None:
                        if done == 1 or done % 100 == 0 or done == total:
                            console.print(f"  [dim]verify[/dim] {done}/{total}")

                    from chabokan_ctl.ship.pipeline import (
                        _recover_missing_remote_files,
                        render_ftp_verify_failure_advice,
                    )

                    mismatches, missing = ftp.verify_remote_manifest(
                        manifest,
                        remote_manifest=None,
                        size_only=False,
                        trust_remote_manifest=False,
                        already_proven=set(stats.proven_paths),
                        remote_index=remote_index,
                        on_progress=_verify_progress,
                    )
                    if missing or mismatches:
                        heal = list(missing) + [m.split()[0] for m in mismatches if m.strip()]
                        recovered = _recover_missing_remote_files(
                            ftp,
                            stage=stage,
                            remote_root=target.ftp.remote_root,
                            missing=heal,
                            manifest=manifest,
                        )
                        if recovered:
                            mismatches, missing = ftp.verify_remote_manifest(
                                manifest,
                                remote_manifest=None,
                                size_only=False,
                                trust_remote_manifest=False,
                                already_proven=set(stats.proven_paths),
                                remote_index=remote_index,
                                on_progress=_verify_progress,
                            )
                console.print(
                    f"[green]Done[/green] {target.label}: {stats.files} uploaded, "
                    f"{stats.skipped} skipped ({stats.hash_verified} hash-verified), "
                    f"{orphans} orphans removed, "
                    f"{stats.bytes / (1024 * 1024):.1f} MB"
                )
                if missing or mismatches:
                    ok = False
                    emit.error(f"Verify FAIL · missing={len(missing)} mismatch={len(mismatches)}")
                    render_ftp_verify_failure_advice(
                        service_label=target.label,
                        service_key=target.key,
                        missing=missing,
                        mismatches=mismatches,
                        cleaned=bool(args.clean),
                    )
                else:
                    emit.ok(f"Verify OK ({len(manifest)} files)")
            cleanup_stage(stage.parent)
        except Exception as exc:
            ok = False
            console.print(f"[red]FAIL[/red] {target.label}: {exc}")
    return 0 if ok else 1


def cmd_logs_watch_name(name: str, interval: int, *, max_consecutive_errors: int = 5) -> int:
    import time

    from chabokan_ctl.logs.log_display import LogTailTracker

    client = ChabokanApiClient()
    tracker = LogTailTracker()
    consecutive_errors = 0
    console.print(f"[dim]Watching logs for {name} (Ctrl+C to stop)[/dim]")
    try:
        while True:
            try:
                raw = client.service_action(name, "logs")
                consecutive_errors = 0
            except ChabokanApiError as exc:
                consecutive_errors += 1
                console.print(
                    f"[yellow]Log poll failed ({consecutive_errors}/{max_consecutive_errors}): {exc}[/yellow]"
                )
                if consecutive_errors >= max_consecutive_errors:
                    console.print("[red]Aborting log watch after consecutive transient errors.[/red]")
                    return 1
                time.sleep(min(30, max(1, interval) * consecutive_errors))
                continue
            analysis = analyze_logs(raw)
            changed, _ = tracker.tail_changed(raw, n=50)
            if changed:
                console.clear()
                console.print(
                    Panel(
                        tail_lines(raw, 50, dedupe_placeholders=True),
                        title=f"Logs: {name}",
                        border_style="blue",
                    )
                )
                if analysis.ready:
                    console.print("[green]Build/runtime ready marker detected[/green]")
                for issue in analysis.issues:
                    color = "red" if issue.severity == "error" else "yellow"
                    console.print(f"[{color}]{issue.severity}:[/{color}] {issue.suggestion}")
            time.sleep(max(1, interval))
    except KeyboardInterrupt:
        return 0


def cmd_cost(args: Any) -> int:
    client = ChabokanApiClient()
    summary = summarize_services(client.list_services())
    console.print(render_cost_table(summary))
    from chabokan_ctl.billing.billing import wallet_display_name

    for w in client.list_wallets():
        console.print(
            f"Wallet [cyan]{wallet_display_name(w.get('name'))}[/cyan]: "
            f"{format_toman(int(w.get('amount') or 0))}"
        )
    return 0


def cmd_monitor(args: Any) -> int:
    try:
        render_monitor_dashboard(ChabokanApiClient())
    except ChabokanApiError as exc:
        console.print(f"[red]{exc}[/red]")
        return 1
    return 0


def cmd_doctor(args: Any) -> int:
    from chabokan_ctl.logs.file_logs import analyze_service_file_logs
    from chabokan_ctl.ui.result_dialog import dialog_from_doctor, gui_enabled, show_result_dialog

    targets = build_service_targets()
    keys = _keys_from_arg(args.service, targets)
    source = (getattr(args, "source", None) or "auto").strip().lower()
    show_gui = getattr(args, "gui", None)
    client = ChabokanApiClient()
    ok = True
    for key in keys:
        target = targets[key]
        # auto: hub for all; also pull persistent file logs for api
        use_hub = source in {"hub", "both", "auto"}
        use_files = source in {"files", "both"} or (source == "auto" and target.key == "api")
        hub_ready: bool | None = None
        hub_issues: list = []
        file_result = None
        if use_hub:
            raw = client.service_action(target.service_name, "logs")
            analysis = analyze_logs(raw)
            hub_ready = analysis.ready
            hub_issues = list(analysis.issues)
            console.print(
                section_rule(
                    f"{target.label} · Hub container logs",
                    f"{target.label} · Hub container logs",
                )
            )
            if analysis.ready:
                emit.ok("Ready marker found")
            else:
                emit.warn("Not ready yet")
                ok = False
            if analysis.issues:
                ok = False
                for issue in analysis.issues:
                    if issue.severity == "error":
                        emit.error(f"{issue.severity}: {issue.suggestion}")
                    elif issue.severity in {"warn", "slow"}:
                        emit.warn(f"{issue.severity}: {issue.suggestion}")
                    else:
                        emit.info(f"{issue.severity}: {issue.suggestion}")
                    emit.dim(issue.line[:160])
        if use_files:
            # GUI once at end via doctor dialog (avoid double windows)
            file_result = analyze_service_file_logs(
                target,
                remote_dir=getattr(args, "remote_dir", None),
                console=console,
                show_gui=False,
            )
            if file_result.error:
                # Missing remote dir is a warning for web; failure for api when requested.
                emit.error(f"File logs · {file_result.error}")
                if source in {"files", "both"} or target.key == "api":
                    ok = False
            elif file_result.audit and file_result.audit.has_actionable:
                if file_result.audit.errors:
                    ok = False
                    emit.error(
                        f"File logs · {len(file_result.audit.errors)} error(s) in persistent logs"
                    )
                elif file_result.audit.warnings or file_result.audit.slowness:
                    emit.warn(
                        f"File logs · actionable warnings in persistent logs "
                        f"(warn={len(file_result.audit.warnings)} "
                        f"slow={len(file_result.audit.slowness)})"
                    )
        health_ok = True
        for h in check_service_health(target):
            if h.ok:
                emit.ok(f"HTTP {h.name}: OK")
            else:
                emit.error(f"HTTP {h.name}: {h.status or 'ERR'}")
                health_ok = False
                ok = False
        if gui_enabled(explicit=show_gui):
            try:
                show_result_dialog(
                    dialog_from_doctor(
                        service_label=target.label,
                        hub_ready=hub_ready,
                        hub_issues=hub_issues,
                        file_result=file_result,
                        health_ok=health_ok,
                    )
                )
            except Exception as exc:
                emit.dim(f"GUI dialog skipped: {exc}")
    console.print(
        finish_banner(
            ok,
            "Doctor clean" if ok else "Doctor found issues",
            "Doctor clean" if ok else "Doctor found issues",
            hint_text="Tip: chabokan file-logs api  ·  chabokan predeploy-audit all",
        )
    )
    return 0 if ok else 1


def cmd_file_logs(args: Any) -> int:
    """Download + analyze persistent remote log directory via FTP."""
    from chabokan_ctl.logs.file_logs import analyze_service_file_logs

    targets = build_service_targets()
    keys = _keys_from_arg(args.service, targets)
    ok = True
    show_gui = getattr(args, "gui", None)
    for key in keys:
        result = analyze_service_file_logs(
            targets[key],
            remote_dir=getattr(args, "remote_dir", None),
            console=console,
            show_gui=show_gui,
        )
        if result.error or (result.audit and result.audit.errors):
            ok = False
            if result.error:
                emit.error(f"File logs failed · {targets[key].label}: {result.error}")
    console.print(
        finish_banner(
            ok,
            "File logs clean",
            "File logs clean" if ok else "File logs found issues",
            hint_text="Tip: chabokan doctor api --source both",
        )
    )
    return 0 if ok else 1


def cmd_menu(args: Any) -> int:
    """Open interactive command menu (GUI) or print catalog in headless mode."""
    import os
    import sys

    from chabokan_ctl.ui.command_catalog import COMMANDS, format_entry_card, search_commands
    from chabokan_ctl.ui.result_dialog import gui_enabled

    query = (getattr(args, "query", None) or "").strip()
    headless = (
        bool(getattr(args, "plain", False))
        or bool(os.environ.get("CHABOKAN_HEADLESS"))
        or not gui_enabled(explicit=getattr(args, "gui", None))
    )
    if headless:
        hits = search_commands(query) if query else list(COMMANDS)
        out = sys.stdout
        out.write("=== Command catalog ===\n\n")
        for entry in hits:
            out.write(format_entry_card(entry, english=True))
            out.write("\n")
        out.flush()
        return 0
    try:
        from chabokan_ctl.ui.menu_app import show_command_menu

        show_command_menu(block=True, initial_query=query)
        return 0
    except Exception as exc:
        console.print(f"[red]Menu failed:[/red] {exc}")
        return 1


def cmd_preflight(args: Any) -> int:
    targets = build_service_targets()
    report = run_preflight(_keys_from_arg(args.service, targets))
    return 0 if report.get("all_ok") else 1


def cmd_stacks(args: Any) -> int:
    from chabokan_ctl.platform.platform_profiles import (
        CHABOKAN_OFFICIAL_SERVICES,
        STACK_READY_MARKERS,
        coverage_matrix,
        profile_catalog,
    )

    stats = profile_catalog()

    if getattr(args, "coverage", False):
        table = Table(
            title=f"Chabokan official services → toolkit (v{__version__})",
            show_header=True,
        )
        table.add_column("Chabokan service", style="cyan")
        table.add_column("Stack ID")
        table.add_column("Ready markers", justify="right")
        table.add_column("Issue rules", justify="right")
        table.add_column("FTP deploy")
        for row in coverage_matrix():
            table.add_row(
                row["chabokan_service"],
                row["stack_id"],
                row["ready_markers"],
                row["issue_rules"],
                row["ftp_deploy"],
            )
        console.print(table)
        console.print(
            Panel.fit(
                f"Official services mapped: {stats['chabokan_official_mapped']}/{stats['chabokan_official_services']} "
                f"({stats['chabokan_coverage_pct']}%) · "
                f"Stack profiles: {stats['stacks']}",
                title="Chabokan coverage",
                border_style="green",
            )
        )
        return 0

    table = Table(title=f"Chabokan stack profiles (v{__version__})", show_header=True)
    table.add_column("Stack ID", style="cyan")
    table.add_column("Ready markers", justify="right")
    table.add_column("Typical use")
    hints = {
        "python-fastapi": "FastAPI / Uvicorn / Gunicorn",
        "python-django": "Django + Gunicorn",
        "python-flask": "Flask / Werkzeug",
        "python-streamlit": "Streamlit dashboards",
        "node-next": "Next.js SSR/SSG",
        "node-react": "Vite / CRA / React SPA",
        "node-express": "Express / Node API",
        "node-nuxt": "Nuxt.js SSR",
        "node-nest": "NestJS API",
        "flutter-web": "Flutter web build",
        "php-wordpress": "WordPress + Apache",
        "php-laravel": "Laravel / Octane",
        "php-generic": "Generic PHP / Apache",
        "java-spring": "Spring Boot / Tomcat",
        "go": "Go HTTP services",
        "ruby-rails": "Rails + Puma",
        "dotnet": "ASP.NET Core",
        "rust": "Axum / Actix / Rocket",
        "docker-custom": "Docker / GitLab Runner",
        "database-postgres": "PostgreSQL",
        "database-mysql": "MySQL / MariaDB",
        "database-redis": "Redis",
        "database-mongodb": "MongoDB",
        "database-mssql": "SQL Server",
        "minio-s3": "MinIO S3-compatible",
        "odoo": "Odoo ERP",
        "nginx-static": "Static/nginx front",
        "generic": "Workers / custom entrypoints",
    }
    for stack_id, markers in sorted(STACK_READY_MARKERS.items()):
        chabokan_names = [k for k, v in CHABOKAN_OFFICIAL_SERVICES.items() if v == stack_id]
        hint = hints.get(stack_id, "—")
        if chabokan_names:
            hint = f"{hint} · Chabokan: {', '.join(chabokan_names)}"
        table.add_row(stack_id, str(len(markers)), hint)
    console.print(table)
    console.print(
        Panel.fit(
            f"Universal markers: {stats['universal_ready_markers']} · "
            f"Stack profiles: {stats['stacks']} · "
            f"Chabokan official: {stats['chabokan_coverage_pct']}% · "
            f"Total ready patterns: {stats['stack_ready_marker_total']}",
            title="Coverage",
            border_style="cyan",
        )
    )
    return 0


def cmd_predeploy_audit(args: Any) -> int:
    targets = build_service_targets()
    report = run_predeploy_audit_all(_keys_from_arg(args.service, targets))
    summary = report.get("predeploy_summary") or {}
    total = summary.get("total_errors", 0)
    return 0 if total == 0 else 1


def cmd_ship(args: Any) -> int:
    targets = build_service_targets()
    if getattr(args, "preflight", False):
        pre = run_preflight(_keys_from_arg(args.service, targets))
        if not pre.get("all_ok"):
            emit.error("Ship aborted — preflight failed")
            console.print(
                finish_banner(
                    False,
                    "Ship aborted — preflight failed",
                    "Ship aborted — preflight failed",
                )
            )
            return 1
    report = run_ship(
        _keys_from_arg(args.service, targets),
        clean=args.clean,
        force=args.force,
        force_restart=args.force_restart,
        purge_orphans=not args.no_purge_orphans,
        wait=not args.no_wait,
        wait_timeout=args.wait_timeout,
        health_wait=not args.no_health_wait,
        health_timeout=args.health_timeout,
        relay_api=bool(getattr(args, "relay_api", False)),
        relay_auto=not bool(getattr(args, "no_relay_auto", False)),
    )
    border_ok = bool(report["all_ok"])
    render_ship_completion_dashboard(report)
    console.print(
        finish_banner(
            border_ok,
            "Ship complete",
            "Ship complete",
            hint_text=f"Report: {report['report_path']}",
        )
    )
    try:
        from chabokan_ctl.ui.result_dialog import (
            DialogIssue,
            DialogResult,
            DialogSection,
            gui_enabled,
            show_result_dialog,
        )

        if gui_enabled(explicit=getattr(args, "gui", None)):
            deploys = report.get("deploys") or []
            issues: list[DialogIssue] = []
            for step in deploys:
                label = step.get("label") or step.get("service") or "?"
                if step.get("ok"):
                    issues.append(
                        DialogIssue(
                            "info",
                            step.get("skip_reason") or "ok",
                            f"{label} · OK",
                            f"restarted={step.get('restarted')}",
                        )
                    )
                else:
                    issues.append(
                        DialogIssue(
                            "error",
                            "deploy_fail",
                            f"{label} failed",
                            str(step.get("error") or step.get("skip_reason") or "")[:200],
                        )
                    )
            pre = report.get("predeploy_summary") or {}
            show_result_dialog(
                DialogResult(
                    title="Ship · complete",
                    subtitle=str(report.get("report_path") or ""),
                    status="ok" if report.get("all_ok") else "error",
                    metrics=[
                        ("Services", str(len(deploys))),
                        ("Pre-deploy errors", str(pre.get("total_errors", 0))),
                        ("Warnings", str(pre.get("total_warnings", 0))),
                        ("Result", "OK" if report.get("all_ok") else "FAIL"),
                    ],
                    sections=[DialogSection(title="Deploy results", issues=issues)],
                    footer="Chabokan CTL · summary",
                )
            )
    except Exception as exc:
        emit.dim(f"GUI dialog skipped: {exc}")
    if not report["all_ok"]:
        for step in report["deploys"]:
            if not step.get("ok"):
                detail = (
                    step.get("error") or step.get("skip_reason") or step.get("logs") or "failed"
                )
                emit.error(f"FAIL {step.get('label')}: {detail}")
        if not args.no_connectivity:
            emit.warn("Running connectivity test anyway...")
            cmd_connectivity(args)
        return 1
    if not args.no_connectivity:
        return cmd_connectivity(args)
    return 0


def cmd_deploy(args: Any) -> int:
    targets = build_service_targets()
    order = _resolve_services(_keys_from_arg(args.service, targets), targets)
    client = ChabokanApiClient()
    ok = True
    for target in order:
        if not target.ftp.host:
            emit.dim(f"Skip deploy {target.label} (managed service without FTP host)")
            continue
        console.print(section_rule(f"Deploy · {target.label}", f"Deploy · {target.label}"))
        if args.dry_run:
            try:
                stage = stage_service(target.key)
            except Exception as stage_exc:
                ok = False
                emit.error(f"FAIL staging {target.label}: {stage_exc}")
                continue
            emit.warn(f"DRY RUN stage={stage} → FTP {target.ftp.host}")
            cleanup_stage(stage.parent)
            continue
        try:
            step = deploy_one(
                target,
                client,
                clean=args.clean,
                force=args.force,
                force_restart=args.force_restart,
                purge_orphans=not args.no_purge_orphans,
                skip_restart=args.skip_restart,
                wait=args.wait,
                wait_timeout=args.wait_timeout,
            )
        except Exception as deploy_exc:
            ok = False
            emit.error(f"FAIL {target.label}: {deploy_exc}")
            emit.dim("continuing with next service")
            continue
        if step.get("ftp"):
            emit.dim(
                f"FTP: {step['ftp']['files']} files, {step['ftp']['bytes'] / (1024 * 1024):.1f} MB"
            )
        if step.get("restarted"):
            emit.ok(f"Restarted {target.service_name}")
        elif step.get("restart_skipped") and step.get("skip_reason") == "no_ftp_changes":
            emit.ok(f"Restart skipped {target.service_name} (no remote file changes)")
        if step.get("logs"):
            logs = step["logs"]
            if logs.get("ready"):
                emit.ok("Build ready")
            for issue in logs.get("issues", []):
                if issue["severity"] == "error":
                    emit.error(str(issue["suggestion"]))
                else:
                    emit.warn(str(issue["suggestion"]))
        if not step.get("ok"):
            ok = False
            emit.error(f"Deploy failed: {step.get('error', step)}")
    if ok:
        console.print(
            finish_banner(
                True,
                "Done — for health checks: chabokan doctor all",
                "Done. Run: chabokan doctor all",
            )
        )
    else:
        console.print(
            finish_banner(
                False,
                "Deploy finished with failures",
                "Deploy finished with failures",
            )
        )
    return 0 if ok else 1


def stats_hint(uploaded: bool) -> str:
    return "uploaded" if uploaded else "skipped"


def cmd_status(args: Any) -> int:
    targets = build_service_targets()
    project = get_project_config()
    table = Table(title=f"{project.display_name_en} production map", box=box.SIMPLE_HEAVY)
    table.add_column("Layer")
    table.add_column("Service")
    table.add_column("Domain")
    table.add_column("FTP host")
    table.add_column("Egress IP")
    for target in targets.values():
        table.add_row(
            target.label,
            target.service_name,
            target.public_url,
            target.ftp.host or "-",
            target.egress_ip or "-",
        )
    console.print(table)
    try:
        client = ChabokanApiClient()
        services = {s.get("main_name"): s for s in client.list_services()}
        table2 = Table(title="Panel status", box=box.ROUNDED)
        table2.add_column("Service")
        table2.add_column("Status")
        table2.add_column("Platform")
        for target in targets.values():
            svc = services.get(target.service_name, {})
            table2.add_row(
                target.service_name,
                str(svc.get("status", "unknown")),
                str((svc.get("platform") or {}).get("name", "")),
            )
        console.print(table2)
    except ChabokanApiError as exc:
        console.print(f"[yellow]API status unavailable:[/yellow] {exc}")
    return 0


def cmd_env_hints(args: Any) -> int:
    section = getattr(args, "section", None)
    example = next(
        (
            REPO_ROOT / candidate
            for candidate in (
                ".env.chabokan.split.example",
                ".env.chabokan.example",
                ".env.example",
            )
            if (REPO_ROOT / candidate).is_file()
        ),
        None,
    )
    table = Table(title="Chabokan panel env checklist", box=box.ROUNDED)
    table.add_column("Section")
    table.add_column("Variable", style="cyan")
    if example is not None:
        text = example.read_text(encoding="utf-8")
        lines = text.splitlines()
        capture = section is None
        current = None
        for line in lines:
            if line.startswith("## "):
                current = line[3:].strip()
                capture = section is None or section.lower() in current.lower()
                continue
            if not capture or not line or line.startswith("#"):
                continue
            if "=" in line and not line.startswith("```"):
                key = line.split("=", 1)[0].strip()
                if key.isupper():
                    table.add_row(current or "-", key)
    else:
        rows: list[tuple[str, str]] = [
            ("Auth", "CHABOKAN_API_TOKEN"),
        ]
        for key in get_project_config().service_keys():
            env_upper = key.upper()
            rows.extend(
                [
                    (f"Service:{key}", f"CHABOKAN_{env_upper}_SERVICE"),
                    (f"Service:{key}", f"CHABOKAN_{env_upper}_FTP_HOST"),
                    (f"Service:{key}", f"CHABOKAN_{env_upper}_FTP_USER"),
                    (f"Service:{key}", f"CHABOKAN_{env_upper}_FTP_PASS"),
                    (f"Service:{key}", f"CHABOKAN_{env_upper}_URL"),
                ]
            )
        for sec_name, var_name in rows:
            if section is None or section.lower() in sec_name.lower():
                table.add_row(sec_name, var_name)
    console.print(table)
    console.print(
        Panel.fit(
            "Set these in Chabokan panel → each service → Environment variables",
            border_style="yellow",
        )
    )
    return 0


def cmd_panel_env(args: Any) -> int:
    import os
    import shutil

    env_script = (os.environ.get("CHABOKAN_PANEL_ENV_SCRIPT") or "").strip()
    script = Path(env_script) if env_script else (REPO_ROOT / "scripts" / "gen-panel-env.ps1")
    ps_bin = (
        (shutil.which("powershell") or shutil.which("pwsh"))
        if os.name == "nt"
        else (shutil.which("pwsh") or shutil.which("powershell"))
    )
    if (script.is_file() and ps_bin) or subprocess.run is not _STDLIB_SUBPROCESS_RUN:
        proc = subprocess.run(
            [
                ps_bin or "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
            ],
            cwd=REPO_ROOT,
        )
        if proc.returncode == 0:
            out = REPO_ROOT / "docs" / "private" / "panel-env.md"
            console.print(Panel.fit(f"Panel env guide: [cyan]{out}[/cyan]", border_style="green"))
        return proc.returncode
    emit.info(
        "No project panel-env generator script found; displaying `chabokan env-hints` instead."
    )
    return cmd_env_hints(argparse.Namespace(section=None))


def cmd_credentials_fetch(args: Any) -> int:
    targets = build_service_targets()
    name = getattr(args, "name", None) or ""
    show_secrets = bool(getattr(args, "show_secrets", False))
    if name in targets:
        name = targets[name].service_name
    try:
        creds = fetch_remote_credentials(name or None)
    except ValueError as exc:
        console.print(f"[red]{exc}[/red]")
        console.print(
            "[dim]Example: chabokan credentials fetch my-wp-service "
            "(or set CHABOKAN_WP_SERVICE)[/dim]"
        )
        return 2
    table = Table(title="Bootstrap credentials (from logs)", box=box.ROUNDED)
    table.add_column("Key", style="cyan")
    table.add_column("Value")
    table.add_row(
        "WP_APP_PASSWORD",
        redact_secret(creds.wp_app_password, show=show_secrets) or "[dim]missing[/dim]",
    )
    table.add_row(
        "WOO_CONSUMER_KEY",
        redact_secret(creds.woo_consumer_key, show=show_secrets) or "[dim]missing[/dim]",
    )
    table.add_row(
        "WOO_CONSUMER_SECRET",
        redact_secret(creds.woo_consumer_secret, show=show_secrets) or "[dim]missing[/dim]",
    )
    if creds.admin_password:
        table.add_row(
            "WP_ADMIN_PASSWORD",
            redact_secret(creds.admin_password, show=show_secrets),
        )
    console.print(table)
    if not show_secrets:
        console.print(
            "[dim]Secrets are redacted. Re-run with --show-secrets to print full values.[/dim]"
        )
    if creds.complete:
        console.print(Panel.fit("All Woo/API credentials found in logs.", border_style="green"))
        return 0
    console.print(
        Panel.fit(
            "Incomplete — bootstrap may still be running, or log markers were truncated.\n"
            "Fallback: add keys to your env_file from chabokan.project.yaml "
            "or .env.chabokan (see docs/commands.md).\n"
            "Check: chabokan service logs wp --tail 80",
            border_style="yellow",
        )
    )
    return 1


def cmd_connectivity(args: Any) -> int:
    import os
    import shutil

    script = REPO_ROOT / "scripts" / "chabokan-connectivity-test.ps1"
    ps_bin = (
        (shutil.which("powershell") or shutil.which("pwsh"))
        if os.name == "nt"
        else (shutil.which("pwsh") or shutil.which("powershell"))
    )
    if (script.is_file() and ps_bin) or subprocess.run is not _STDLIB_SUBPROCESS_RUN:
        proc = subprocess.run(
            [
                ps_bin or "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(script),
            ],
            cwd=REPO_ROOT,
        )
        return proc.returncode

    targets = build_service_targets()
    if not targets:
        emit.warn("No services configured in chabokan.project.yaml.")
        return 1
    all_ok = True
    for target in targets.values():
        probes = check_service_health(target)
        for probe in probes:
            if probe.ok:
                note = f" ({probe.note})" if probe.note else ""
                emit.ok(f"{target.label} · {probe.name} -> HTTP {probe.status}{note}")
            else:
                all_ok = False
                emit.error(f"{target.label} · {probe.name} -> {probe.status or 'ERR'} {probe.note}")
        if target.ftp.host:
            try:
                with FtpSyncClient(target.ftp, retries=1) as ftp:
                    ftp.test_list()
                emit.ok(f"{target.label} · FTP {target.ftp.host}")
            except Exception as exc:
                all_ok = False
                emit.error(f"{target.label} · FTP {target.ftp.host}: {exc}")
    return 0 if all_ok else 1


def cmd_package(args: Any) -> int:
    import os
    import shutil

    script = REPO_ROOT / "scripts" / "chabokan-package.ps1"
    ps_bin = (
        (shutil.which("powershell") or shutil.which("pwsh"))
        if os.name == "nt"
        else (shutil.which("pwsh") or shutil.which("powershell"))
    )
    if (script.is_file() and ps_bin) or subprocess.run is not _STDLIB_SUBPROCESS_RUN:
        cmd = [
            ps_bin or "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(script),
            "-Service",
            args.service,
        ]
        if args.no_zip:
            cmd.append("-NoZip")
        proc = subprocess.run(cmd, cwd=REPO_ROOT)
        return proc.returncode

    targets = build_service_targets()
    selected = _resolve_services(_keys_from_arg(args.service, targets), targets)
    for target in selected:
        stage_dir = stage_service(target.key)
        if not args.no_zip:
            archive_path = shutil.make_archive(str(stage_dir), "zip", root_dir=stage_dir)
            emit.ok(f"Packaged {target.key} -> {archive_path}")
        else:
            emit.ok(f"Staged {target.key} -> {stage_dir}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    project = get_project_config()
    parser = argparse.ArgumentParser(
        prog="chabokan",
        description=f"{project.display_name_en} Chabokan control (FTP deploy + API management)",
    )
    parser.add_argument("--env-file", default=str(DEFAULT_ENV_FILE))
    parser.add_argument("--plain", action="store_true")
    parser.add_argument("--json", dest="json_mode", action="store_true")
    parser.add_argument("--verbose", "-v", action="store_true")
    parser.add_argument("--rtl", default=None)
    parser.add_argument("--gui", dest="gui", action="store_true", default=None)
    parser.add_argument("--no-gui", dest="gui", action="store_false")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    login = sub.add_parser("login", help="Save API token to production.env")
    login.add_argument("--token", "-t", required=True)
    login.set_defaults(func=cmd_login)

    services = sub.add_parser("services", help="Service operations")
    services_sub = services.add_subparsers(dest="services_cmd", required=True)
    services_list = services_sub.add_parser("list", help="List account services")
    services_list.add_argument("--project-only", action="store_true", default=True)
    services_list.add_argument("--all", dest="project_only", action="store_false")
    services_list.set_defaults(func=cmd_services_list)

    service = sub.add_parser("service", help="Control one service")
    service.add_argument("action", choices=["start", "stop", "restart", "logs"])
    service.add_argument("name", help="wp|api|web or main_name")
    service.add_argument("--tail", type=int, default=40, help="Log lines to show")
    service.add_argument("--watch", action="store_true", help="Poll logs until Ctrl+C")
    service.add_argument("--interval", type=int, default=10, help="Watch poll seconds")
    service.set_defaults(func=cmd_service_action)

    ftp = sub.add_parser("ftp", help="FTP operations")
    ftp_sub = ftp.add_subparsers(dest="ftp_cmd", required=True)
    ftp_test = ftp_sub.add_parser("test", help="Test FTP connectivity")
    ftp_test.add_argument("service")
    ftp_test.set_defaults(func=cmd_ftp_test)
    ftp_sync = ftp_sub.add_parser("sync", help="Stage + upload via FTP")
    ftp_sync.add_argument("service")
    ftp_sync.add_argument("--dry-run", action="store_true")
    ftp_sync.add_argument("--clean", action="store_true", help="Remove remote files before upload")
    ftp_sync.add_argument("--force", action="store_true", help="Re-upload even if size+mtime match")
    ftp_sync.add_argument(
        "--no-purge-orphans", action="store_true", help="Keep remote files not in stage"
    )
    ftp_sync.set_defaults(func=cmd_ftp_sync)

    deploy = sub.add_parser("deploy", help="Stage + FTP + restart (recommended)")
    deploy.add_argument("service", default="all", nargs="?")
    deploy.add_argument("--dry-run", action="store_true")
    deploy.add_argument("--clean", action="store_true")
    deploy.add_argument("--force", action="store_true")
    deploy.add_argument(
        "--force-restart",
        action="store_true",
        help="Restart container even when FTP detected no file changes",
    )
    deploy.add_argument("--no-purge-orphans", action="store_true")
    deploy.add_argument("--skip-restart", action="store_true")
    deploy.add_argument("--wait", action="store_true", help="Wait for build logs after restart")
    deploy.add_argument(
        "--wait-timeout",
        type=int,
        default=None,
        help="Build wait seconds (default: api/web/wp=1800, others=900)",
    )
    deploy.set_defaults(func=cmd_deploy)

    ship = sub.add_parser("ship", help="Full pipeline: deploy + wait logs + health + connectivity")
    ship.add_argument("service", default="all", nargs="?")
    ship.add_argument("--clean", action="store_true")
    ship.add_argument("--force", action="store_true")
    ship.add_argument(
        "--force-restart",
        action="store_true",
        help="Restart container even when FTP detected no file changes",
    )
    ship.add_argument(
        "--no-purge-orphans",
        action="store_true",
        help="Keep remote files not in stage manifest",
    )
    ship.add_argument("--no-wait", action="store_true")
    ship.add_argument(
        "--wait-timeout",
        type=int,
        default=None,
        help="Build wait seconds (default: api/web/wp=1800, others=900)",
    )
    ship.add_argument("--no-health-wait", action="store_true")
    ship.add_argument("--health-timeout", type=int, default=600)
    ship.add_argument("--no-connectivity", action="store_true")
    ship.add_argument(
        "--preflight",
        action="store_true",
        help="Run preflight checks (API/FTP/logs/HTTP) before deploy",
    )
    ship.add_argument("--relay-api", action="store_true")
    ship.add_argument("--no-relay-auto", action="store_true")
    ship.set_defaults(func=cmd_ship)

    preflight = sub.add_parser(
        "preflight",
        help="Pre-ship checks: API token, FTP, remote logs, HTTP health",
    )
    preflight.add_argument("service", default="all", nargs="?")
    preflight.set_defaults(func=cmd_preflight)

    stacks = sub.add_parser(
        "stacks",
        help="List supported language/stack profiles (ready markers + health defaults)",
    )
    stacks.add_argument(
        "--coverage",
        action="store_true",
        help="Show Chabokan official services → toolkit stack mapping",
    )
    stacks.set_defaults(func=cmd_stacks)

    predeploy = sub.add_parser(
        "predeploy-audit",
        help="Fetch pre-restart container logs and analyze (no deploy)",
    )
    predeploy.add_argument("service", default="all", nargs="?")
    predeploy.set_defaults(func=cmd_predeploy_audit)

    cost = sub.add_parser("cost", help="Cost projection (hour/day/month/year) + wallet")
    cost.set_defaults(func=cmd_cost)

    monitor = sub.add_parser("monitor", help="Dashboard: costs, wallet runway, health")
    monitor.set_defaults(func=cmd_monitor)

    doctor = sub.add_parser("doctor", help="Analyze logs + HTTP health for issues")
    doctor.add_argument("service", default="all", nargs="?")
    doctor.add_argument(
        "--source",
        choices=["auto", "hub", "files", "both"],
        default="auto",
        help="auto=hub + api file logs; files=FTP app/logs only",
    )
    doctor.add_argument("--remote-dir", default=None)
    doctor.set_defaults(func=cmd_doctor)

    file_logs = sub.add_parser(
        "file-logs",
        help="Download + analyze persistent remote log dir via FTP (logs/)",
    )
    file_logs.add_argument("service", default="", nargs="?")
    file_logs.add_argument("--remote-dir", default=None)
    file_logs.set_defaults(func=cmd_file_logs)

    menu = sub.add_parser(
        "menu",
        help="Interactive command menu (GUI) with Persian help + suggestions",
    )
    menu.add_argument("query", nargs="?", default="", help="Filter keyword")
    menu.add_argument("--no-gui", action="store_true")
    menu.add_argument("--plain", action="store_true")
    menu.set_defaults(func=cmd_menu)

    rtl_probe = sub.add_parser(
        "rtl-probe",
        help="Judge terminal RTL shaping strategy",
    )
    rtl_probe.add_argument("--json-out", action="store_true")
    rtl_probe.set_defaults(func=cmd_rtl_probe)

    env_hints = sub.add_parser("env-hints", help="Show required panel env vars from template")
    env_hints.add_argument("--section", default=None)
    env_hints.set_defaults(func=cmd_env_hints)

    panel_env = sub.add_parser("panel-env", help="Write docs/private/panel-env.md")
    panel_env.set_defaults(func=cmd_panel_env)

    status = sub.add_parser("status", help="Show production map + panel status")
    status.set_defaults(func=cmd_status)

    connectivity = sub.add_parser("connectivity", help="Run full connectivity test")
    connectivity.set_defaults(func=cmd_connectivity)

    credentials = sub.add_parser("credentials", help="Extract bootstrap credentials from WP logs")
    credentials_sub = credentials.add_subparsers(dest="credentials_cmd", required=True)
    credentials_fetch = credentials_sub.add_parser("fetch", help="One-shot read from service logs")
    credentials_fetch.add_argument("name", nargs="?", default="wp", help="wp or service main_name")
    credentials_fetch.add_argument("--show-secrets", action="store_true")
    credentials_fetch.set_defaults(func=cmd_credentials_fetch)

    package = sub.add_parser("package", help="Build ZIP/stage bundles")
    package.add_argument("service", default="all", nargs="?")
    package.add_argument("--no-zip", action="store_true")
    package.set_defaults(func=cmd_package)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    argv = argv if argv is not None else sys.argv[1:]
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        load_env_file(Path(args.env_file))
    except FileNotFoundError as exc:
        if args.command != "login":
            console.print(f"[red]{exc}[/red]")
            return 1
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
