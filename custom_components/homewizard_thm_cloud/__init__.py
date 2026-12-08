"""HomeWizard Temperature Humidity Meter via the HomeWizard cloud."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD, Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .api import CloudDevice, HomeWizardAuthError, HomeWizardCloudClient, HomeWizardCloudError
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.SENSOR]


@dataclass
class HomeWizardTHMData:
    """Runtime data for one HomeWizard account."""

    client: HomeWizardCloudClient
    devices: list[CloudDevice]
    states: dict[str, dict[str, Any]] = field(default_factory=dict)
    last_update: dict[str, datetime] = field(default_factory=dict)
    connected: bool = False
    task: asyncio.Task | None = None

    def signal(self, entry_id: str) -> str:
        """Dispatcher signal for updates of this entry."""
        return f"{DOMAIN}_{entry_id}_update"


type HomeWizardTHMConfigEntry = ConfigEntry[HomeWizardTHMData]


async def async_setup_entry(hass: HomeAssistant, entry: HomeWizardTHMConfigEntry) -> bool:
    """Set up the integration from a config entry."""
    client = HomeWizardCloudClient(
        async_get_clientsession(hass), entry.data[CONF_EMAIL], entry.data[CONF_PASSWORD]
    )
    try:
        await client.async_authenticate()
        devices = await client.async_get_devices()
    except HomeWizardAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except HomeWizardCloudError as err:
        raise ConfigEntryNotReady(str(err)) from err

    if not devices:
        _LOGGER.warning(
            "No Temperature Humidity Meters found in this HomeWizard account. "
            "Add them in the HomeWizard app and reload the integration"
        )

    data = HomeWizardTHMData(client=client, devices=devices)
    entry.runtime_data = data

    @callback
    def _on_update(device_id: str, message: dict[str, Any]) -> None:
        data.states[device_id] = message
        data.last_update[device_id] = dt_util.utcnow()
        async_dispatcher_send(hass, data.signal(entry.entry_id), device_id)

    @callback
    def _on_connection(connected: bool) -> None:
        if data.connected == connected:
            return
        data.connected = connected
        _LOGGER.debug("HomeWizard cloud connection: %s", "up" if connected else "down")
        async_dispatcher_send(hass, data.signal(entry.entry_id), None)

    async def _runner() -> None:
        try:
            await client.async_run([d.device_id for d in devices], _on_update, _on_connection)
        except HomeWizardAuthError:
            _LOGGER.warning("HomeWizard account no longer accepted, please sign in again")
            entry.async_start_reauth(hass)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    if devices:
        data.task = entry.async_create_background_task(
            hass, _runner(), f"{DOMAIN}_{entry.entry_id}_websocket"
        )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: HomeWizardTHMConfigEntry) -> bool:
    """Unload a config entry."""
    data = entry.runtime_data
    if data.task is not None:
        data.task.cancel()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
