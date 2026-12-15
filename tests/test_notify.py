"""Sending: notify entity, anysms.send_sms, status report webhook."""

from __future__ import annotations

import traceback

import aiohttp
import pytest

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.anysms.api import DOMAIN, SEND_URL

from .conftest import NOTIFY, RECIPIENT, SENSOR, WEBHOOK_ID, reply, sends


async def _send(hass: HomeAssistant, message: str) -> None:
    await hass.services.async_call("notify", "send_message", {"entity_id": NOTIFY, "message": message}, blocking=True)


@pytest.mark.parametrize(
    ("message", "utf", "long"),
    [("ON", "0", "0"), ("x" * 160, "0", "0"), ("x" * 161, "0", "1"), ("ä" * 70, "1", "0"), ("ä" * 71, "1", "1")],
)
async def test_send(hass: HomeAssistant, aioclient_mock, entry, message, utf, long) -> None:
    """Parameters per API doc; long only beyond one SMS; balance from the answer."""
    reply(aioclient_mock)
    await _send(hass, message)
    assert sends(aioclient_mock) == [{
        "id": "100000", "pass": "secret", "gateway": "20", "absender": "HomeAssist",
        "nummer": RECIPIENT, "text": message, "utf": utf, "long": long,
    }]
    assert hass.states.get(SENSOR).state == "10.0"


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
async def test_unreachable_hides_key(hass: HomeAssistant, aioclient_mock, entry, caplog, fail) -> None:
    """Network errors carry the URL with pass=…; it must not reach traceback or log."""
    aioclient_mock.clear_requests()
    aioclient_mock.get(SEND_URL, **fail)
    with pytest.raises(HomeAssistantError) as exc:
        await _send(hass, "ON")
    assert "secret" not in "".join(traceback.format_exception(exc.value))
    assert "secret" not in caplog.text


async def test_service_any_number(hass: HomeAssistant, aioclient_mock, entry) -> None:
    """anysms.send_sms: any number, sender/gateway override, response."""
    reply(aioclient_mock)
    response = await hass.services.async_call(
        DOMAIN, "send_sms",
        {"config_entry_id": entry.entry_id, "recipient": "+43 660 1234567", "message": "Hallo",
         "sender": "Auto", "gateway": "28"},
        blocking=True, return_response=True,
    )
    assert response == {"msgid": "4711", "price": "6.5 Cent", "balance": 10.0}
    query = sends(aioclient_mock)[0]
    assert (query["nummer"], query["absender"], query["gateway"]) == ("00436601234567", "Auto", "28")
    assert "notify" not in query

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "send_sms", {"config_entry_id": entry.entry_id, "recipient": "123", "message": "x"}, blocking=True
        )
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "send_sms", {"config_entry_id": "nope", "recipient": RECIPIENT, "message": "x"}, blocking=True
        )


async def test_status_report(hass: HomeAssistant, aioclient_mock, hass_client_no_auth, entry) -> None:
    """With status report on: notify=1 and the webhook turns reports into events."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, "status_report": True})
    await hass.async_block_till_done()
    reply(aioclient_mock)
    await _send(hass, "ON")
    assert sends(aioclient_mock)[0]["notify"] == "1"

    events = async_capture_events(hass, "anysms_status")
    client = await hass_client_no_auth()
    resp = await client.get(f"/api/webhook/{WEBHOOK_ID}", params={"msgid": "4711", "not": "x", "status": "1", "time": "202612151200"})
    assert resp.status == 200
    resp = await client.post(f"/api/webhook/{WEBHOOK_ID}", data={"msgid": "4711", "status": "0", "time": "202612151201"})
    assert resp.status == 200
    resp = await client.get(f"/api/webhook/{WEBHOOK_ID}", params={"msgid": "../x"})
    assert resp.status == 400
    await hass.async_block_till_done()
    assert [(e.data["status"], e.data["recipient"]) for e in events] == [("buffered", RECIPIENT), ("delivered", RECIPIENT)]
    assert not entry.runtime_data.pending


async def test_no_status_report_on_gateway_29(hass: HomeAssistant, aioclient_mock, entry) -> None:
    """AnySMS offers status reports only on some gateways; others get no notify=1."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, "gateway": 29, "status_report": True})
    await hass.async_block_till_done()
    reply(aioclient_mock)
    await _send(hass, "ON")
    assert "notify" not in sends(aioclient_mock)[0]


async def test_unload(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.states.get(NOTIFY).state == "unavailable"
