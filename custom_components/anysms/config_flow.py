"""Config flow for AnySMS: account entry, recipients as subentries."""

from __future__ import annotations

from collections.abc import Mapping
import re
from typing import Any
from urllib.parse import urlsplit

import voluptuous as vol

from homeassistant.components import webhook

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryData,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.const import CONF_API_KEY, CONF_CLIENT_ID, CONF_CODE, CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import (
    SelectSelector,
    SelectSelectorConfig,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    CONF_GATEWAY,
    CONF_RECIPIENT,
    CONF_SENDER,
    CONF_STATUS_REPORT,
    CONF_WEBHOOK_ID,
    DOMAIN,
    GATEWAYS,
    SUBENTRY_RECIPIENT,
    AnySmsError,
    async_send,
    normalize_recipient,
)

API_KEY = {vol.Required(CONF_API_KEY): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))}
OPTIONS = {
    # select options are strings; options keep the gateway as int
    vol.Required(CONF_GATEWAY, default=str(GATEWAYS[0])): SelectSelector(
        SelectSelectorConfig(options=[str(g) for g in GATEWAYS])
    ),
    vol.Required(CONF_SENDER): str,
}
USER_SCHEMA = vol.Schema({vol.Required(CONF_CLIENT_ID): cv.positive_int, **API_KEY, **OPTIONS})
OPTIONS_SCHEMA = vol.Schema({**OPTIONS, vol.Required(CONF_STATUS_REPORT, default=False): bool})


def _status_url(hass: HomeAssistant, webhook_id: str) -> dict[str, str]:
    """What to enter in the AnySMS customer area (domain, port and path are separate fields)."""
    try:
        url = urlsplit(get_url(hass, allow_internal=False, prefer_cloud=True))
        domain, port = url.hostname or "", str(url.port or (443 if url.scheme == "https" else 80))
        scheme = url.scheme
    except NoURLAvailableError:
        domain, port, scheme = "(no external URL in Home Assistant)", "443", "https"
    return {"scheme": scheme, "domain": domain, "port": port, "path": webhook.async_generate_path(webhook_id).lstrip("/")}
RECIPIENT_SCHEMA = vol.Schema({vol.Required(CONF_NAME): str, vol.Required(CONF_RECIPIENT): str})


def _form_values(values: Mapping[str, Any] | None) -> dict[str, Any] | None:
    """Stored options as the form shows them (gateway as string)."""
    return values and {**values, CONF_GATEWAY: str(values.get(CONF_GATEWAY, GATEWAYS[0]))}


def _gateway_int(user_input: dict[str, Any]) -> dict[str, Any]:
    return {**user_input, CONF_GATEWAY: int(user_input[CONF_GATEWAY])}


def _check_sender(sender: str, errors: dict[str, str]) -> None:
    # API: max. 16 digits or 11 characters
    if not re.fullmatch(r"\d{1,16}|.{1,11}", sender):
        errors[CONF_SENDER] = "invalid_sender"


async def _check_account(flow: ConfigFlow, client_id: int, api_key: str, errors: dict[str, str]) -> None:
    """Gateway test mode (test=1): checks id and key, sends nothing."""
    try:
        await async_send(
            async_get_clientsession(flow.hass), {"id": client_id, "pass": api_key, "test": 1}
        )
    except AnySmsError as err:
        errors["base"] = {-1: "invalid_auth", -2: "invalid_ip"}.get(err.code, "cannot_connect")


class AnySmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry per AnySMS account."""

    VERSION = 2

    @classmethod
    @callback
    def async_get_supported_subentry_types(cls, config_entry: ConfigEntry) -> dict[str, type[ConfigSubentryFlow]]:
        """Recipients are subentries."""
        return {SUBENTRY_RECIPIENT: RecipientSubentryFlow}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Default gateway and sender."""
        return AnySmsOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Customer id, API key, default gateway and sender."""
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(str(user_input[CONF_CLIENT_ID]))
            self._abort_if_unique_id_configured()
            _check_sender(user_input[CONF_SENDER], errors)
            if not errors:
                await _check_account(self, user_input[CONF_CLIENT_ID], user_input[CONF_API_KEY], errors)
            if not errors:
                return self.async_create_entry(
                    title=f"AnySMS {user_input[CONF_CLIENT_ID]}",
                    data={
                        **{k: user_input[k] for k in (CONF_CLIENT_ID, CONF_API_KEY)},
                        CONF_WEBHOOK_ID: webhook.async_generate_id(),
                    },
                    options={k: _gateway_int(user_input)[k] for k in (CONF_GATEWAY, CONF_SENDER)},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, _form_values(user_input)),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """API key was rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Ask for the new API key."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            await _check_account(self, entry.data[CONF_CLIENT_ID], user_input[CONF_API_KEY], errors)
            if not errors:
                # the update listener reloads the entry
                return self.async_update_and_abort(entry, data_updates=user_input)
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(API_KEY),
            description_placeholders={"client_id": str(entry.data[CONF_CLIENT_ID])},
            errors=errors,
        )

    async def async_step_import(self, import_data: dict[str, Any]) -> ConfigFlowResult:
        """Old YAML notify platform: account plus its one recipient."""
        await self.async_set_unique_id(str(import_data[CONF_CLIENT_ID]))
        self._abort_if_unique_id_configured()
        recipient = normalize_recipient(import_data[CONF_RECIPIENT])
        errors: dict[str, str] = {}
        if recipient is None:
            errors["base"] = "invalid_recipient"
        _check_sender(import_data[CONF_SENDER], errors)
        if not errors:
            await _check_account(self, import_data[CONF_CLIENT_ID], import_data[CONF_API_KEY], errors)
        if errors:
            return self.async_abort(reason=next(iter(errors.values())))
        return self.async_create_entry(
            title=f"AnySMS {import_data[CONF_CLIENT_ID]}",
            data={
                CONF_CLIENT_ID: import_data[CONF_CLIENT_ID],
                CONF_API_KEY: import_data[CONF_API_KEY],
                CONF_WEBHOOK_ID: webhook.async_generate_id(),
            },
            options={CONF_GATEWAY: import_data[CONF_CODE], CONF_SENDER: import_data[CONF_SENDER]},
            subentries=[
                ConfigSubentryData(
                    subentry_type=SUBENTRY_RECIPIENT,
                    title=import_data.get(CONF_NAME, DOMAIN),
                    unique_id=recipient,
                    data={CONF_RECIPIENT: recipient},
                )
            ],
        )


class AnySmsOptionsFlow(OptionsFlow):
    """Default gateway and sender of the account, status report."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show and check the defaults."""
        errors: dict[str, str] = {}
        if user_input is not None:
            _check_sender(user_input[CONF_SENDER], errors)
            if not errors:
                return self.async_create_entry(data=_gateway_int(user_input))
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, _form_values(user_input or self.config_entry.options)
            ),
            description_placeholders=_status_url(self.hass, self.config_entry.data[CONF_WEBHOOK_ID]),
            errors=errors,
        )


class RecipientSubentryFlow(ConfigSubentryFlow):
    """Fixed recipient with its own notify entity."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Add a recipient."""
        return await self._step("user", user_input)

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        """Change name or number of a recipient."""
        return await self._step("reconfigure", user_input)

    async def _step(self, step_id: str, user_input: dict[str, Any] | None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            recipient = normalize_recipient(user_input[CONF_RECIPIENT])
            current = self._get_reconfigure_subentry() if step_id == "reconfigure" else None
            if recipient is None:
                errors[CONF_RECIPIENT] = "invalid_recipient"
            elif any(
                sub.unique_id == recipient and sub is not current
                for sub in self._get_entry().subentries.values()
            ):
                errors[CONF_RECIPIENT] = "already_configured"
            elif current is None:
                return self.async_create_entry(
                    title=user_input[CONF_NAME], data={CONF_RECIPIENT: recipient}, unique_id=recipient
                )
            else:
                return self.async_update_and_abort(
                    self._get_entry(), current, title=user_input[CONF_NAME],
                    data={CONF_RECIPIENT: recipient}, unique_id=recipient,
                )
        suggested = user_input
        if suggested is None and step_id == "reconfigure":
            sub = self._get_reconfigure_subentry()
            suggested = {CONF_NAME: sub.title, CONF_RECIPIENT: sub.data[CONF_RECIPIENT]}
        return self.async_show_form(
            step_id=step_id,
            data_schema=self.add_suggested_values_to_schema(RECIPIENT_SCHEMA, suggested),
            errors=errors,
        )
