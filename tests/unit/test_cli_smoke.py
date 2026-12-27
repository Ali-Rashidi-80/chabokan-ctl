"""CLI smoke — help / version without network."""

from __future__ import annotations

import tomllib
from pathlib import Path

from chabokan_ctl import __version__
from chabokan_ctl.cli.app import main


def test_version_constant() -> None:
    pyproject = Path(__file__).resolve().parents[2] / "pyproject.toml"
    expected = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]["version"]
    assert __version__ == expected


def test_help_exits_zero() -> None:
    code = main(["--help"])
    assert code == 0


def test_version_flag() -> None:
    code = main(["--version"])
    assert code == 0


def test_main_propagates_nonzero_exit(monkeypatch) -> None:
    """standalone_mode=False returns exit codes — main must not force 0."""
    from chabokan_ctl.cli import app as app_mod
    from chabokan_ctl.cli.usage_assist import ArgvRewrite

    class _FakeApp:
        def __call__(self, *args, **kwargs):
            return 7

    monkeypatch.setattr(app_mod, "app", _FakeApp())
    monkeypatch.setattr(
        app_mod,
        "prepare_argv",
        lambda raw: ArgvRewrite(argv=list(raw), notices=(), changed=False),
    )
    assert main(["doctor", "all"]) == 7


def test_main_propagates_typer_exit_exception(monkeypatch) -> None:
    import typer

    from chabokan_ctl.cli import app as app_mod
    from chabokan_ctl.cli.usage_assist import ArgvRewrite

    class _FakeApp:
        def __call__(self, *args, **kwargs):
            raise typer.Exit(3)

    monkeypatch.setattr(app_mod, "app", _FakeApp())
    monkeypatch.setattr(
        app_mod,
        "prepare_argv",
        lambda raw: ArgvRewrite(argv=list(raw), notices=(), changed=False),
    )
    assert main(["doctor", "all"]) == 3
