"""AnySMS notify entities, one per recipient subentry; YAML import."""

from __future__ import annotations

import asyncio

import voluptuous as vol

from homeassistant.components.notify import PLATFORM_SCHEMA, NotifyEntity
from homeassistant.config_entries import SOURCE_IMPORT, ConfigSubentry
from homeassistant.const import CONF_API_KEY, CONF_CLIENT_ID, CONF_CODE, CONF_NAME
from homeassistant.core import DOMAIN as HOMEASSISTANT_DOMAIN, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.issue_registry import (
    IssueSeverity,
    async_create_issue,
)
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType

from . import AnySmsConfigEntry, async_send_sms
from .api import CONF_RECIPIENT, CONF_SENDER, DOMAIN, SUBENTRY_RECIPIENT, normalize_recipient

# old YAML platform of 0.0.x, only read to import it
PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_CLIENT_ID): cv.positive_int,
        vol.Required(CONF_API_KEY): cv.string,
        vol.Optional(CONF_CODE, default=20): vol.All(vol.Coerce(int), vol.In([20, 28, 29])),
        # int: unquoted in YAML; +49… lost its +, 0… may have been read as octal, so no guessing
        vol.Required(CONF_RECIPIENT): vol.Any(int, cv.string),
        vol.Optional(CONF_SENDER, default="hass"): cv.string,
    }
)


async def async_get_service(
    hass: HomeAssistant, config: ConfigType, discovery_info: DiscoveryInfoType | None = None
) -> None:
    """Import `notify: - platform: anysms` into a config entry; no legacy service any more.

    0.0.x had one block per recipient, so further blocks of the same account become subentries.
    """
    # blocks are set up in parallel; serialise so the second one finds the first entry
    async with hass.data.setdefault(f"{DOMAIN}_import", asyncio.Lock()):
        entry = hass.config_entries.async_entry_for_domain_unique_id(DOMAIN, str(config[CONF_CLIENT_ID]))
        recipient = None if isinstance(config[CONF_RECIPIENT], int) else normalize_recipient(config[CONF_RECIPIENT])
        if isinstance(config[CONF_RECIPIENT], int):
            result = {"type": FlowResultType.ABORT, "reason": "quote_recipient"}
        elif recipient is None:
            result = {"type": FlowResultType.ABORT, "reason": "invalid_recipient"}
        elif entry is None:
            result = await hass.config_entries.flow.async_init(
                DOMAIN, context={"source": SOURCE_IMPORT}, data=dict(config)
            )
        else:
            if all(s.unique_id != recipient for s in entry.subentries.values()):
                hass.config_entries.async_add_subentry(entry, ConfigSubentry(
                    subentry_type=SUBENTRY_RECIPIENT, title=config.get(CONF_NAME, DOMAIN),
                    unique_id=recipient, data={CONF_RECIPIENT: recipient},
                ))
            result = {"type": FlowResultType.ABORT, "reason": "already_configured"}
    ok = result["type"] is FlowResultType.CREATE_ENTRY or result.get("reason") == "already_configured"
    # one failure issue per block, so a good block does not hide a bad one
    failed_id = f"yaml_import_failed_{config[CONF_CLIENT_ID]}_{config[CONF_RECIPIENT]}"
    quote = result.get("reason") == "quote_recipient"
    async_create_issue(
        hass,
        HOMEASSISTANT_DOMAIN if ok else DOMAIN,
        f"deprecated_yaml_{DOMAIN}" if ok else failed_id,
        is_fixable=False,
        issue_domain=DOMAIN,
        severity=IssueSeverity.WARNING,
        translation_key="deprecated_yaml" if ok else "yaml_quote_recipient" if quote else "yaml_import_failed",
        translation_placeholders={
            "domain": DOMAIN,
            "integration_title": "AnySMS",
            "action": f"notify.{config.get(CONF_NAME, DOMAIN)}",
            "reason": result.get("reason", ""),
        },
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnySmsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """One notify entity per recipient."""
    for subentry in entry.subentries.values():
        async_add_entities(
            [AnySmsNotifyEntity(entry, subentry)], config_subentry_id=subentry.subentry_id
        )


class AnySmsNotifyEntity(NotifyEntity):
    """Sends an SMS to the recipient of a subentry."""

    _attr_has_entity_name = True
    _attr_name = None

    def __init__(self, entry: AnySmsConfigEntry, subentry: ConfigSubentry) -> None:
        """Initialize the entity."""
        self._entry = entry
        self._recipient: str = subentry.data[CONF_RECIPIENT]
        self._attr_unique_id = subentry.subentry_id
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, subentry.subentry_id)},
            name=subentry.title,
            manufacturer="AnySMS",
            entry_type=DeviceEntryType.SERVICE,
        )

    async def async_send_message(self, message: str, title: str | None = None) -> None:
        """Send the message; SMS has no title."""
        await async_send_sms(self.hass, self._entry, self._recipient, message, context=self._context)
