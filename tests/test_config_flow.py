"""Config flow."""

from __future__ import annotations

import pytest

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.anysms.api import DOMAIN

from .conftest import DATA, reply


async def _submit(hass: HomeAssistant, data: dict):
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    return await hass.config_entries.flow.async_configure(result["flow_id"], data)


async def test_create_entry(hass: HomeAssistant, aioclient_mock) -> None:
    """Valid account: entry per recipient, checked with test=1, notify entity exists."""
    reply(aioclient_mock)
    result = await _submit(hass, DATA)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == DATA["recipient"]
    assert result["data"] == DATA
    query = aioclient_mock.mock_calls[0][1].query
    assert query["test"] == "1" and query["id"] == "100000" and "nummer" not in query
    await hass.async_block_till_done()
    assert hass.states.get("notify.00491770000000") is not None

    reply(aioclient_mock)
    result = await _submit(hass, DATA)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.parametrize(
    ("text", "error"),
    [("err:-1\n", "invalid_auth"), ("err:-2\n", "invalid_ip"), ("<html>", "cannot_connect")],
)
async def test_gateway_errors(hass: HomeAssistant, aioclient_mock, text, error) -> None:
    """Gateway answers map to form errors."""
    reply(aioclient_mock, text)
    result = await _submit(hass, DATA)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}


async def test_invalid_sender(hass: HomeAssistant, aioclient_mock) -> None:
    """Sender longer than 11 characters and not all digits is refused before any request."""
    reply(aioclient_mock)
    result = await _submit(hass, {**DATA, "sender": "Home Assistant"})
    assert result["errors"] == {"sender": "invalid_sender"}
    assert aioclient_mock.call_count == 0


@pytest.mark.parametrize("recipient", ["+49 176 0000000", "0049176/0000000"])
async def test_recipient_normalized(hass: HomeAssistant, aioclient_mock, recipient) -> None:
    """+ becomes 00, separators go, so the unique id does not depend on the spelling."""
    reply(aioclient_mock)
    result = await _submit(hass, {**DATA, "recipient": recipient})
    assert result["data"]["recipient"] == "00491760000000"


@pytest.mark.parametrize("recipient", ["abc", "0176123456", "00491"])
async def test_invalid_recipient(hass: HomeAssistant, aioclient_mock, recipient) -> None:
    """The gateway's test mode accepts any number, so the flow refuses bad ones itself."""
    reply(aioclient_mock)
    result = await _submit(hass, {**DATA, "recipient": recipient})
    assert result["errors"] == {"recipient": "invalid_recipient"}
    assert aioclient_mock.call_count == 0
