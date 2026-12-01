from homeassistant.components.select import SelectEntity
from homeassistant.helpers.entity import EntityCategory

DOMAIN = "ave_thermostat"


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Configura i selettori di configurazione del termostato AVE."""
    coord = hass.data[DOMAIN]
    async_add_entities(
        [
            AveSeasonSelect(coord),
            AveViewModeSelect(coord),
        ]
    )


class AveSeasonSelect(SelectEntity):
    """Selettore Stagione (Inverno / Estate)."""

    _attr_has_entity_name = True
    _attr_name = "Stagione"
    _attr_icon = "mdi:sun-snowflake-variant"
    _attr_options = ["Inverno", "Estate"]
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator):
        self._coord = coordinator
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_season"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def current_option(self) -> str:
        return self._coord.season

    async def async_select_option(self, option: str):
        await self._coord.send_program_flags(season=option)


class AveViewModeSelect(SelectEntity):
    """Selettore contenuto schermo standby (Spento / Umidità / Ora / Data)."""

    _attr_has_entity_name = True
    _attr_name = "Schermo Standby"
    _attr_icon = "mdi:monitor-dashboard"
    _attr_options = ["Spento", "Umidità", "Ora", "Data"]
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator):
        self._coord = coordinator
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_view_mode"
        self._attr_device_info = coordinator.device_info

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def current_option(self) -> str:
        return self._coord.view_mode

    async def async_select_option(self, option: str):
        await self._coord.send_mode_and_view(view_mode=option)

