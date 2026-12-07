"""A house battery that is nearly empty or switches itself off is told to the phone (the user's choice of 2026-12-07:
that morning Battery 3 and 2 cut off at 09:09/09:10 on one cell at 2.80 V, Battery 1 at about 09:28, and the house bus,
the PC and the Alpha Pro went dark; the shown SOC still said 14 %, so only the cells told the truth).

From each fresh BMS reading (at most 5 min old):
* the BMS's own alarm "Cell voltage low" level 1 (a warning), then level 2 (about to cut off): told once per level;
* the discharge MOSFET going from on to off without a MOS/SOC control from the app in the 3 minutes before: the BMS
  switched the battery off itself - told once, with the lowest cell and how many batteries still carry the load.
A battery is armed again only when it has been without a low-cell alarm and with discharge on for 30 min (no repeats on
a flicker). What was told is kept in data/battery_alerts.json, so a restart in the middle does not tell it again.
The SOC alarms are not used: the SOC drifts (it said 14 % with empty cells).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

log = logging.getLogger("mastervolt")
LOW_RE = re.compile(r"cell voltage low\W*level\s*(\d)", re.I)
FRESH_S = 300
CONTROL_GRACE_S = 180
REARM_S = 1800


def low_level(alarms) -> int:
    """The highest "Cell voltage low" level among the BMS alarms (0: none)."""
    return max([int(m.group(1)) for a in alarms or [] if (m := LOW_RE.search(str(a)))] or [0])


def _age(reading: dict, now: float) -> float | None:
    try:
        return now - datetime.fromisoformat(str(reading["captured_at"])).timestamp()
    except (KeyError, ValueError, TypeError):
        return None


class BatteryAlerts:
    def __init__(self, batteries: Callable[[], dict], data_dir: Path, notify: Callable[[str], None] | None = None,
                 last_control: Callable[[], dict] = dict, clock=time.monotonic, wall=time.time):
        self.batteries, self.notify, self.last_control, self.clock, self.wall = batteries, notify or (lambda text: None), last_control, clock, wall
        self.file = Path(data_dir) / "battery_alerts.json"
        self.state = self._load()          # {battery: {"level": told low level, "off": told cut-off, "ok_since": wall or None}}
        self.prev_dis: dict[str, bool] = {}

    def _load(self) -> dict:
        try:
            d = json.loads(self.file.read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _save(self) -> None:
        self.file.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.file.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state), encoding="utf-8")
        tmp.replace(self.file)

    def tick(self) -> None:
        now_wall, now = self.wall(), self.clock()
        readings = {k: v for k, v in (self.batteries() or {}).items() if isinstance(v, dict)}
        fresh = {k: v for k, v in readings.items() if (a := _age(v, now_wall)) is not None and a < FRESH_S}
        changed = False
        for name, r in sorted(fresh.items()):
            st = self.state.setdefault(name, {"level": 0, "off": False, "ok_since": None})
            cells = [c for c in r.get("cells_mv") or [] if isinstance(c, (int, float))]
            low = f"{min(cells) / 1000:.2f} V" if cells else "?"
            label = name.title()
            level, dis = low_level(r.get("alarms")), r.get("discharge_mosfet_on")
            if level > st["level"]:
                what = "about to switch itself off" if level >= 2 else "low"
                self.notify(f"{label}: cell voltage {what} (lowest cell {low}). Charge the house batteries.")
                log.warning("%s: cell voltage low level %d (lowest cell %s)", label, level, low)
                st["level"], changed = level, True
            was = self.prev_dis.get(name)
            self.prev_dis[name] = dis
            by_app = now - self.last_control().get(name, -1e9) < CONTROL_GRACE_S
            if was is True and dis is False and not by_app and not st["off"]:
                on = [k for k, v in fresh.items() if k != name and v.get("discharge_mosfet_on") is True]
                rest = f"{len(on)} other batter{'y' if len(on) == 1 else 'ies'} still carr{'ies' if len(on) == 1 else 'y'} the load" if on else "no battery carries the load any more"
                self.notify(f"{label} switched itself off (discharge), lowest cell {low}; {rest}. Charge now.")
                log.warning("%s switched itself off (discharge), lowest cell %s", label, low)
                st["off"], changed = True, True
            if level == 0 and dis is True:                        # healthy again: armed after REARM_S
                if st["ok_since"] is None:
                    st["ok_since"], changed = now_wall, True
                elif (st["level"] or st["off"]) and now_wall - st["ok_since"] >= REARM_S:
                    st.update(level=0, off=False)
                    changed = True
            elif st["ok_since"] is not None:
                st["ok_since"], changed = None, True
        if changed:
            self._save()

    def run(self, stop: threading.Event, every_s: float = 20) -> None:
        while not stop.wait(every_s):
            try:
                self.tick()
            except Exception:
                log.exception("Battery alert check failed")
