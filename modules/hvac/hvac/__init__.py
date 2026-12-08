"""HVAC: switches a heater (a Tuya Wi-Fi switch) from a Tuya Wi-Fi temperature sensor, with a day/night schedule and
safety limits, the API behind the HVAC page of the Drifter app. FastAPI on 127.0.0.1:8098 with Drifter's module
contract (common/service.py). Both devices are reached on the boat's LAN only (Tuya's local protocol), never the cloud.

    thermostat.py  the decision: on or off, from the mode, the schedule, the reading and the safety limits (pure)
    store.py       the settings, the device keys (devices.json, never committed), the mode and the history
    tuya.py        the two devices over Tuya's local protocol (tinytuya)
    controller.py  the loop: read, decide, switch and verify, log and push
    api.py         the HTTP API
"""
import sys
from pathlib import Path

VERSION = "1.0.0"
sys.path.insert(0, str(Path(__file__).resolve().parents[3]))   # the repository root: common/ (shared with the Drifter gateway)
