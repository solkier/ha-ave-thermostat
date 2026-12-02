"""Config Flow per AVE Cloud Smart Thermostat."""
from __future__ import annotations

import logging
from typing import Any
import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import AveAuthError, AveCloudApiClient, AveConnectionError
from .const import (
    CONF_PLANT_ID,
    CONF_PLANT_NAME,
    CONF_STEP,
    CONF_USERPARAM,
    DEFAULT_STEP,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)


class AveThermostatConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Gestisce la configurazione guidata da UI di Home Assistant."""

    VERSION = 1

    def __init__(self) -> None:
        self._email: str = ""
        self._userparam: str = ""
        self._plants: list[dict] = []

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Primo step: inserimento email e password AVE Cloud."""
        errors: dict[str, str] = {}

        if user_input is not None:
            email = user_input[CONF_EMAIL].strip().lower()
            password = user_input[CONF_PASSWORD]
            session = async_get_clientsession(self.hass)
            client = AveCloudApiClient(session, email, password)

            try:
                await client.async_validate_login()
                plants = await client.async_get_iot_plants()
            except AveAuthError:
                errors["base"] = "invalid_auth"
            except AveConnectionError:
                errors["base"] = "cannot_connect"
            except Exception:
                _LOGGER.exception("Errore imprevisto durante il login AVE Cloud")
                errors["base"] = "unknown"
            else:
                if not plants:
                    errors["base"] = "no_iot_plants"
                else:
                    self._email = email
                    self._userparam = client.userparam
                    self._plants = plants

                    if len(plants) == 1:
                        return await self._create_plant_entry(plants[0])
                    return await self.async_step_select_plant()

        schema = vol.Schema(
            {
                vol.Required(CONF_EMAIL): str,
                vol.Required(CONF_PASSWORD): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_select_plant(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        """Secondo step (solo se l'account ha più impianti IoT)."""
        if user_input is not None:
            selected_id = user_input[CONF_PLANT_ID]
            plant = next(p for p in self._plants if p["plant_id"] == selected_id)
            return await self._create_plant_entry(plant)

        options = {
            p["plant_id"]: f"{p['plant_name']} ({p['plant_id']})"
            for p in self._plants
        }
        schema = vol.Schema({vol.Required(CONF_PLANT_ID): vol.In(options)})
        return self.async_show_form(step_id="select_plant", data_schema=schema)

    async def _create_plant_entry(self, plant: dict) -> FlowResult:
        """Crea la ConfigEntry univoca per l'impianto selezionato."""
        plant_id = plant["plant_id"]
        plant_name = plant["plant_name"]

        await self.async_set_unique_id(f"{self._email}_{plant_id}")
        self._abort_if_unique_id_configured()

        return self.async_create_entry(
            title=f"AVE Cloud - {plant_name}",
            data={
                CONF_EMAIL: self._email,
                CONF_USERPARAM: self._userparam,
                CONF_PLANT_ID: plant_id,
                CONF_PLANT_NAME: plant_name,
                CONF_STEP: DEFAULT_STEP,
            },
        )

