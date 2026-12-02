"""Sensori automatici per ogni termostato AVE rilevato."""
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
    coordinator: AveThermostatCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _add_device(device: AveThermostatDevice) -> None:
        async_add_entities(
            [
                AveTempSensor(device),
                AveHumiditySensor(device),
                AveCpuTempSensor(device),
            ]
        )

    coordinator.register_platform_callback("sensor", _add_device)


class _BaseAveSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, device: AveThermostatDevice) -> None:
        self._dev = device
        self._attr_device_info = device.device_info

    async def async_added_to_hass(self) -> None:
        self._dev.register_listener(self.async_write_ha_state)


class AveTempSensor(_BaseAveSensor):
    _attr_name = "Temperatura"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, device: AveThermostatDevice) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_temp"

    @property
    def native_value(self):
        return self._dev.current_temperature


class AveHumiditySensor(_BaseAveSensor):
    _attr_name = "Umidità"
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, device: AveThermostatDevice) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_humidity"

    @property
    def native_value(self):
        return self._dev.current_humidity


class AveCpuTempSensor(_BaseAveSensor):
    _attr_name = "Temperatura CPU"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_entity_registry_enabled_default = False

    def __init__(self, device: AveThermostatDevice) -> None:
        super().__init__(device)
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_cpu_temp"

    @property
    def native_value(self):
        return self._dev.cpu_temperature
