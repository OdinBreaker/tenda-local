"""Tenda Local: the mesh, its devices and address reservations, without the cloud."""

from __future__ import annotations

import voluptuous as vol

from homeassistant.const import CONF_HOST, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .api import TendaApi, TendaAuthError, TendaError, TendaRequestError, with_reservation, without_reservation
from .const import CONF_ALLOW_CHANGES, DOMAIN
from .coordinator import TendaCoordinator, TendaEntry

PLATFORMS = [Platform.BINARY_SENSOR, Platform.SENSOR]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions."""

    def coordinator() -> TendaCoordinator:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError("Tenda Local isn't connected to the router")
        if not entries[0].options.get(CONF_ALLOW_CHANGES):
            raise ServiceValidationError("Changes are switched off. Turn on 'Allow changes' in Tenda Local's settings")
        return entries[0].runtime_data

    async def guarded(work):
        try:
            return await work
        except TendaRequestError as err:
            raise ServiceValidationError(str(err)) from err
        except (TendaError, TendaAuthError) as err:
            raise HomeAssistantError(str(err)) from err

    async def add(call: ServiceCall) -> ServiceResponse:
        c = coordinator()
        mesh = await guarded(
            c.api.change_reservations(
                lambda m: with_reservation(m, call.data["mac"], call.data["ip"], call.data.get("name"))
            )
        )
        c.async_set_updated_data(mesh)
        return {"reservations": mesh.reservations}

    async def remove(call: ServiceCall) -> ServiceResponse:
        c = coordinator()
        mesh = await guarded(c.api.change_reservations(lambda m: without_reservation(m, call.data["mac"])))
        c.async_set_updated_data(mesh)
        return {"reservations": mesh.reservations}

    async def restart(call: ServiceCall) -> None:
        c = coordinator()
        wanted = call.data["router"].strip().lower()
        found = [n for n in c.data.nodes.values() if wanted in (n.name.lower(), n.sn.lower())]
        if len(found) != 1:
            names = ", ".join(sorted(n.name for n in c.data.nodes.values()))
            raise ServiceValidationError(f"Which router? The names are: {names}")
        await guarded(c.api.restart(found[0]))

    optional = SupportsResponse.OPTIONAL
    hass.services.async_register(
        DOMAIN,
        "add_reservation",
        add,
        vol.Schema({vol.Required("mac"): cv.string, vol.Required("ip"): cv.string, vol.Optional("name"): cv.string}),
        optional,
    )
    hass.services.async_register(
        DOMAIN, "remove_reservation", remove, vol.Schema({vol.Required("mac"): cv.string}), optional
    )
    hass.services.async_register(DOMAIN, "restart_router", restart, vol.Schema({vol.Required("router"): cv.string}))
    return True


async def async_setup_entry(hass: HomeAssistant, entry: TendaEntry) -> bool:
    """Connect to the router."""
    api = TendaApi(entry.data[CONF_HOST], entry.data[CONF_PASSWORD])
    entry.async_on_unload(api.close)
    entry.runtime_data = TendaCoordinator(hass, entry, api)
    await entry.runtime_data.async_config_entry_first_refresh()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: TendaEntry) -> bool:
    """Disconnect."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
