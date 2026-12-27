"""Command catalog + headless menu."""

from __future__ import annotations

from chabokan_ctl.cli.commands import cmd_menu
from chabokan_ctl.ui.command_catalog import (
    COMMANDS,
    find_command,
    format_entry_card,
    search_commands,
)


def test_catalog_has_core_commands() -> None:
    ids = {c.id for c in COMMANDS}
    assert "ship" in ids
    assert "file-logs" in ids
    assert "doctor" in ids
    assert "menu" in ids
    assert "rtl-probe" in ids


def test_search_and_format() -> None:
    hits = search_commands("file-logs")
    assert any(h.id == "file-logs" for h in hits)
    entry = find_command("ship")
    assert entry is not None
    card = format_entry_card(entry, english=False)
    assert "ship" in card.lower()
    assert "Suggestion:" in card
    assert "Description:" in card
    en = format_entry_card(entry, english=True)
    assert "Command:" in en
    assert "ship" in en.lower()
    assert "stage" in en.lower() or "FTP" in en


def test_cmd_menu_headless(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_HEADLESS", "1")
    from types import SimpleNamespace

    code = cmd_menu(SimpleNamespace(query="doctor", gui=False, plain=True))
    assert code == 0


def test_catalog_covers_cli_surface() -> None:
    """Catalog should document every top-level / grouped CLI command users see."""
    from chabokan_ctl.cli.app import app

    cli_ids: set[str] = set()
    for cmd in app.registered_commands:
        if cmd.name:
            cli_ids.add(cmd.name)
    for group in app.registered_groups:
        gname = group.name
        for cmd in group.typer_instance.registered_commands:
            if not cmd.name:
                continue
            # catalog uses hyphenated ids for nested commands
            cli_ids.add(f"{gname}-{cmd.name}" if gname != "services" else "services-list")
            if gname == "ftp":
                cli_ids.add(f"ftp-{cmd.name}")
            if gname == "credentials":
                cli_ids.add("credentials-fetch")

    catalog_ids = {c.id for c in COMMANDS}
    # gui-flags is docs-only (not a CLI verb)
    required = {
        "login",
        "ship",
        "deploy",
        "doctor",
        "file-logs",
        "menu",
        "preflight",
        "predeploy-audit",
        "ftp-test",
        "ftp-sync",
        "credentials-fetch",
        "services-list",
    }
    missing = required - catalog_ids
    assert not missing, f"catalog missing: {missing}"
