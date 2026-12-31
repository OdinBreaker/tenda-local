"""Setup, password renewal and the 'allow changes' switch."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.const import CONF_HOST, CONF_PASSWORD
from homeassistant.core import callback
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType

from .api import TendaApi, TendaAuthError, TendaError, TendaLockedError
from .const import CONF_ALLOW_CHANGES, DOMAIN

SECRET = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


async def _try(host: str, password: str) -> str | None:
    api = TendaApi(host, password)
    try:
        await api.fetch()
    except TendaAuthError:
        return "invalid_auth"
    except TendaLockedError:
        return "locked"
    except TendaError:
        return "cannot_connect"
    finally:
        await api.close()
    return None


class TendaLocalFlow(ConfigFlow, domain=DOMAIN):
    """Asks for the router's address and password."""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_HOST].strip())
            self._abort_if_unique_id_configured()
            error = await _try(user_input[CONF_HOST], user_input[CONF_PASSWORD])
            if not error:
                return self.async_create_entry(title="Tenda mesh", data=user_input, options={CONF_ALLOW_CHANGES: False})
            errors["base"] = error
        schema = vol.Schema({vol.Required(CONF_HOST, default="192.168.0.1"): str, vol.Required(CONF_PASSWORD): SECRET})
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(self, entry_data: dict[str, Any]) -> ConfigFlowResult:
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors, entry = {}, self._get_reauth_entry()
        if user_input is not None:
            error = await _try(entry.data[CONF_HOST], user_input[CONF_PASSWORD])
            if not error:
                return self.async_update_reload_and_abort(entry, data_updates=user_input)
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=vol.Schema({vol.Required(CONF_PASSWORD): SECRET}), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> TendaLocalOptions:
        return TendaLocalOptions()


class TendaLocalOptions(OptionsFlowWithReload):
    """One switch: may Home Assistant change the router?"""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        on = self.config_entry.options.get(CONF_ALLOW_CHANGES, False)
        return self.async_show_form(
            step_id="init", data_schema=vol.Schema({vol.Required(CONF_ALLOW_CHANGES, default=on): bool})
        )
