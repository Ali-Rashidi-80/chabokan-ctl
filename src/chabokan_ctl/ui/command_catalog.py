"""Catalog of Chabokan CLI commands — descriptions, suggestions, examples.

Used by the interactive menu GUI and the result-dialog help browser.
UI copy is English-only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class CommandEntry:
    """One user-facing command card."""

    id: str
    category: str
    title_fa: str
    title_en: str
    synopsis: str
    description: str
    suggestion: str
    example: str
    keys: str = ""
    related: tuple[str, ...] = ()


CATEGORIES: tuple[str, ...] = (
    "Start",
    "Deploy",
    "Diagnose",
    "Service",
    "FTP",
    "Monitor",
    "Tools",
)


COMMANDS: tuple[CommandEntry, ...] = (
    CommandEntry(
        id="menu",
        category="Start",
        title_fa="Interactive menu",
        title_en="Interactive menu",
        synopsis="chabokan menu",
        description=(
            "Graphical help browser: every command with description, practical "
            "suggestion, and one-click copy. Navigate with arrow keys."
        ),
        suggestion="Start here if you forgot a command.",
        example="chabokan menu",
        keys="↑↓ Enter Esc",
    ),
    CommandEntry(
        id="login",
        category="Start",
        title_fa="API login",
        title_en="API login",
        synopsis="chabokan login --token <TOKEN>",
        description="Saves the Chabokan token in production.env so other commands work.",
        suggestion="Always login before the first ship/doctor.",
        example="chabokan login --token YOUR_TOKEN",
        related=("status", "ship"),
    ),
    CommandEntry(
        id="ship",
        category="Deploy",
        title_fa="Full ship pipeline",
        title_en="Full ship pipeline",
        synopsis="chabokan ship <api|web|all>",
        description=(
            "stage → FTP (manifest) → restart only on content change → wait for HTTP health. "
            "Metadata like PACKAGE.txt alone does not trigger a restart."
        ),
        suggestion="For normal deploys use ship all; run preflight first.",
        example="chabokan ship all",
        related=("preflight", "doctor", "file-logs"),
    ),
    CommandEntry(
        id="deploy",
        category="Deploy",
        title_fa="Controlled deploy",
        title_en="Controlled deploy",
        synopsis="chabokan deploy <service> [--wait] [--skip-restart]",
        description="Same as ship with finer flags for wait / skip-restart / force.",
        suggestion="To upload without restarting: --skip-restart.",
        example="chabokan deploy web --wait",
        related=("ship", "ftp"),
    ),
    CommandEntry(
        id="preflight",
        category="Deploy",
        title_fa="Preflight",
        title_en="Preflight",
        synopsis="chabokan preflight [service]",
        description="Checks connectivity, credentials, and readiness before a real ship.",
        suggestion="Always run preflight once before shipping to production.",
        example="chabokan preflight all",
        related=("ship", "connectivity"),
    ),
    CommandEntry(
        id="predeploy-audit",
        category="Deploy",
        title_fa="Predeploy audit",
        title_en="Predeploy audit",
        synopsis="chabokan predeploy-audit",
        description="Audits readiness of all services before a full deploy.",
        suggestion="If preflight is green but you still doubt, run predeploy-audit.",
        example="chabokan predeploy-audit",
        related=("preflight", "ship"),
    ),
    CommandEntry(
        id="package",
        category="Deploy",
        title_fa="Stage package",
        title_en="Stage package",
        synopsis="chabokan package <service> [--no-zip]",
        description="Builds local stage/package only — no FTP upload.",
        suggestion="Useful to inspect stage contents before sync.",
        example="chabokan package web --no-zip",
        related=("ship",),
    ),
    CommandEntry(
        id="doctor",
        category="Diagnose",
        title_fa="Doctor",
        title_en="Doctor",
        synopsis="chabokan doctor <service|all> [--source auto|hub|files|both]",
        description=(
            "HTTP health + Hub log analysis; with --source files/both also pulls "
            "persistent server logs (server.log / operations.log) over FTP."
        ),
        suggestion="For API, --source both usually gives the best picture.",
        example="chabokan doctor api --source both",
        related=("file-logs", "service"),
    ),
    CommandEntry(
        id="file-logs",
        category="Diagnose",
        title_fa="Persistent file logs",
        title_en="Persistent file logs",
        synopsis="chabokan file-logs <api|web|…>",
        description=(
            "FTP download from logs/ (or app/logs), analyze errors/warnings/slowness, "
            "and open a GUI dialog with copy + command help."
        ),
        suggestion="When Hub logs are short, file-logs is the runtime source of truth.",
        example="chabokan file-logs api",
        related=("doctor", "menu"),
    ),
    CommandEntry(
        id="service",
        category="Service",
        title_fa="Service action",
        title_en="Service action",
        synopsis="chabokan service <start|stop|restart|logs> <name>",
        description="Hub control: start/stop/restart or show container logs.",
        suggestion="For live logs: service logs api --watch",
        example="chabokan service logs api --tail 80",
        related=("doctor", "ship"),
    ),
    CommandEntry(
        id="services-list",
        category="Service",
        title_fa="List services",
        title_en="List services",
        synopsis="chabokan services list [--all]",
        description="Table of project services in the Chabokan panel (RAM/CPU/cost).",
        suggestion="To see all account services: --all",
        example="chabokan services list",
        related=("cost", "status"),
    ),
    CommandEntry(
        id="credentials-fetch",
        category="Service",
        title_fa="Fetch credentials",
        title_en="Fetch credentials",
        synopsis="chabokan credentials fetch [wp]",
        description="One-shot read of bootstrap credentials from service logs (e.g. WP).",
        suggestion="Only when initial access is needed; never commit secrets to git.",
        example="chabokan credentials fetch wp",
        related=("service", "login"),
    ),
    CommandEntry(
        id="ftp-test",
        category="FTP",
        title_fa="FTP test",
        title_en="FTP test",
        synopsis="chabokan ftp test <service|all>",
        description="Checks FTP connect and root listing for each service.",
        suggestion="If file-logs or ship fails, run ftp test first.",
        example="chabokan ftp test api",
        related=("ftp-sync", "file-logs"),
    ),
    CommandEntry(
        id="ftp-sync",
        category="FTP",
        title_fa="FTP sync",
        title_en="FTP sync",
        synopsis="chabokan ftp sync <service> [--dry-run] [--force]",
        description="Upload/delete from manifest without the full ship pipeline.",
        suggestion="Preview without writing: --dry-run",
        example="chabokan ftp sync web --dry-run",
        related=("ship", "ftp-test"),
    ),
    CommandEntry(
        id="monitor",
        category="Monitor",
        title_fa="Monitor dashboard",
        title_en="Monitor dashboard",
        synopsis="chabokan monitor",
        description="Live cost + status view for project services.",
        suggestion="Quick check after ship.",
        example="chabokan monitor",
        related=("cost", "status"),
    ),
    CommandEntry(
        id="cost",
        category="Monitor",
        title_fa="Cost",
        title_en="Cost",
        synopsis="chabokan cost",
        description="Toman/hour summary for project services.",
        suggestion="Check cost before scaling up resources.",
        example="chabokan cost",
        related=("monitor",),
    ),
    CommandEntry(
        id="status",
        category="Monitor",
        title_fa="Project status",
        title_en="Project status",
        synopsis="chabokan status",
        description="Overall status of services defined in chabokan.project.yaml.",
        suggestion="After restart, confirm services are UP.",
        example="chabokan status",
        related=("doctor", "connectivity"),
    ),
    CommandEntry(
        id="connectivity",
        category="Monitor",
        title_fa="Connectivity",
        title_en="Connectivity",
        synopsis="chabokan connectivity",
        description="Probes reachability of the Chabokan API and health endpoints.",
        suggestion="When ship sticks on the network step.",
        example="chabokan connectivity",
        related=("preflight",),
    ),
    CommandEntry(
        id="stacks",
        category="Tools",
        title_fa="Stack profiles",
        title_en="Stack profiles",
        synopsis="chabokan stacks [--coverage]",
        description="Shows platform profiles (FastAPI / Next / WP) and project coverage.",
        suggestion="To confirm a service is mapped correctly: --coverage",
        example="chabokan stacks --coverage",
        related=("ship",),
    ),
    CommandEntry(
        id="rtl-probe",
        category="Tools",
        title_fa="Persian RTL probe",
        title_en="Persian RTL probe",
        synopsis="chabokan rtl-probe [--json-out]",
        description=(
            "Optional probe: auto-detect terminal strategy (logical/shaped/visual) with "
            "arabic-reshaper and python-bidi, and judge Persian sample strings. "
            "UI chrome itself is English-only."
        ),
        suggestion=(
            "Do not use --rtl shaped/visual on Cursor/WT (it gets worse). "
            "Best: Ctrl+Shift+T (RTL Terminal) for reshape experiments, or chabokan menu"
        ),
        example="chabokan rtl-probe",
        related=("menu",),
    ),
    CommandEntry(
        id="install-rtl-terminal",
        category="Tools",
        title_fa="Install RTL Terminal",
        title_en="Install RTL Terminal",
        synopsis=".\\scripts\\install-rtl-terminal.ps1",
        description=(
            "Downloads and installs the khalid-alzahrani.ar-terminal extension in Cursor "
            "so Persian letters join in that overlay shell (xterm.js overlay)."
        ),
        suggestion="After install, Reload Cursor, then Ctrl+Shift+T.",
        example=".\\scripts\\install-rtl-terminal.ps1",
        related=("rtl-probe", "menu"),
    ),
    CommandEntry(
        id="env-hints",
        category="Tools",
        title_fa="Env hints",
        title_en="Env hints",
        synopsis="chabokan env-hints",
        description="Important env keys for panel/local without exposing secrets.",
        suggestion="When you added a new variable and are unsure where to set it.",
        example="chabokan env-hints",
        related=("panel-env",),
    ),
    CommandEntry(
        id="panel-env",
        category="Tools",
        title_fa="Panel env template",
        title_en="Panel env template",
        synopsis="chabokan panel-env",
        description="Prints a Chabokan panel env guide for copy-paste.",
        suggestion="After changing panel secrets, align with this output.",
        example="chabokan panel-env",
        related=("env-hints",),
    ),
    CommandEntry(
        id="gui-flags",
        category="Tools",
        title_fa="GUI dialog flags",
        title_en="GUI dialog flags",
        synopsis="chabokan --gui / --no-gui …",
        description=(
            "After file-logs / doctor / ship a Tkinter dialog opens with menus, copy, "
            "and a command browser (default on Windows)."
        ),
        suggestion="In CI or SSH: CHABOKAN_HEADLESS=1 or --no-gui",
        example="chabokan file-logs api --gui",
        keys="F1 command menu · Esc close",
        related=("menu", "file-logs"),
    ),
)


def commands_by_category() -> dict[str, list[CommandEntry]]:
    out: dict[str, list[CommandEntry]] = {c: [] for c in CATEGORIES}
    for entry in COMMANDS:
        out.setdefault(entry.category, []).append(entry)
    return {k: v for k, v in out.items() if v}


def find_command(command_id: str) -> CommandEntry | None:
    for entry in COMMANDS:
        if entry.id == command_id:
            return entry
    return None


def search_commands(query: str) -> list[CommandEntry]:
    q = (query or "").strip().lower()
    if not q:
        return list(COMMANDS)
    exact = [e for e in COMMANDS if e.id == q]
    if exact:
        return exact
    hits: list[CommandEntry] = []
    for entry in COMMANDS:
        blob = " ".join(
            [
                entry.id,
                entry.title_fa,
                entry.title_en,
                entry.synopsis,
                entry.description,
                entry.suggestion,
                entry.example,
                entry.category,
            ]
        ).lower()
        if q in blob:
            hits.append(entry)
    return hits


def format_entry_card(entry: CommandEntry, *, width: int = 72, english: bool | None = None) -> str:
    """Plain-text help card with soft wraps (English labels and catalog bodies)."""
    import textwrap

    _ = english  # catalog is English-only; flag kept for call-site compatibility

    def _wrap(label: str, body: str) -> list[str]:
        body = (body or "").strip()
        if not body:
            return [label, ""]
        wrapped = textwrap.fill(
            body,
            width=max(24, width),
            break_long_words=False,
            break_on_hyphens=False,
        )
        return [label, wrapped, ""]

    parts: list[str] = [
        entry.title_en,
        f"Command: {entry.synopsis}",
        "",
    ]
    parts.extend(_wrap("Description:", entry.description))
    parts.extend(_wrap("Suggestion:", entry.suggestion))
    parts.extend(["Example:", entry.example, ""])
    if entry.keys:
        parts.extend([f"Keys: {entry.keys}", ""])
    if entry.related:
        parts.extend(["Related: " + ", ".join(entry.related), ""])
    return "\n".join(parts).rstrip() + "\n"
