"""Select automatico per la visualizzazione display in standby."""
from homeassistant.components.select import SelectEntity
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
        async_add_entities([AveDisplaySelect(coordinator, device)])

    coordinator.register_platform_callback("select", _add_device)


class AveDisplaySelect(SelectEntity):
    _attr_has_entity_name = True
    _attr_name = "Display Standby"
    _attr_icon = "mdi:monitor-eye"
    _attr_options = ["Spento", "Umidità", "Ora", "Data"]

    def __init__(
        self, coordinator: AveThermostatCoordinator, device: AveThermostatDevice
    ) -> None:
        self._coord = coordinator
        self._dev = device
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_view_mode"
        self._attr_device_info = device.device_info

    async def async_added_to_hass(self) -> None:
        self._dev.register_listener(self.async_write_ha_state)

    @property
    def current_option(self) -> str:
        return self._dev.view_mode

    async def async_select_option(self, option: str) -> None:
        await self._coord.send_mode_and_view(self._dev, view_mode=option)
