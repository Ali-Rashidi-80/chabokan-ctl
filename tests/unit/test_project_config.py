"""Project config must stay generic (no customer hardcodes)."""

from __future__ import annotations

from pathlib import Path

from chabokan_ctl.core.project_config import (
    ascii_project_label,
    load_project_config,
)


def test_ascii_project_label_strips_arabic() -> None:
    out = ascii_project_label("My App — Demo")
    assert "\u0639" not in out
    assert "My App" in out


def test_load_services_only_from_yaml(tmp_path: Path, monkeypatch) -> None:
    for key in (
        "CHABOKAN_API_SERVICE",
        "CHABOKAN_WEB_SERVICE",
        "CHABOKAN_PROJECT_PREFIX",
        "CHABOKAN_PROJECT_DISPLAY",
    ):
        monkeypatch.delenv(key, raising=False)
    yaml_text = """
name: demo
display_name: Demo App
project_prefix: demo
services:
  api:
    label: API
    service_name: demo-api
  web:
    label: Web
    service_name: demo-web
"""
    (tmp_path / "chabokan.project.yaml").write_text(yaml_text, encoding="utf-8")
    cfg = load_project_config(repo_root=tmp_path)
    assert cfg.project_prefix == "demo"
    assert cfg.service_keys() == ("api", "web")
    assert cfg.services[0].service_name == "demo-api"
    assert cfg.services[1].service_name == "demo-web"


def test_empty_yaml_has_no_hardcoded_services(tmp_path: Path, monkeypatch) -> None:
    for key in (
        "CHABOKAN_API_SERVICE",
        "CHABOKAN_WEB_SERVICE",
        "CHABOKAN_PROJECT_PREFIX",
        "CHABOKAN_PROJECT_DISPLAY",
    ):
        monkeypatch.delenv(key, raising=False)
    (tmp_path / "chabokan.project.yaml").write_text("name: x\n", encoding="utf-8")
    cfg = load_project_config(repo_root=tmp_path)
    assert cfg.services == ()
    assert cfg.project_prefix == "app"


def test_redact_secret() -> None:
    from chabokan_ctl.core.credentials import redact_secret

    assert redact_secret("abcdefgh") == "ab…gh (8 chars)"
    assert redact_secret("abcdefgh", show=True) == "abcdefgh"
    assert redact_secret("") == ""
