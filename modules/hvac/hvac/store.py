"""Everything the HVAC module keeps, each in its own file in its data folder, written atomically:

    settings.json   the thermostat, the safety limits and the notifications (validated here)
    devices.json    per device: IP, Tuya device id, local key, protocol version and data points. The local keys are
                    secrets: never committed, never logged, the page only sees their last 4 characters
    state.json      the mode (Off/Auto/On and On's end), when the switch went on/off, the rest after the maximum on time
    history.json    temperature samples (every 5 min), the switch's on/off changes, the energy used per hour (Wh, from
                    the switch's own power reading) and the events, 8 days
"""
from __future__ import annotations

import json, math, re, threading, time
from pathlib import Path

from common import pushover
from hvac.thermostat import MODES

KEEP_S = 8 * 86400
SAMPLE_S = 300
TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
DEFAULTS = {
    "day_from": "07:00", "day_c": 20.0, "night_from": "23:00", "night_c": 16.0, "hysteresis_c": 0.5, "min_off_s": 300,
    "stale_s": 1200, "max_on_s": 10800, "rest_s": 900, "max_c": 24.0, "frost_on": True, "shore_only": False, "frost_c": 5.0, "on_hold_s": 3600,
}
LIMITS = {  # key: (name, low, high, whole number)
    "day_c": ("Day temperature", 5, 30, False), "night_c": ("Night temperature", 5, 30, False),
    "hysteresis_c": ("Switch band", 0.1, 3, False), "min_off_s": ("Minimum off time", 0, 3600, True),
    "stale_s": ("Sensor older than", 120, 7200, True), "max_on_s": ("Maximum on time", 600, 86400, True),
    "rest_s": ("Rest after the maximum on time", 60, 7200, True), "max_c": ("Never above", 10, 40, False),
    "frost_c": ("Frost guard", 1, 10, False), "on_hold_s": ("On lasts", 600, 43200, True),
}
EVENTS = {"safety": "HVAC safety stop", "frost": "HVAC frost guard on"}
NOTIFY = {"safety": {"on": True, "priority": 1, "sound": ""}, "frost": {"on": True, "priority": 0, "sound": ""}}
DEVICES = {
    "switch": {"ip": "192.168.1.106", "id": "", "key": "", "version": "3.5", "switch_dp": "1", "power_dp": "19", "power_scale": 10, "current_dp": "18", "volt_dp": "20"},
    "sensor": {"ip": "192.168.1.39", "id": "", "key": "", "version": "3.4", "temp_dp": "1", "temp_scale": 10, "hum_dp": "2"},
}
VERSIONS = ("3.1", "3.3", "3.4", "3.5")
ID_RE, KEY_RE, DP_RE = re.compile(r"^[A-Za-z0-9]{10,32}$"), re.compile(r"^[\x21-\x7e]{16}$"), re.compile(r"^\d{1,3}$")


def _read(path: Path, default):
    try:
        d = json.loads(path.read_text(encoding="utf-8"))
        return d if isinstance(d, type(default)) else default
    except (OSError, ValueError):
        return default


def _write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp"); tmp.write_text(json.dumps(data, indent=1), encoding="utf-8"); tmp.replace(path)


def clean_settings(body, current: dict) -> dict:
    if not isinstance(body, dict): raise ValueError("Settings must be an object")
    out = dict(current)
    for k, v in body.items():
        if k == "notify": continue
        if k not in DEFAULTS: raise ValueError(f"Unknown setting {k}")
        if k in ("day_from", "night_from"):
            if not isinstance(v, str) or not TIME_RE.match(v): raise ValueError("A time must be HH:MM, 24-hour (like 07:00)")
            out[k] = v
        elif k in ("frost_on", "shore_only"):
            if not isinstance(v, bool): raise ValueError(("Frost guard on" if k == "frost_on" else "Shore power only") + " must be true or false")
            out[k] = v
        else:
            name, lo, hi, whole = LIMITS[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v): raise ValueError(f"{name} must be a number")
            if not lo <= v <= hi: raise ValueError(f"{name} must be between {lo:g} and {hi:g}")
            if whole and v != int(v): raise ValueError(f"{name} must be a whole number")
            out[k] = int(v) if whole else round(float(v), 1)
    if out["day_from"] == out["night_from"]: raise ValueError("Day and night must start at different times")
    if out["max_c"] <= max(out["day_c"], out["night_c"]) + out["hysteresis_c"]:
        raise ValueError("Never above must be higher than the day and night temperature plus the switch band")
    if out["frost_c"] >= min(out["day_c"], out["night_c"]) - out["hysteresis_c"]:
        raise ValueError("The frost guard must be below the day and night temperature minus the switch band")
    return out


def clean_device(name: str, body, current: dict) -> dict:
    """One device's connection; an empty or missing key keeps the saved one (the page never has it)."""
    if not isinstance(body, dict): raise ValueError("Device must be an object")
    out = dict(current)
    for k, v in body.items():
        if k not in DEVICES[name]: raise ValueError(f"Unknown device field {k}")
        if k == "key":
            v = str(v or "").strip()
            if not v: continue
            if not KEY_RE.match(v): raise ValueError("A local key is 16 characters (as the Tuya IoT platform or tinytuya shows it)")
        elif k == "ip":
            from common import net
            if not net.is_lan(v) or str(v).startswith("127."): raise ValueError("IP must be an address on the boat's LAN")
            v = str(v).strip()
        elif k == "id":
            v = str(v or "").strip()
            if v and not ID_RE.match(v): raise ValueError("A device id is 10 to 32 letters and digits")
        elif k == "version":
            if v not in VERSIONS: raise ValueError(f"Version must be one of {', '.join(VERSIONS)}")
        elif k == "temp_scale":
            if v not in (1, 10, 100): raise ValueError("Temperature scale must be 1, 10 or 100")
        elif k == "power_scale":
            if v not in (1, 10, 100): raise ValueError("Power scale must be 1, 10 or 100")
        elif not isinstance(v, str) or not DP_RE.match(v): raise ValueError("A data point is a number like 1")
        out[k] = v
    return out


def masked(dev: dict) -> dict:
    k = dev.get("key") or ""
    return {**{x: y for x, y in dev.items() if x != "key"}, "key": ("…" + k[-4:]) if k else "", "configured": bool(dev.get("id") and k)}


class Store:
    def __init__(self, folder: Path | str):
        self.dir = Path(folder); self.lock = threading.RLock()
        self._settings = {**DEFAULTS, **_read(self.dir / "settings.json", {})}
        saved = _read(self.dir / "devices.json", {})
        self._devices = {n: {**d, **(saved.get(n) or {})} for n, d in DEVICES.items()}
        self._notify = pushover.clean_prefs(None, NOTIFY, _read(self.dir / "notify.json", {}))
        self._state = {"mode": "off", "on_until": None, "on_since": None, "off_since": None, "rest_until": None, **_read(self.dir / "state.json", {})}
        if self._state["mode"] not in MODES: self._state["mode"] = "off"
        h = _read(self.dir / "history.json", {})
        self._hist = {"temps": h.get("temps") or [], "switch": h.get("switch") or [], "energy": h.get("energy") or [], "events": h.get("events") or []}
        self._saved_hist = time.time()

    # ---- settings, devices, notifications
    def settings(self) -> dict:
        with self.lock: return dict(self._settings)

    def set_settings(self, body) -> dict:
        with self.lock:
            new = clean_settings(body, self._settings)
            notify = pushover.clean_prefs(body.get("notify"), NOTIFY, self._notify) if isinstance(body, dict) else self._notify
            self._settings, self._notify = new, notify
            _write(self.dir / "settings.json", new); _write(self.dir / "notify.json", notify)
            return dict(new)

    def notify(self) -> dict:
        with self.lock: return json.loads(json.dumps(self._notify))

    def device(self, name: str) -> dict:
        with self.lock: return dict(self._devices[name])

    def devices_masked(self) -> dict:
        with self.lock: return {n: masked(d) for n, d in self._devices.items()}

    def set_device(self, name: str, body) -> dict:
        if name not in DEVICES: raise KeyError(name)
        with self.lock:
            self._devices[name] = clean_device(name, body, self._devices[name])
            _write(self.dir / "devices.json", self._devices)
            return masked(self._devices[name])

    # ---- the mode and the switch's own times
    def state(self) -> dict:
        with self.lock: return dict(self._state)

    def update_state(self, **kw) -> dict:
        with self.lock:
            self._state.update(kw); _write(self.dir / "state.json", self._state); return dict(self._state)

    # ---- history
    def add_temp(self, t: float, c: float, rh: float | None) -> None:
        with self.lock:
            T = self._hist["temps"]
            if T and t - T[-1][0] < SAMPLE_S: return
            T.append([round(t), round(c, 2), rh]); self._prune(t); self._save_hist(t)

    def add_switch(self, t: float, on: bool) -> None:
        with self.lock:
            S = self._hist["switch"]
            if S and S[-1][1] == on: return
            S.append([round(t), on]); self._prune(t); self._save_hist(t, now=True)

    def add_energy(self, t: float, hour: float, wh: float) -> None:
        """Add `wh` to the hour that starts at `hour` (local time); saved with the 5-minute history save."""
        with self.lock:
            E = self._hist["energy"]
            if E and E[-1][0] == round(hour): E[-1][1] = round(E[-1][1] + wh, 3)
            else: E.append([round(hour), round(wh, 3)]); self._prune(t)
            self._save_hist(t)

    def add_event(self, t: float, text: str) -> None:
        with self.lock:
            self._hist["events"].append([round(t), text]); self._hist["events"] = self._hist["events"][-300:]; self._save_hist(t, now=True)

    def history(self) -> dict:
        with self.lock: return json.loads(json.dumps(self._hist))

    def _prune(self, t: float) -> None:
        cut = t - KEEP_S
        self._hist["temps"] = [x for x in self._hist["temps"] if x[0] >= cut]
        self._hist["energy"] = [x for x in self._hist["energy"] if x[0] >= cut - 3600]
        S = self._hist["switch"]; old = [x for x in S if x[0] < cut]
        self._hist["switch"] = ([[round(cut), old[-1][1]]] if old else []) + [x for x in S if x[0] >= cut]   # keep the state at the cut

    def _save_hist(self, t: float, now: bool = False) -> None:
        if now or t - self._saved_hist >= SAMPLE_S:
            _write(self.dir / "history.json", self._hist); self._saved_hist = t
