"""A MasterBus device that stops answering is told to the phone (the user's choice of 2026-12-07, after the Alpha Pro had
been off since a power loss and was noticed only through an empty chart).

The poll loop notes, per device, when it last answered (MasterBusService.last_answer). A device counts as silent when it
has not answered for SILENT_S (5 min), counted from the start too, so a device that is off at a start is found as well.
The Solar controller may sleep through a night without sun (seen 2026-12-06/07), so it gets SLEEPY_S (14 h). Nothing is
judged while no device answers at all (the USB Link itself is away: that is not a device's fault). Each silence is told
once, and its return once; what was told is kept in data/masterbus_silent.json, so a restart does not repeat it.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .registry import DEVICE_INFO, SOLAR

log = logging.getLogger("mastervolt.masterbus")
SILENT_S = 300
SLEEPY_S = {SOLAR: 14 * 3600}
LABELS = {"charger_house": "the Charge house (shore power, inverter, house charger)", "solar": "the Solar charge controller",
          "alternator": "the Alpha Pro alternator regulator", "yanmar": "the Yanmar engine ECU interface",
          "charger_bow": "the Mass charger of the bow battery", "charger_start": "the Mass charger of the start battery",
          "start_shunt": "the MasterShunt of the start battery", "bow_shunt": "the MasterShunt of the bow battery",
          "house_shunt": "the MasterShunt of the house battery"}


def describe(addr: int) -> str:
    info = DEVICE_INFO.get(addr, {})
    return f"{info.get('name', hex(addr))} ({LABELS.get(info.get('role', ''), 'MasterBus device')})"


class DeviceWatch:
    def __init__(self, last_answer: Callable[[], dict], devices, data_dir: Path, notify: Callable[[str], None] | None = None,
                 clock=time.monotonic, wall=time.time):
        self.last_answer, self.devices = last_answer, list(devices)
        self.file = Path(data_dir) / "masterbus_silent.json"
        self.notify, self.clock, self.wall = notify or (lambda text: None), clock, wall
        self.started = clock()
        self.told = self._load()                 # {addr hex: wall time the silence was told}

    def _load(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            return {str(k): float(v) for k, v in d.get("told", {}).items()} if isinstance(d, dict) else {}
        except (OSError, ValueError, TypeError, AttributeError):
            return {}

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps({"told": self.told}), encoding="utf-8")
        tmp.replace(self.file)

    def _silent_for(self, addr: int, seen: dict, now: float) -> float:
        return now - max(seen.get(addr, self.started), self.started)

    def silent(self) -> dict:
        """{addr: seconds without an answer} of the devices counted as silent now ({} while no device answers at all)."""
        now, seen = self.clock(), dict(self.last_answer())
        if not any(now - t < SILENT_S for t in seen.values()):
            return {}
        return {a: s for a in self.devices if (s := self._silent_for(a, seen, now)) >= SLEEPY_S.get(a, SILENT_S)}

    def tick(self) -> None:
        now, seen = self.clock(), dict(self.last_answer())
        if not any(now - t < SILENT_S for t in seen.values()):
            return                                # the Link is away or the service just started: judge nothing
        changed = False
        for addr in self.devices:
            key, quiet = f"{addr:06X}", self._silent_for(addr, seen, now)
            if key not in self.told and quiet >= SLEEPY_S.get(addr, SILENT_S):
                since = time.strftime("%H:%M", time.localtime(self.wall() - quiet))
                log.warning("MasterBus: %s gives no answer since %s", describe(addr), since)
                self.notify(f"MasterBus: {describe(addr)} gives no answer since {since}. Is it switched on and connected?")
                self.told[key], changed = self.wall(), True
            elif key in self.told and addr in seen and now - seen[addr] < SILENT_S:
                log.info("MasterBus: %s answers again", describe(addr))
                self.notify(f"MasterBus: {describe(addr)} answers again")
                del self.told[key]
                changed = True
        if changed:
            self._save()

    def status(self) -> list:
        """Per device: name and whether it is silent now (for the app)."""
        quiet = self.silent()
        return [{"address": f"{a:06X}", "name": DEVICE_INFO.get(a, {}).get("name", hex(a)), "silent": a in quiet,
                 "silent_s": round(quiet[a]) if a in quiet else None} for a in self.devices]

    def run(self, stop: threading.Event, every_s: float = 30) -> None:
        while not stop.wait(every_s):
            try:
                self.tick()
            except Exception:
                log.exception("MasterBus device check failed")
