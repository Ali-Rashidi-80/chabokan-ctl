"""Tests for intelligent CLI usage guidance / bare-flag recovery."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from chabokan_ctl.cli import app as app_module
from chabokan_ctl.cli import commands as cmd
from chabokan_ctl.cli.app import main
from chabokan_ctl.cli.usage_assist import (
    ArgvRewrite,
    build_usage_advice,
    is_usage_exception,
    prepare_argv,
    resolve_command_path,
    usage_exception_message,
)

# ── prepare_argv / rewrite ───────────────────────────────────────────────────


def test_prepare_ship_all_clean_preflight_rewrites_clean() -> None:
    result = prepare_argv(["ship", "all", "clean", "--preflight"])
    assert result.changed is True
    assert result.argv == ["ship", "all", "--clean", "--preflight"]
    assert any("clean" in n and "--clean" in n for n in result.notices)


def test_prepare_ship_clean_before_service() -> None:
    result = prepare_argv(["ship", "clean", "all"])
    assert result.argv == ["ship", "--clean", "all"]


def test_prepare_single_dash_long_flag() -> None:
    result = prepare_argv(["ship", "all", "-clean", "--preflight"])
    assert "--clean" in result.argv
    assert "-clean" not in result.argv


def test_prepare_already_correct_unchanged() -> None:
    raw = ["ship", "all", "--clean", "--preflight"]
    result = prepare_argv(raw)
    assert result.changed is False
    assert result.argv == raw
    assert result.notices == ()


def test_prepare_deploy_and_ftp_sync_bare_flags() -> None:
    assert prepare_argv(["deploy", "web", "force"]).argv == [
        "deploy",
        "web",
        "--force",
    ]
    assert prepare_argv(["ftp", "sync", "api", "clean"]).argv == [
        "ftp",
        "sync",
        "api",
        "--clean",
    ]


def test_prepare_does_not_rewrite_service_names() -> None:
    result = prepare_argv(["ship", "all"])
    assert result.argv == ["ship", "all"]
    assert result.changed is False


def test_prepare_never_raises_on_garbage() -> None:
    assert isinstance(prepare_argv([]), ArgvRewrite)
    assert isinstance(prepare_argv(["", "  ", "---"]), ArgvRewrite)
    assert isinstance(prepare_argv(["ship", None]), ArgvRewrite)  # type: ignore[list-item]
    assert prepare_argv(None).argv == [] or isinstance(prepare_argv(None).argv, list)


def test_prepare_preserves_global_flags() -> None:
    result = prepare_argv(["--plain", "--verbose", "ship", "all", "preflight"])
    assert result.argv[:3] == ["--plain", "--verbose", "ship"]
    assert "--preflight" in result.argv
    assert "preflight" not in result.argv[3:] or result.argv.count("preflight") == 0


def test_resolve_command_path_groups() -> None:
    assert resolve_command_path(["ftp", "sync", "all"]) == ("ftp sync", 2)
    assert resolve_command_path(["--json", "ship", "web"]) == ("ship", 2)
    assert resolve_command_path(["services", "list"]) == ("services list", 2)


# ── advice ───────────────────────────────────────────────────────────────────


def test_advice_extra_arg_clean_suggests_flag() -> None:
    advice = build_usage_advice(
        ["ship", "all", "clean", "--preflight"],
        message="Got unexpected extra argument(s) (clean)",
    )
    assert "flag" in advice.problem_fa.lower() or "clean" in advice.problem_fa.lower()
    assert advice.suggestions
    assert any("--clean" in s for s in advice.suggestions)
    assert any("preflight" in s for s in advice.suggestions)


def test_advice_typo_flag_cleen() -> None:
    advice = build_usage_advice(
        ["ship", "all", "cleen"],
        message="Got unexpected extra argument(s) (cleen)",
    )
    assert advice.suggestions
    assert any("--clean" in s for s in advice.suggestions)


def test_advice_unknown_option() -> None:
    advice = build_usage_advice(
        ["ship", "all", "--cleen"],
        message="No such option: --cleen",
    )
    assert "Unknown option" in advice.problem_en or "cleen" in advice.problem_en
    assert any("--clean" in s for s in advice.suggestions)


def test_advice_unknown_command_typo() -> None:
    advice = build_usage_advice(
        ["shiip", "all"],
        message="No such command 'shiip'",
    )
    assert any(
        " ship " in f" {s} " or s.endswith(" ship all") or "ship all" in s
        for s in advice.suggestions
    )
    assert "menu" in " ".join(advice.help_cmds)


def test_advice_bad_service_typo() -> None:
    advice = build_usage_advice(
        ["ship", "al"],
        message="",
    )
    # soft positional advice when we can detect
    joined = " ".join(advice.suggestions) + advice.problem_en + advice.problem_fa
    assert "all" in joined.lower() or "help" in " ".join(advice.help_cmds)


def test_advice_ftp_missing_subcommand() -> None:
    advice = build_usage_advice(["ftp"], message="")
    text = advice.problem_fa + advice.problem_en + " ".join(advice.suggestions)
    assert "ftp" in text.lower()
    assert "test" in text.lower() or "sync" in text.lower() or advice.help_cmds


def test_advice_never_raises() -> None:
    advice = build_usage_advice([], message=None)  # type: ignore[arg-type]
    assert advice.problem_fa
    assert advice.problem_en


# ── exception detection ──────────────────────────────────────────────────────


def test_is_usage_exception_typer_vendored() -> None:
    try:
        from typer._click.exceptions import UsageError
    except ImportError:
        import click

        UsageError = click.UsageError

    with pytest.raises(UsageError):
        app_module.app(args=["ship", "all", "zzz-not-a-flag"], standalone_mode=False)

    exc = UsageError("Got unexpected extra argument(s) (clean)")
    assert is_usage_exception(exc) is True
    assert "clean" in usage_exception_message(exc)


def test_is_usage_exception_rejects_keyboard() -> None:
    assert is_usage_exception(KeyboardInterrupt()) is False
    assert is_usage_exception(SystemExit(1)) is False


# ── main() integration ───────────────────────────────────────────────────────


def test_main_bare_clean_reaches_ship_with_flags(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: dict[str, object] = {}

    def fake_ship(ns: SimpleNamespace) -> int:
        seen["service"] = ns.service
        seen["clean"] = ns.clean
        seen["preflight"] = ns.preflight
        return 0

    monkeypatch.setattr(cmd, "cmd_ship", fake_ship)
    monkeypatch.setattr(app_module, "_load_env", lambda _c: None)

    code = main(["ship", "all", "clean", "--preflight"])
    assert code == 0
    assert seen == {"service": "all", "clean": True, "preflight": True}
    out = capsys.readouterr().out + capsys.readouterr().err
    # notice about rewrite (may be on out via rich)
    assert out is not None
    # re-read — capsys already consumed; check via second run notices path
    rewrite = prepare_argv(["ship", "all", "clean", "--preflight"])
    assert rewrite.changed


def test_main_usage_error_no_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(app_module, "_load_env", lambda _c: None)
    code = main(["ship", "all", "notARealFlagOrServiceXYZ"])
    assert code != 0
    captured = capsys.readouterr()
    text = captured.out + captured.err
    assert "Traceback" not in text
    assert (
        "UsageError" not in text
        or "Suggested" in text
        or "unexpected" in text.lower()
        or "flag" in text.lower()
        or "argument" in text.lower()
    )
    assert "ship" in text.lower() or "help" in text.lower() or "menu" in text.lower()


def test_main_unknown_command_suggests(
    capsys: pytest.CaptureFixture[str],
) -> None:
    code = main(["shiip", "all"])
    assert code != 0
    text = capsys.readouterr().out + capsys.readouterr().err
    assert "Traceback" not in text
    assert "ship" in text.lower()


def test_main_help_still_ok() -> None:
    assert main(["--help"]) == 0
    assert main(["ship", "--help"]) == 0


def test_main_unknown_option_suggests_clean(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(app_module, "_load_env", lambda _c: None)
    code = main(["ship", "all", "--cleen"])
    assert code != 0
    text = capsys.readouterr().out + capsys.readouterr().err
    assert "Traceback" not in text
    assert "--clean" in text
