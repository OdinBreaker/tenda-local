"""Polls the main router."""

from __future__ import annotations

from datetime import timedelta
import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import Mesh, TendaApi, TendaAuthError, TendaError
from .const import DOMAIN, MAX_BACKOFF_SECONDS, SCAN_SECONDS

_LOGGER = logging.getLogger(__name__)

type TendaEntry = ConfigEntry[TendaCoordinator]


class TendaCoordinator(DataUpdateCoordinator[Mesh]):
    """Reads the mesh every minute, slowing down while it doesn't answer."""

    def __init__(self, hass: HomeAssistant, entry: TendaEntry, api: TendaApi) -> None:
        super().__init__(hass, _LOGGER, config_entry=entry, name=DOMAIN, update_interval=timedelta(seconds=SCAN_SECONDS))
        self.api = api
        self._misses = 0

    async def _async_update_data(self) -> Mesh:
        try:
            data = await self.api.fetch()
        except TendaAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except TendaError as err:
            self._misses += 1
            self.update_interval = timedelta(seconds=min(SCAN_SECONDS * 2**self._misses, MAX_BACKOFF_SECONDS))
            raise UpdateFailed(str(err)) from err
        self._misses = 0
        self.update_interval = timedelta(seconds=SCAN_SECONDS)
        return data
