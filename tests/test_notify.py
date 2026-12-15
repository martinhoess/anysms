"""Sending: notify entity, anysms.send_sms, status report webhook."""

from __future__ import annotations

import traceback

import aiohttp
import pytest

from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from pytest_homeassistant.common import async_capture_events

from custom_components.anysms.api import DOMAIN, SEND_URL

from .conftest import NOTIFY, RECIPIENT, SENSOR, WEBHOOK_ID, raw_sends, reply, sends


async def _send(hass: HomeAssistant, message: str) -> None:
    await hass.services.async_call("notify", "send_message", {"entity_id": NOTIFY, "message": message}, blocking=True)


@pytest.mark.parametrize(
    ("message", "text", "utf", "long"),
    [
        ("ON", "ON", "0", "0"),
        ("x" * 160, "x" * 160, "0", "0"),
        ("x" * 161, "x" * 161, "0", "1"),
        ("Grüße €", "Gr%FC%DFe+%A4", "0", "0"),
        # € is two septets; ° is no GSM character and switches to unicode (gateway dropped it, 15.12.2026)
        ("€" * 80, "%A4" * 80, "0", "0"),
        ("€" * 81, "%A4" * 81, "0", "1"),
        ("21 °C", "00320031002000B00043", "1", "0"),
        # GSM but not ISO-8859-15: must not turn into "?"
        ("Δ", "0394", "1", "0"),
        ("a\nb", "a%0Ab", "0", "0"),
        # unicode: long=1 once the hex text exceeds 160 characters
        ("✓" * 40, "2713" * 40, "1", "0"),
        ("✓" * 41, "2713" * 41, "1", "1"),
        ("B ✓", "004200202713", "1", "0"),
        # an emoji is a surrogate pair, 8 hex characters
        ("😀" * 20, "D83DDE00" * 20, "1", "0"),
        ("😀" * 21, "D83DDE00" * 21, "1", "1"),
    ],
)
async def test_send(hass: HomeAssistant, aioclient_mock, entry, message, text, utf, long) -> None:
    """ISO-8859-15 as plain text, anything else as UTF-16 hex with utf=1; long only beyond one SMS."""
    reply(aioclient_mock)
    await _send(hass, message)
    assert raw_sends(aioclient_mock) == [
        f"id=100000&pass=secret&gateway=20&absender=HomeAssist&nummer={RECIPIENT}&text={text}&utf={utf}&long={long}"
    ]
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
    # same limit as the setup dialog: 16 digits or 11 characters
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "send_sms",
            {"config_entry_id": entry.entry_id, "recipient": RECIPIENT, "message": "x", "sender": "Home Assistant"},
            blocking=True,
        )
    assert len(sends(aioclient_mock)) == 1
    await hass.services.async_call(
        DOMAIN, "send_sms", {"config_entry_id": entry.entry_id, "recipient": RECIPIENT, "message": "x", "sender": ""},
        blocking=True,
    )
    assert sends(aioclient_mock)[1]["absender"] == "HomeAssist"


@pytest.mark.parametrize(("option", "field", "notify"), [(False, True, "1"), (True, False, None), (True, None, "1")])
async def test_service_status_report(hass: HomeAssistant, aioclient_mock, entry, option, field, notify) -> None:
    """status_report of the action overrides the account option; left out, the option applies."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, "status_report": option})
    await hass.async_block_till_done()
    reply(aioclient_mock)
    data = {"config_entry_id": entry.entry_id, "recipient": RECIPIENT, "message": "ON"}
    if field is not None:
        data["status_report"] = field
    await hass.services.async_call(DOMAIN, "send_sms", data, blocking=True)
    assert sends(aioclient_mock)[0].get("notify") == notify


async def test_status_report(hass: HomeAssistant, aioclient_mock, hass_client_no_auth, entry) -> None:
    """With status report on: notify=1 and the webhook turns reports into events."""
    hass.config_entries.async_update_entry(entry, options={**entry.options, "status_report": True})
    await hass.async_block_till_done()
    reply(aioclient_mock)
    sent = async_capture_events(hass, "anysms_sent")
    await _send(hass, "ON")
    assert sends(aioclient_mock)[0]["notify"] == "1"

    events = async_capture_events(hass, "anysms_status")
    client = await hass_client_no_auth()
    # as sent by the AnySMS test call (ISO-8859-1, %FC = ü)
    resp = await client.get(
        f"/api/webhook/{WEBHOOK_ID}?msgid=123456&nummer=0049151123456&time=1797350364"
        "&not=Die+SMS+wurde+erfolgreich+%FCbermittelt.&status=0&test=1"
    )
    assert resp.status == 200
    resp = await client.get(f"/api/webhook/{WEBHOOK_ID}?msgid=4711&nummer={RECIPIENT}&status=2&time=1&not=100%2541")
    assert resp.status == 200
    resp = await client.get(f"/api/webhook/{WEBHOOK_ID}", params={"msgid": "../x"})
    assert resp.status == 400
    await hass.async_block_till_done()
    assert all(e.data["device_id"] for e in events)
    assert [{k: e.data[k] for k in ("msgid", "recipient", "status", "text", "test")} for e in events] == [
        {"msgid": "123456", "recipient": "0049151123456", "status": "delivered",
         "text": "Die SMS wurde erfolgreich übermittelt.", "test": True},
        {"msgid": "4711", "recipient": RECIPIENT, "status": "failed", "text": "100%41", "test": False},
    ]
    # the report of our send carries the context of the action, so the activity log shows the same cause
    assert events[1].context.id == sent[0].context.id
    assert events[0].context.id != sent[0].context.id

    from custom_components.anysms import logbook

    described = {}
    logbook.async_describe_events(hass, lambda domain, event, fn: described.update({event: fn}))
    assert [described["anysms_status"](e) for e in events] == [
        {"name": "AnySMS", "message": "Delivered: SMS 123456 to 0049151123456 (test)",
         "icon": "mdi:message-check-outline"},
        {"name": "AnySMS", "message": f"Failed: SMS 4711 to {RECIPIENT}", "icon": "mdi:message-alert-outline"},
    ]


async def test_unload(hass: HomeAssistant, entry) -> None:
    assert await hass.config_entries.async_unload(entry.entry_id)
    assert hass.states.get(NOTIFY).state == "unavailable"


async def test_activity(hass: HomeAssistant, aioclient_mock, entry) -> None:
    """Every send fires anysms_sent with the account device, described for its activity log."""
    from homeassistant.helpers import device_registry as dr

    from custom_components.anysms import logbook

    events = async_capture_events(hass, "anysms_sent")
    reply(aioclient_mock)
    context = Context()
    await hass.services.async_call(
        "notify", "send_message", {"entity_id": NOTIFY, "message": "ON"}, blocking=True, context=context
    )
    await hass.services.async_call(
        DOMAIN, "send_sms", {"config_entry_id": entry.entry_id, "recipient": RECIPIENT, "message": "ON"},
        blocking=True, context=context,
    )
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    assert [e.data for e in events] == 2 * [{
        "config_entry_id": entry.entry_id, "device_id": device.id, "recipient": RECIPIENT,
        "msgid": "4711", "price": "6.5 Cent",
    }]
    # entity and action both pass on the caller, the activity log shows it as the cause
    assert [e.context for e in events] == [context, context]
    described = {}
    logbook.async_describe_events(hass, lambda domain, event, fn: described.update({event: fn}))
    assert described["anysms_sent"](events[0])["message"] == f"Sent: SMS 4711 to {RECIPIENT} (6.5 Cent)"
