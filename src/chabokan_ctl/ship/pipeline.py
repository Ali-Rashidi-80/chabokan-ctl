from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from rich.console import Group
from rich.padding import Padding
from rich.progress import Progress, TransferSpeedColumn
from rich.table import Table
from rich.text import Text
from rich.tree import Tree

from ..billing.billing import format_toman, summarize_services, wallet_display_name
from ..core.api_client import ChabokanApiClient
from ..core.config import REPO_ROOT, ServiceTarget, build_service_targets, get_project_config
from ..ftp.ftp_client import FileFingerprint, FtpSyncClient, OrphanPurgeAborted
from ..ftp.restart_policy import (
    restart_skip_reason,
    should_restart_after_ftp,
)
from ..health.health import check_service_health, wait_for_health
from ..logs.build_state import is_build_in_progress, is_runtime_ready
from ..logs.log_display import LogTailTracker, render_predeploy_audit, sanitize_log_line
from ..logs.logs_analysis import (
    LogAnalysis,
    PredeployAudit,
    analyze_logs,
    analyze_logs_predeploy,
)
from ..platform.platform_profiles import all_ready_markers
from ..ui.console import get_console
from ..ui.stylekit import (
    BOX_DEFAULT,
    bi,
    count_summary,
    finish_banner,
    get_emit,
    make_panel,
    make_table,
    section_rule,
    t,
)
from .staging import cleanup_stage, stage_service

logger = logging.getLogger(__name__)


def is_local_ftp_connect_failure(exc: BaseException) -> bool:
    return False


def _local_path_for_remote(stage: Path, remote_root: str, remote_path: str) -> Path | None:
    """Map a remote FTP path back to a file under the local stage directory.

    Handles both layouts:
    * stage mirrors paths *under* ``remote_root`` (``stage/main.py`` ↔ ``app/main.py``)
    * stage mirrors the full remote tree (``stage/app/main.py`` ↔ ``app/main.py``)
    """
    root = remote_root.replace("\\", "/").rstrip("/")
    if root in {"", "."}:
        root = ""
    norm = remote_path.replace("\\", "/").lstrip("/")
    root_norm = root.lstrip("/")
    if root_norm and (norm == root_norm or norm.startswith(root_norm + "/")):
        rel = norm[len(root_norm) :].lstrip("/")
    else:
        rel = norm
    if not rel and not norm:
        return None
    candidates: list[Path] = []
    if rel:
        candidates.append(stage / rel)
    if norm and norm != rel:
        candidates.append(stage / norm)
    if root_norm and rel:
        candidates.append(stage / root_norm / rel)
    seen: set[Path] = set()
    for local in candidates:
        if local in seen:
            continue
        seen.add(local)
        if local.is_file():
            return local
    return None


def render_ftp_verify_failure_advice(
    *,
    service_label: str,
    service_key: str,
    missing: list[str],
    mismatches: list[str],
    cleaned: bool,
    recovered: int = 0,
) -> None:
    """Bilingual actionable panel when FTP hash verify fails."""
    from rich.text import Text

    body = Text()
    body.append(t(bi("FTP verify failed", "FTP verify failed")), style="error")
    body.append(f"  —  {service_label}\n", style="title")
    body.append(
        t(
            f"missing={len(missing)}  mismatch={len(mismatches)}"
            + (f"  recovered={recovered}" if recovered else "")
        ),
        style="meta",
    )
    body.append("\n\n")
    if missing:
        body.append(t(bi("Missing remote files", "Missing remote files")), style="title")
        body.append("\n")
        for path in missing[:15]:
            body.append(f"  · {path}\n", style="path")
        if len(missing) > 15:
            body.append(t(f"  … and {len(missing) - 15} more\n"), style="meta")
        body.append("\n")
    if mismatches:
        body.append(t(bi("Hash/size mismatches", "Hash/size mismatches")), style="title")
        body.append("\n")
        for item in mismatches[:10]:
            body.append(f"  · {item}\n", style="warn")
        if len(mismatches) > 10:
            body.append(t(f"  … and {len(mismatches) - 10} more\n"), style="meta")
        body.append("\n")
    body.append(t(bi("What to do next", "What to do next")), style="warn")
    body.append("\n")
    if cleaned:
        body.append(t("  · With --clean, files may have been wiped and not fully re-uploaded.\n"))
        body.append(
            "  · --clean may have wiped remotes that were not fully re-uploaded.\n",
            style="meta",
        )
    body.append(
        f"  · Force upload: chabokan ship {service_key} --force\n",
        style="info",
    )
    body.append(
        f"  · Without cleanup: chabokan ship {service_key} --preflight\n",
        style="info",
    )
    body.append(
        t("  · Restart intentionally blocked so a partial version does not come up.\n"),
        style="meta",
    )
    emit.panel(
        body,
        title_fa="FTP verify guide",
        title_en="FTP verify guide",
        kind="error",
        fit=True,
    )


def _recover_remote_file_paths(
    ftp: FtpSyncClient,
    *,
    stage: Path,
    remote_root: str,
    paths: list[str],
    manifest: dict[str, FileFingerprint],
    label: str = "missing",
) -> int:
    """Force re-upload of paths reported missing/mismatched by verify. Returns count uploaded."""
    if not paths:
        return 0
    emit.warn(f"Recovering {len(paths)} {label} file(s) via forced re-upload…")
    recovered = 0
    recovered_fps: dict[str, FileFingerprint] = {}
    for remote_path in paths:
        # mismatch lines look like "path md5 local=... remote=..." — take path token
        path_only = remote_path.split()[0] if remote_path else remote_path
        local = _local_path_for_remote(stage, remote_root, path_only)
        if local is None:
            emit.dim(f"recover skip · no local file for {path_only}")
            continue
        local_fp = manifest.get(path_only) or manifest.get(remote_path)
        try:
            ok = ftp.upload_file(
                local,
                path_only,
                skip_existing=False,
                local_fp=local_fp,
                force=True,
            )
        except Exception as exc:
            emit.error(f"recover fail · {path_only}: {exc}")
            continue
        if ok:
            recovered += 1
            if local_fp is not None:
                recovered_fps[path_only] = local_fp
            if recovered <= 10 or recovered % 25 == 0:
                emit.dim(f"recover #{recovered} {path_only}")
    if recovered_fps:
        try:
            prior_raw = ftp.fetch_remote_manifest(remote_root)
            merged: dict[str, FileFingerprint] = {}
            for key, entry in prior_raw.items():
                try:
                    md5 = str(entry.get("md5") or "")
                    raw_sz = entry.get("size")
                    size = int(str(raw_sz)) if raw_sz is not None else -1
                except (TypeError, ValueError):
                    continue
                if md5 and size >= 0:
                    merged[key] = FileFingerprint(size=size, mtime=0, md5=md5)
            merged.update(recovered_fps)
            ftp.store_remote_manifest(ftp.present_manifest_subset(merged), remote_root)
        except Exception as exc:
            emit.warn(f"Failed persisting recovered manifest: {exc}")
    emit.dim(f"Recovered {recovered}/{len(paths)} {label} file(s)")
    return recovered


def _recover_missing_remote_files(
    ftp: FtpSyncClient,
    *,
    stage: Path,
    remote_root: str,
    missing: list[str],
    manifest: dict[str, FileFingerprint],
) -> int:
    """Backward-compatible alias for missing-file recovery."""
    return _recover_remote_file_paths(
        ftp,
        stage=stage,
        remote_root=remote_root,
        paths=missing,
        manifest=manifest,
        label="missing",
    )


def ship_wp_via_api_relay(*_a: Any, **_k: Any) -> dict[str, Any]:
    raise RuntimeError("WP API relay is not available in this project")


_HAS_RELAY = False
try:
    from . import relay as _relay

    is_local_ftp_connect_failure = _relay.is_local_ftp_connect_failure
    ship_wp_via_api_relay = _relay.ship_wp_via_api_relay
    _HAS_RELAY = True
except ImportError as e:
    logger.debug("Optional relay module not present: %s", e)

console = get_console()
emit = get_emit(console)

SESSION_ACTIVITY_TOUCH_SECONDS = 30

# Long docker builds (Next/nginx frontend) often exceed 900s on Chabokan.
DEFAULT_WAIT_TIMEOUT_BY_KEY: dict[str, int] = {
    "wp": 1800,
    "web": 1800,
    "api": 1800,
}


def resolve_wait_timeout(target: ServiceTarget, wait_timeout: int | None) -> int:
    """Per-service build-wait default when CLI omits --wait-timeout."""
    if wait_timeout is not None:
        return wait_timeout
    if getattr(target, "build_wait_timeout", None):
        return int(target.build_wait_timeout)  # type: ignore[arg-type]
    return DEFAULT_WAIT_TIMEOUT_BY_KEY.get(target.key, 900)


def wait_for_build(
    client: ChabokanApiClient,
    service_name: str,
    *,
    timeout_sec: int = 900,
    poll_sec: int = 8,
    stable_polls: int = 3,
    on_tick: Callable[[LogAnalysis], None] | None = None,
    health_target: ServiceTarget | None = None,
) -> LogAnalysis:
    """Wait until docker build finishes and runtime is stable (consecutive ready tail polls).

    Also accepts consecutive HTTP health OK as ready when the log buffer still contains
    stale BuildKit layers after nginx/runtime has already started (common on Chabokan).
    """
    deadline = time.time() + timeout_sec
    last = LogAnalysis(raw="", success=False, ready=False)
    poll = 0
    consecutive_ready = 0
    consecutive_health_ok = 0
    tracker = LogTailTracker()
    elapsed_start = time.time()
    ready_markers = all_ready_markers()
    # Don't HTTP-probe during the first moments after restart (panel may still be wiring DNS).
    health_probe_after_sec = min(45, max(20, poll_sec * 3))
    sleep_sec = poll_sec

    from rich.progress import (
        BarColumn,
        MofNCompleteColumn,
        SpinnerColumn,
        TextColumn,
        TimeElapsedColumn,
        TimeRemainingColumn,
    )

    with Progress(
        SpinnerColumn("dots12", style="build", finished_text="✓"),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(
            bar_width=28,
            style="bar.back",
            complete_style="bar.complete",
            finished_style="bar.finished",
            pulse_style="bar.pulse",
        ),
        MofNCompleteColumn(),
        TransferSpeedColumn(),
        TimeRemainingColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=True,
        refresh_per_second=12,
        expand=True,
    ) as progress:
        task = progress.add_task(f"Waiting for {service_name} build...", total=None)
        while time.time() < deadline:
            poll += 1
            elapsed = int(time.time() - elapsed_start)
            progress.update(
                task,
                description=(
                    f"Build wait poll {poll} ({elapsed}s, stable {consecutive_ready}/{stable_polls}"
                    f", http {consecutive_health_ok}/{stable_polls}) — {service_name}"
                ),
            )
            raw = client.service_action(service_name, "logs")
            last = analyze_logs(raw)
            if on_tick:
                on_tick(last)

            building = is_build_in_progress(raw)
            tail_ready = is_runtime_ready(raw, ready_markers=ready_markers)

            # Parallel HTTP readiness — escapes false "still building" when runtime is up.
            health_ok_now = False
            if health_target and elapsed >= health_probe_after_sec:
                probes = check_service_health(health_target)
                health_ok_now = bool(probes) and all(p.ok for p in probes)
                if health_ok_now:
                    consecutive_health_ok += 1
                    # Lighter Hub/log polling once HTTP is already green.
                    sleep_sec = max(poll_sec, min(16, poll_sec * 2))
                else:
                    consecutive_health_ok = 0
                    sleep_sec = poll_sec
            else:
                consecutive_health_ok = 0
                sleep_sec = poll_sec

            changed, tail = tracker.tail_changed(raw, n=5)
            if changed and tail:
                snippet = sanitize_log_line(tail.replace("\n", " | "), max_len=240)
                progress.console.print(f"  [dim]log Δ[/dim] {snippet}")
            elif tracker.heartbeat_due(poll):
                if building and health_ok_now:
                    state = "runtime-via-http"
                elif building:
                    state = "building"
                elif tail_ready:
                    state = "ready-tail"
                else:
                    state = "starting"
                progress.console.print(
                    f"  [dim]still {state}[/dim] poll {poll} ({elapsed}s) — "
                    f"stable {consecutive_ready}/{stable_polls}"
                    f", http {consecutive_health_ok}/{stable_polls}"
                )

            if consecutive_health_ok >= stable_polls:
                emit.ok(
                    f"Build ready for {service_name} "
                    f"(HTTP health stable {stable_polls} polls, {elapsed}s)"
                )
                last.ready = True
                last.success = not last.has_errors
                return last

            if building:
                consecutive_ready = 0
            elif tail_ready:
                consecutive_ready += 1
            else:
                consecutive_ready = max(0, consecutive_ready - 1)

            if consecutive_ready >= stable_polls:
                if health_target:
                    if health_ok_now:
                        health_ok = True
                    else:
                        emit.dim(f"Log tail ready — confirming HTTP health for {service_name}…")
                        health_ok, _health = wait_for_health(
                            health_target,
                            timeout_sec=min(25, max(12, poll_sec * 2)),
                            interval_sec=max(3, poll_sec // 2),
                            stable_polls=1,
                            initial_grace_sec=1,
                            starting_codes=frozenset({502, 503, 0, None}),
                        )
                    if not health_ok:
                        consecutive_ready = 0
                        time.sleep(sleep_sec)
                        continue
                emit.ok(f"Build ready for {service_name} (stable {stable_polls} polls, {elapsed}s)")
                last.ready = True
                last.success = not last.has_errors
                return last

            _abort_keys = {
                "docker_build",
                "fatal",
                "debian_mirror",
                "nonzero_exit",
                "npm_install",
                "cargo",
                "cmake_make",
                "dockerfile",
                "pgbouncer_boot",
                "prod_guard_boot",
            }
            if (
                not last.ready
                and last.has_errors
                and any(
                    (getattr(i, "key", "") in _abort_keys) or (i.pattern in _abort_keys)
                    for i in last.issues
                )
            ):
                emit.error(f"Build error detected for {service_name}")
                last.aborted_on_error = True
                return last
            time.sleep(sleep_sec)
    emit.error(f"Build wait timed out ({timeout_sec}s) for {service_name}")
    last.timed_out = True
    # Last-chance: if public HTTP is already healthy, do not fail the ship on sticky logs.
    if health_target:
        probes = check_service_health(health_target)
        if probes and all(p.ok for p in probes):
            emit.ok(f"Build ready for {service_name} (timeout reached but HTTP health OK)")
            last.ready = True
            last.success = not last.has_errors
            return last
    return last


def _predeploy_audit_to_dict(
    audit: PredeployAudit,
    *,
    log_path: str,
    meta_path: str,
) -> dict[str, Any]:
    return {
        "ok": True,
        "line_count": audit.line_count,
        "ready": audit.ready,
        "error_count": len(audit.errors),
        "warn_count": len(audit.warnings),
        "slow_count": len(audit.slowness),
        "has_actionable": audit.has_actionable,
        "log_path": log_path,
        "meta_path": meta_path,
        "issues": [
            {
                "severity": i.severity,
                "pattern": i.pattern,
                "line": sanitize_log_line(i.line, max_len=200),
                "suggestion": i.suggestion,
            }
            for i in audit.issues
        ],
        "tail_preview": sanitize_log_line(audit.tail_preview, max_len=2000),
    }


def capture_predeploy_audit(
    client: ChabokanApiClient,
    target: ServiceTarget,
    *,
    log_dir: Path | None = None,
) -> dict[str, Any]:
    """Fetch container logs after FTP verify and before restart (preserves pre-deploy state)."""
    console.print(f"  [dim]Pre-deploy log audit[/dim] — fetching {target.service_name} logs...")
    try:
        raw = client.service_action(target.service_name, "logs")
    except Exception as exc:
        emit.warn(f"Pre-deploy logs unavailable: {exc}")

        return {"ok": False, "error": str(exc)}

    audit = analyze_logs_predeploy(raw)
    render_predeploy_audit(
        audit,
        service_name=target.service_name,
        label=target.label,
        console=console,
    )

    out_dir = log_dir or (REPO_ROOT / ".qa-audit-logs")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    safe = target.service_name.replace("/", "-")
    log_path = out_dir / f"predeploy-{safe}-{stamp}.log"
    meta_path = out_dir / f"predeploy-{safe}-{stamp}.json"
    sanitized_raw = "\n".join(
        sanitize_log_line(line, max_len=2000) for line in audit.raw.splitlines()
    )
    log_path.write_text(sanitized_raw, encoding="utf-8")
    meta = _predeploy_audit_to_dict(
        audit,
        log_path=str(log_path),
        meta_path=str(meta_path),
    )
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    console.print(
        f"  [dim]Pre-deploy audit saved[/dim] {meta_path.name} "
        f"({audit.line_count:,} lines, "
        f"errors={len(audit.errors)} warn={len(audit.warnings)} slow={len(audit.slowness)})"
    )
    return meta


def _summarize_predeploy_audits(deploys: list[dict[str, Any]]) -> dict[str, Any]:
    total_errors = 0
    total_warns = 0
    total_slow = 0
    skipped = 0
    fetched = 0
    rows: list[dict[str, Any]] = []
    for step in deploys:
        if step.get("predeploy_audit_skipped"):
            skipped += 1
            rows.append(
                {
                    "label": step.get("label", "?"),
                    "service": step.get("service", "?"),
                    "skipped": True,
                    "errors": 0,
                    "warnings": 0,
                    "slow": 0,
                }
            )
            continue
        audit = step.get("predeploy_audit") or {}
        if not audit.get("ok", True) and audit.get("error"):
            rows.append(
                {
                    "label": step.get("label", "?"),
                    "service": step.get("service", "?"),
                    "fetch_error": audit.get("error"),
                }
            )
            continue
        if not audit:
            skipped += 1
            rows.append(
                {
                    "label": step.get("label", "?"),
                    "service": step.get("service", "?"),
                    "skipped": True,
                    "errors": 0,
                    "warnings": 0,
                    "slow": 0,
                }
            )
            continue
        fetched += 1
        err = int(audit.get("error_count") or 0)
        warn = int(audit.get("warn_count") or 0)
        slow = int(audit.get("slow_count") or 0)
        total_errors += err
        total_warns += warn
        total_slow += slow
        rows.append(
            {
                "label": step.get("label", "?"),
                "service": step.get("service", "?"),
                "errors": err,
                "warnings": warn,
                "slow": slow,
                "ready": audit.get("ready"),
                "meta_path": audit.get("meta_path"),
            }
        )
    return {
        "total_errors": total_errors,
        "total_warnings": total_warns,
        "total_slow": total_slow,
        "skipped": skipped,
        "fetched": fetched,
        "services": rows,
    }


def render_predeploy_ship_summary(summary: dict[str, Any]) -> object:
    errors = int(summary.get("total_errors", 0) or 0)
    warnings = int(summary.get("total_warnings", 0) or 0)
    slow = int(summary.get("total_slow", 0) or 0)
    skipped = int(summary.get("skipped", 0) or 0)
    fetched = int(summary.get("fetched", 0) or 0)
    total = errors + warnings + slow
    if total == 0 and skipped and not fetched:
        body = Text()
        body.append("Pre-deploy audits skipped", style="meta")
        body.append(
            " — no content changes (use doctor for live logs).",
            style="meta",
        )
        kind = "info"
    elif total == 0:
        body = Text()
        body.append("Pre-deploy audits clean", style="success")
        body.append(" — no errors, warnings, or slowness.", style="meta")
        kind = "ok"
    else:
        head = Text()
        head.append("Pre-deploy (before restart): ", style="title")
        head.append_text(count_summary(errors=errors, warnings=warnings, slow=slow))
        lines: list[Text] = [head]
        for row in summary.get("services", []):
            label = str(row.get("label") or "?")
            if row.get("skipped"):
                line = Text("  · ")
                line.append(label, style="meta")
                line.append(": skipped", style="meta")
                lines.append(line)
                continue
            if row.get("fetch_error"):
                line = Text("  · ")
                line.append(label, style="meta")
                line.append(": fetch failed — ", style="meta")
                line.append(str(row["fetch_error"]), style="error")
                lines.append(line)
                continue
            if row.get("errors") or row.get("warnings") or row.get("slow"):
                line = Text("  · ")
                line.append(label, style="meta")
                line.append(": ", style="meta")
                line.append_text(
                    count_summary(
                        errors=int(row.get("errors") or 0),
                        warnings=int(row.get("warnings") or 0),
                        slow=int(row.get("slow") or 0),
                    )
                )
                lines.append(line)
        body = Group(*lines)
        kind = "error" if errors else "warn"
    return make_panel(
        body,
        title_fa="Pre-deploy log audit",
        title_en="Pre-deploy log audit",
        kind=kind,
        fit=True,
    )


def _render_wallet_table(wallets: list[dict[str, Any]]) -> Table | None:
    if not wallets:
        return None
    wtable = make_table(
        "Wallet",
        [
            ("Name", {"style": "table.key"}),
            ("Balance", {"justify": "right"}),
        ],
        title_en="Wallets",
        box_style=BOX_DEFAULT,
    )
    for w in wallets:
        wtable.add_row(
            wallet_display_name(w.get("name")),
            format_toman(int(w.get("amount") or 0)),
        )
    return wtable


def _render_runway_panel(wallets: list[dict[str, Any]], billing: dict[str, Any]) -> object | None:
    total_hourly = int((billing.get("totals") or {}).get("hourly") or 0)
    if total_hourly <= 0 or not wallets:
        return None
    main_wallet = max(wallets, key=lambda w: int(w.get("amount") or 0))
    balance = int(main_wallet.get("amount") or 0)
    hours_left = balance // total_hourly if total_hourly else 0
    days_left = hours_left // 24
    body = Text()
    body.append("At the current rate (~", style="meta")
    body.append(format_toman(total_hourly), style="title")
    body.append("/hour), the primary wallet lasts about ", style="meta")
    body.append(f"{hours_left:,}", style="bold warn")
    body.append(" hours", style="meta")
    body.append(f" (~{days_left:,} days).", style="meta")
    return make_panel(
        body,
        title_fa="Runway estimate",
        title_en="Runway estimate",
        kind="warn",
        fit=True,
    )


def _render_deploy_recap_table(deploys: list[dict[str, Any]]) -> Table:
    table = make_table(
        "Deploy summary",
        [
            ("Layer", {"style": "table.key"}),
            ("FTP", {"justify": "right"}),
            ("Restart", {}),
            ("Pre-deploy", {"justify": "center"}),
            ("Build", {}),
            ("Health", {}),
        ],
        title_en="Deploy recap",
        expand=True,
    )
    for step in deploys:
        label = str(step.get("label") or "?")
        ftp = step.get("ftp") or {}
        ftp_txt = f"{ftp.get('files', 0)}↑ / {ftp.get('skipped', 0)} skip"
        if step.get("orphan_purge_aborted") or ftp.get("orphan_purge_aborted"):
            ftp_txt = f"{ftp_txt} · [warn]purge aborted[/warn]"
        if (step.get("ftp_verify") or {}).get("ok") is False:
            ftp_txt = f"{ftp_txt} · [error]verify fail[/error]"
        if step.get("restarted"):
            restart_txt = "[success]yes[/success]"
        elif step.get("restart_skipped"):
            reason = step.get("skip_reason") or "skipped"
            restart_txt = f"[meta]{reason}[/meta]"
        else:
            restart_txt = "[meta]—[/meta]"

        pre = step.get("predeploy_audit") or {}
        if step.get("predeploy_audit_skipped"):
            pre_txt = "[meta]skipped[/meta]"
        elif pre.get("error"):
            pre_txt = "[error]fetch fail[/error]"
        else:
            err = int(pre.get("error_count") or 0)
            warn = int(pre.get("warn_count") or 0)
            slow = int(pre.get("slow_count") or 0)
            if err or warn or slow:
                pre_txt = f"[error]{err}[/error]/[warn]{warn}[/warn]/[build]{slow}[/build]"
            elif pre:
                pre_txt = "[success]clean[/success]"
            else:
                pre_txt = "[meta]—[/meta]"

        logs = step.get("logs") or {}
        if logs.get("ready"):
            build_txt = "[success]ready[/success]"
        elif step.get("skip_reason") == "build_failed" or logs.get("aborted_on_error"):
            build_txt = "[error]failed[/error]"
        elif step.get("skip_reason") == "build_wait_timeout" or (
            logs and not logs.get("ready") and step.get("restarted")
        ):
            build_txt = "[error]timeout[/error]"
        elif logs:
            build_txt = "[warn]pending[/warn]"
        elif step.get("restarted"):
            build_txt = "[meta]no wait[/meta]"
        else:
            build_txt = "[meta]—[/meta]"

        health_rows = step.get("health") or []
        if health_rows:
            parts: list[str] = []
            for h in health_rows:
                name = h.get("name") or "?"
                if h.get("ok"):
                    note = str(h.get("note") or "")
                    if "stealth" in note.lower() or h.get("status") in (502, 503):
                        tag = note or f"stealth {h.get('status')}"
                        parts.append(f"{name}=[success]OK[/success] ([meta]{tag}[/meta])")
                    else:
                        parts.append(f"{name}=[success]OK[/success]")
                else:
                    status = h.get("status") or "ERR"
                    parts.append(f"{name}=[error]{status}[/error]")
            health_txt = ", ".join(parts)
            # Wait expiry must stay visible even when probe rows exist.
            if step.get("health_wait_ok") is False:
                health_txt = f"{health_txt} · [error]timeout[/error]"
        elif step.get("health_wait_ok") is False:
            health_txt = "[error]timeout[/error]"
        else:
            health_txt = "[meta]—[/meta]"

        table.add_row(label, ftp_txt, restart_txt, pre_txt, build_txt, health_txt)
    return table


def _render_postdeploy_issues_table(deploys: list[dict[str, Any]]) -> Table | None:
    rows: list[tuple[str, str, str, str]] = []
    for step in deploys:
        label = str(step.get("label") or "?")
        for issue in (step.get("logs") or {}).get("issues", []):
            rows.append(
                (
                    label,
                    str(issue.get("severity") or "?"),
                    str(issue.get("suggestion") or ""),
                    sanitize_log_line(str(issue.get("line") or ""), max_len=160),
                )
            )
    if not rows:
        return None
    table = make_table(
        "Post-deploy findings",
        [
            ("Layer", {"style": "table.key", "no_wrap": True}),
            ("Kind", {"width": 8}),
            ("Suggestion", {"ratio": 2}),
            ("Line", {"ratio": 3, "overflow": "fold"}),
        ],
        title_en="Post-deploy issues",
        expand=True,
    )
    for label, severity, suggestion, line in rows:
        color = "error" if severity == "error" else "warn"
        table.add_row(label, f"[{color}]{severity}[/{color}]", suggestion, line)
    return table


def _render_layer_status_table(deploys: list[dict[str, Any]], billing: dict[str, Any]) -> Table:
    svc_map = {row["main_name"]: row for row in billing.get("services", [])}
    health_by_service = {str(d.get("service")): d.get("health") or [] for d in deploys}
    table = make_table(
        "Layer status + health",
        [
            ("Layer", {"style": "table.key"}),
            ("Service", {}),
            ("Panel", {}),
            ("RAM", {}),
            ("HTTP", {"overflow": "fold"}),
        ],
        title_en="Layers + health",
    )
    targets = build_service_targets()
    deploy_services = {str(d.get("service")) for d in deploys if d.get("service")}
    for target in targets.values():
        if deploy_services and target.service_name not in deploy_services:
            continue
        svc_row = svc_map.get(target.service_name) or {}
        panel_status = str(svc_row.get("status") or "?")
        ram = str(svc_row.get("ram") or "—")
        health_rows = health_by_service.get(target.service_name) or []
        if health_rows:
            http_status = ", ".join(
                f"{h['name']}={'OK' if h.get('ok') else h.get('status') or 'ERR'}"
                for h in health_rows
            )
        else:
            base = (target.public_url or "").strip().rstrip("/")
            if base.lower().startswith(("http://", "https://")):
                live = check_service_health(target)
                http_status = ", ".join(
                    f"{h.name}={'OK' if h.ok else h.status or 'ERR'}" for h in live
                )
            else:
                http_status = "—"
        table.add_row(target.label, target.service_name, panel_status, ram, http_status)
    return table


def render_ship_completion_dashboard(report: dict[str, Any]) -> None:
    """Print supplementary ship info: deploy recap, billing, wallet, layer status, issues."""
    console.print(section_rule("Ship summary & billing", "Ship summary & billing"))
    billing = report.get("billing") or {}
    wallets = report.get("wallets") or []
    deploys = report.get("deploys") or []

    tree = Tree(Text(t(bi("Deploy tree", "Deploy tree")), style="title"))
    for step in deploys:
        label = str(step.get("label") or step.get("service") or "?")
        ok = bool(step.get("ok"))
        restarted = (
            "restart" if step.get("restarted") else (step.get("skip_reason") or "no-restart")
        )
        branch = Text()
        branch.append(label, style="table.key")
        branch.append("  ·  ", style="meta")
        branch.append("OK" if ok else "FAIL", style="success" if ok else "error")
        branch.append("  ·  ", style="meta")
        branch.append(str(restarted), style="meta")
        if step.get("orphan_purge_aborted") or (step.get("ftp") or {}).get("orphan_purge_aborted"):
            branch.append("  ·  ", style="meta")
            branch.append("orphan purge aborted", style="warn")
        tree.add(branch)

    blocks: list[Any] = [tree, _render_deploy_recap_table(deploys)]
    if report.get("predeploy_summary"):
        blocks.append(render_predeploy_ship_summary(report["predeploy_summary"]))
    post = _render_postdeploy_issues_table(deploys)
    if post:
        blocks.append(post)
    blocks.append(render_cost_table(billing))
    wallet_table = _render_wallet_table(wallets)
    if wallet_table:
        blocks.append(wallet_table)
    runway = _render_runway_panel(wallets, billing)
    if runway:
        blocks.append(runway)
    blocks.append(_render_layer_status_table(deploys, billing))
    spaced: list[Any] = []
    for i, block in enumerate(blocks):
        if i:
            spaced.append(Text(""))
        spaced.append(Padding(block, (0, 0)))
    console.print(Group(*spaced))
    emit.blank()


def run_predeploy_audit_all(services: list[str]) -> dict[str, Any]:
    """Fetch and analyze container logs for all services without deploying."""
    targets_map = build_service_targets()
    client = ChabokanApiClient()
    audits: list[dict[str, Any]] = []
    for key in services:
        target = targets_map[key]
        console.print(
            section_rule(f"Pre-deploy audit · {target.label}", f"Pre-deploy audit · {target.label}")
        )
        meta = capture_predeploy_audit(client, target)
        audits.append(
            {
                "label": target.label,
                "service": target.service_name,
                "predeploy_audit": meta,
            }
        )
    summary = _summarize_predeploy_audits(audits)
    console.print(render_predeploy_ship_summary(summary))
    return {"audits": audits, "predeploy_summary": summary}


def run_preflight(services: list[str]) -> dict[str, Any]:
    """Pre-ship checks: API token, FTP, remote logs, HTTP health."""
    targets_map = build_service_targets()
    client = ChabokanApiClient()
    checks: list[dict[str, Any]] = []
    all_ok = True
    console.print(section_rule("Preflight checks", "Preflight checks"))
    try:
        client.account_info()
        checks.append({"name": "API token / hub", "ok": True, "note": "authorized"})
    except Exception as exc:
        checks.append({"name": "API token / hub", "ok": False, "note": str(exc)})
        all_ok = False
    for key in services:
        target = targets_map[key]
        if getattr(target.ftp, "host", None) == "":
            checks.append(
                {
                    "name": f"{target.label} FTP",
                    "ok": True,
                    "note": "managed service (no FTP host)",
                }
            )
        else:
            try:
                with FtpSyncClient(target.ftp) as ftp:
                    ftp.connect()
                checks.append(
                    {
                        "name": f"{target.label} FTP",
                        "ok": True,
                        "note": target.ftp.host,
                    }
                )
            except Exception as exc:
                checks.append(
                    {
                        "name": f"{target.label} FTP",
                        "ok": False,
                        "note": str(exc)[:160],
                    }
                )
                all_ok = False
        try:
            client.service_action(target.service_name, "logs")
            checks.append(
                {
                    "name": f"{target.label} remote logs",
                    "ok": True,
                    "note": target.service_name,
                }
            )
        except Exception as exc:
            checks.append(
                {
                    "name": f"{target.label} remote logs",
                    "ok": False,
                    "note": str(exc)[:160],
                }
            )
            all_ok = False
        health = check_service_health(target)
        h_ok = bool(health) and all(h.ok for h in health)

        def _health_detail(h: Any) -> str:
            if h.ok:
                return f"{h.name}=OK"
            code = h.status if h.status is not None else "ERR"
            detail = f"{h.name}={code}"
            if h.note:
                detail = f"{detail} ({str(h.note)[:80]})"
            return detail

        checks.append(
            {
                "name": f"{target.label} HTTP",
                "ok": h_ok,
                "note": ", ".join(_health_detail(h) for h in health),
            }
        )
        if not h_ok:
            all_ok = False
    table = make_table(
        "Preflight results",
        [
            (bi("Check", "Check"), {"style": "table.key"}),
            (bi("Status", "Status"), {"width": 10}),
            (bi("Details", "Details"), {"ratio": 2, "overflow": "fold"}),
        ],
        title_en="Preflight results",
    )
    for row in checks:
        status = "[success]OK[/success]" if row["ok"] else "[error]FAIL[/error]"
        table.add_row(row["name"], status, str(row.get("note", "")))
        if not row["ok"]:
            emit.error(f"Preflight FAIL · {row['name']}: {row.get('note', '')}")
    console.print(table)
    console.print(
        finish_banner(
            all_ok,
            "All checks passed" if all_ok else "Preflight failed — fix before ship",
            "All preflight checks passed" if all_ok else "Preflight failed — fix before ship",
        )
    )
    return {"all_ok": all_ok, "checks": checks}


def deploy_one(
    target: ServiceTarget,
    client: ChabokanApiClient,
    *,
    clean: bool = False,
    force: bool = False,
    purge_orphans: bool = True,
    skip_restart: bool = False,
    force_restart: bool = False,
    wait: bool = False,
    wait_timeout: int | None = None,
    relay_api: bool = False,
    relay_auto: bool = True,
) -> dict[str, Any]:
    result: dict[str, Any] = {
        "service": target.service_name,
        "label": target.label,
        "ok": False,
    }
    if getattr(target.ftp, "host", None) == "":
        emit.dim(f"Skip deploy {target.label} (managed service without FTP host)")
        result["ok"] = True
        result["restart_skipped"] = True
        result["skip_reason"] = "managed_no_ftp"
        return result
    effective_wait = resolve_wait_timeout(target, wait_timeout)
    stage: Path | None = None
    try:
        emit.dim(f"Staging {target.label} (packaging — may take a few minutes)…")
        stage = stage_service(target.key)
        emit.dim(f"Stage ready · {stage}")
    except Exception as stage_exc:
        result["error"] = f"staging failed: {stage_exc}"
        result["skip_reason"] = "staging_failed"
        emit.error(f"Staging failed for {target.label}: {stage_exc}")
        emit.panel(
            "\n".join(
                [
                    t(bi("Staging failed", "Staging failed")) + f" — {target.label}",
                    str(stage_exc)[:1200],
                    "",
                    t(bi("Next steps", "Next steps")),
                    f"  · chabokan package {target.key}",
                    f"  · chabokan ship {target.key} --preflight",
                    t("  · For web, ensure the frontend build has no errors."),
                ]
            ),
            title_fa="Staging guide",
            title_en="Staging guide",
            kind="error",
            fit=True,
        )
        return result

    try:
        uploaded_count = 0

        def _on_file(local_path: Path, remote_path: str, uploaded: bool) -> None:
            nonlocal uploaded_count
            if uploaded:
                uploaded_count += 1
                if uploaded_count == 1 or uploaded_count % 10 == 0:
                    console.print(
                        f"  [dim]FTP[/dim] {uploaded_count} files "
                        f"({local_path.name} → {remote_path})"
                    )

        if target.key == "wp" and relay_api and _HAS_RELAY:
            raise RuntimeError("relay-api: skip local FTP")

        with FtpSyncClient(target.ftp) as ftp:
            if clean:
                preserved = target.ftp.preserve_prefixes or ()
                console.print(
                    "  [yellow]--clean[/yellow] wiping remote code tree — "
                    "[green]uploads / logs / backups are never deleted[/green]"
                )
                if preserved:
                    preview = ", ".join(preserved[:8])
                    more = f" (+{len(preserved) - 8} more)" if len(preserved) > 8 else ""
                    console.print(f"  [dim]preserve[/dim] {preview}{more}")
                cleaned_n = ftp.clean_remote_root(
                    remote_root=target.ftp.remote_root,
                    preserve_prefixes=target.ftp.preserve_prefixes,
                )
                result["cleaned"] = cleaned_n
                # Stale deploy manifest must not mark wiped files as "already synced".
                cleared = ftp.clear_remote_manifest(target.ftp.remote_root)
                console.print(
                    f"  [dim]Cleaned[/dim] {cleaned_n} remote entries"
                    + ("; deploy manifest cleared" if cleared else "")
                )
            manifest = ftp.collect_local_manifest(
                stage,
                remote_root=target.ftp.remote_root,
                skip_paths=target.ftp.skip_paths,
            )
            force_upload = bool(force or clean)
            console.print("  [dim]Indexing remote FTP tree (MLSD/STAT)…[/dim]")
            remote_index = None
            remote_manifest = None
            if not force_upload:
                remote_index = ftp.build_remote_index(
                    target.ftp.remote_root,
                    preserve_prefixes=target.ftp.preserve_prefixes or (),
                )
                console.print(f"  [dim]Remote index[/dim] {len(remote_index)} files")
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
            reason_bits = ""
            if stats.skip_reasons:
                top = ", ".join(
                    f"{k}={v}"
                    for k, v in sorted(stats.skip_reasons.items(), key=lambda kv: -kv[1])[:4]
                )
                reason_bits = f" [{top}]"
            console.print(
                f"  [dim]FTP upload done[/dim] {stats.files} uploaded, "
                f"{stats.skipped} skipped "
                f"({stats.hash_verified} content-verified){reason_bits}, "
                f"{stats.bytes / (1024 * 1024):.1f} MB"
            )
            if purge_orphans and not clean:
                console.print(
                    "  [dim]Purging orphan remote files[/dim] (preserved paths skipped)..."
                )

                def _orphan_progress(path: str, count: int) -> None:
                    if count <= 5 or count % 25 == 0:
                        console.print(f"  [dim]orphan[/dim] removed #{count}: {path}")

                try:
                    removed = ftp.purge_orphans(
                        set(manifest.keys()),
                        remote_root=target.ftp.remote_root,
                        preserve_prefixes=target.ftp.preserve_prefixes,
                        on_progress=_orphan_progress,
                        remote_index=remote_index,
                    )
                except OrphanPurgeAborted as abort:
                    # Safety skip — deploy continues, but the abort must stay visible.
                    emit.warn(f"Orphan purge skipped — {abort}")
                    emit.dim("(avoiding false delete+recover cycle)")
                    result["orphan_purge_aborted"] = True
                    result["orphan_purge_abort_reason"] = str(abort)
                    removed = 0
                stats.orphans_removed = removed
                if result.get("orphan_purge_aborted"):
                    emit.warn("Orphans removed: 0 (purge aborted — mass-delete guard)")
                else:
                    emit.dim(f"Orphans removed: {removed}")
            proven_n = len(stats.proven_paths)
            need_retr_n = max(0, len(manifest) - proven_n)
            if need_retr_n == 0:
                console.print(
                    f"  [dim]Verifying remote[/dim] ({proven_n} session-proven — instant check)…"
                )
            else:
                console.print(
                    f"  [dim]Verifying remote[/dim] ({proven_n} proven, {need_retr_n} need RETR)…"
                )

            def _verify_progress(done: int, total: int) -> None:
                if done == 1 or done % 100 == 0 or done == total:
                    console.print(f"  [dim]verify[/dim] {done}/{total}")

            mismatches: list[str] = []
            missing: list[str] = []
            recovered = 0
            already_proven = set(stats.proven_paths)
            for verify_attempt in range(1, 4):
                mismatches, missing = ftp.verify_remote_manifest(
                    manifest,
                    remote_manifest=None,
                    size_only=False,
                    trust_remote_manifest=False,
                    already_proven=already_proven,
                    remote_index=remote_index,
                    on_progress=_verify_progress,
                )
                if not mismatches and not missing:
                    break
                # After first failure, heal missing + hash-mismatched files once.
                if verify_attempt == 1 and (missing or mismatches):
                    heal_paths = list(missing) + [m.split()[0] for m in mismatches if m.strip()]
                    # de-dupe while preserving order
                    seen_heal: set[str] = set()
                    unique_heal: list[str] = []
                    for p in heal_paths:
                        if p not in seen_heal:
                            seen_heal.add(p)
                            unique_heal.append(p)
                    recovered = _recover_remote_file_paths(
                        ftp,
                        stage=stage,
                        remote_root=target.ftp.remote_root,
                        paths=unique_heal,
                        manifest=manifest,
                        label="missing/mismatched",
                    )
                    if recovered:
                        for path in unique_heal:
                            if path not in stats.uploaded_paths:
                                stats.uploaded_paths.append(path)
                        stats.files += recovered
                        continue
                if verify_attempt < 3:
                    emit.warn(
                        f"FTP verify retry {verify_attempt}/3 "
                        f"missing={len(missing)} mismatch={len(mismatches)} — waiting 5s"
                    )
                    time.sleep(5)
            verify_ok = not mismatches and not missing
            result["ftp_verify"] = {
                "manifest_files": len(manifest),
                "mismatches": mismatches[:20],
                "missing": missing[:20],
                "missing_total": len(missing),
                "mismatch_total": len(mismatches),
                "recovered": recovered,
                "ok": verify_ok,
                "size_only": False,
            }
            if not verify_ok:
                emit.error(f"FTP verify FAIL · missing={len(missing)} mismatch={len(mismatches)}")
                render_ftp_verify_failure_advice(
                    service_label=target.label,
                    service_key=target.key,
                    missing=missing,
                    mismatches=mismatches,
                    cleaned=bool(clean),
                    recovered=recovered,
                )
                try:
                    ftp.store_remote_manifest(
                        ftp.present_manifest_subset(manifest),
                        target.ftp.remote_root,
                    )
                except Exception as exc:
                    emit.warn(f"Failed persisting remote manifest: {exc}")
            else:
                emit.ok(f"FTP verify OK ({len(manifest)} files)")
                if recovered:
                    emit.ok(f"Auto-recovered {recovered} previously missing/mismatched file(s)")
            result["ftp"] = {
                "files": stats.files,
                "bytes": stats.bytes,
                "skipped": stats.skipped,
                "hash_verified": stats.hash_verified,
                "orphans_removed": stats.orphans_removed,
                "orphan_purge_aborted": bool(result.get("orphan_purge_aborted")),
            }
        if not result.get("ftp_verify", {}).get("ok", True):
            emit.error(f"Restart blocked — FTP hash verify failed for {target.service_name}")
            result["restarted"] = False
            result["restart_skipped"] = True
            result["skip_reason"] = "ftp_verify_failed"
            result["ok"] = False
            try:
                result["predeploy_audit"] = capture_predeploy_audit(client, target)
            except Exception as audit_exc:
                result["predeploy_audit_error"] = str(audit_exc)
            return result
        cleaned_entries = int(result.get("cleaned") or 0)
        uploaded_paths = list(stats.uploaded_paths or [])
        needs_restart = should_restart_after_ftp(
            uploaded_paths=uploaded_paths,
            orphans_removed=int(stats.orphans_removed or 0),
            cleaned_entries=cleaned_entries,
            force_restart=force_restart,
        )
        # Skip expensive Hub log fetch on warm no-op ships (no content / no restart).
        if needs_restart or cleaned_entries or int(stats.files or 0) > 0:
            result["predeploy_audit"] = capture_predeploy_audit(client, target)
        else:
            console.print(
                "  [dim]Pre-deploy audit skipped[/dim] (no content changes; use doctor for logs)"
            )
            result["predeploy_audit_skipped"] = True
        meta_reason = restart_skip_reason(
            uploaded_paths=uploaded_paths,
            orphans_removed=int(stats.orphans_removed or 0),
            cleaned_entries=cleaned_entries,
            force_restart=force_restart,
        )
        if skip_restart:
            console.print(
                f"  [yellow]Restart skipped[/yellow] (--skip-restart) for {target.service_name}"
            )
            result["restarted"] = False
            result["restart_skipped"] = True
            result["skip_reason"] = "skip_restart_flag"
        elif not needs_restart:
            if meta_reason == "metadata_only":
                console.print(
                    f"  [green]Restart skipped — metadata only[/green] "
                    f"(PACKAGE.txt / manifest) — {target.service_name}"
                )
                result["skip_reason"] = "metadata_only"
            else:
                console.print(
                    f"  [green]No remote content changes[/green] — skipping restart for "
                    f"{target.service_name} ({stats.skipped} files RETR-verified unchanged)"
                )
                console.print(
                    "  [dim]If the app still shows the old version, the Docker image "
                    "must be rebuilt:[/dim] "
                    f"[cyan]chabokan ship {target.key} --force-restart[/cyan]"
                )
                result["skip_reason"] = "no_ftp_changes"
            result["restarted"] = False
            result["restart_skipped"] = True
        else:
            console.print(f"  [dim]Restarting[/dim] {target.service_name}...")
            client.service_action(target.service_name, "restart")
            result["restarted"] = True
        if wait and result.get("restarted"):
            emit.dim(f"Waiting for build (timeout {effective_wait}s)…")
            log_analysis = wait_for_build(
                client,
                target.service_name,
                timeout_sec=effective_wait,
                health_target=target,
            )
            result["logs"] = {
                "ready": log_analysis.ready,
                "success": log_analysis.success,
                "aborted_on_error": log_analysis.aborted_on_error,
                "timed_out": log_analysis.timed_out,
                "issues": [
                    {"severity": i.severity, "line": i.line, "suggestion": i.suggestion}
                    for i in log_analysis.issues
                ],
            }
            health = check_service_health(target)
            result["health"] = [
                {
                    "name": h.name,
                    "url": h.url,
                    "status": h.status,
                    "ok": h.ok,
                    "note": h.note,
                }
                for h in health
            ]
            result["ok"] = log_analysis.success or (
                log_analysis.ready and not log_analysis.has_errors
            )
            if not result["ok"]:
                if log_analysis.aborted_on_error or log_analysis.has_errors:
                    result["error"] = (
                        result.get("error")
                        or "build/runtime error detected (see post-deploy issues)"
                    )
                    result["skip_reason"] = result.get("skip_reason") or "build_failed"
                elif not log_analysis.ready:
                    result["error"] = result.get("error") or "build wait timed out"
                    result["skip_reason"] = result.get("skip_reason") or "build_wait_timeout"
                else:
                    result["error"] = result.get("error") or "deploy health/log verification failed"
                    result["skip_reason"] = result.get("skip_reason") or "deploy_failed"
        else:
            result["ok"] = True
    except Exception as exc:
        use_relay = (
            _HAS_RELAY
            and target.key == "wp"
            and (relay_api or (relay_auto and is_local_ftp_connect_failure(exc)))
        )
        if use_relay:
            console.print("[yellow]Local WP FTP unreachable — relaying via API container[/yellow]")
            try:
                relay_result = ship_wp_via_api_relay(stage, force=force)
            except Exception as relay_exc:
                result["error"] = f"local FTP: {exc}; API relay: {relay_exc}"
                return result
            relay_bytes = relay_result.get("zip_bytes") or relay_result.get("bytes_uploaded", 0)
            console.print(
                f"  [green]API relay OK[/green] uploaded={relay_result.get('files_uploaded')} "
                f"skipped={relay_result.get('files_skipped')} "
                f"({float(relay_bytes) / (1024 * 1024):.1f} MB)"
            )
            result["ftp_relay"] = relay_result
            uploaded_files = int(relay_result.get("files_uploaded") or 0)
            result["ftp"] = {
                "files": uploaded_files,
                "bytes": relay_result.get("bytes_uploaded", 0),
                "skipped": relay_result.get("files_skipped", 0),
                "hash_verified": 0,
                "orphans_removed": 0,
            }
            result["ftp_verify"] = {"ok": True, "via": "api-relay"}
            # Relay without path list: treat file count as content (legacy).
            needs_restart = should_restart_after_ftp(
                uploaded_files=uploaded_files,
                orphans_removed=0,
                cleaned_entries=0,
                force_restart=force_restart,
            )
            if skip_restart or not needs_restart:
                result["restarted"] = False
                result["restart_skipped"] = True
                result["ok"] = True
            else:
                console.print(f"  [dim]Restarting[/dim] {target.service_name}...")
                client.service_action(target.service_name, "restart")
                result["restarted"] = True
                result["ok"] = True
                if wait:
                    log_analysis = wait_for_build(
                        client,
                        target.service_name,
                        timeout_sec=effective_wait,
                        health_target=target,
                    )
                    result["logs"] = {
                        "ready": log_analysis.ready,
                        "success": log_analysis.success,
                        "aborted_on_error": log_analysis.aborted_on_error,
                        "timed_out": log_analysis.timed_out,
                        "issues": [
                            {
                                "severity": i.severity,
                                "line": i.line,
                                "suggestion": i.suggestion,
                            }
                            for i in log_analysis.issues
                        ],
                    }
                    result["ok"] = log_analysis.success or (
                        log_analysis.ready and not log_analysis.has_errors
                    )
                    if not result["ok"] and not log_analysis.ready:
                        if log_analysis.aborted_on_error:
                            result["error"] = (
                                result.get("error") or "build failed (see post-deploy issues)"
                            )
                            result["skip_reason"] = result.get("skip_reason") or "build_failed"
                        else:
                            result["error"] = result.get("error") or "build wait timed out"
                            result["skip_reason"] = (
                                result.get("skip_reason") or "build_wait_timeout"
                            )
        else:
            result["error"] = str(exc)
            emit.error(f"Deploy failed for {target.label}: {exc}")
            emit.panel(
                "\n".join(
                    [
                        t(bi("Deploy error", "Deploy error")) + f" — {target.label}",
                        str(exc)[:1200],
                        "",
                        t(bi("Next steps", "Next steps")),
                        f"  · chabokan ftp test {target.key}",
                        f"  · chabokan ship {target.key} --force --preflight",
                        t("  · If this is a network/FTP error, retry in a few minutes."),
                    ]
                ),
                title_fa="Deploy guide",
                title_en="Deploy guide",
                kind="error",
                fit=True,
            )
    finally:
        if stage is not None:
            cleanup_stage(stage.parent)
    return result


def web_ship_blocked_by_api(
    deploys: list[dict[str, Any]],
    *,
    api_service_name: str,
    health_wait: bool,
) -> str | None:
    """Return skip_reason when web must not ship after a failed API step in the same batch."""
    api_step: dict[str, Any] | None = None
    for step in deploys:
        if step.get("service") == api_service_name:
            api_step = step
    if api_step is None:
        return None
    if not api_step.get("ok"):
        return "api_deploy_failed"
    if health_wait and api_step.get("restarted") and api_step.get("health_wait_ok") is False:
        return "api_health_not_ready"
    return None


def run_ship(
    services: list[str],
    *,
    clean: bool = False,
    force: bool = False,
    force_restart: bool = False,
    purge_orphans: bool = True,
    wait: bool = True,
    wait_timeout: int | None = None,
    health_wait: bool = True,
    health_timeout: int = 600,
    relay_api: bool = False,
    relay_auto: bool = True,
) -> dict[str, Any]:
    targets_map = build_service_targets()
    client = ChabokanApiClient()
    order = [targets_map[k] for k in services]
    api_target = targets_map.get("api")
    report: dict[str, Any] = {
        "timestamp": datetime.now(UTC).isoformat(),
        "deploys": [],
        "billing": summarize_services(client.list_services()),
        "wallets": client.list_wallets(),
    }
    for target in order:
        if target.key == "web" and api_target is not None and "api" in services:
            skip_reason = web_ship_blocked_by_api(
                report["deploys"],
                api_service_name=api_target.service_name,
                health_wait=health_wait,
            )
            if skip_reason:
                emit.error(f"Skipping web ship — API not ready ({skip_reason.replace('_', ' ')})")
                report["deploys"].append(
                    {
                        "service": target.service_name,
                        "label": target.label,
                        "ok": False,
                        "error": skip_reason.replace("_", " "),
                        "skip_reason": skip_reason,
                    }
                )
                continue
        console.print(section_rule(f"Ship · {target.label}", f"Ship · {target.label}"))
        step: dict[str, Any]
        try:
            step = deploy_one(
                target,
                client,
                clean=clean,
                force=force,
                force_restart=force_restart,
                purge_orphans=purge_orphans,
                wait=wait,
                wait_timeout=resolve_wait_timeout(target, wait_timeout),
                relay_api=relay_api,
                relay_auto=relay_auto,
            )
        except Exception as ship_exc:
            emit.panel(
                "\n".join(
                    [
                        t(bi("Ship crashed", "Ship crashed")) + f" — {target.label}",
                        str(ship_exc)[:1200],
                        "",
                        t(bi("Next steps", "Next steps")),
                        f"  · chabokan ship {target.key} --preflight",
                        f"  · chabokan doctor {target.key} --source both",
                        t("  · The next service still continues (all is not aborted)."),
                    ]
                ),
                title_fa="Unexpected ship error",
                title_en="Unexpected ship error",
                kind="error",
                fit=True,
            )
            step = {
                "service": target.service_name,
                "label": target.label,
                "ok": False,
                "error": str(ship_exc),
                "skip_reason": "unhandled_exception",
            }
        report["deploys"].append(step)
        # Warm ships with no restart: skip ≥50s of redundant HTTP polling.
        if step.get("ok") and health_wait and step.get("restarted"):

            def _health_poll(poll: int, health: list) -> None:
                status = ", ".join(
                    f"{h.name}={'OK' if h.ok else h.status or 'ERR'}" for h in health
                )
                emit.dim(f"health wait poll {poll}: {status}")

            ok, health = wait_for_health(
                target,
                timeout_sec=health_timeout,
                interval_sec=10,
                stable_polls=3,
                initial_grace_sec=20,
                starting_codes=frozenset({502, 503, 0, None}),
                on_poll=_health_poll,
            )
            step["health_wait_ok"] = ok
            if "health" not in step:
                step["health"] = [
                    {
                        "name": h.name,
                        "url": h.url,
                        "status": h.status,
                        "ok": h.ok,
                        "note": h.note,
                    }
                    for h in health
                ]
            if ok:
                emit.ok(f"Health stable for {target.service_name}")
            else:
                # Health timeout must fail this deploy step (not only overall all_ok).
                step["ok"] = False
                step["error"] = step.get("error") or "health wait timed out"
                emit.error(
                    f"Health wait timed out for {target.service_name} (timeout={health_timeout}s)"
                )
        elif step.get("ok") and health_wait and not step.get("restarted"):
            emit.dim(f"Health wait skipped (no restart for {target.service_name})")
    report["all_ok"] = all(d.get("ok") for d in report["deploys"])
    # When health_wait ran, a timeout must fail the overall ship report.
    for _step in report["deploys"]:
        if "health_wait_ok" in _step:
            report["all_ok"] = bool(report["all_ok"] and _step.get("health_wait_ok"))
    report["predeploy_summary"] = _summarize_predeploy_audits(report["deploys"])
    log_dir = REPO_ROOT / ".qa-audit-logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    out = log_dir / f"chabokan-ship-{stamp}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    report["report_path"] = str(out)
    return report


def render_cost_table(summary: dict[str, Any]) -> Table:
    name = get_project_config().display_name_en
    table = make_table(
        f"Service cost · {name} (Toman)",
        [
            ("Service", {"style": "table.key"}),
            ("Platform", {}),
            ("Status", {}),
            ("RAM", {}),
            ("CPU", {}),
            ("Disk", {}),
            ("Hourly", {"justify": "right"}),
            ("Daily", {"justify": "right"}),
            ("Monthly", {"justify": "right"}),
            ("Yearly", {"justify": "right"}),
        ],
        title_en="Service cost (Toman)",
        show_footer=False,
        zebra=False,
        expand=True,
    )
    for row in summary["services"]:
        table.add_row(
            str(row["main_name"]),
            str(row["platform"]),
            str(row["status"]),
            str(row["ram"]),
            str(row["cpu"]),
            str(row["disk"]),
            f"{int(row['hourly']):,}",
            f"{int(row['daily']):,}",
            f"{int(row['monthly_30']):,}",
            f"{int(row['yearly_365']):,}",
        )
    totals = summary["totals"]
    # Total as a styled data row (footer disabled — avoids the empty footer strip).
    table.add_row(
        Text("Total", style="bold"),
        "",
        "",
        "",
        "",
        "",
        Text(f"{int(totals['hourly']):,}", style="bold"),
        Text(f"{int(totals['daily']):,}", style="bold"),
        Text(f"{int(totals['monthly_30']):,}", style="bold"),
        Text(f"{int(totals['yearly_365']):,}", style="bold"),
        end_section=True,
    )
    return table


def render_monitor_dashboard(client: ChabokanApiClient) -> None:
    targets = build_service_targets()
    services = client.list_services()
    summary = summarize_services(services)
    wallets = client.list_wallets()
    console.print(section_rule("Cost & health monitor", "Cost & health monitor"))
    console.print(render_cost_table(summary))
    wallet_table = _render_wallet_table(wallets)
    if wallet_table:
        console.print(wallet_table)
    runway = _render_runway_panel(wallets, summary)
    if runway:
        console.print(runway)
    stable = make_table(
        "Layer status + health",
        [
            ("Layer", {"style": "table.key"}),
            ("Service", {}),
            ("Panel", {}),
            ("HTTP", {"overflow": "fold"}),
        ],
        title_en="Layers + health",
    )
    svc_map = {s["main_name"]: s for s in services}
    for target in targets.values():
        panel_status = str((svc_map.get(target.service_name) or {}).get("status", "?"))
        health = check_service_health(target)
        http_status = ", ".join(f"{h.name}={'OK' if h.ok else h.status or 'ERR'}" for h in health)
        stable.add_row(target.label, target.service_name, panel_status, http_status)
    console.print(stable)
