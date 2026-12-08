"""Sensors for the HomeWizard Temperature Humidity Meter."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import HomeWizardTHMConfigEntry, HomeWizardTHMData
from .api import CloudDevice
from .const import (
    DOMAIN,
    KEY_BATTERY,
    KEY_HUMIDITY,
    KEY_TEMPERATURE,
    MANUFACTURER,
    MODEL,
    STALE_AFTER,
)


def _num(state: dict[str, Any], key: str) -> float | None:
    value = state.get(key)
    if value is None or isinstance(value, bool):
        return None
    try:
        return round(float(value), 1)
    except (TypeError, ValueError):
        return None


def _text(state: dict[str, Any], key: str) -> str | None:
    value = state.get(key)
    return None if value is None else str(value)


@dataclass(frozen=True, kw_only=True)
class THMSensorDescription(SensorEntityDescription):
    """Describes a sensor of the meter."""

    value_fn: Callable[[dict[str, Any]], Any]
    always_available: bool = False


SENSORS: tuple[THMSensorDescription, ...] = (
    THMSensorDescription(
        key="temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda s: _num(s, KEY_TEMPERATURE),
    ),
    THMSensorDescription(
        key="humidity",
        device_class=SensorDeviceClass.HUMIDITY,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda s: _num(s, KEY_HUMIDITY),
    ),
    THMSensorDescription(
        key="battery_level",
        translation_key="battery_level",
        entity_category=EntityCategory.DIAGNOSTIC,
        icon="mdi:battery",
        value_fn=lambda s: _text(s, KEY_BATTERY),
    ),
    THMSensorDescription(
        key="last_update",
        translation_key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda s: None,  # filled from the update time, see below
        always_available=True,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: HomeWizardTHMConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    data = entry.runtime_data
    async_add_entities(
        THMSensor(entry.entry_id, data, device, description)
        for device in data.devices
        for description in SENSORS
    )


class THMSensor(SensorEntity):
    """One value of a Temperature Humidity Meter."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    entity_description: THMSensorDescription

    def __init__(
        self,
        entry_id: str,
        data: HomeWizardTHMData,
        device: CloudDevice,
        description: THMSensorDescription,
    ) -> None:
        self.entity_description = description
        self._entry_id = entry_id
        self._data = data
        self._device_id = device.device_id
        self._attr_unique_id = f"{device.device_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, device.device_id)},
            name=device.name,
            manufacturer=MANUFACTURER,
            model=MODEL,
            suggested_area=None,
        )

    async def async_added_to_hass(self) -> None:
        """Listen for updates."""
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, self._data.signal(self._entry_id), self._handle_update
            )
        )

    @callback
    def _handle_update(self, device_id: str | None) -> None:
        if device_id is None or device_id == self._device_id:
            self.async_write_ha_state()

    @property
    def _state(self) -> dict[str, Any] | None:
        message = self._data.states.get(self._device_id)
        if not message:
            return None
        state = message.get("state")
        return state if isinstance(state, dict) else None

    @property
    def _last_update(self) -> datetime | None:
        return self._data.last_update.get(self._device_id)

    @property
    def available(self) -> bool:
        """Available while the data is fresh enough."""
        if self.entity_description.always_available:
            return True
        last = self._last_update
        if last is None or self._state is None:
            return False
        return dt_util.utcnow() - last < timedelta(seconds=STALE_AFTER)

    @property
    def native_value(self) -> Any:
        """Current value."""
        if self.entity_description.key == "last_update":
            return self._last_update
        state = self._state
        if state is None:
            return None
        return self.entity_description.value_fn(state)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Show the cloud connection state on the last-update sensor."""
        if self.entity_description.key != "last_update":
            return None
        message = self._data.states.get(self._device_id) or {}
        return {
            "cloud_connected": self._data.connected,
            "online": message.get("online"),
        }
