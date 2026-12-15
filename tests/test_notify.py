"""Sending via notify.send_message."""

from __future__ import annotations

import traceback

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.anysms.api import DOMAIN, SEND_URL

from .conftest import DATA, reply

ENTITY = "notify.00491770000000"


@pytest.fixture
async def entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(domain=DOMAIN, title=DATA["recipient"], data=DATA)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


async def _send(hass: HomeAssistant, message: str) -> None:
    await hass.services.async_call(
        "notify", "send_message", {"entity_id": ENTITY, "message": message}, blocking=True
    )


@pytest.mark.parametrize(
    ("message", "utf", "long"),
    [
        ("ON", "0", "0"),
        ("x" * 160, "0", "0"),
        ("x" * 161, "0", "1"),
        ("ä" * 70, "1", "0"),
        ("ä" * 71, "1", "1"),
    ],
)
async def test_send(hass: HomeAssistant, aioclient_mock, entry, message, utf, long) -> None:
    """Parameters per API doc; long only beyond one SMS."""
    reply(aioclient_mock)
    await _send(hass, message)
    query = aioclient_mock.mock_calls[0][1].query
    assert dict(query) == {
        "id": "100000",
        "pass": "secret",
        "gateway": "20",
        "absender": "HomeAssist",
        "nummer": "00491770000000",
        "text": message,
        "utf": utf,
        "long": long,
    }
    assert hass.states.get(ENTITY).state not in (None, "unknown")


async def test_send_error(hass: HomeAssistant, aioclient_mock, entry) -> None:
    """A refused SMS raises with the gateway code instead of failing silently."""
    reply(aioclient_mock, "err:-3\n")
    with pytest.raises(HomeAssistantError) as exc:
        await _send(hass, "ON")
    assert "err:-3" in str(exc.value.translation_placeholders)


@pytest.mark.parametrize(
    "fail",
    [
        # aiohttp puts the request URL, query included, into its error text
        {"exc": aiohttp.ClientError(f"{SEND_URL}?id=100000&pass=secret")},
        {"exc": TimeoutError("pass=secret")},
        {"status": 500},  # status path only, the mock URL has no query
    ],
)
async def test_unreachable_hides_password(
    hass: HomeAssistant, aioclient_mock, entry, caplog, fail
) -> None:
    """Network errors carry the URL with pass=…; it must not reach traceback or log."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(SEND_URL, **fail)
    with pytest.raises(HomeAssistantError) as exc:
        await _send(hass, "ON")
    assert "secret" not in "".join(traceback.format_exception(exc.value))
    assert "secret" not in caplog.text


async def test_unload(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.states.get(ENTITY).state == "unavailable"
