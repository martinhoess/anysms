"""The AnySMS integration."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import timedelta
import logging
from typing import Any
from urllib.parse import parse_qsl

from aiohttp import web
import voluptuous as vol

from homeassistant.components import webhook

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, CONF_CLIENT_ID, Platform
from homeassistant.core import Context, HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import (
    ConfigEntryAuthFailed,
    HomeAssistantError,
    ServiceValidationError,
)
from homeassistant.helpers import config_validation as cv, device_registry as dr, service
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
    EVENT_SENT,
    EVENT_STATUS,
    STATUS,
    GATEWAYS,
    GSM7,
    GSM7_EXT,
    AnySmsError,
    async_balance,
    async_send,
    balance_from_send,
    normalize_recipient,
    valid_sender,
)

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [Platform.NOTIFY, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)



@dataclass
class AnySmsData:
    """Runtime data of an account entry."""

    coordinator: DataUpdateCoordinator[float]
    # msgid -> context of the send, so the status report shows the same cause in the activity log
    contexts: dict[str, Context] = field(default_factory=dict)


type AnySmsConfigEntry = ConfigEntry[AnySmsData]

SEND_SMS_SCHEMA = vol.Schema(
    {
        vol.Required("config_entry_id"): cv.string,
        vol.Required(CONF_RECIPIENT): cv.string,
        vol.Required("message"): cv.string,
        vol.Optional(CONF_SENDER): cv.string,
        vol.Optional(CONF_GATEWAY): vol.All(vol.Coerce(int), vol.In(GATEWAYS)),
        vol.Optional(CONF_STATUS_REPORT): cv.boolean,
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register anysms.send_sms."""

    async def send_sms(call: ServiceCall) -> ServiceResponse:
        entry: AnySmsConfigEntry = service.async_get_config_entry(hass, DOMAIN, call.data["config_entry_id"])
        recipient = normalize_recipient(call.data[CONF_RECIPIENT])
        if recipient is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_recipient")
        # empty sender (e.g. a template rendering empty) falls back to the account default
        if call.data.get(CONF_SENDER) and not valid_sender(call.data[CONF_SENDER]):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="invalid_sender")
        return await async_send_sms(
            hass, entry, recipient, call.data["message"],
            call.data.get(CONF_SENDER), call.data.get(CONF_GATEWAY), call.data.get(CONF_STATUS_REPORT),
            call.context,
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
        _async_handle_status, allowed_methods=["GET"],
    )
    entry.async_on_unload(lambda: webhook.async_unregister(hass, entry.data[CONF_WEBHOOK_ID]))
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)


async def _async_reload(hass: HomeAssistant, entry: AnySmsConfigEntry) -> None:
    """Options or recipients changed."""
    hass.config_entries.async_schedule_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AnySmsConfigEntry) -> None:
    """Unload a config entry."""
    await hass.config_entries.async_unload_platforms_or_raise(entry, PLATFORMS)


def _account_device_id(hass: HomeAssistant, entry: ConfigEntry) -> str | None:
    """Device of the account (balance sensor); events carry it for the logbook."""
    device = dr.async_get(hass).async_get_device_by_identifier((DOMAIN, entry.entry_id), entry.entry_id)
    return device.id if device else None


async def _async_handle_status(
    hass: HomeAssistant, webhook_id: str, request: web.Request
) -> web.Response:
    """Status report from AnySMS: msgid, nummer, status, time, not (text), test."""
    # AnySMS calls GET and encodes in ISO-8859-1 (not=…%FCbermittelt); raw, so nothing is decoded twice
    data: dict[str, Any] = dict(parse_qsl(request.rel_url.raw_query_string, encoding="latin-1"))
    entry = next(
        (e for e in hass.config_entries.async_loaded_entries(DOMAIN) if e.data[CONF_WEBHOOK_ID] == webhook_id),
        None,
    )
    msgid = str(data.get("msgid", ""))
    if entry is None or not msgid.isalnum() or len(msgid) > 64:
        return web.Response(status=400)
    status = str(data.get("status", ""))
    number = str(data.get("nummer", ""))
    hass.bus.async_fire(
        EVENT_STATUS,
        {
            "config_entry_id": entry.entry_id,
            "device_id": _account_device_id(hass, entry),
            "msgid": msgid,
            "recipient": number if number.isdigit() and len(number) <= 20 else None,
            "status": STATUS.get(status, status[:16]),
            "time": str(data.get("time", ""))[:32],
            "text": str(data.get("not", ""))[:200],
            "test": data.get("test") == "1",
        },
        # get, not pop: a report can come twice (buffered, then delivered)
        context=entry.runtime_data.contexts.get(msgid),
    )
    return web.Response()


async def async_send_sms(
    hass: HomeAssistant,
    entry: AnySmsConfigEntry,
    recipient: str,
    message: str,
    sender: str | None = None,
    gateway: int | None = None,
    status_report: bool | None = None,
    context: Context | None = None,
) -> dict[str, Any]:
    """Send one SMS with the account of entry; options give the defaults."""
    # plain text goes out as ISO-8859-15 (API doc), so it must fit both that and GSM 03.38
    try:
        message.encode("iso-8859-15")
        plain = set(message) <= GSM7 | GSM7_EXT
    except UnicodeEncodeError:
        plain = False
    if plain:
        text, unicode = message, False
        length = len(message) + sum(c in GSM7_EXT for c in message)
    else:
        # utf=1 wants UTF-16 as hex; plain UTF-8 arrives as garbage (real test 15.12.2026)
        text, unicode = message.encode("utf-16-be").hex().upper(), True
        # API doc: text up to 160 characters, long=1 beyond; unclear whether the gateway counts hex
        # characters or UTF-16 units, so count the hex text (long=1 only allows concatenation)
        length = len(text)
    params = {
        "id": entry.data[CONF_CLIENT_ID],
        "pass": entry.data[CONF_API_KEY],
        "gateway": gateway or entry.options[CONF_GATEWAY],
        "absender": sender or entry.options[CONF_SENDER],
        "nummer": recipient,
        "text": text,
        # one SMS holds 160 septets
        "utf": int(unicode),
        "long": int(length > 160),
    }
    # all selectable gateways (20, 28, 29) offer status reports (AnySMS customer area, 12/2026)
    report = entry.options.get(CONF_STATUS_REPORT) if status_report is None else status_report
    if report:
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
    response = {"msgid": result.get("MSGID", "").strip(), "price": result.get("Preis", "").strip(), "balance": balance}
    hass.bus.async_fire(
        EVENT_SENT,
        {"config_entry_id": entry.entry_id, "device_id": _account_device_id(hass, entry), "recipient": recipient,
         "msgid": response["msgid"], "price": response["price"]},
        context=context,
    )
    if report and context:
        contexts = entry.runtime_data.contexts
        contexts[response["msgid"]] = context
        # shortcut: keeps the last 100 sends in memory and loses them on restart or reload; reports come within minutes
        if len(contexts) > 100:
            del contexts[next(iter(contexts))]
    return response
