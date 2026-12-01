from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.helpers.entity import EntityCategory

DOMAIN = "ave_thermostat"


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Configura il sensore binario finestra aperta."""
    coord = hass.data[DOMAIN]
    async_add_entities([AveWindowBinarySensor(coord)])


class AveWindowBinarySensor(BinarySensorEntity):
    """Stato rilevamento finestra aperta."""

    _attr_has_entity_name = True
    _attr_name = "Finestra"
    _attr_device_class = BinarySensorDeviceClass.WINDOW
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator):
        self._coord = coordinator
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_window"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def is_on(self) -> bool:
        return self._coord.window_open

