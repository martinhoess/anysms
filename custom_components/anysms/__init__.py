"""The AnySMS integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging
from typing import Any

from aiohttp import web
import voluptuous as vol

from homeassistant.components import webhook

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import CONF_API_KEY, CONF_CLIENT_ID, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType
from homeassistant.helpers.update_coordinator import (
    DataUpdateCoordinator,
    UpdateFailed,
    UpdateFailedUnreachable,
)

from .api import (
    CONF_GATEWAY,
    CONF_RECIPIENT,
    CONF_SENDER,
    CONF_STATUS_REPORT,
    CONF_WEBHOOK_ID,
    DOMAIN,
    EVENT_STATUS,
    STATUS,
    GATEWAYS,
    AnySmsError,
    async_balance,
    async_send,
    balance_from_send,
    normalize_recipient,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.NOTIFY, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)



@dataclass
class AnySmsData:
    """Runtime data of an account entry."""

    coordinator: DataUpdateCoordinator[float]
    # msgid -> recipient of SMS sent with status report, for the event
    pending: dict[str, str] = field(default_factory=dict)


type AnySmsConfigEntry = ConfigEntry[AnySmsData]

SEND_SMS_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required(CONF_RECIPIENT): cv.string,
        vol.Required("message"): cv.string,
        vol.Optional(CONF_SENDER): cv.string,
        vol.Optional(CONF_GATEWAY): vol.All(vol.Coerce(int), vol.In(GATEWAYS)),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register anysms.send_sms."""

    async def send_sms(call: ServiceCall) -> ServiceResponse:
        entry = hass.config_entries.async_get_entry(call.data["config_entry_id"])
        if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="entry_not_loaded")
        recipient = normalize_recipient(call.data[CONF_RECIPIENT])
        if recipient is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_recipient")
        return await async_send_sms(
            hass, entry, recipient, call.data["message"],
            call.data.get(CONF_SENDER), call.data.get(CONF_GATEWAY),
        )

    hass.services.async_register(
        DOMAIN, "send_sms", send_sms, SEND_SMS_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AnySmsConfigEntry) -> None:
    """Set up the account: balance coordinator, notify entities per recipient."""
    session = async_get_clientsession(hass)

    async def update() -> float:
        try:
            return await async_balance(session, entry.data[CONF_CLIENT_ID], entry.data[CONF_API_KEY])
        except AnySmsError as err:
            if err.code == -1:
                raise ConfigEntryAuthFailed(str(err)) from err
            if err.unreachable:
                raise UpdateFailedUnreachable(str(err)) from err
            raise UpdateFailed(str(err)) from err

    coordinator = DataUpdateCoordinator(
        hass, _LOGGER, config_entry=entry, name=DOMAIN,
        # sends refresh it from their answer, polling only catches top-ups
        update_method=update, update_interval=timedelta(hours=6),
    )
    # not first_refresh: SMS must work even if balance.php fails; auth errors still start reauth
    await coordinator.async_refresh()
    entry.runtime_data = AnySmsData(coordinator)
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    webhook.async_register(
        hass, DOMAIN, entry.title, entry.data[CONF_WEBHOOK_ID],
        _async_handle_status, allowed_methods=["GET", "POST"],
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID]))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: AnySmsConfigEntry) -> None:
    """Options or recipients changed."""
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AnySmsConfigEntry) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


async def _async_handle_status(
    hass: HomeAssistant, webhook_id: str, request: web.Request
) -> web.Response:
    """Status report from AnySMS: msgid, not, status, time."""
    data: dict[str, Any] = dict(request.query)
    if request.method == "POST":
        data.update(await request.post())
    entry = next(
        (e for e in hass.config_entries.async_loaded_entries(DOMAIN) if e.data[CONF_WEBHOOK_ID] == webhook_id),
        None,
    )
    msgid = str(data.get("msgid", ""))
    if entry is None or not msgid.isalnum() or len(msgid) > 64:
        return web.Response(status=400)
    status = str(data.get("status", ""))
    pending = entry.runtime_data.pending
    recipient = pending.get(msgid) if status == "1" else pending.pop(msgid, None)
    hass.bus.async_fire(
        EVENT_STATUS,
        {
            "config_entry_id": entry.entry_id,
            "msgid": msgid,
            "recipient": recipient,
            "status": STATUS.get(status, status[:16]),
            "time": str(data.get("time", ""))[:32],
        },
    )
    return web.Response()


async def async_send_sms(
    hass: HomeAssistant,
    entry: AnySmsConfigEntry,
    recipient: str,
    message: str,
    sender: str | None = None,
    gateway: int | None = None,
) -> dict[str, Any]:
    """Send one SMS with the account of entry; options give the defaults."""
    unicode = not message.isascii()
    params = {
        "id": entry.data[CONF_CLIENT_ID],
        "pass": entry.data[CONF_API_KEY],
        "gateway": gateway or entry.options[CONF_GATEWAY],
        "absender": sender or entry.options[CONF_SENDER],
        "nummer": recipient,
        "text": message,
        # one SMS holds 160 characters, 70 in unicode mode
        "utf": int(unicode),
        "long": int(len(message) > (70 if unicode else 160)),
    }
    # all selectable gateways (20, 28, 29) offer status reports (AnySMS customer area, 12/2026)
    if entry.options.get(CONF_STATUS_REPORT):
        params["notify"] = 1
    try:
        result = await async_send(async_get_clientsession(hass), params)
    except AnySmsError as err:
        if err.code == -1:
            entry.async_start_reauth(hass)
        raise HomeAssistantError(
            translation_domain=DOMAIN,
            translation_key="send_failed",
            translation_placeholders={"error": str(err)},
        ) from err
    if (balance := balance_from_send(result)) is not None:
        entry.runtime_data.coordinator.async_set_updated_data(balance)
    msgid = result.get("MSGID", "").strip()
    if msgid and "notify" in params:
        pending = entry.runtime_data.pending
        pending[msgid] = recipient
        if len(pending) > 100:  # reports that never came
            del pending[next(iter(pending))]
    return {"msgid": msgid, "price": result.get("Preis", "").strip(), "balance": balance}
