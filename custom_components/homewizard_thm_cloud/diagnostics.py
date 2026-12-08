"""Diagnostics: shows the raw cloud data so field names can be checked."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.core import HomeAssistant

from . import HomeWizardTHMConfigEntry

TO_REDACT = {CONF_EMAIL, CONF_PASSWORD, "token", "access_token", "serial", "mac", "wifi_ssid"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: HomeWizardTHMConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    data = entry.runtime_data
    return {
        "entry": async_redact_data(dict(entry.data), TO_REDACT),
        "cloud_connected": data.connected,
        "devices": [
            {
                "device_id": d.device_id,
                "name": d.name,
                "type": d.type,
                "location": d.location_name,
                "raw": async_redact_data(d.raw, TO_REDACT),
                "last_update": (
                    data.last_update[d.device_id].isoformat()
                    if d.device_id in data.last_update
                    else None
                ),
                "message": async_redact_data(data.states.get(d.device_id) or {}, TO_REDACT),
            }
            for d in data.devices
        ],
    }
