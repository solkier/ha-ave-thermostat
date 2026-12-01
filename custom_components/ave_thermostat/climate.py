import asyncio
import base64
import logging
import aiohttp
import voluptuous as vol

from homeassistant.components.climate import (
    ClimateEntity,
    ClimateEntityFeature,
    HVACMode,
    PLATFORM_SCHEMA,
)
from homeassistant.const import (
    ATTR_TEMPERATURE,
    CONF_USERNAME,
    UnitOfTemperature,
)
import homeassistant.helpers.config_validation as cv

_LOGGER = logging.getLogger(__name__)

CONF_USERPARAM = "userparam"
CONF_PLANT_ID = "plant_id"
CONF_SERIAL = "serial"
CONF_STEP = "step"

AVE_URL = "https://ave.it"
WS_URL = "wss://avecloud.ave.it/WebSocketService"

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_USERNAME): cv.string,
        vol.Required(CONF_USERPARAM): cv.string,
        vol.Required(CONF_PLANT_ID): cv.string,
        vol.Optional(CONF_SERIAL, default="10090101C06300"): cv.string,
        vol.Optional(CONF_STEP, default=0.1): vol.Coerce(float),
    }
)


def calc_ave_checksum(frame_with_stx_etx: bytes) -> bytes:
    """Calcola il checksum esatto AVE (0xFF ^ XOR di tutti i byte da STX a ETX)."""
    xor_val = 0
    for b in frame_with_stx_etx:
        xor_val ^= b
    csum = 0xFF ^ xor_val
    return f"{csum:02X}".encode("ascii")


def build_ave_frame(payload: bytes) -> bytes:
    """Costruisce un pacchetto AVE completo con STX, ETX, Checksum ed EOT."""
    raw = b"\x02" + payload + b"\x03"
    return raw + calc_ave_checksum(raw) + b"\x04"


async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Configura l'entità climate AVE."""
    from . import DOMAIN
    conf = hass.data.get(DOMAIN, config)
    thermostat = AveCloudThermostat(
        hass,
        conf[CONF_USERNAME],
        conf[CONF_USERPARAM],
        conf[CONF_PLANT_ID],
        conf.get(CONF_SERIAL, "10090101C06300"),
        conf.get(CONF_STEP, 0.1),
    )
    async_add_entities([thermostat], update_before_add=False)


class AveCloudThermostat(ClimateEntity):
    """Termostato AVE Cloud Smart IoT."""

    _attr_has_entity_name = True
    _attr_name = "Termostato Salotto AVE"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )
    _attr_min_temp = 5.0
    _attr_max_temp = 35.0

    def __init__(
        self,
        hass,
        username: str,
        userparam: str,
        plant_id: str,
        serial_prefix: str,
        step: float,
    ):
        self.hass = hass
        self._username = username
        self._userparam = userparam
        self._plant_id = plant_id
        self._serial_prefix = serial_prefix
        self._attr_target_temperature_step = step
        self._attr_unique_id = f"ave_cloud_{plant_id}_{serial_prefix}"
        self._attr_current_temperature = None
        self._attr_target_temperature = None
        self._attr_hvac_mode = HVACMode.HEAT
        self._ws = None
        self._session = None
        self._task = None

    async def async_added_to_hass(self):
        """Avvia la connessione WebSocket in background."""
        self._task = self.hass.async_create_background_task(
            self._ws_loop(), name="ave_cloud_ws_loop"
        )

    async def async_will_remove_from_hass(self):
        """Chiude le risorse alla rimozione."""
        if self._task:
            self._task.cancel()
        if self._ws:
            await self._ws.close()
        if self._session:
            await self._session.close()

    async def _ws_loop(self):
        """Mantiene aperta la connessione WebSocket con riconnessione automatica."""
        system_id_b64 = base64.b64encode(self._plant_id.encode("ascii")).decode("ascii")
        headers = {
            "User-Agent": "Mozilla/5.0",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": AVE_URL,
            "Referer": f"{AVE_URL}/sinottico2.0/UI/listImpianti.php",
        }
        cookies = {
            "username": self._username,
            "userparam": self._userparam,
            "systemId": system_id_b64,
            "IOT_selectedGUI": "legacy",
        }

        while True:
            try:
                self._session = aiohttp.ClientSession(headers=headers, cookies=cookies)
                await self._session.post(
                    f"{AVE_URL}/Main",
                    data={"operation": "getSystem", "id_impianto": self._plant_id},
                )
                async with self._session.ws_connect(WS_URL, origin=AVE_URL) as ws:
                    self._ws = ws
                    _LOGGER.info("Connesso a AVE Cloud WebSocket per impianto %s", self._plant_id)

                    sub_frame = build_ave_frame(b"ABM 10090101C06300C3FA08")
                    await ws.send_bytes(sub_frame)

                    async for msg in ws:
                        if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                            raw = msg.data if isinstance(msg.data, bytes) else msg.data.encode()
                            self._parse_message(raw)
            except asyncio.CancelledError:
                break
            except Exception as err:
                _LOGGER.warning("Connessione AVE Cloud persa (%s), riconnessione tra 15s...", err)
                self._ws = None
                await asyncio.sleep(15)
            finally:
                if self._session and not self._session.closed:
                    await self._session.close()

    def _parse_message(self, raw: bytes):
        """Decodifica i messaggi ricevuti da AVE Cloud."""
        if b"PING" in raw and self._ws:
            pong = build_ave_frame(b"PONG")
            self.hass.async_create_task(self._ws.send_bytes(pong))
            return

        if b"abm\x1d" not in raw:
            return

        try:
            clean = raw.strip(b"\x02\x04").split(b"\x03")[0]
            parts = clean.split(b"\x1d")
            if len(parts) < 3:
                return

            hex_data = parts[2].decode("ascii")
            updated = False

            if hex_data.startswith("B809FF01") and len(hex_data) >= 16:
                ambient_hex = hex_data[12:16]
                val = int(ambient_hex, 16) / 10.0
                if 0.0 <= val <= 50.0:
                    self._attr_current_temperature = val
                    updated = True

            elif hex_data.startswith("78180101") and len(hex_data) >= 48:
                target_hex = hex_data[42:46]
                val = int(target_hex, 16) / 10.0
                if 5.0 <= val <= 40.0:
                    self._attr_target_temperature = val
                    updated = True

            elif hex_data.startswith("68190101") and len(hex_data) >= 52:
                mode_byte = hex_data[-2:]
                if mode_byte == "AB":
                    self._attr_hvac_mode = HVACMode.OFF
                    updated = True
                elif mode_byte in ("0B", "07"):
                    self._attr_hvac_mode = HVACMode.HEAT
                    updated = True

            if updated:
                self.async_write_ha_state()
        except Exception as exc:
            _LOGGER.debug("Errore parsing pacchetto AVE %s: %s", raw, exc)

    async def async_set_temperature(self, **kwargs):
        """Invia il nuovo setpoint al termostato AVE."""
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None or not self._ws:
            return

        temp_int = int(round(temp * 10))
        cmd = f"ABM {self._serial_prefix}{temp_int:04X}FA0D"
        frame = build_ave_frame(cmd.encode("ascii"))
        await self._ws.send_bytes(frame)

        self._attr_target_temperature = temp
        self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode):
        """Accende (HEAT) o spegne (OFF) il termostato AVE."""
        if not self._ws:
            return

        mode_suffix = "AB" if hvac_mode == HVACMode.OFF else "0B"
        cmd = f"ABM 68190101C099003A01010B01010205000005321E00031000EA{mode_suffix}"
        frame = build_ave_frame(cmd.encode("ascii"))
        await self._ws.send_bytes(frame)

        self._attr_hvac_mode = hvac_mode
        self.async_write_ha_state()

    async def async_turn_on(self):
        """Accende il termostato."""
        await self.async_set_hvac_mode(HVACMode.HEAT)

    async def async_turn_off(self):
        """Spegne il termostato."""
        await self.async_set_hvac_mode(HVACMode.OFF)

