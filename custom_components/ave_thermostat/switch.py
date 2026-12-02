"""Switch Blocco bambini per il termostato AVE con ripristino stato."""
from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN
from .coordinator import AveThermostatCoordinator, AveThermostatDevice


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Configura lo switch Blocco bambini."""
    coordinator: AveThermostatCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _add_device(device: AveThermostatDevice) -> None:
        async_add_entities([AveChildLockSwitch(coordinator, device)])

    coordinator.register_platform_callback("switch", _add_device)


class AveChildLockSwitch(SwitchEntity, RestoreEntity):
    """Blocco tasti locale sul termostato (child lock)."""

    _attr_has_entity_name = True
    _attr_name = "Blocco bambini"
    _attr_icon = "mdi:lock"

    def __init__(
        self, coordinator: AveThermostatCoordinator, device: AveThermostatDevice
    ) -> None:
        self._coord = coordinator
        self._dev = device
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_child_lock"
        self._attr_device_info = device.device_info

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None:
            self._dev.child_lock = last_state.state == STATE_ON
            if self._dev.child_lock:
                self._dev.flags_byte |= 0x02
            else:
                self._dev.flags_byte &= ~0x02
        self._dev.register_listener(self.async_write_ha_state)

    @property
    def is_on(self) -> bool:
        return self._dev.child_lock

    async def async_turn_on(self, **kwargs) -> None:
        await self._coord.send_program_flags(self._dev, child_lock=True)

    async def async_turn_off(self, **kwargs) -> None:
        await self._coord.send_program_flags(self._dev, child_lock=False)
