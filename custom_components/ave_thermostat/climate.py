"""Entità Climate automatica con ripristino stato al riavvio."""
from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_TEMPERATURE, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import DOMAIN
from .coordinator import AveThermostatCoordinator, AveThermostatDevice


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Configura l'entità climate per il termostato rilevato."""
    coordinator: AveThermostatCoordinator = hass.data[DOMAIN][entry.entry_id]

    def _add_device(device: AveThermostatDevice) -> None:
        async_add_entities([AveClimateEntity(coordinator, device)])

    coordinator.register_platform_callback("climate", _add_device)


class AveClimateEntity(ClimateEntity, RestoreEntity):
    """Termostato principale AVE DOMINA Smart IoT."""

    _attr_has_entity_name = True
    _attr_name = None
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

    def __init__(
        self, coordinator: AveThermostatCoordinator, device: AveThermostatDevice
    ) -> None:
        self._coord = coordinator
        self._dev = device
        self._attr_unique_id = f"{device.plant_id}_{device.device_id}_climate"
        self._attr_device_info = device.device_info
        self._attr_target_temperature_step = coordinator.step

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        if last_state is not None:
            if last_state.state == HVACMode.OFF:
                self._dev.is_on = False
                self._dev.flags_byte |= 0x04
            elif last_state.state in (HVACMode.HEAT, HVACMode.COOL):
                self._dev.is_on = True
                self._dev.flags_byte &= ~0x04
                self._dev.season = (
                    "Estate" if last_state.state == HVACMode.COOL else "Inverno"
                )
            if (
                preset := last_state.attributes.get("preset_mode")
            ) in self._attr_preset_modes:
                self._dev.function_mode = preset
        self._dev.register_listener(self.async_write_ha_state)
        self.async_write_ha_state()

    @property
    def current_temperature(self) -> float | None:
        return self._dev.current_temperature

    @property
    def target_temperature(self) -> float | None:
        return self._dev.target_temperature

    @property
    def current_humidity(self) -> int | None:
        return self._dev.current_humidity

    @property
    def hvac_mode(self) -> HVACMode:
        if not self._dev.is_on:
            return HVACMode.OFF
        return HVACMode.COOL if self._dev.season == "Estate" else HVACMode.HEAT

    @property
    def preset_mode(self) -> str:
        return self._dev.function_mode

    async def async_set_temperature(self, **kwargs) -> None:
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is not None:
            await self._coord.send_setpoint(self._dev, temp)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        if hvac_mode == HVACMode.OFF:
            await self._coord.send_program_flags(self._dev, is_on=False)
        elif hvac_mode == HVACMode.COOL:
            await self._coord.send_program_flags(
                self._dev, is_on=True, season="Estate"
            )
        else:
            await self._coord.send_program_flags(
                self._dev, is_on=True, season="Inverno"
            )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        await self._coord.send_mode_and_view(self._dev, function_mode=preset_mode)

    async def async_turn_on(self) -> None:
        await self._coord.send_program_flags(self._dev, is_on=True)

    async def async_turn_off(self) -> None:
        await self._coord.send_program_flags(self._dev, is_on=False)
