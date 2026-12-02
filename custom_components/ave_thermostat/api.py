"""Client HTTP per autenticazione e scoperta impianti su AVE Cloud."""
import hashlib
import logging
import time
import aiohttp

from .const import AVE_API_URL, AVE_BASE_URL, AVE_HASH_SALT

_LOGGER = logging.getLogger(__name__)

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "application/json, text/javascript, */*; q=0.01",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": f"{AVE_BASE_URL}/sinottico2.0/UI/",
}


def compute_userparam(email: str, password: str) -> str:
    """Calcola userparam = SHA256(email_minuscola + password)."""
    raw = f"{email.strip().lower()}{password}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_request_hash(userparam: str, ts_ms: int) -> str:
    """Calcola l'hash di firma richiesto dalle API AVE Cloud."""
    raw = f"{userparam}|{ts_ms}|{AVE_HASH_SALT}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class AveAuthError(Exception):
    """Credenziali non valide o account disabilitato."""


class AveConnectionError(Exception):
    """Errore di connessione ai server AVE Cloud."""


class AveCloudApiClient:
    """Gestisce login e lista impianti su AVE Cloud."""

    def __init__(self, session: aiohttp.ClientSession, email: str, password: str) -> None:
        self._session = session
        self.email = email.strip().lower()
        self.userparam = compute_userparam(self.email, password)

    async def async_validate_login(self) -> bool:
        """Verifica le credenziali tramite command=checkuser2."""
        ts = int(time.time() * 1000)
        params = {
            "command": "checkuser2",
            "email": self.email,
            "ts": str(ts),
            "hash": compute_request_hash(self.userparam, ts),
        }
        try:
            async with self._session.get(
                AVE_API_URL,
                params=params,
                headers=DEFAULT_HEADERS,
                ssl=False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.error("AVE Cloud checkuser2 HTTP %s", resp.status)
                    raise AveConnectionError(f"HTTP {resp.status}")
                data = await resp.json(content_type=None)
        except AveConnectionError:
            raise
        except Exception as err:
            _LOGGER.error("Errore connessione AVE Cloud checkuser2: %s", err)
            raise AveConnectionError(str(err)) from err

        if not isinstance(data, dict) or data.get("login") != "OK":
            raise AveAuthError("Email o password non validi")
        return True

    async def async_get_iot_plants(self) -> list[dict]:
        """Scarica tutti gli impianti dell'utente e filtra quelli IoT (Tipo == 3)."""
        ts = int(time.time() * 1000)
        params = {
            "command": "listext4",
            "email": self.email,
            "ts": str(ts),
            "hash": compute_request_hash(self.userparam, ts),
        }
        headers = {
            **DEFAULT_HEADERS,
            "Referer": f"{AVE_BASE_URL}/sinottico2.0/UI/listImpianti.php",
        }
        try:
            async with self._session.get(
                AVE_API_URL,
                params=params,
                headers=headers,
                ssl=False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                if resp.status != 200:
                    _LOGGER.error("AVE Cloud listext4 HTTP %s", resp.status)
                    raise AveConnectionError(f"HTTP {resp.status}")
                data = await resp.json(content_type=None)
        except AveConnectionError:
            raise
        except Exception as err:
            _LOGGER.error("Errore connessione AVE Cloud listext4: %s", err)
            raise AveConnectionError(str(err)) from err

        if not isinstance(data, list):
            return []

        iot_plants = []
        for plant in data:
            if str(plant.get("UserStatus")) == "9":
                continue
            if str(plant.get("Tipo")) == "3":
                iot_plants.append(
                    {
                        "plant_id": str(plant.get("Impianto")),
                        "plant_name": str(plant.get("Nome") or plant.get("Impianto")),
                        "mac": plant.get("MAC"),
                    }
                )
        return iot_plants
