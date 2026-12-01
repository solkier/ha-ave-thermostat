import logging
from homeassistant.core import HomeAssistant
from homeassistant.helpers.discovery import async_load_platform

_LOGGER = logging.getLogger(__name__)
DOMAIN = "ave_thermostat"


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Inizializza l'integrazione AVE Thermostat."""
    conf = config.get(DOMAIN)
    if conf is None:
        return True

    hass.data[DOMAIN] = conf
    hass.async_create_task(
        async_load_platform(hass, "climate", DOMAIN, {}, config)
    )
    return True
