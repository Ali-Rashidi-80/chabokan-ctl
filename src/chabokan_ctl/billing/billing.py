from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class CostProjection:
    hourly: int
    daily: int
    monthly_30: int
    yearly_365: int
    checkout_type: str


def project_cost(hourly_price: int, checkout_type: str = "hourly") -> CostProjection:
    """Chabokan checkout_price is Tomans per hour for hourly billing."""
    if checkout_type != "hourly":
        # Future: monthly/yearly checkout types from API
        return CostProjection(hourly_price, hourly_price, hourly_price, hourly_price, checkout_type)
    return CostProjection(
        hourly=hourly_price,
        daily=hourly_price * 24,
        monthly_30=hourly_price * 24 * 30,
        yearly_365=hourly_price * 24 * 365,
        checkout_type=checkout_type,
    )


def format_toman(amount: int) -> str:
    return f"{amount:,} Toman"


# Common Chabokan wallet labels → English chrome (API often returns Persian names).
_WALLET_NAME_EN: dict[str, str] = {
    "اصلی": "Primary",
    "اصلی‌": "Primary",
    "اصلی ": "Primary",
    "primary": "Primary",
    "main": "Primary",
}


def wallet_display_name(name: object) -> str:
    """English-safe wallet label for tables and runway copy."""
    raw = str(name or "").strip()
    if not raw:
        return "Wallet"
    mapped = _WALLET_NAME_EN.get(raw) or _WALLET_NAME_EN.get(raw.casefold())
    if mapped:
        return mapped
    from ..core.project_config import ascii_project_label

    cleaned = ascii_project_label(raw)
    return cleaned or raw


def summarize_services(
    services: list[dict[str, Any]],
    *,
    name_prefix: str | None = None,
) -> dict[str, Any]:
    if name_prefix is None:
        from ..core.config import get_project_config

        name_prefix = get_project_config().project_prefix
    filtered = [s for s in services if str(s.get("main_name", "")).startswith(name_prefix)]
    rows: list[dict[str, Any]] = []
    totals = CostProjection(0, 0, 0, 0, "hourly")
    for svc in filtered:
        hourly = int(svc.get("checkout_price") or 0)
        ctype = str(svc.get("checkout_type") or "hourly")
        proj = project_cost(hourly, ctype)
        totals = CostProjection(
            totals.hourly + proj.hourly,
            totals.daily + proj.daily,
            totals.monthly_30 + proj.monthly_30,
            totals.yearly_365 + proj.yearly_365,
            "hourly",
        )
        platform = (svc.get("platform") or {}).get("name", "")
        rows.append(
            {
                "main_name": svc.get("main_name"),
                "platform": platform,
                "status": svc.get("status"),
                "ram": svc.get("ram"),
                "cpu": svc.get("cpu"),
                "disk": svc.get("disk"),
                "checkout_type": ctype,
                "hourly": proj.hourly,
                "daily": proj.daily,
                "monthly_30": proj.monthly_30,
                "yearly_365": proj.yearly_365,
                "due_date": svc.get("due_date"),
            }
        )
    return {
        "services": rows,
        "totals": {
            "hourly": totals.hourly,
            "daily": totals.daily,
            "monthly_30": totals.monthly_30,
            "yearly_365": totals.yearly_365,
            "checkout_type": totals.checkout_type,
        },
        "count": len(rows),
    }
