"""Flatastic integration for Home Assistant."""
from __future__ import annotations

import asyncio
import logging
from datetime import timedelta

import homeassistant.helpers.config_validation as cv
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import PlatformNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .flatastic_api import FlatasticApiError, FlatasticDataFetcher

DOMAIN = "flatastic"
SCAN_INTERVAL = timedelta(minutes=1)

_LOGGER = logging.getLogger(__name__)

# Configuration lives under the sensor:/todo: platforms, not under flatastic:
CONFIG_SCHEMA = cv.platform_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    return True


class FlatasticCoordinator(DataUpdateCoordinator[None]):
    """Polls the Flatastic API once for all entities sharing an API key."""

    def __init__(self, hass: HomeAssistant, api_key: str) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=SCAN_INTERVAL)
        self.fetcher = FlatasticDataFetcher(api_key, async_get_clientsession(hass))

    async def _async_update_data(self) -> None:
        try:
            await self.fetcher.update_all()
        except FlatasticApiError as err:
            raise UpdateFailed(str(err)) from err


async def async_get_coordinator(hass: HomeAssistant, api_key: str) -> FlatasticCoordinator:
    """Return the shared coordinator for this API key, creating it on first use.

    The sensor and todo platforms are set up concurrently, so creation is
    guarded by a lock to avoid two coordinators polling the same account.
    """
    data = hass.data.setdefault(DOMAIN, {"lock": asyncio.Lock(), "coordinators": {}})
    async with data["lock"]:
        coordinator = data["coordinators"].get(api_key)
        if coordinator is None:
            coordinator = FlatasticCoordinator(hass, api_key)
            data["coordinators"][api_key] = coordinator
        if not coordinator.fetcher.loaded or not coordinator.last_update_success:
            await coordinator.async_refresh()
    if not coordinator.last_update_success:
        raise PlatformNotReady("Could not fetch data from Flatastic")
    return coordinator
