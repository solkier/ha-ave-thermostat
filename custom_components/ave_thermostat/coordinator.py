"""Coordinatore WebSocket AVE Cloud con dispositivo unico unificato."""
import asyncio
import logging
import ssl
from typing import Callable

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo

from .const import AVE_MAIN_URL, AVE_WS_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

VIEW_REVERSE = {
    "Temperatura ambiente": 0,
    "Temperatura impostata": 1,
    "Umidità relativa": 2,
    "Data e ora": 3,
}


def build_ws_frame(cmd: str, params: list[str] | None = None) -> bytes:
    """Costruisce un frame binario per il WebSocketService AVE."""
    parts = [cmd]
    if params:
        parts.extend(params)
    payload = "\x1d".join(parts)
    return f"\x02{payload}\x03\x04".encode("latin1")


class AveThermostatDevice:
    """Rappresentazione dello stato e dei comandi del termostato AVE."""

    def __init__(self, plant_id: str, device_id: str, name: str | None = None) -> None:
        self.plant_id = plant_id
        self.device_id = device_id
        self.name = name or "Termostato AVE"

        self.current_temperature: float | None = None
        self.target_temperature: float | None = 20.0
        self.current_humidity: int | None = None
        self.cpu_temperature: int | None = None
        self.is_on: bool = True
        self.season: str = "Inverno"
        self.function_mode: str = "Manuale"
        self.display_view: str = "Temperatura ambiente"
        self.child_lock: bool = False
        self.window_control: bool = False
        self.window_open: bool = False
        self.night_reduction: bool = False

        self.cmd_params_prefix: str = (
            f"68190101{device_id}01000001040000000000000000000000"
        )
        self.flags_byte: int = 0x20
        self.splits_byte: int = 0x22
        self.mode_prefix: str = f"98070101{device_id}0002"

        self._listeners: list[Callable[[], None]] = []

    @property
    def device_info(self) -> DeviceInfo:
        """Informazioni dispositivo per il registro di Home Assistant."""
        return DeviceInfo(
            identifiers={(DOMAIN, f"{self.plant_id}_MAIN")},
            name=self.name,
            manufacturer="AVE",
            model="DOMINA Smart IoT Thermostat",
        )

    def register_listener(self, callback: Callable[[], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def notify(self) -> None:
        for cb in list(self._listeners):
            cb()
class AveThermostatCoordinator:
    """Gestisce la connessione WebSocket all'impianto e unifica i dati del termostato."""

    def __init__(
        self,
        hass: HomeAssistant,
        username: str,
        userparam: str,
        plant_id: str,
        plant_name: str | None = None,
        step: float = 0.5,
    ) -> None:
        self.hass = hass
        self.username = username.strip().lower()
        self.userparam = userparam
        self.plant_id = str(plant_id)
        self.plant_name = plant_name or f"Termostato {self.plant_id}"
        self.step = step

        self.session = async_get_clientsession(hass)
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._listen_task: asyncio.Task | None = None
        self._poll_task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()

        self.devices: dict[str, AveThermostatDevice] = {}
        self._platform_callbacks: dict[str, Callable[[AveThermostatDevice], None]] = {}

    def register_platform_callback(
        self, platform: str, callback: Callable[[AveThermostatDevice], None]
    ) -> None:
        """Registra una piattaforma per ricevere il dispositivo unificato."""
        self._platform_callbacks[platform] = callback
        for device in self.devices.values():
            callback(device)

    def _get_or_create_device(self, key: str = "MAIN") -> AveThermostatDevice:
        """Recupera o crea l'unico dispositivo termostato unificato."""
        if key not in self.devices:
            device = AveThermostatDevice(self.plant_id, "0101", self.plant_name)
            self.devices[key] = device
            _LOGGER.info("Termostato AVE unificato creato: %s", device.name)
            for cb in self._platform_callbacks.values():
                cb(device)
        return self.devices[key]

    async def async_start(self) -> None:
        """Avvia la connessione WebSocket e i cicli di ascolto/polling."""
        self._stop_event.clear()
        self._listen_task = self.hass.async_create_task(self._ws_loop())
        self._poll_task = self.hass.async_create_task(self._poll_loop())

    async def async_stop(self) -> None:
        """Ferma i task in background e chiude il WebSocket."""
        self._stop_event.set()
        if self._ws and not self._ws.closed:
            await self._ws.close()
        if self._listen_task:
            self._listen_task.cancel()
        if self._poll_task:
            self._poll_task.cancel()

    async def _authenticate_ws_session(self) -> bool:
        """Effettua il login sul portale /Main per ottenere i cookie di sessione WS."""
        form_data = {
            "username": self.username,
            "userparam": self.userparam,
            "impianto": self.plant_id,
        }
        try:
            async with self.session.post(
                AVE_MAIN_URL,
                data=form_data,
                ssl=False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                return resp.status in (200, 302)
        except Exception as err:
            _LOGGER.error("Errore autenticazione sessione WebSocket AVE: %s", err)
            return False

    async def _ws_loop(self) -> None:
        """Loop di connessione e riconnessione automatica al WebSocket AVE."""
        ssl_ctx = ssl.create_default_context()
        ssl_ctx.check_hostname = False
        ssl_ctx.verify_mode = ssl.CERT_NONE

        while not self._stop_event.is_set():
            try:
                await self._authenticate_ws_session()
                _LOGGER.info("Connessione al WebSocket AVE per impianto %s", self.plant_id)

                async with self.session.ws_connect(
                    AVE_WS_URL,
                    protocols=["ave-protocol", "binary", "chat"],
                    ssl=ssl_ctx,
                    heartbeat=20,
                ) as ws:
                    self._ws = ws
                    await self._send_initial_handshake()

                    async for msg in ws:
                        if self._stop_event.is_set():
                            break
                        if msg.type == aiohttp.WSMsgType.BINARY:
                            self._parse_message(msg.data)
                        elif msg.type == aiohttp.WSMsgType.TEXT:
                            self._parse_message(msg.data.encode("latin1"))
                        elif msg.type in (
                            aiohttp.WSMsgType.CLOSED,
                            aiohttp.WSMsgType.ERROR,
                        ):
                            break

            except asyncio.CancelledError:
                break
            except Exception as err:
                _LOGGER.warning(
                    "Disconnessione WebSocket AVE (%s), riconnessione in 15s...", err
                )

            self._ws = None
            if not self._stop_event.is_set():
                await asyncio.sleep(15)

    async def _send_initial_handshake(self) -> None:
        """Invia l'handshake di autenticazione impianto e richiesta stato iniziale."""
        if not self._ws or self._ws.closed:
            return
        try:
            await self._ws.send_bytes(
                build_ws_frame("AUTH", [self.username, self.userparam, self.plant_id])
            )
            await asyncio.sleep(0.5)
            await self._ws.send_bytes(build_ws_frame("IOT", ["DL"]))
            await asyncio.sleep(0.5)
            await self._ws.send_bytes(build_ws_frame("ABM", ["B8090101FF01000000"]))
        except Exception as err:
            _LOGGER.debug("Errore invio handshake AVE: %s", err)

    async def _poll_loop(self) -> None:
        """Richiede periodicamente lo stato del termostato."""
        while not self._stop_event.is_set():
            await asyncio.sleep(60)
            if self._ws and not self._ws.closed:
                try:
                    for dev in list(self.devices.values()):
                        await self._ws.send_bytes(
                            build_ws_frame("ABM", [f"B8090101{dev.device_id}000000"])
                        )
                        await asyncio.sleep(0.3)
                except Exception as err:
                    _LOGGER.debug("Errore invio poll AVE: %s", err)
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

        device = self._get_or_create_device("MAIN")
        updated = False

        if hex_data.startswith("B809FF01"):
            real_id = hex_data[8:12]
            if real_id not in ("0000", "FFFF", "FF01"):
                device.device_id = real_id
                device.mode_prefix = f"98070101{real_id}0002"
            val = int(hex_data[12:16], 16) / 10.0
            if 0.0 <= val <= 50.0:
                device.current_temperature = val
                updated = True

        elif hex_data.startswith("781D"):
            real_id = hex_data[4:8]
            if real_id not in ("0000", "FFFF", "FF01"):
                device.device_id = real_id
                device.mode_prefix = f"98070101{real_id}0002"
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
            updated = True

        elif hex_data.startswith("6819"):
            device.cmd_params_prefix = hex_data[:44]
            flags = int(hex_data[-8:-6], 16)
            device.flags_byte = flags
            device.splits_byte = int(hex_data[-6:-4], 16)
            device.is_on = not bool(flags & 0x04)
            device.child_lock = bool(flags & 0x02)
            device.season = "Estate" if (flags & 0x01) else "Inverno"
            updated = True

        if updated:
            device.notify()

    async def _send_abm(self, hex_payload: str) -> None:
        """Invia un pacchetto ABM sul bus AVEbus tramite WebSocket."""
        if not self._ws or self._ws.closed:
            _LOGGER.warning("WebSocket non connesso: impossibile inviare comando AVE")
            return
        await self._ws.send_bytes(build_ws_frame("ABM", [hex_payload]))

    async def send_setpoint(self, device: AveThermostatDevice, temp: float) -> None:
        """Imposta la temperatura target (setpoint)."""
        raw_val = int(round(temp * 10))
        hex_temp = f"{raw_val:04X}"
        payload = f"78090101{device.device_id}00{hex_temp}0000"
        await self._send_abm(payload)
        device.target_temperature = temp
        device.notify()

    async def send_program_flags(
        self,
        device: AveThermostatDevice,
        *,
        is_on: bool | None = None,
        season: str | None = None,
        child_lock: bool | None = None,
        window_control: bool | None = None,
        night_reduction: bool | None = None,
    ) -> None:
        """Aggiorna i flag operativi (ON/OFF, Stagione, Blocco tasti)."""
        flags = device.flags_byte
        if is_on is not None:
            flags = (flags & ~0x04) if is_on else (flags | 0x04)
            device.is_on = is_on
        if season is not None:
            flags = (flags | 0x01) if season == "Estate" else (flags & ~0x01)
            device.season = season
        if child_lock is not None:
            flags = (flags | 0x02) if child_lock else (flags & ~0x02)
            device.child_lock = child_lock

        device.flags_byte = flags
        payload = f"{device.cmd_params_prefix}{flags:02X}{device.splits_byte:02X}0000"
        await self._send_abm(payload)
        device.notify()

    async def send_mode_and_view(
        self,
        device: AveThermostatDevice,
        *,
        function_mode: str | None = None,
        display_view: str | None = None,
    ) -> None:
        """Imposta modalità di funzionamento (Manuale/Automatico/Assente)."""
        if function_mode is not None:
            device.function_mode = function_mode
        if display_view is not None:
            device.display_view = display_view

        mode_code = {"Manuale": "00", "Automatico": "01", "Assente": "02"}.get(
            device.function_mode, "00"
        )
        view_code = f"{VIEW_REVERSE.get(device.display_view, 0):02X}"
        payload = f"{device.mode_prefix}{mode_code}{view_code}0000"
        await self._send_abm(payload)
        device.notify()
