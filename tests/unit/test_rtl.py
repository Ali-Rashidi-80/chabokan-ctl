"""RTL / Persian display — automatic scenario judgment contract tests."""

from __future__ import annotations

import json

import pytest

from chabokan_ctl.ui.rtl import (
    DISPLAY_SCENARIOS,
    ScenarioKind,
    bilingual,
    classify_text,
    contains_arabic_script,
    detect_display_strategy,
    judge_all_scenarios,
    judge_rtl_pipeline,
    prepare_display_text,
    reset_display_calibration,
    resolve_display_strategy,
    rtl_mode,
)


@pytest.fixture(autouse=True)
def _reset_calibration() -> None:
    reset_display_calibration()
    yield
    reset_display_calibration()


def test_contains_persian() -> None:
    assert contains_arabic_script("ری‌استارت رد شد")
    assert not contains_arabic_script("Restart skipped")
    shaped = prepare_display_text("سلام", strategy="shaped")
    assert shaped != "سلام"
    assert not contains_arabic_script(shaped)


def test_bilingual_label(monkeypatch) -> None:
    # Product UI is English-only regardless of CHABOKAN_FA_SURFACE / host.
    monkeypatch.setenv("CHABOKAN_FA_SURFACE", "fa")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._modern_bidi_terminal", lambda: False)
    assert bilingual("وضعیت", "Status") == "Status"

    monkeypatch.setenv("CHABOKAN_FA_SURFACE", "auto")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._modern_bidi_terminal", lambda: True)
    assert bilingual("وضعیت", "Status") == "Status"
    assert bilingual("فقط فارسی", "") == "فقط فارسی"


def test_prepare_display_off_keeps_logical(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "off")
    text = "اخطارها · وضعیت · ری‌استارت رد شد"
    out = prepare_display_text(text)
    assert out == text
    assert "?" not in out


def test_prepare_display_auto_modern_terminal_logical(monkeypatch) -> None:
    """BiDi hosts stay pure logical (no reshape, no auto-LRM on free text)."""
    monkeypatch.setenv("CHABOKAN_RTL", "auto")
    monkeypatch.setenv("WT_SESSION", "1")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._stdout_is_tty", lambda: True)
    text = "ری‌استارت رد شد — فقط metadata"
    out = prepare_display_text(text)
    shaped = prepare_display_text(text, strategy="shaped")
    assert resolve_display_strategy() == "logical"
    assert out == text
    assert out != shaped
    assert "metadata" in out
    assert "?" not in out


def test_prepare_display_auto_legacy_visual(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "auto")
    monkeypatch.delenv("WT_SESSION", raising=False)
    monkeypatch.delenv("WT_PROFILE_ID", raising=False)
    monkeypatch.delenv("TERM_PROGRAM", raising=False)
    monkeypatch.delenv("CURSOR_TRACE_ID", raising=False)
    monkeypatch.delenv("VSCODE_PID", raising=False)
    monkeypatch.delenv("ConEmuANSI", raising=False)
    monkeypatch.delenv("ConEmuPID", raising=False)
    monkeypatch.delenv("CHABOKAN_BIDI_HOST", raising=False)
    monkeypatch.setenv("TERM", "dumb")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._stdout_is_tty", lambda: True)
    monkeypatch.setattr("chabokan_ctl.ui.rtl._modern_bidi_terminal", lambda: False)
    monkeypatch.setattr(
        "chabokan_ctl.ui.rtl.judge_rtl_pipeline",
        lambda: type("R", (), {"ok": True})(),
    )
    text = "سلام دنیا"
    assert detect_display_strategy() == "visual"
    reset_display_calibration()
    out = prepare_display_text(text)
    assert out == prepare_display_text(text, strategy="visual")
    assert out != prepare_display_text(text, strategy="shaped")


def test_prepare_display_auto_nontty_logical(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "auto")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._stdout_is_tty", lambda: False)
    text = "وضعیت · Status"
    assert resolve_display_strategy() == "logical"
    assert prepare_display_text(text) == text


def test_all_builtin_scenarios_pass() -> None:
    """Automatic matrix: FA / EN / mixed / edge cases must all PASS."""
    verdicts = judge_all_scenarios()
    assert len(verdicts) == len(DISPLAY_SCENARIOS)
    failures = [v for v in verdicts if not v.ok]
    assert not failures, "\n".join(f"{v.kind.value}: {'; '.join(v.notes)}" for v in failures)


def test_judge_pipeline_includes_every_scenario_kind() -> None:
    report = judge_rtl_pipeline()
    kinds = {v.kind for v in report.scenario_verdicts}
    expected = {s.kind for s in DISPLAY_SCENARIOS}
    assert kinds == expected
    assert report.ok, "\n".join(report.judgments)
    names = {s.name for s in report.samples}
    assert ScenarioKind.URL_MIXED.value in names
    assert ScenarioKind.ZWNJ.value in names
    assert ScenarioKind.MULTILINE.value in names


@pytest.mark.parametrize("scenario", DISPLAY_SCENARIOS, ids=lambda s: s.kind.value)
def test_each_scenario_shaped_preserves_must_keep(scenario) -> None:
    logical = scenario.logical
    if scenario.kind == ScenarioKind.ALREADY_SHAPED and not logical:
        logical = prepare_display_text("سلام", strategy="shaped")
    shaped = prepare_display_text(logical, strategy="shaped")
    for token in scenario.must_keep:
        assert token in shaped, f"{scenario.kind}: lost {token!r} in {shaped!r}"


def test_url_and_path_survive_visual() -> None:
    url = "مستندات: https://hub.chabokan.net/docs"
    path = "مرحله: dist/chabokan/_stage/api"
    assert "https://hub.chabokan.net/docs" in prepare_display_text(url, strategy="visual")
    assert "dist/chabokan/_stage/api" in prepare_display_text(path, strategy="visual")
    assert "https://hub.chabokan.net/docs" in prepare_display_text(url, strategy="shaped")


def test_multiline_newline_count_stable() -> None:
    raw = "خط یک فارسی\nline two English\nخط سه"
    for strategy in ("shaped", "visual"):
        out = prepare_display_text(raw, strategy=strategy)
        assert out.count("\n") == 2
        assert "English" in out


def test_classify_text_helpers() -> None:
    assert classify_text("") == ScenarioKind.EMPTY
    assert classify_text("Hello") == ScenarioKind.EN_ONLY
    assert classify_text("سلام") == ScenarioKind.FA_ONLY
    assert classify_text("وضعیت · Status") == ScenarioKind.BILINGUAL
    assert classify_text("[green]x[/green]") == ScenarioKind.EN_ONLY  # no Arabic
    assert classify_text("[green]موفق[/green]") == ScenarioKind.MARKUP


def test_rich_markup_preserved_under_strategies() -> None:
    raw = "[green]موفق[/green] · OK"
    for strategy in ("shaped", "visual"):
        out = prepare_display_text(raw, strategy=strategy)
        assert "[green]" in out and "[/green]" in out
        assert "OK" in out


def test_double_prepare_is_stable() -> None:
    raw = "ری‌استارت رد شد"
    once = prepare_display_text(raw, strategy="shaped")
    twice = prepare_display_text(once, strategy="shaped")
    assert once == twice


def test_ltr_anchor_keeps_chrome_stable(monkeypatch) -> None:
    from chabokan_ctl.ui.rtl import _LRM, anchor_ltr_paragraph

    monkeypatch.setenv("CHABOKAN_RTL", "logical")
    assert anchor_ltr_paragraph("hello") == "hello"
    assert anchor_ltr_paragraph("سلام").startswith(_LRM)
    # Free-text prepare stays pure logical; LRM is opt-in via anchor/bilingual/t().
    assert prepare_display_text("سلام") == "سلام"
    once = prepare_display_text("سلام")
    assert prepare_display_text(once) == once


def test_force_bool_api() -> None:
    raw = "سلام"
    assert prepare_display_text(raw, force=False) == raw
    assert prepare_display_text(raw, force=True) == prepare_display_text(raw, strategy="visual")


def test_judge_pipeline_pass(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "auto")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._stdout_is_tty", lambda: False)
    report = judge_rtl_pipeline()
    assert report.ok, "\n".join(report.judgments)
    assert report.strategy == "logical"


def test_auto_calibrates_on_resolve(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "auto")
    monkeypatch.setenv("WT_SESSION", "1")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._stdout_is_tty", lambda: True)
    reset_display_calibration()
    assert resolve_display_strategy() == "logical"
    assert resolve_display_strategy() == "logical"


def test_rtl_mode_aliases(monkeypatch) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "reshape")
    assert rtl_mode() == "shaped"
    monkeypatch.setenv("CHABOKAN_RTL", "full")
    assert rtl_mode() == "visual"


def test_cmd_rtl_probe_json(monkeypatch, capsys) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", "off")
    from types import SimpleNamespace

    from chabokan_ctl.cli.commands import cmd_rtl_probe

    code = cmd_rtl_probe(SimpleNamespace(json_out=True))
    assert code == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert len(payload["samples"]) >= 10
    kinds = {s["name"] for s in payload["samples"]}
    assert "url_mixed" in kinds
    assert "zwnj" in kinds
    assert "ranked" in payload and len(payload["ranked"]) >= 5
    assert payload["best"]["id"]
    assert "rtl_terminal_extension" in payload


def test_rank_host_strategies_bidi_host() -> None:
    from chabokan_ctl.ui.rtl import rank_host_strategies

    ranks = {r.id: r for r in rank_host_strategies(modern_bidi_host=True)}
    assert ranks["logical"].score > ranks["shaped"].score
    assert ranks["logical"].score > ranks["visual"].score
    assert ranks["shaped"].verdict == "FAIL"
    assert ranks["gui_tk_vazir"].verdict == "PASS"


def test_rank_host_strategies_dumb_host() -> None:
    from chabokan_ctl.ui.rtl import rank_host_strategies

    ranks = {r.id: r for r in rank_host_strategies(modern_bidi_host=False)}
    assert ranks["visual"].score > ranks["logical"].score
    assert ranks["visual"].verdict == "PASS"


def test_english_terminal_chrome_auto(monkeypatch) -> None:
    from chabokan_ctl.ui.rtl import bilingual, english_terminal_chrome

    monkeypatch.setenv("CHABOKAN_FA_SURFACE", "auto")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._modern_bidi_terminal", lambda: True)
    assert english_terminal_chrome() is True
    assert bilingual("بررسی", "Check") == "Check"

    monkeypatch.setenv("CHABOKAN_FA_SURFACE", "fa")
    assert english_terminal_chrome() is True
    assert bilingual("بررسی", "Check") == "Check"

    monkeypatch.setenv("CHABOKAN_FA_SURFACE", "auto")
    monkeypatch.setattr("chabokan_ctl.ui.rtl._modern_bidi_terminal", lambda: False)
    assert english_terminal_chrome() is True


@pytest.mark.parametrize(
    "mode,expected",
    [
        ("off", "logical"),
        ("logical", "logical"),
        ("shaped", "shaped"),
        ("visual", "visual"),
        ("on", "visual"),
    ],
)
def test_explicit_modes(monkeypatch, mode: str, expected: str) -> None:
    monkeypatch.setenv("CHABOKAN_RTL", mode)
    assert detect_display_strategy() == expected
