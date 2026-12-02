"""Coordinatore WebSocket AVE Cloud con auto-discovery multi-dispositivo."""
import asyncio
import logging
from typing import Any, Callable

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.device_registry import DeviceInfo

from .api import AveCloudApi, build_ws_frame
from .const import DOMAIN, VIEW_MAP, VIEW_REVERSE

_LOGGER = logging.getLogger(__name__)


class AveThermostatDevice:
    """Rappresentazione dello stato e dei comandi di un singolo termostato AVE."""

    def __init__(self, plant_id: str, device_id: str, name: str | None = None) -> None:
        self.plant_id = plant_id
        self.device_id = device_id
        self.name = name or f"Termostato AVE ({device_id})"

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
            identifiers={(DOMAIN, f"{self.plant_id}_{self.device_id}")},
            name=self.name,
            manufacturer="AVE",
            model="DOMINA Smart IoT Thermostat",
            via_device=(DOMAIN, self.plant_id),
        )

    def register_listener(self, callback: Callable[[], None]) -> None:
        if callback not in self._listeners:
            self._listeners.append(callback)

    def notify(self) -> None:
        for cb in list(self._listeners):
            cb()
class AveThermostatCoordinator:
    """Gestisce la connessione WebSocket all'impianto e scopre i dispositivi."""

    def __init__(
        self,
        hass: HomeAssistant,
        username: str,
        password: str,
        plant_id: str | None = None,
        step: float = 0.5,
    ) -> None:
        self.hass = hass
        self.username = username
        self.password = password
        self.plant_id = plant_id
        self.step = step

        self.session = async_get_clientsession(hass)
        self.api = AveCloudApi(self.session)
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._listen_task: asyncio.Task | None = None
        self._poll_task: asyncio.Task | None = None
        self._stop_event = asyncio.Event()

        self.devices: dict[str, AveThermostatDevice] = {}
        self.discovered_names: dict[str, str] = {}
        self._platform_callbacks: dict[str, Callable[[AveThermostatDevice], None]] = {}

    def register_platform_callback(
        self, platform: str, callback: Callable[[AveThermostatDevice], None]
    ) -> None:
        """Registra una piattaforma per ricevere nuovi dispositivi scoperti a runtime."""
        self._platform_callbacks[platform] = callback
        for device in self.devices.values():
            callback(device)

    def _get_or_create_device(self, device_id: str) -> AveThermostatDevice:
        """Recupera un dispositivo esistente o lo crea e notifica le piattaforme."""
        device_id = device_id.upper()
        if device_id not in self.devices:
            plant_key = self.plant_id or "default"
            name = self.discovered_names.get(device_id)
            device = AveThermostatDevice(plant_key, device_id, name)
            self.devices[device_id] = device
            _LOGGER.info(
                "Nuovo termostato AVE rilevato automaticamente: %s (%s)",
                device.name,
                device_id,
            )
            for cb in self._platform_callbacks.values():
                cb(device)
        return self.devices[device_id]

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

    async def _ws_loop(self) -> None:
        """Loop di connessione e riconnessione automatica al WebSocket AVE."""
        while not self._stop_event.is_set():
            try:
                if not await self.api.login(self.username, self.password):
                    _LOGGER.error("Login AVE Cloud fallito, riprovo tra 60s")
                    await asyncio.sleep(60)
                    continue

                plants = await self.api.get_plants()
                if not plants:
                    _LOGGER.error("Nessun impianto trovato su AVE Cloud")
                    await asyncio.sleep(60)
                    continue

                plant = next(
                    (p for p in plants if str(p.get("id")) == str(self.plant_id)),
                    plants[0],
                )
                self.plant_id = str(plant["id"])
                ws_url, subprotocol = await self.api.get_ws_credentials(self.plant_id)

                _LOGGER.info("Connessione al WebSocket AVE per impianto %s", self.plant_id)
                async with self.session.ws_connect(
                    ws_url, protocols=[subprotocol], heartbeat=20
                ) as ws:
                    self._ws = ws
                    await self._send_initial_discovery()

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

    async def _send_initial_discovery(self) -> None:
        """Invia i comandi iniziali di interrogazione dispositivi/stanze all'impianto."""
        if not self._ws or self._ws.closed:
            return
        try:
            await self._ws.send_bytes(build_ws_frame("IOT", ["DL"]))
            await asyncio.sleep(0.5)
            await self._ws.send_bytes(build_ws_frame("IOT", ["GC"]))
            await asyncio.sleep(0.5)
            await self._ws.send_bytes(build_ws_frame("ABM", ["B8090101FF01000000"]))
        except Exception as err:
            _LOGGER.debug("Errore invio discovery iniziale: %s", err)

    async def _poll_loop(self) -> None:
        """Richiede periodicamente lo stato dei termostati per mantenere i valori freschi."""
        while not self._stop_event.is_set():
            await asyncio.sleep(60)
            if self._ws and not self._ws.closed:
                try:
                    for dev_id in list(self.devices.keys()):
                        await self._ws.send_bytes(
                            build_ws_frame("ABM", [f"B8090101{dev_id}000000"])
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
            or hex_data.startswith("4809")
        )
        if not is_thermostat_frame:
            return

        if hex_data.startswith("B809FF01"):
            dev_addr = hex_data[8:12]
        else:
            dev_addr = hex_data[4:8]

        if dev_addr in ("0000", "FFFF", "FF01"):
            return

        device = self._get_or_create_device(dev_addr)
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
            cpu_val = int(hex_data[46:48], 16)
            if 0.0 <= t_val <= 50.0:
                device.current_temperature = t_val
            if 0 <= h_val <= 100:
                device.current_humidity = h_val
            if 5.0 <= sp_val <= 40.0:
                device.target_temperature = sp_val
            if 0 <= cpu_val <= 100:
                device.cpu_temperature = cpu_val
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
            device.window_control = bool(flags & 0x08)
            device.night_reduction = bool(flags & 0x40)
            device.season = "Estate" if (flags & 0x01) else "Inverno"
            updated = True

        elif hex_data.startswith("4809"):
            win_byte = int(hex_data[12:14], 16)
            device.window_open = win_byte == 0x02
            updated = True

        if updated:
            device.notify()

    def _parse_discovery_frame(self, fields: list[bytes]) -> None:
        """Estrae eventuali nomi stanza/termostato dai frame IOT DL/GC."""
        try:
            decoded = [f.decode("latin1", errors="ignore").strip() for f in fields]
            for i, token in enumerate(decoded):
                if len(token) == 4 and all(c in "0123456789ABCDEFabcdef" for c in token):
                    addr = token.upper()
                    if i + 1 < len(decoded) and len(decoded[i + 1]) > 1:
                        label = decoded[i + 1]
                        self.discovered_names[addr] = label
                        if addr in self.devices:
                            self.devices[addr].name = label
                            self.devices[addr].notify()
        except Exception as err:
            _LOGGER.debug("Parsing discovery frame non riuscito: %s", err)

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
        """Aggiorna i flag operativi (ON/OFF, Stagione, Blocco tasti, Finestra, Riduzione)."""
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
        if window_control is not None:
            flags = (flags | 0x08) if window_control else (flags & ~0x08)
            device.window_control = window_control
        if night_reduction is not None:
            flags = (flags | 0x40) if night_reduction else (flags & ~0x40)
            device.night_reduction = night_reduction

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
        """Imposta modalità di funzionamento (Manuale/Automatico/Assente) o vista display."""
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
