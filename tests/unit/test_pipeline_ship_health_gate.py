"""Ship pipeline: web must not deploy when API health gate failed in same batch."""

from __future__ import annotations

from chabokan_ctl.ship.pipeline import web_ship_blocked_by_api


def test_web_not_blocked_when_no_api_step() -> None:
    assert (
        web_ship_blocked_by_api(
            [],
            api_service_name="myapp-api",
            health_wait=True,
        )
        is None
    )


def test_web_blocked_when_api_deploy_failed() -> None:
    reason = web_ship_blocked_by_api(
        [{"service": "myapp-api", "ok": False}],
        api_service_name="myapp-api",
        health_wait=True,
    )
    assert reason == "api_deploy_failed"


def test_web_blocked_when_api_health_wait_failed() -> None:
    reason = web_ship_blocked_by_api(
        [
            {
                "service": "myapp-api",
                "ok": True,
                "restarted": True,
                "health_wait_ok": False,
            }
        ],
        api_service_name="myapp-api",
        health_wait=True,
    )
    assert reason == "api_health_not_ready"


def test_web_allowed_when_api_healthy() -> None:
    assert (
        web_ship_blocked_by_api(
            [
                {
                    "service": "myapp-api",
                    "ok": True,
                    "restarted": True,
                    "health_wait_ok": True,
                }
            ],
            api_service_name="myapp-api",
            health_wait=True,
        )
        is None
    )


def test_web_allowed_when_health_wait_disabled() -> None:
    assert (
        web_ship_blocked_by_api(
            [
                {
                    "service": "myapp-api",
                    "ok": True,
                    "restarted": True,
                    "health_wait_ok": False,
                }
            ],
            api_service_name="myapp-api",
            health_wait=False,
        )
        is None
    )
