from homeassistant.components.switch import SwitchEntity
from homeassistant.helpers.entity import EntityCategory

DOMAIN = "ave_thermostat"


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Configura gli interruttori di configurazione del termostato AVE."""
    coord = hass.data[DOMAIN]
    async_add_entities(
        [
            AveConfigSwitch(coord, "child_lock", "Blocco Bambino", "mdi:lock"),
            AveConfigSwitch(coord, "night_reduction", "Riduzione Notturna", "mdi:weather-night"),
            AveConfigSwitch(coord, "window_control", "Rilevamento Finestra Aperta", "mdi:window-open-variant"),
        ]
    )


class AveConfigSwitch(SwitchEntity):
    """Interruttore per le impostazioni del termostato AVE."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, key: str, name: str, icon: str):
        self._coord = coordinator
        self._key = key
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_{key}"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def is_on(self) -> bool:
        return getattr(self._coord, self._key, False)

    async def async_turn_on(self, **kwargs):
        await self._coord.send_program_flags(**{self._key: True})

    async def async_turn_off(self, **kwargs):
        await self._coord.send_program_flags(**{self._key: False})

