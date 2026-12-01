from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfTemperature
from homeassistant.helpers.entity import EntityCategory

DOMAIN = "ave_thermostat"


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Configura i sensori del termostato AVE."""
    coord = hass.data[DOMAIN]
    async_add_entities(
        [
            AveTemperatureSensor(coord),
            AveHumiditySensor(coord),
            AveCpuTempSensor(coord),
        ]
    )


class AveTemperatureSensor(SensorEntity):
    """Sensore Temperatura ambiente."""

    _attr_has_entity_name = True
    _attr_name = "Temperatura"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS

    def __init__(self, coordinator):
        self._coord = coordinator
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_temp"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def native_value(self):
        return self._coord.current_temperature


class AveHumiditySensor(SensorEntity):
    """Sensore Umidità relativa."""

    _attr_has_entity_name = True
    _attr_name = "Umidità"
    _attr_device_class = SensorDeviceClass.HUMIDITY
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE

    def __init__(self, coordinator):
        self._coord = coordinator
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_hum"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def native_value(self):
        return self._coord.current_humidity


class AveCpuTempSensor(SensorEntity):
    """Sensore diagnostico temperatura CPU interna."""

    _attr_has_entity_name = True
    _attr_name = "Temperatura CPU"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        self._coord = coordinator
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_cpu"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def native_value(self):
        return self._coord.cpu_temperature

