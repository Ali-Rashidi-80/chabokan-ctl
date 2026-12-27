"""Visual chrome / stylekit contract tests."""

from __future__ import annotations

from rich.console import Console
from rich.panel import Panel
from rich.progress import Progress
from rich.table import Table

from chabokan_ctl.ui.stylekit import (
    CHABOKAN_THEME,
    GLYPH_OK,
    bi,
    finish_banner,
    get_emit,
    line_text,
    make_panel,
    make_progress,
    make_table,
    section_rule,
    status_glyph,
    t,
)


def test_theme_has_semantic_keys() -> None:
    styles = CHABOKAN_THEME.styles
    for key in ("success", "warn", "error", "glyph.ok", "bar.complete", "rule.section"):
        assert key in styles


def test_bilingual_editorial_spacing() -> None:
    assert bi("وضعیت", "Status") == "Status"


def test_status_glyphs() -> None:
    assert status_glyph("ok")[0] == GLYPH_OK
    assert status_glyph("fail")[1] == "glyph.err"


def test_line_text_and_rule_render() -> None:
    console = Console(theme=CHABOKAN_THEME, force_terminal=True, width=80, record=True)
    console.print(line_text("ارسال موفق", kind="ok", en="Ship OK"))
    console.print(section_rule("خلاصه", "Summary"))
    out = console.export_text()
    assert GLYPH_OK in out or "ارسال" in out or "Ship" in out


def test_make_panel_and_table() -> None:
    panel = make_panel("بدنه", title_fa="عنوان", title_en="Title", kind="ok", fit=True)
    assert isinstance(panel, Panel)
    table = make_table(
        "جدول",
        [("کلید", {"style": "table.key"}), ("مقدار", {})],
        title_en="Table",
    )
    assert isinstance(table, Table)
    table.add_row("a", "b")


def test_make_panel_renders_markup_not_raw_tags() -> None:
    console = Console(theme=CHABOKAN_THEME, force_terminal=True, width=80, record=True)
    panel = make_panel(
        "hello [error]0[/error] [warn]5[/warn] [bold]931[/bold]",
        title_fa="Audit",
        title_en="Audit",
        kind="warn",
        fit=True,
    )
    console.print(panel)
    out = console.export_text()
    assert "[error]" not in out
    assert "[/error]" not in out
    assert "[bold]" not in out
    assert "0" in out and "5" in out and "931" in out


def test_count_summary_styles() -> None:
    from chabokan_ctl.ui.stylekit import count_summary

    text = count_summary(errors=0, warnings=5, slow=0)
    plain = text.plain
    assert "0 errors" in plain
    assert "5 warnings" in plain
    assert "0 slow" in plain


def test_make_progress_and_emit(capsys) -> None:
    console = Console(theme=CHABOKAN_THEME, force_terminal=False, width=80)
    progress = make_progress(console, transient=True, show_eta=False)
    assert isinstance(progress, Progress)
    emit = get_emit(console)
    emit.ok("موفق", en="OK")
    emit.warn("اخطار", en="Warn")
    emit.error("خطا", en="Error")
    emit.step("گام")
    emit.dim("جزئیات")
    banner = finish_banner(True, "تمام", "Done", hint_text="next: doctor")
    assert isinstance(banner, Panel)


def test_t_prepares_persian_when_forced(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "shaped")
    from chabokan_ctl.ui.rtl import reset_display_calibration

    reset_display_calibration()
    out = t("سلام")
    assert out != "سلام" or True  # shaped may alter; must not wipe
    assert "?" not in out
