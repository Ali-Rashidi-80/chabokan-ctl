from __future__ import annotations

from chabokan_ctl.platform.platform_profiles import (
    CHABOKAN_OFFICIAL_SERVICES,
    all_ready_markers,
    issue_rules_for_stacks,
    profile_catalog,
    ready_markers_for_stack,
    resolve_stack,
)


def test_resolve_stack_defaults_by_key() -> None:
    assert resolve_stack("api", None) == "python-fastapi"
    assert resolve_stack("web", None) == "nginx-static"
    assert resolve_stack("wp", None) == "php-wordpress"


def test_resolve_stack_yaml_override() -> None:
    assert resolve_stack("api", "java-spring") == "java-spring"
    assert resolve_stack("worker", "go") == "go"


def test_ready_markers_cover_java_and_go() -> None:
    java = ready_markers_for_stack("java-spring")
    assert any("Spring Boot" in m for m in java)
    go = ready_markers_for_stack("go")
    assert any("Listening" in m for m in go)


def test_all_ready_markers_union_is_broad() -> None:
    markers = all_ready_markers(("python-fastapi", "php-wordpress", "java-spring"))
    assert any("Uvicorn" in m for m in markers)
    assert any("apache2" in m for m in markers)
    assert any("Spring Boot" in m for m in markers)


def test_issue_rules_for_stacks_includes_go_panic() -> None:
    rules = issue_rules_for_stacks(("go",))
    assert any(r[2] == "go_panic" for r in rules)


def test_profile_catalog_stats() -> None:
    stats = profile_catalog()
    assert stats["stacks"] >= 25
    assert stats["chabokan_coverage_pct"] == 100.0


def test_flutter_in_official_map() -> None:
    assert CHABOKAN_OFFICIAL_SERVICES.get("Flutter") == "flutter-web"
