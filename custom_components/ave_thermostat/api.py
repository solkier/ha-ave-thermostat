"""Client HTTP per autenticazione e scoperta impianti su AVE Cloud."""
import hashlib
import logging
import time
import urllib.parse
import aiohttp

_LOGGER = logging.getLogger(__name__)

CLOUD_API = "https://ave.it"
CLOUD_UI = "https://ave.it"
SALT = "insquintalepklutiscufurnuax"

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    ),
    "Accept": "*/*",
    "Content-Type": "json",
    "X-Requested-With": "XMLHttpRequest",
    "Referer": CLOUD_UI,
}


def compute_userparam(email: str, password: str) -> str:
    raw = f"{email.strip().lower()}{password}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def compute_request_hash(userparam: str, ts_ms: int) -> str:
    raw = f"{userparam}|{ts_ms}|{SALT}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


class AveAuthError(Exception):
    """Credenziali non valide."""


class AveConnectionError(Exception):
    """Errore di connessione."""


class AveCloudApiClient:
    """Client AVE Cloud."""

    def __init__(self, session: aiohttp.ClientSession, email: str, password: str) -> None:
        self._session = session
        self.email = email.strip().lower()
        self.userparam = compute_userparam(self.email, password)

    async def async_validate_login(self) -> bool:
        ts = int(time.time() * 1000)
        h = compute_request_hash(self.userparam, ts)
        email_enc = urllib.parse.quote(self.email, safe="@.")
        url = (
            f"{CLOUD_API}?command=checkuser2"
            f"&email={email_enc}&ts={ts}&hash={h}&_={ts - 2000}"
        )

        try:
            async with self._session.get(
                url,
                headers=DEFAULT_HEADERS,
                ssl=False,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                text = await resp.text()
                if resp.status != 200:
                    _LOGGER.error("Login HTTP %s su %s: %s", resp.status, resp.url, text[:150])
                    raise AveConnectionError(f"HTTP {resp.status}")
                data = await resp.json(content_type=None)
        except AveConnectionError:
            raise
        except Exception as err:
            _LOGGER.error("Errore login AVE Cloud: %s", err)
            raise AveConnectionError(str(err)) from err

        if not isinstance(data, dict) or data.get("login") != "OK":
            raise AveAuthError("Email o password non validi")
        return True

    async def async_get_iot_plants(self) -> list[dict]:
        ts = int(time.time() * 1000)
        h = compute_request_hash(self.userparam, ts)
        email_enc = urllib.parse.quote(self.email, safe="@.")
        url = (
            f"{CLOUD_API}?command=listext4"
            f"&email={email_enc}&ts={ts}&hash={h}&_={ts - 10}"
        )
        headers = {
            **DEFAULT_HEADERS,
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Referer": f"{CLOUD_UI}listImpianti.php",
        }
        try:
            async with self._session.get(
                url,
                headers=headers,
                ssl=False,
                allow_redirects=False,
                timeout=aiohttp.ClientTimeout(total=15),
            ) as resp:
                text = await resp.text()
                if resp.status != 200:
                    _LOGGER.error("Listext4 HTTP %s su %s: %s", resp.status, resp.url, text[:150])
                    raise AveConnectionError(f"HTTP {resp.status}")
                data = await resp.json(content_type=None)
        except AveConnectionError:
            raise
        except Exception as err:
            _LOGGER.error("Errore listext4 AVE Cloud: %s", err)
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
