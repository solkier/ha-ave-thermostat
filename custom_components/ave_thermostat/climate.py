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


def build_crc_avebus(hex_str: str) -> str:
    """Calcola il CRC a 16-bit (4 caratteri HEX) ufficiale AVEbus (THERMO_IOT_buildCRCAveBus)."""
    crc = 0
    for i in range(0, len(hex_str), 2):
        byte_val = int(hex_str[i : i + 2], 16)
        crc += 255 - byte_val
    crc = (65535 - crc) & 0xFFFF
    return f"{crc:04X}"


def build_crc_dominaplus(frame_with_stx_etx: bytes) -> bytes:
    """Calcola il CRC a 8-bit (2 caratteri HEX) del wrapper DominaPlus (0xFF ^ XOR)."""
    xor_val = 0
    for b in frame_with_stx_etx:
        xor_val ^= b
    csum = 0xFF ^ xor_val
    return f"{csum:02X}".encode("ascii")


def prepare_dominaplus_message(dpcmd: str, msg: str) -> bytes:
    """Costruisce il frame DominaPlus esatto (THERMO_IOT_prepareDominaPlusMessage)."""
    raw = b"\x02" + dpcmd.encode("ascii") + b"\x1d" + msg.encode("ascii") + b"\x03"
    return raw + build_crc_dominaplus(raw) + b"\x04"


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
        # Salva l'ultimo payload parametri ricevuto (per preservare isteresi, offset, stagione su ON/OFF)
        self._last_params_body = "68190101C099003A01010B01010205000005321E00031000"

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

                    # Richiesta stato iniziale al termostato
                    init_body = f"{self._serial_prefix}00C8"
                    init_msg = init_body + build_crc_avebus(init_body)
                    await ws.send_bytes(prepare_dominaplus_message("ABM", init_msg))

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
            pong_raw = b"\x02PONG\x03"
            pong = pong_raw + build_crc_dominaplus(pong_raw) + b"\x04"
            self.hass.async_create_task(self._ws.send_bytes(pong))
            return

        if b"abm\x1d" not in raw and b"ABM\x1d" not in raw:
            return

        try:
            clean = raw.strip(b"\x02\x04").split(b"\x03")[0]
            parts = clean.split(b"\x1d")
            if len(parts) < 2:
                return

            hex_data = parts[-1].decode("ascii")
            updated = False

            # 1. Temperatura ambiente (es. B809FF010C2300C2FAB9 -> 00C2 = 19.4°C)
            if hex_data.startswith("B809FF01") and len(hex_data) >= 16:
                ambient_hex = hex_data[12:16]
                val = int(ambient_hex, 16) / 10.0
                if 0.0 <= val <= 50.0:
                    self._attr_current_temperature = val
                    updated = True

            # 2. Temperatura target (es. 78180101CC56410001003A01813D2141011226030000D6ED79 -> 00D6 = 21.4°C)
            elif hex_data.startswith("78180101") and len(hex_data) >= 48:
                target_hex = hex_data[42:46]
                val = int(target_hex, 16) / 10.0
                if 5.0 <= val <= 40.0:
                    self._attr_target_temperature = val
                    updated = True

            # 3. Stato parametri e ON/OFF (frame 6819... -> bit 0x04 del byte prima del CRC 16-bit)
            elif hex_data.startswith("6819") and len(hex_data) >= 52:
                self._last_params_body = hex_data[:-4]
                flags_byte = int(hex_data[-8:-6], 16)
                is_on = bool(flags_byte & 0x04)
                self._attr_hvac_mode = HVACMode.HEAT if is_on else HVACMode.OFF
                updated = True

            if updated:
                self.async_write_ha_state()
        except Exception as exc:
            _LOGGER.debug("Errore parsing pacchetto AVE %s: %s", raw, exc)

    async def async_set_temperature(self, **kwargs):
        """Invia il nuovo setpoint al termostato AVE (WRITE_SETPOINT ufficiale)."""
        temp = kwargs.get(ATTR_TEMPERATURE)
        if temp is None or not self._ws:
            return

        temp_int = int(round(temp * 10))
        # Esempio: 10090101C063 + 00C8 + FA0D
        avebus_body = f"{self._serial_prefix}{temp_int:04X}"
        avebus_msg = avebus_body + build_crc_avebus(avebus_body)
        frame = prepare_dominaplus_message("ABM", avebus_msg)

        await self._ws.send_bytes(frame)
        self._attr_target_temperature = temp
        self.async_write_ha_state()

    async def async_set_hvac_mode(self, hvac_mode: HVACMode):
        """Accende (HEAT) o spegne (OFF) il termostato AVE (WRITE_STATE ufficiale)."""
        if not self._ws:
            return

        # Nella struttura AVEbus: locAvebusPayloadPart2 è il penultimo byte prima di Part3 e CRC-16
        # Bit 2 (0x04) = stateVal (1 = ON, 0 = OFF)
        base = self._last_params_body
        flags_byte = int(base[-4:-2], 16)
        if hvac_mode == HVACMode.HEAT:
            flags_byte |= 0x04
        else:
            flags_byte &= ~0x04

        avebus_body = f"{base[:-4]}{flags_byte:02X}{base[-2:]}"
        avebus_msg = avebus_body + build_crc_avebus(avebus_body)
        frame = prepare_dominaplus_message("ABM", avebus_msg)

        await self._ws.send_bytes(frame)
        self._attr_hvac_mode = hvac_mode
        self.async_write_ha_state()

    async def async_turn_on(self):
        """Accende il termostato."""
