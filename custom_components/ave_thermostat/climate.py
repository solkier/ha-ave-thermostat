from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature

DOMAIN = "ave_thermostat"


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Configura l'entità climate principale."""
    coordinator = hass.data[DOMAIN]
    async_add_entities([AveClimateEntity(coordinator)])


class AveClimateEntity(ClimateEntity):
    """Termostato principale AVE DOMINA Smart IoT."""

    _attr_has_entity_name = True
    _attr_name = None  # Usa il nome principale del dispositivo
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.COOL, HVACMode.OFF]
    _attr_preset_modes = ["Manuale", "Automatico", "Assente"]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.PRESET_MODE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_min_temp = 5.0
    _attr_max_temp = 35.0

    def __init__(self, coordinator):
        self._coord = coordinator
        self._attr_unique_id = f"{coordinator.plant_id}_{coordinator.serial_prefix}_climate"
        self._attr_device_info = coordinator.device_info
        self._attr_target_temperature_step = coordinator.step

    async def async_added_to_hass(self):
        self._coord.register_listener(self.async_write_ha_state)

    @property
    def current_temperature(self):
        return self._coord.current_temperature

    @property
    def target_temperature(self):
        return self._coord.target_temperature

    @property
    def current_humidity(self):
        return self._coord.current_humidity

    @property
    def hvac_mode(self):
        if not self._coord.is_on:
            return HVACMode.OFF
        return HVACMode.COOL if self._coord.season == "Estate" else HVACMode.HEAT

    @property
    def preset_mode(self):
        return self._coord.function_mode

    async def async_set_temperature(self, **kwargs):
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is not None:
            await self._coord.send_setpoint(temp)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode):
        if hvac_mode == HVACMode.OFF:
            await self._coord.send_program_flags(is_on=False)
        elif hvac_mode == HVACMode.COOL:
            await self._coord.send_program_flags(is_on=True, season="Estate")
        else:
            await self._coord.send_program_flags(is_on=True, season="Inverno")

    async def async_set_preset_mode(self, preset_mode: str):
        await self._coord.send_mode_and_view(function_mode=preset_mode)

    async def async_turn_on(self):
        await self._coord.send_program_flags(is_on=True)

    async def async_turn_off(self):
        await self._coord.send_program_flags(is_on=False)
