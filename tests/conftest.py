"""Shared fixtures (dummy account data only, the repo is public)."""

from __future__ import annotations

import pytest

from custom_components.anysms.api import SEND_URL

DATA = {
    "client_id": 100000,
    "password": "secret",
    "gateway": 20,
    "sender": "HomeAssist",
    "recipient": "00491770000000",
}
OK = "err:0\nNummer:00491770000000\nMSGID:1\nPreis:6.5 Cent\nRestguthaben:10.00 EUR\nGuthabenlimit:1 EUR\n"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/anysms."""


def reply(aioclient_mock, text: str = OK) -> None:
    """Answer every send_sms.php call with text."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(SEND_URL, text=text)
