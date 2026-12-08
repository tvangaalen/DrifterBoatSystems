"""The two Tuya Wi-Fi devices over Tuya's local protocol (TCP 6668 on the boat's LAN, tinytuya), never the Tuya cloud.

A device needs its device id and local key (from the Tuya IoT platform or `python -m tinytuya wizard`, typed by the
user on the Settings page). Every call opens its own short connection with a hard timeout, so a device that is off
or slow never holds up the controller for long. Only `set_switch` sends a command, and only the controller calls it.
"""
from __future__ import annotations

TIMEOUT_S = 5


class TuyaError(Exception):
    pass


def _device(dev: dict):
    if not (dev.get("id") and dev.get("key")): raise TuyaError("not set up: device id and local key missing")
    import tinytuya     # here, so importing the module (and its tests) never needs the network or the package
    d = tinytuya.Device(dev["id"], dev["ip"], dev["key"], version=float(dev["version"]))
    d.set_socketTimeout(TIMEOUT_S); d.set_socketRetryLimit(1); d.set_socketPersistent(False)
    return d


def read(dev: dict) -> dict:
    """The device's data points {"1": True, "2": 215, ...}; raises TuyaError."""
    try: r = _device(dev).status()
    except TuyaError: raise
    except Exception as e: raise TuyaError(f"{type(e).__name__}: {e}") from None
    if not isinstance(r, dict) or "dps" not in r:
        raise TuyaError(str((r or {}).get("Error") or "no answer") if isinstance(r, dict) else "no answer")
    return {str(k): v for k, v in r["dps"].items()}


def set_switch(dev: dict, on: bool) -> None:
    """Switch the relay; the controller reads it back to verify."""
    try: r = _device(dev).set_value(int(dev["switch_dp"]), bool(on))
    except TuyaError: raise
    except Exception as e: raise TuyaError(f"{type(e).__name__}: {e}") from None
    if isinstance(r, dict) and r.get("Error"): raise TuyaError(str(r["Error"]))
