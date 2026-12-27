from __future__ import annotations

from chabokan_ctl.core.api_client import ChabokanApiClient


def test_hub_token_uses_bearer_auth_header() -> None:
    client = ChabokanApiClient(token="hub_example_token_value", base_urls=["https://example.invalid"])
    assert client.session.headers["Authorization"] == "Bearer hub_example_token_value"


def test_legacy_token_uses_token_auth_header() -> None:
    client = ChabokanApiClient(token="legacy_hex_token_value", base_urls=["https://example.invalid"])
    assert client.session.headers["Authorization"] == "Token legacy_hex_token_value"
