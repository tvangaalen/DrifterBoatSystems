"""Shore power, read from the energy module (MasterVolt) for the setting *Shore power only* (the user's choice of
2026-12-08: never run the heater on the inverter).

Read-only: GET /api/energy on the energy module (127.0.0.1, the shared X-Drifter-Token that drifterd gives every
module), `sources.shore`. Connected only with a recent shore voltage (MasterVolt drops a value older than 20 s); no
voltage = unknown. The thermostat treats anything but True as no shore power.

`supply()` also gives the inverter (`combimaster.inverter_enabled`): the heater's switch has no power without shore
power and with the inverter off, so its silence is then expected (the user's choice of 2026-12-14: no alarm then).
"""
from __future__ import annotations

import json, os, urllib.request

URL_ENV, DEFAULT_URL = "HVAC_ENERGY_URL", "http://127.0.0.1:8000"


class ShoreError(Exception):
    pass


def _energy(url: str | None, token: str | None, timeout: float) -> dict:
    url = (url or os.environ.get(URL_ENV) or DEFAULT_URL).rstrip("/")
    token = token if token is not None else os.environ.get("DRIFTER_TOKEN", "")
    req = urllib.request.Request(url + "/api/energy", headers={"X-Drifter-Token": token, "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r: data = json.loads(r.read())
    except Exception as e:
        raise ShoreError(f"energy module not answering ({type(e).__name__})") from None
    return data if isinstance(data, dict) else {}


def _shore(data: dict) -> bool | None:
    shore = (data.get("sources") or {}).get("shore") or {}
    if shore.get("voltage") is None: return None
    return shore.get("connected") is True


def read(url: str | None = None, token: str | None = None, timeout: float = 4) -> bool | None:
    """True/False from the energy module, None when it has no shore voltage; ShoreError when it cannot be asked."""
    return _shore(_energy(url, token, timeout))


def supply(url: str | None = None, token: str | None = None, timeout: float = 4) -> dict:
    """{"shore": True/False/None, "inverter": True/False/None} (None = unknown); ShoreError when it cannot be asked."""
    data = _energy(url, token, timeout)
    inv = (data.get("combimaster") or {}).get("inverter_enabled")
    inv = None if isinstance(inv, bool) or not isinstance(inv, (int, float)) else inv >= 0.5
    return {"shore": _shore(data), "inverter": inv}
