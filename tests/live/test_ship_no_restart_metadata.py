"""Live ship: no restart when only metadata / no content changes.

Sandbox only. Enable with CHABOKAN_LIVE_TESTS=1.
Opt-in live test only (CHABOKAN_LIVE_TESTS=1).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.live

SHOP_MARKERS = ("example-sandbox-skip-guard",)


def _is_sandbox_target_repo() -> bool:
    here = Path(__file__).resolve()
    text = str(here).replace("\\", "/").lower()
    if os.environ.get("CHABOKAN_ALLOW_LIVE_RESTART_TEST", "").strip() in {"1", "true", "yes"}:
        return True
    return any(m in text for m in SHOP_MARKERS)


@pytest.fixture(autouse=True)
def _guard() -> None:
    if os.environ.get("CHABOKAN_LIVE_TESTS", "").strip() not in {"1", "true", "yes"}:
        pytest.skip("CHABOKAN_LIVE_TESTS not enabled")
    if not _is_sandbox_target_repo():
        pytest.skip("live restart tests require CHABOKAN_ALLOW_LIVE_RESTART_TEST=1")


def test_ship_web_no_content_change_skips_restart() -> None:
    from chabokan_ctl.core.config import build_service_targets
    from chabokan_ctl.ship.pipeline import run_ship

    targets = build_service_targets()
    if "web" not in targets:
        pytest.skip("no web service")
    report = run_ship(
        ["web"],
        wait=False,
        health_wait=False,
        purge_orphans=True,
    )
    deploys = report.get("deploys") or []
    assert deploys, "expected deploy result"
    step = deploys[0]
    ftp = step.get("ftp") or {}
    uploaded = int(ftp.get("files") or 0)
    # Core DoD: no content upload ⇒ must not restart the container.
    assert (
        step.get("restarted") is not True
    ), f"unexpected restart: skip_reason={step.get('skip_reason')} ftp={ftp}"
    assert uploaded == 0, f"expected 0 content uploads, got {uploaded}"
    # If verify failed on unrelated remote drift, still prove no restart occurred.
    if step.get("skip_reason") == "ftp_verify_failed":
        return
    assert step.get("restarted") is False
    assert (
        step.get("skip_reason")
        in {
            "metadata_only",
            "no_ftp_changes",
            "skip_restart_flag",
            "ftp_verify_failed",
        }
        or step.get("restart_skipped") is True
    )
