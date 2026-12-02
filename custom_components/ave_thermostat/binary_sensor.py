"""Sensore binario automatico per stato finestra aperta."""
from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .coordinator import AveThermostatCoordinator, AveThermostatDevice


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    coordinator: AveThermostatCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _add_device(device: AveThermostatDevice) -> None:
        async_add_entities([AveWindowBinarySensor(device)])

    coordinator.register_platform_callback("binary_sensor", _add_device)


class AveWindowBinarySensor(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Finestra"
    _attr_device_class = BinarySensorDeviceClass.WINDOW

    def __init__(self, device: AveThermostatDevice) -> None:
        self._dev = device
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_window_open"
        self._attr_device_info = device.device_info

    async def async_added_to_hass(self) -> None:
        self._dev.register_listener(self.async_write_ha_state)

    @property
    def is_on(self) -> bool:
        return self._dev.window_open
