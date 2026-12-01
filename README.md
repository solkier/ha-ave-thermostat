# AVE Cloud Smart Thermostat per Home Assistant

Integrazione custom per controllare i termostati Wi-Fi diretti **AVE DOMINA Smart IoT** tramite AVE Cloud in Home Assistant.

## Installazione tramite HACS

1. Carica questi file su un repository GitHub rispettando questa struttura:
   - `hacs.json`
   - `README.md`
   - `custom_components/ave_thermostat/__init__.py`
   - `custom_components/ave_thermostat/climate.py`
   - `custom_components/ave_thermostat/manifest.json`
2. In Home Assistant, apri **HACS** -> **Repository personalizzati** -> aggiungi l'URL del tuo repository selezionando categoria **Integrazione**.
3. Scarica **AVE Cloud Smart Thermostat** e riavvia Home Assistant.

## Configurazione

Aggiungi nel tuo `configuration.yaml`:

```yaml
ave_thermostat:
  username: "LA_TUA_EMAIL"
  userparam: "IL_TUO_USERPARAM"
  plant_id: "ID_IMPIANTO"
  serial: "10090101C06300"
  step: 0.1
```
