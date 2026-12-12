# HVAC

The API behind the **HVAC** module of the Drifter app, version `1.0.0`: a thermostat that switches a Tuya Wi-Fi switch
(the heater) from a Tuya temperature sensor, with a day/night schedule, Off/Auto/On and safety first. FastAPI on
`127.0.0.1:8098`, on Drifter's module contract (`common/service.py`).

| File | What |
|---|---|
| `hvac/thermostat.py` | the decision, in safety order: stale reading, too warm, rest, maximum on time, frost guard, mode, Auto's switch band, minimum off time |
| `hvac/controller.py` | the loop (every 10 s): reads the sensor and the switch, switches and reads back, pushes once per episode |
| `hvac/shore.py` | shore power from the energy module (read-only `GET /api/energy`, 127.0.0.1) for *Shore power only* |
| `hvac/tuya.py` | the devices over Tuya's local protocol (tinytuya, LAN only, never the Tuya cloud) |
| `hvac/store.py` | settings, devices, notifications, state and 8 days of history in `<DRIFTER_DATA>\hvac` |
| `hvac/api.py` | `GET /api/status`, `GET /api/history?range=today|yesterday|week`, `POST /api/mode`, `/api/settings`, `/api/devices/<switch or sensor>`, `/api/notify-test` |

Nothing is switched or pushed until both devices have a device id and a local key (typed on HVAC → Settings; the page
only ever sees their last 4 characters). The local keys live in `devices.json` only: never commit them. The data points
(sensor temperature dp 1 in tenths, humidity dp 2, switch dp 1) are defaults to check against the real devices. The switch's
energy data points were read on the real switch (2026-12-12): power dp 19 in tenths of a watt, current dp 18 in mA, voltage dp 20
in tenths of a volt; the controller adds the power up into Wh per hour (`history.json`, 8 days) for the page's *Energy use*.

Tests: `.venv\Scripts\python.exe -m unittest test_hvac` (no test reaches a device or Pushover).
