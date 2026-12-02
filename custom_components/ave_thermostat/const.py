"""Costanti per l'integrazione AVE Cloud Smart Thermostat."""

DOMAIN = "ave_thermostat"
PLATFORMS = ["climate", "sensor", "switch", "binary_sensor"]

AVE_BASE_URL = "https://avecloud.ave.it"
AVE_API_URL = "https://ave.it"
AVE_MAIN_URL = "https://ave.it"
AVE_WS_URL = "wss://avecloud.ave.it/WebSocketService"
AVE_HASH_SALT = "insquintalepklutiscufurnuax"

CONF_PLANT_ID = "plant_id"
CONF_PLANT_NAME = "plant_name"
CONF_USERPARAM = "userparam"
CONF_STEP = "step"

DEFAULT_STEP = 0.1
