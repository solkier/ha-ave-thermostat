import asyncio
import base64
import logging
import aiohttp
from homeassistant.helpers.entity import DeviceInfo

_LOGGER = logging.getLogger(__name__)

AVE_URL = "https://ave.it"
WS_URL = "wss://avecloud.ave.it/WebSocketService"


def build_crc_avebus(hex_str: str) -> str:
    """Calcola il CRC a 16-bit (4 caratteri HEX) ufficiale AVEbus (THERMO_IOT_buildCRCAveBus)."""
    crc = 0
    for i in range(0, len(hex_str), 2):
        byte_val = int(hex_str[i : i + 2], 16)
        crc += 255 - byte_val
    crc = (65535 - crc) & 0xFFFF
    return f"{crc:04X}"


def build_crc_ws(frame_str: str) -> str:
    """Calcola il CRC a 8-bit ufficiale WS_CONNECTION_buildCRC (0xFF - XOR)."""
    xor_val = 0
    for ch in frame_str:
        xor_val ^= ord(ch)
    csum = (0xFF - xor_val) & 0xFF
    return f"{csum:02X}"


def build_ws_frame(*parts: str) -> bytes:
    """Costruisce il frame esatto DominaPlus (\x02 + parts separati da \x1d + \x03 + CRC + \x04)."""
    body = "\x1d".join(parts)
    raw = f"\x02{body}\x03"
    return f"{raw}{build_crc_ws(raw)}\x04".encode("latin1")


class AveThermostatCoordinator:
    """Gestisce l'unica connessione WebSocket AVE Cloud e condivide lo stato con tutte le entità."""

    def __init__(self, hass, username: str, userparam: str, plant_id: str, serial_prefix: str, step: float):
        self.hass = hass
        self.username = username
        self.userparam = userparam
        self.plant_id = plant_id
        self.serial_prefix = serial_prefix
        self.step = step

        # Stati condivisi del termostato
        self.current_temperature: float | None = None
        self.target_temperature: float | None = None
        self.current_humidity: int | None = None
        self.cpu_temperature: int | None = None
        self.is_on: bool = True
        self.child_lock: bool = False
        self.night_reduction: bool = False
        self.window_control: bool = False
        self.window_open: bool = False
        self.season: str = "Inverno"          # "Inverno" (0) | "Estate" (1)
        self.function_mode: str = "Manuale"   # "Automatico" (0) | "Manuale" (1) | "Assente" (2)
        self.view_mode: str = "Umidità"       # "Spento" (0) | "Umidità" (1) | "Ora" (2) | "Data" (3)

        # Byte parametri base (catturato dai log reali del termostato 003A)
        self._cmd_params_prefix = "68190101C099003A01010B01010205000005321E0003"
        self._flags_byte = 0x10
        self._splits_byte = 0x00

        self._ws = None
        self._session = None
        self._task = None
        self._pong_task = None
        self._listeners = []

    @property
    def device_info(self) -> DeviceInfo:
        """Raggruppa tutte le entità sotto un unico Dispositivo ufficiale in Home Assistant."""
        return DeviceInfo(
            identifiers={("ave_thermostat", f"{self.plant_id}_{self.serial_prefix}")},
            name="Termostato Salotto AVE",
            manufacturer="AVE S.p.A.",
            model="DOMINA Smart IoT (003A)",
            configuration_url="https://ave.it",
        )

    def register_listener(self, callback):
        """Registra una entità per ricevere aggiornamenti istantanei."""
        self._listeners.append(callback)

    def _notify_listeners(self):
        """Notifica tutte le entità collegate."""
        for cb in self._listeners:
            cb()

    async def async_start(self):
        """Avvia il loop WebSocket in background."""
        self._task = self.hass.async_create_background_task(
            self._ws_loop(), name="ave_cloud_ws_loop"
        )
    async def _keepalive_loop(self, ws):
        """Invia PONG ogni 30 secondi esattamente come il portale web AVE."""
        try:
            while not ws.closed:
                await asyncio.sleep(30)
                await ws.send_bytes(build_ws_frame("PONG"))
        except asyncio.CancelledError:
            pass

    async def _ws_loop(self):
        """Mantiene aperta la connessione WebSocket con riconnessione automatica."""
        system_id_b64 = base64.b64encode(self.plant_id.encode("ascii")).decode("ascii")
        headers = {
            "User-Agent": "Mozilla/5.0",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": AVE_URL,
            "Referer": f"{AVE_URL}/sinottico2.0/UI/listImpianti.php",
        }
        cookies = {
            "username": self.username,
            "userparam": self.userparam,
            "systemId": system_id_b64,
            "IOT_selectedGUI": "legacy",
        }

        while True:
            try:
                self._session = aiohttp.ClientSession(headers=headers, cookies=cookies)
                await self._session.post(
                    f"{AVE_URL}/Main",
                    data={"operation": "getSystem", "id_impianto": self.plant_id},
                )
                async with self._session.ws_connect(WS_URL, origin=AVE_URL) as ws:
                    self._ws = ws
                    _LOGGER.info("Connesso a AVE Cloud WebSocket per impianto %s", self.plant_id)

                    if self._pong_task:
                        self._pong_task.cancel()
                    self._pong_task = self.hass.async_create_background_task(
                        self._keepalive_loop(ws), name="ave_cloud_pong"
                    )

                    await ws.send_bytes(build_ws_frame("IOT", "GC"))
                    await asyncio.sleep(0.2)
                    await ws.send_bytes(build_ws_frame("IOT", "NP"))
                    await asyncio.sleep(0.2)
                    await ws.send_bytes(build_ws_frame("IOT", "GP"))
                    await asyncio.sleep(0.2)
                    await ws.send_bytes(build_ws_frame("IOT", "DL"))

                    async for msg in ws:
                        if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                            raw = msg.data if isinstance(msg.data, bytes) else msg.data.encode("latin1")
                            self._parse_message(raw)
            except asyncio.CancelledError:
                break
            except Exception as err:
                _LOGGER.warning("Connessione AVE Cloud persa (%s), riconnessione tra 15s...", err)
                self._ws = None
                await asyncio.sleep(15)
            finally:
                if self._pong_task:
                    self._pong_task.cancel()
                if self._session and not self._session.closed:
                    await self._session.close()

    def _parse_message(self, raw: bytes):
        """Decodifica tutti i pacchetti ricevuti da AVE Cloud."""
        if b"PING" in raw and self._ws:
            self.hass.async_create_task(self._ws.send_bytes(build_ws_frame("PONG")))
            return

        if b"NAC" in raw:
            _LOGGER.warning("AVE Cloud: gateway occupato (2 connessioni già attive). Chiudi l'app/browser AVE.")
            return

        if b"abm\x1d" not in raw and b"ABM\x1d" not in raw:
            return

        try:
            clean = raw.strip(b"\x02\x04").split(b"\x03")[0]
            parts = clean.split(b"\x1d")
            if len(parts) < 2:
                return

            hex_data = parts[-1].decode("ascii").upper()
            updated = False

            # 1. Temperatura ambiente breve (B809FF01...)
            if hex_data.startswith("B809FF01") and len(hex_data) >= 16:
                val = int(hex_data[12:16], 16) / 10.0
                if 0.0 <= val <= 50.0:
                    self.current_temperature = val
                    updated = True

            # 2. Telemetria estesa (781D0101...: Tmeas, Hmeas, Tsens, Tcpu)
            elif hex_data.startswith("781D0101") and len(hex_data) >= 48:
                t_val = int(hex_data[22:26], 16) / 10.0
                h_val = int(hex_data[26:28], 16)
                sp_val = int(hex_data[28:32], 16) / 10.0
                cpu_val = int(hex_data[46:48], 16)
                if 0.0 <= t_val <= 50.0:
                    self.current_temperature = t_val
                if 0 <= h_val <= 100:
                    self.current_humidity = h_val
                if 5.0 <= sp_val <= 40.0:
                    self.target_temperature = sp_val
                if 0 <= cpu_val <= 100:
                    self.cpu_temperature = cpu_val
                updated = True

            # 3. Pacchetto stato setpoint + modalità (78180101...)
            elif hex_data.startswith("78180101") and len(hex_data) >= 48:
                val = int(hex_data[42:46], 16) / 10.0
                if 5.0 <= val <= 40.0:
                    self.target_temperature = val
                updated = True

            # 4. Pacchetto parametri completi (6819...): ON/OFF, Blocco Bambino, Riduzione Notturna, Finestra, Stagione
            elif hex_data.startswith("6819") and len(hex_data) >= 52:
                flags = int(hex_data[-8:-6], 16)
                self._flags_byte = flags
                self._splits_byte = int(hex_data[-6:-4], 16)
                self.is_on = not bool(flags & 0x04)
                self.child_lock = bool(flags & 0x02)
                self.window_control = bool(flags & 0x08)
                self.night_reduction = bool(flags & 0x40)
                self.season = "Estate" if (flags & 0x01) else "Inverno"
                updated = True

            # 5. Stato finestra aperta/chiusa (4809...)
            elif hex_data.startswith("48090101") and len(hex_data) >= 16:
                win_byte = int(hex_data[12:14], 16)
                self.window_open = (win_byte == 0x02)
                updated = True

            if updated:
                self._notify_listeners()
        except Exception as exc:
            _LOGGER.debug("Errore parsing pacchetto AVE %s: %s", raw, exc)

    async def send_program_flags(self, *, is_on=None, child_lock=None, night_reduction=None, window_control=None, season=None):
        """Invia il frame 6819 aggiornando uno o più flag ufficiali AVE."""
        if not self._ws:
            return

        flags = self._flags_byte
        if is_on is not None:
            flags = (flags & ~0x04) if is_on else (flags | 0x04)
            self.is_on = is_on
        if child_lock is not None:
            flags = (flags | 0x02) if child_lock else (flags & ~0x02)
            self.child_lock = child_lock
        if window_control is not None:
            flags = (flags | 0x08) if window_control else (flags & ~0x08)
            self.window_control = window_control
        if night_reduction is not None:
            flags = (flags | 0x40) if night_reduction else (flags & ~0x40)
            self.night_reduction = night_reduction
        if season is not None:
            flags = (flags | 0x01) if season == "Estate" else (flags & ~0x01)
            self.season = season

        self._flags_byte = flags
        avebus_body = f"{self._cmd_params_prefix}{flags:02X}{self._splits_byte:02X}"
        avebus_msg = avebus_body + build_crc_avebus(avebus_body)
        await self._ws.send_str(build_ws_frame("ABM", avebus_msg).decode("latin1"))
        self._notify_listeners()

    async def send_mode_and_view(self, function_mode: str | None = None, view_mode: str | None = None):
        """Invia il frame 7812 (MODIFY_MODES_AND_VIEW_PARAMS) per modalità Auto/Manuale/Assente e schermo standby."""
        if not self._ws:
            return

        mode_map = {"Automatico": 0, "Manuale": 1, "Assente": 2}
        view_map = {"Spento": 0, "Umidità": 1, "Ora": 2, "Data": 3}

        if function_mode is not None:
            self.function_mode = function_mode
        if view_mode is not None:
            self.view_mode = view_mode

        f_code = mode_map.get(self.function_mode, 1)
        v_code = 0x80 | view_map.get(self.view_mode, 1)  # Bit 0x80 = viewModeStatusUpdateEnable
        avebus_body = f"78120101C00156430001003A{f_code:02X}{v_code:02X}00000000"
        avebus_msg = avebus_body + build_crc_avebus(avebus_body)
        await self._ws.send_str(build_ws_frame("ABM", avebus_msg).decode("latin1"))
        self._notify_listeners()

    async def send_setpoint(self, temp: float):
        """Imposta modalità Manuale e invia il setpoint (10090101C063...)."""
        if not self._ws:
            return

        await self.send_mode_and_view(function_mode="Manuale")
        await asyncio.sleep(0.2)

        temp_int = int(round(temp * 10))
        avebus_body = f"10090101C063{temp_int:04X}"
        avebus_msg = avebus_body + build_crc_avebus(avebus_body)
        await self._ws.send_str(build_ws_frame("ABM", avebus_msg).decode("latin1"))
        self.target_temperature = temp
        self._notify_listeners()

