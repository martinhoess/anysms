"""Shared fixtures (dummy account data only, the repo is public)."""

from __future__ import annotations

import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.config_entries import ConfigSubentryData
from homeassistant.core import HomeAssistant

from custom_components.anysms.api import BALANCE_URL, DOMAIN, SEND_URL

ACCOUNT = {"client_id": 100000, "api_key": "secret"}
OPTIONS = {"gateway": 20, "sender": "HomeAssist"}
RECIPIENT = "00491770000000"
WEBHOOK_ID = "hook123"
OK = f"err:0\nNummer:{RECIPIENT}\nMSGID:4711\nPreis:6.5 Cent\nRestguthaben:10.00 EUR\nGuthabenlimit:1 EUR\n"
BALANCE = '<?xml version="1.0" encoding="iso-8859-1"?>\n<status>\n<error>0</error><balance>1821.9</balance></status>'
NOTIFY = "notify.car_heater"
SENSOR = "sensor.anysms_100000_balance"


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Load custom_components/anysms."""


def reply(aioclient_mock, text: str = OK, balance: str = BALANCE) -> None:
    """Answer send_sms.php with text and balance.php with balance."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(SEND_URL, text=text)
    aioclient_mock.get(BALANCE_URL, text=balance)


def sends(aioclient_mock) -> list[dict]:
    """Query of every send_sms.php call."""
    return [dict(c[1].query) for c in aioclient_mock.mock_calls if str(c[1]).startswith(SEND_URL)]


def raw_sends(aioclient_mock) -> list[str]:
    """Query of every send_sms.php call as sent, percent-encoding included."""
    return [c[1].raw_query_string for c in aioclient_mock.mock_calls if str(c[1]).startswith(SEND_URL)]


@pytest.fixture
async def entry(hass: HomeAssistant, aioclient_mock) -> MockConfigEntry:
    """Loaded account with recipient Car heater."""
    reply(aioclient_mock)
    entry = MockConfigEntry(
        domain=DOMAIN, version=2, title="AnySMS 100000", unique_id="100000",
        data={**ACCOUNT, "webhook_id": WEBHOOK_ID}, options=OPTIONS,
        subentries_data=[ConfigSubentryData(
            subentry_type="recipient", title="Car heater", unique_id=RECIPIENT,
            data={"recipient": RECIPIENT},
        )],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
