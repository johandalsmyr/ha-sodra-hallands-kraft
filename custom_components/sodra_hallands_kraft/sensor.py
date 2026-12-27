"""Sensors for Södra Hallands Kraft."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import EntityCategory, UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import BASE_URL, DOMAIN
from .coordinator import ShkConfigEntry, ShkCoordinator, ShkData


@dataclass(frozen=True, kw_only=True)
class ShkSensorDescription(SensorEntityDescription):
    """Describes a sensor."""

    value: Callable[[ShkData], float | datetime | None]
    attributes: Callable[[ShkData], dict[str, Any]] | None = None


# No state class: the values arrive a day late, so statistics made from the
# sensors would land on the wrong day. The coordinator imports correct ones.
SENSORS = (
    ShkSensorDescription(
        key="latest_day",
        translation_key="latest_day",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda data: data.latest_day_kwh,
        attributes=lambda data: {"date": data.latest_day.isoformat() if data.latest_day else None},
    ),
    ShkSensorDescription(
        key="month",
        translation_key="month",
        device_class=SensorDeviceClass.ENERGY,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=1,
        value=lambda data: data.month_kwh,
    ),
    ShkSensorDescription(
        key="data_until",
        translation_key="data_until",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        value=lambda data: data.data_until,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ShkConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    async_add_entities(ShkSensor(entry.runtime_data, description) for description in SENSORS)


class ShkSensor(CoordinatorEntity[ShkCoordinator], SensorEntity):
    """A value from the portal."""

    _attr_has_entity_name = True
    entity_description: ShkSensorDescription

    def __init__(self, coordinator: ShkCoordinator, description: ShkSensorDescription) -> None:
        """Set up the sensor."""
        super().__init__(coordinator)
        self.entity_description = description
        site = coordinator.data.site
        self._attr_unique_id = f"{site.meter_id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, site.meter_id)},
            entry_type=DeviceEntryType.SERVICE,
            manufacturer="Södra Hallands Kraft",
            name=site.name,
            configuration_url=BASE_URL,
        )

    @property
    def native_value(self) -> float | datetime | None:
        """Return the value."""
        return self.entity_description.value(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra details."""
        if self.entity_description.attributes is None:
            return None
        return self.entity_description.attributes(self.coordinator.data)
