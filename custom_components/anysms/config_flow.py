"""Config flow for AnySMS."""

from __future__ import annotations

import re
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_CLIENT_ID, CONF_PASSWORD
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    CONF_GATEWAY,
    CONF_RECIPIENT,
    CONF_SENDER,
    DOMAIN,
    GATEWAYS,
    AnySmsError,
    async_send,
)

SCHEMA = vol.Schema(
    {
        vol.Required(CONF_CLIENT_ID): cv.positive_int,
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD)
        ),
        vol.Required(CONF_GATEWAY, default=GATEWAYS[0]): vol.In(GATEWAYS),
        vol.Required(CONF_SENDER): str,
        vol.Required(CONF_RECIPIENT): str,
    }
)


class AnySmsConfigFlow(ConfigFlow, domain=DOMAIN):
    """One entry per recipient."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for account, sender and recipient; check the account with test=1."""
        errors: dict[str, str] = {}
        if user_input is not None:
            # gateway wants 0049…; its test mode accepts any number, so check here
            recipient = re.sub(r"[\s/-]", "", user_input[CONF_RECIPIENT])
            user_input[CONF_RECIPIENT] = re.sub(r"^\+", "00", recipient)
            await self.async_set_unique_id(
                f"{user_input[CONF_CLIENT_ID]}_{user_input[CONF_RECIPIENT]}"
            )
            self._abort_if_unique_id_configured()
            if not re.fullmatch(r"00\d{4,15}", user_input[CONF_RECIPIENT]):
                errors[CONF_RECIPIENT] = "invalid_recipient"
            # API: max. 16 digits or 11 characters
            if not re.fullmatch(r"\d{1,16}|.{1,11}", user_input[CONF_SENDER]):
                errors[CONF_SENDER] = "invalid_sender"
            if not errors:
                try:
                    await async_send(
                        async_get_clientsession(self.hass),
                        {
                            "id": user_input[CONF_CLIENT_ID],
                            "pass": user_input[CONF_PASSWORD],
                            "test": 1,
                        },
                    )
                except AnySmsError as err:
                    errors["base"] = {-1: "invalid_auth", -2: "invalid_ip"}.get(
                        err.code, "cannot_connect"
                    )
                else:
                    return self.async_create_entry(
                        title=user_input[CONF_RECIPIENT], data=user_input
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(SCHEMA, user_input),
            errors=errors,
        )
