"""Inizializzazione dell'integrazione AVE Cloud Smart Thermostat."""
import logging
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_EMAIL
from homeassistant.core import HomeAssistant

from .const import (
    CONF_PLANT_ID,
    CONF_PLANT_NAME,
    CONF_STEP,
    CONF_USERPARAM,
    DEFAULT_STEP,
    DOMAIN,
    PLATFORMS,
)
from .coordinator import AveThermostatCoordinator

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Configura AVE Cloud da una ConfigEntry."""
    coordinator = AveThermostatCoordinator(
        hass=hass,
        username=entry.data[CONF_EMAIL],
        userparam=entry.data[CONF_USERPARAM],
        plant_id=entry.data[CONF_PLANT_ID],
        plant_name=entry.data.get(CONF_PLANT_NAME, entry.data[CONF_PLANT_ID]),
        step=float(entry.data.get(CONF_STEP, DEFAULT_STEP)),
    )

    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator
    await coordinator.async_start()

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Scarica l'integrazione e chiude il WebSocket."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unload_ok:
        coordinator: AveThermostatCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_stop()
    return unload_ok
