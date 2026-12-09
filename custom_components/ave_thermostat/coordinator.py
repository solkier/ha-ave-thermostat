"""Coordinatore WebSocket AVE Cloud con dispositivo unico unificato (Anti-Reset)."""
import asyncio
import base64
from dataclasses import dataclass, field
import logging
import time
from typing import Callable
import aiohttp
from homeassistant.helpers.entity import DeviceInfo

from .const import AVE_BASE_URL, AVE_MAIN_URL, AVE_WS_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)


def build_crc_avebus(hex_str: str) -> str:
    """Calcola il CRC a 16-bit ufficiale AVEbus."""
    crc = 0
    for i in range(0, len(hex_str), 2):
        byte_val = int(hex_str[i : i + 2], 16)
        crc += 255 - byte_val
    crc = (65535 - crc) & 0xFFFF
    return f"{crc:04X}"


def verify_crc_avebus(full_hex: str) -> bool:
    """Verifica che il frame AVEbus ricevuto non sia corrotto (Anti-Reset)."""
    if len(full_hex) < 8 or len(full_hex) % 2 != 0:
        return False
    body = full_hex[:-4]
    received_crc = full_hex[-4:].upper()
    return build_crc_avebus(body) == received_crc


def build_crc_ws(frame_str: str) -> str:
    """Calcola il CRC a 8-bit ufficiale WS_CONNECTION_buildCRC."""
    xor_val = 0
    for ch in frame_str:
        xor_val ^= ord(ch)
    csum = (0xFF - xor_val) & 0xFF
    return f"{csum:02X}"


def build_ws_frame(*parts: str) -> bytes:
    """Costruisce il frame DominaPlus."""
    body = "\x1d".join(parts)
    raw = f"\x02{body}\x03"
    return f"{raw}{build_crc_ws(raw)}\x04".encode("latin1")


@dataclass
class AveThermostatDevice:
    """Rappresenta l'unico termostato rilevato sull'impianto."""

    plant_id: str
    plant_name: str
    device_id: str
    name: str
    current_temperature: float | None = None
    target_temperature: float | None = None
    current_humidity: int | None = None
    cpu_temperature: int | None = None
    is_on: bool = True
    child_lock: bool = False
    night_reduction: bool = False
    window_control: bool = False
    window_open: bool = False
    season: str = "Inverno"
    function_mode: str = "Manuale"
    view_mode: str = "Umidità"
    cmd_params_prefix: str | None = None
    params_synced: bool = False
    flags_byte: int = 0x11
    splits_byte: int = 0x00
    ignore_flags_until: float = 0.0
    listeners: list[Callable[[], None]] = field(default_factory=list)

    @property
    def device_info(self) -> DeviceInfo:
        return DeviceInfo(
            identifiers={(DOMAIN, f"{self.plant_id}_MAIN")},
            name=self.name,
            manufacturer="AVE S.p.A.",
            model="DOMINA Smart IoT",
            configuration_url=AVE_BASE_URL,
        )

    def register_listener(self, callback: Callable[[], None]) -> None:
        self.listeners.append(callback)

    def notify(self) -> None:
        for cb in list(self.listeners):
            cb()

class AveThermostatCoordinator:
    """Gestisce il WebSocket AVE Cloud e unifica il termostato in un solo dispositivo."""

    def __init__(
        self,
        hass,
        username: str,
        userparam: str,
        plant_id: str,
        plant_name: str,
        step: float,
    ) -> None:
        self.hass = hass
        self.username = username
        self.userparam = userparam
        self.plant_id = plant_id
        self.plant_name = plant_name
        self.step = step

        self.devices: dict[str, AveThermostatDevice] = {}
        self._platform_callbacks: dict[str, Callable[[AveThermostatDevice], None]] = {}

        self._ws = None
        self._session = None
        self._task = None
        self._pong_task = None
        self._stopped = False
        self._cmd_lock = asyncio.Lock()

    def register_platform_callback(
        self, platform: str, callback: Callable[[AveThermostatDevice], None]
    ) -> None:
        """Registra il callback di una piattaforma per aggiungere nuove entità a caldo."""
        self._platform_callbacks[platform] = callback
        for device in self.devices.values():
            callback(device)

    def _get_or_create_device(self, custom_name: str | None = None) -> AveThermostatDevice:
        """Restituisce o crea l'unico dispositivo termostato unificato."""
        if "MAIN" not in self.devices:
            device = AveThermostatDevice(
                plant_id=self.plant_id,
                plant_name=self.plant_name,
                device_id="0101",
                name=custom_name or f"Termostato {self.plant_name}",
            )
            self.devices["MAIN"] = device
            _LOGGER.info("Termostato AVE unificato creato: %s", device.name)
            for cb in self._platform_callbacks.values():
                cb(device)
        elif custom_name and self.devices["MAIN"].name.startswith("Termostato "):
            self.devices["MAIN"].name = custom_name
        return self.devices["MAIN"]

    async def async_start(self) -> None:
        self._stopped = False
        self._task = self.hass.async_create_background_task(
            self._ws_loop(), name=f"ave_cloud_ws_{self.plant_id}"
        )

    async def async_stop(self) -> None:
        self._stopped = True
        if self._pong_task:
            self._pong_task.cancel()
        if self._task:
            self._task.cancel()
        if self._session and not self._session.closed:
            await self._session.close()

    async def _keepalive_loop(self, ws) -> None:
        try:
            while not ws.closed and not self._stopped:
                await asyncio.sleep(30)
                await ws.send_bytes(build_ws_frame("PONG"))
        except asyncio.CancelledError:
            pass

    async def _request_parameters_sync(self, ws) -> None:
        """Richiede i parametri reali del termostato per evitare scritture con valori vecchi."""
        disc_body = "68080101C08900"
        await ws.send_str(
            build_ws_frame("ABM", disc_body + build_crc_avebus(disc_body)).decode("latin1")
        )
        await asyncio.sleep(0.2)
        temp_body = "C0070101C037"
        await ws.send_str(
            build_ws_frame("ABM", temp_body + build_crc_avebus(temp_body)).decode("latin1")
        )

    async def _ws_loop(self) -> None:
        system_id_b64 = base64.b64encode(self.plant_id.encode("ascii")).decode("ascii")
        headers = {
            "User-Agent": "Mozilla/5.0",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": AVE_BASE_URL,
            "Referer": f"{AVE_BASE_URL}/sinottico2.0/UI/listImpianti.php",
        }
        cookies = {
            "username": self.username,
            "userparam": self.userparam,
            "systemId": system_id_b64,
            "IOT_selectedGUI": "legacy",
        }

        while not self._stopped:
            try:
                self._session = aiohttp.ClientSession(headers=headers, cookies=cookies)
                await self._session.post(
                    AVE_MAIN_URL,
                    data={"operation": "getSystem", "id_impianto": self.plant_id},
                )
                async with self._session.ws_connect(AVE_WS_URL, origin=AVE_BASE_URL) as ws:
                    self._ws = ws
                    _LOGGER.info("Connesso a AVE Cloud WebSocket per impianto %s", self.plant_id)

                    if "MAIN" in self.devices:
                        self.devices["MAIN"].params_synced = False

                    if self._pong_task:
                        self._pong_task.cancel()
                    self._pong_task = self.hass.async_create_background_task(
                        self._keepalive_loop(ws), name=f"ave_cloud_pong_{self.plant_id}"
                    )

                    await ws.send_bytes(build_ws_frame("IOT", "GC"))
                    await asyncio.sleep(0.2)
                    await ws.send_bytes(build_ws_frame("IOT", "NP"))
                    await asyncio.sleep(0.2)
                    await ws.send_bytes(build_ws_frame("IOT", "GP"))
                    await asyncio.sleep(0.2)
                    await ws.send_bytes(build_ws_frame("IOT", "DL"))
                    await asyncio.sleep(0.2)
                    await ws.send_bytes(build_ws_frame("IOT", "TT"))
                    await asyncio.sleep(0.3)

                    await self._request_parameters_sync(ws)

                    async for msg in ws:
                        if msg.type in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                            raw = (
                                msg.data
                                if isinstance(msg.data, bytes)
                                else msg.data.encode("latin1")
                            )
                            self._parse_message(raw)
            except asyncio.CancelledError:
                break
            except Exception as err:
                if self._stopped:
                    break
                _LOGGER.warning(
                    "Connessione AVE Cloud persa (%s), riconnessione tra 15s...", err
                )
                self._ws = None
                if "MAIN" in self.devices:
                    self.devices["MAIN"].params_synced = False
                await asyncio.sleep(15)
            finally:
                if self._pong_task:
                    self._pong_task.cancel()
                if self._session and not self._session.closed:
                    await self._session.close()

    def _parse_message(self, raw: bytes) -> None:
        if b"PING" in raw and self._ws:
            self.hass.async_create_task(self._ws.send_bytes(build_ws_frame("PONG")))
            return

        if b"NAC" in raw:
            _LOGGER.warning(
                "AVE Cloud: gateway occupato (2 connessioni già attive). Chiudi l'app/browser AVE."
            )
            return

        clean = raw.strip(b"\x02\x04").split(b"\x03")[0]
        parts = clean.split(b"\x1d")
        if len(parts) < 2:
            return

        cmd = parts[0].decode("latin1").upper()
        if cmd not in ("ABM", "IOT"):
            return

        if cmd == "IOT" and len(parts) >= 3:
            sub = parts[1].decode("latin1").upper()
            if sub in ("DL", "GC"):
                self._parse_discovery_frame(parts[2:])
                return

        hex_data = parts[-1].decode("ascii", errors="ignore").upper()
        if len(hex_data) < 16:
            return

        is_thermostat_frame = (
            hex_data.startswith("B809FF01")
            or (hex_data.startswith("781D") and len(hex_data) >= 48)
            or (hex_data.startswith("7818") and len(hex_data) >= 48)
            or (hex_data.startswith("6819") and len(hex_data) >= 52)
        )
        if not is_thermostat_frame:
            return

        device = self._get_or_create_device()
        updated = False

        if hex_data.startswith("B809FF01"):
            val = int(hex_data[12:16], 16) / 10.0
            if 0.0 <= val <= 50.0:
                device.current_temperature = val
                updated = True

        elif hex_data.startswith("781D"):
            t_val = int(hex_data[22:26], 16) / 10.0
            h_val = int(hex_data[26:28], 16)
            sp_val = int(hex_data[28:32], 16) / 10.0
            if 0.0 <= t_val <= 50.0:
                device.current_temperature = t_val
            if 0 <= h_val <= 100:
                device.current_humidity = h_val
            if 5.0 <= sp_val <= 40.0:
                device.target_temperature = sp_val
            updated = True

        elif hex_data.startswith("7818"):
            val = int(hex_data[42:46], 16) / 10.0
            if 5.0 <= val <= 40.0:
                device.target_temperature = val
            mode_byte = int(hex_data[22:24], 16)
            rev_mode = {0: "Automatico", 1: "Manuale", 2: "Assente"}
            if mode_byte in rev_mode:
                device.function_mode = rev_mode[mode_byte]
            updated = True

        elif hex_data.startswith("6819"):
            if (
                hex_data.startswith("68190101C099")
                and len(hex_data) == 52
                and verify_crc_avebus(hex_data)
            ):
                device.cmd_params_prefix = hex_data[:44]
                device.params_synced = True

            if verify_crc_avebus(hex_data):
                flags = int(hex_data[-8:-6], 16)
                incoming_is_on = not bool(flags & 0x04)

                if (
                    time.monotonic() >= device.ignore_flags_until
                    or incoming_is_on == device.is_on
                ):
                    device.flags_byte = flags
                    device.splits_byte = int(hex_data[-6:-4], 16)
                    device.is_on = incoming_is_on
                    device.child_lock = bool(flags & 0x02)
                    device.window_control = bool(flags & 0x08)
                    device.night_reduction = bool(flags & 0x40)
                    device.season = "Estate" if (flags & 0x01) else "Inverno"
                    updated = True

        if updated:
            device.notify()

    def _parse_discovery_frame(self, fields: list[bytes]) -> None:
        """Tenta di estrarre il nome del termostato dai frame DL/GC."""
        for item in fields:
            text = item.decode("latin1", errors="ignore").strip()
            if "=" in text or ":" in text:
                sep = "=" if "=" in text else ":"
                key, _, val = text.partition(sep)
                if len(key) == 4 and all(c in "0123456789ABCDEFabcdef" for c in key):
                    if val.strip():
                        self._get_or_create_device(custom_name=val.strip())

    async def send_program_flags(
        self,
        device: AveThermostatDevice,
        *,
        is_on=None,
        child_lock=None,
        night_reduction=None,
        window_control=None,
        season=None,
    ) -> None:
        if not self._ws:
            _LOGGER.warning("WebSocket AVE non connesso: impossibile inviare comando.")
            return

        async with self._cmd_lock:
            if not device.params_synced or not device.cmd_params_prefix:
                device.ignore_flags_until = 0.0
                await self._request_parameters_sync(self._ws)
                for _ in range(20):
                    await asyncio.sleep(0.1)
                    if device.params_synced and device.cmd_params_prefix:
                        break

            if (
                not device.params_synced
                or not device.cmd_params_prefix
                or not device.cmd_params_prefix.startswith("68190101C099")
                or len(device.cmd_params_prefix) != 44
            ):
                _LOGGER.warning(
                    "Blocco Anti-Reset attivo: parametri T44 non ricevuti in tempo."
                )
                return

            flags = device.flags_byte
            if is_on is not None:
                flags = (flags & ~0x04) if is_on else (flags | 0x04)
                device.is_on = is_on
            if child_lock is not None:
                flags = (flags | 0x02) if child_lock else (flags & ~0x02)
                device.child_lock = child_lock
            if window_control is not None:
                flags = (flags | 0x08) if window_control else (flags & ~0x08)
                device.window_control = window_control
            if night_reduction is not None:
                flags = (flags | 0x40) if night_reduction else (flags & ~0x40)
                device.night_reduction = night_reduction
            if season is not None:
                flags = (flags | 0x01) if season == "Estate" else (flags & ~0x01)
                device.season = season

            device.flags_byte = flags
            device.ignore_flags_until = time.monotonic() + 2.0

            avebus_body = f"{device.cmd_params_prefix}{flags:02X}{device.splits_byte:02X}"
            avebus_msg = avebus_body + build_crc_avebus(avebus_body)
            await self._ws.send_str(build_ws_frame("ABM", avebus_msg).decode("latin1"))
            device.notify()
            await asyncio.sleep(0.35)

    async def send_mode_and_view(
        self,
        device: AveThermostatDevice,
        function_mode: str | None = None,
        view_mode: str | None = None,
    ) -> None:
        if not self._ws:
            return

        async with self._cmd_lock:
            mode_map = {"Automatico": 0, "Manuale": 1, "Assente": 2}
            view_map = {"Spento": 0, "Umidità": 1, "Ora": 2, "Data": 3}

            if function_mode is not None:
                device.function_mode = function_mode
            if view_mode is not None:
                device.view_mode = view_mode

            f_code = mode_map.get(device.function_mode, 1)
            v_code = 0x80 | view_map.get(device.view_mode, 1)
            avebus_body = f"78120101C056430001003A{f_code:02X}{v_code:02X}00000000"
            avebus_msg = avebus_body + build_crc_avebus(avebus_body)
            await self._ws.send_str(build_ws_frame("ABM", avebus_msg).decode("latin1"))
            device.notify()

    async def send_setpoint(self, device: AveThermostatDevice, temp: float) -> None:
        if not self._ws:
            return

        async with self._cmd_lock:
            temp_int = int(round(temp * 10))
            avebus_body = f"10090101C063{temp_int:04X}"
            avebus_msg = avebus_body + build_crc_avebus(avebus_body)
            await self._ws.send_str(build_ws_frame("ABM", avebus_msg).decode("latin1"))
            device.target_temperature = temp
            device.notify()

