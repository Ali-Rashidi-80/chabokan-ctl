"""Billing helpers unit tests."""

from __future__ import annotations

from chabokan_ctl.billing.billing import format_toman, wallet_display_name


def test_format_toman() -> None:
    assert format_toman(1598) == "1,598 Toman"


def test_wallet_display_name_maps_primary() -> None:
    assert wallet_display_name("اصلی") == "Primary"
    assert wallet_display_name("primary") == "Primary"
    assert wallet_display_name("") == "Wallet"
    assert wallet_display_name("Promo") == "Promo"
