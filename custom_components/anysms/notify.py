"""AnySMS notify entity."""

from __future__ import annotations

from homeassistant.components.notify import NotifyEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_CLIENT_ID, CONF_PASSWORD
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import (
    CONF_GATEWAY,
    CONF_RECIPIENT,
    CONF_SENDER,
    DOMAIN,
    AnySmsError,
    async_send,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the notify entity."""
    async_add_entities([AnySmsNotifyEntity(entry)])


class AnySmsNotifyEntity(NotifyEntity):
    """Sends an SMS to the recipient of the config entry."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry: ConfigEntry) -> None:
        """Initialize the entity."""
        self._data = entry.data
        self._attr_unique_id = entry.entry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="AnySMS",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Send the message; title is not supported by SMS."""
        unicode = not message.isascii()
        params = {
            "id": self._data[CONF_CLIENT_ID],
            "pass": self._data[CONF_PASSWORD],
            "gateway": self._data[CONF_GATEWAY],
            "absender": self._data[CONF_SENDER],
            "nummer": self._data[CONF_RECIPIENT],
            "text": message,
            # one SMS holds 160 characters, 70 in unicode mode
            "utf": int(unicode),
            "long": int(len(message) > (70 if unicode else 160)),
        }
        try:
            await async_send(async_get_clientsession(self.hass), params)
        except AnySmsError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="send_failed",
                translation_placeholders={"error": str(err)},
            ) from err
