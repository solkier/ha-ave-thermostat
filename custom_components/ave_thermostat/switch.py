"""Switch automatici per le funzioni del termostato AVE."""
from homeassistant.components.switch import SwitchEntity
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
        async_add_entities(
            [
                AveFlagSwitch(coordinator, device, "child_lock", "Blocco Bambini", "mdi:lock"),
                AveFlagSwitch(coordinator, device, "night_reduction", "Riduzione Notturna", "mdi:weather-night"),
                AveFlagSwitch(coordinator, device, "window_control", "Rilevamento Finestra", "mdi:window-open-variant"),
            ]
        )

    coordinator.register_platform_callback("switch", _add_device)


class AveFlagSwitch(SwitchEntity):
    _attr_has_entity_name = True

    def __init__(
        self,
        coordinator: AveThermostatCoordinator,
        device: AveThermostatDevice,
        flag_key: str,
        name: str,
        icon: str,
    ) -> None:
        self._coord = coordinator
        self._dev = device
        self._flag_key = flag_key
        self._attr_name = name
        self._attr_icon = icon
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_{flag_key}"
        self._attr_device_info = device.device_info

    async def async_added_to_hass(self) -> None:
        self._dev.register_listener(self.async_write_ha_state)

    @property
    def is_on(self) -> bool:
        return getattr(self._dev, self._flag_key)

    async def async_turn_on(self, **kwargs) -> None:
        await self._coord.send_program_flags(self._dev, **{self._flag_key: True})

    async def async_turn_off(self, **kwargs) -> None:
        await self._coord.send_program_flags(self._dev, **{self._flag_key: False})
