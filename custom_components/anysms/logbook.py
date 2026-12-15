"""Sent SMS and status reports in the logbook of the account device."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.components.logbook import LOGBOOK_ENTRY_MESSAGE, LOGBOOK_ENTRY_NAME
from homeassistant.core import Event, HomeAssistant, callback

from .api import DOMAIN, EVENT_SENT, EVENT_STATUS


@callback
def async_describe_events(
    hass: HomeAssistant,
    async_describe_event: Callable[[str, str, Callable[[Event], dict[str, Any]]], None],
) -> None:
    """Describe anysms_sent and anysms_status."""

    @callback
    def describe_sent(event: Event) -> dict[str, Any]:
        data = event.data
        return {
            LOGBOOK_ENTRY_NAME: "AnySMS",
            LOGBOOK_ENTRY_MESSAGE: f"sent SMS {data['msgid']} to {data['recipient']} ({data['price']})",
        }

    @callback
    def describe_status(event: Event) -> dict[str, Any]:
        data = event.data
        test = " (test)" if data["test"] else ""
        return {
            LOGBOOK_ENTRY_NAME: "AnySMS",
            LOGBOOK_ENTRY_MESSAGE: f"SMS {data['msgid']} to {data['recipient']}: {data['status']}{test}",
        }

    async_describe_event(DOMAIN, EVENT_SENT, describe_sent)
    async_describe_event(DOMAIN, EVENT_STATUS, describe_status)
