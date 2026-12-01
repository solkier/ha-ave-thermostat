import logging
from homeassistant.core import HomeAssistant
from homeassistant.helpers.discovery import async_load_platform

from .coordinator import AveThermostatCoordinator

_LOGGER = logging.getLogger(__name__)
DOMAIN = "ave_thermostat"
PLATFORMS = ["climate", "switch", "select", "sensor", "binary_sensor"]


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Inizializza l'integrazione AVE Thermostat e il coordinatore WebSocket unico."""
    conf = config.get(DOMAIN)
    if conf is None:
        return True

    coordinator = AveThermostatCoordinator(
        hass=hass,
        username=conf["username"],
        userparam=conf["userparam"],
        plant_id=conf["plant_id"],
        serial_prefix=conf.get("serial", "10090101C06300"),
        step=float(conf.get("step", 0.1)),
    )
    hass.data[DOMAIN] = coordinator
    await coordinator.async_start()

    for platform in PLATFORMS:
        hass.async_create_task(
            async_load_platform(hass, platform, DOMAIN, {}, config)
        )

    return True
