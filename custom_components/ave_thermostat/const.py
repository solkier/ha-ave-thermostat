"""Costanti per l'integrazione AVE Cloud Smart Thermostat."""

DOMAIN = "ave_thermostat"
PLATFORMS = ["climate", "sensor", "switch", "binary_sensor", "select"]

AVE_HOST = "avecloud" + ".ave.it"
AVE_BASE_URL = "https://" + AVE_HOST
AVE_API_URL = AVE_BASE_URL + "/sinottico2.0/API/getinfo.php"
AVE_MAIN_URL = AVE_BASE_URL + "/Main"
AVE_WS_URL = "wss://" + AVE_HOST + "/WebSocketService"
AVE_HASH_SALT = "insquintalepklutiscufurnuax"

CONF_PLANT_ID = "plant_id"
CONF_PLANT_NAME = "plant_name"
CONF_USERPARAM = "userparam"
CONF_STEP = "step"

DEFAULT_STEP = 0.1
