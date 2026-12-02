"""Sensori automatici per Temperatura e Umidità del termostato AVE."""
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import AveThermostatCoordinator, AveThermostatDevice


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Configura i sensori per il termostato rilevato."""
    coordinator: AveThermostatCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _add_device(device: AveThermostatDevice) -> None:
        async_add_entities(
            [
                AveTemperatureSensor(device),
                AveHumiditySensor(device),
            ]
        )

    coordinator.register_platform_callback("sensor", _add_device)


class AveBaseSensor(SensorEntity):
    """Classe base per i sensori AVE."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, device: AveThermostatDevice) -> None:
        self._dev = device
        self._attr_device_info = device.device_info

    async def async_added_to_hass(self) -> None:
        self._dev.register_listener(self.async_write_ha_state)


class AveTemperatureSensor(AveBaseSensor):
    """Temperatura ambiente misurata."""

    _attr_name = "Temperatura"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, device: AveThermostatDevice) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_temperature"

    @property
    def native_value(self) -> float | None:
        return self._dev.current_temperature


class AveHumiditySensor(AveBaseSensor):
    """Umidità relativa misurata."""

    _attr_name = "Umidità"
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, device: AveThermostatDevice) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_humidity"

    @property
    def native_value(self) -> int | None:
        return self._dev.current_humidity
