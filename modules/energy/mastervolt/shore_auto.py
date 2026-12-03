"""Shore power on: a chosen operating mode switched on by itself (the user's choice of 2026-12-03: the Charger House was
forgotten after starting the generator).

Off by default; the switch and the mode (Generator or Marina, the two modes that switch the Charger House on) are kept in
data/shore_auto.json, not in the settings table (whose API is pinned to 1.22.2 by the golden test). It acts only when
shore power goes from off to on and has stayed on for 30 s (notify.Notifier.shore_seen: a flicker is ignored, and the
state found after a start is the baseline, so a restart with shore power on switches nothing). The mode goes through
exactly the same verified path as the mode buttons of the Control page (DeviceControls.set_operating_mode: every write
read back, the Engine ECU never switched off), in its own thread, so the history recorder that saw the change is not
held up. The result, applied or not, goes to the phone (the shore power notification's priority and sound, also when
that notification is off) and to the log.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

log = logging.getLogger("mastervolt")
MODES = {"generator": "Generator", "marina": "Marina"}
DEFAULTS = {"on": False, "mode": "generator"}


class ShoreAuto:
    def __init__(self, data_dir: Path, apply_mode: Callable[[str], dict], notify: Callable[[str], None] | None = None, clock=time.time):
        self.file = Path(data_dir) / "shore_auto.json"
        self.apply_mode, self.notify, self.clock = apply_mode, notify or (lambda text: None), clock
        self._lock = threading.Lock()
        self.last: dict | None = None        # {"t", "mode", "ok", "error"}: the last time it acted (not kept over a restart)

    def settings(self) -> dict:
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        out = dict(DEFAULTS)
        if isinstance(saved, dict):
            if isinstance(saved.get("on"), bool):
                out["on"] = saved["on"]
            if saved.get("mode") in MODES:
                out["mode"] = saved["mode"]
        return out

    def set(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("on and mode expected")
        unknown = set(body) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"unknown setting {sorted(unknown)[0]}")
        new = self.settings()
        if "on" in body:
            if not isinstance(body["on"], bool):
                raise ValueError("on must be true or false")
            new["on"] = body["on"]
        if "mode" in body:
            if body["mode"] not in MODES:
                raise ValueError("mode must be " + " or ".join(MODES))
            new["mode"] = body["mode"]
        with self._lock:
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(new), encoding="utf-8")
            tmp.replace(self.file)
        log.info("Shore power auto mode: %s, %s", "on" if new["on"] else "off", MODES[new["mode"]])
        return self.status()

    def status(self) -> dict:
        return {**self.settings(), "modes": MODES, "last": self.last}

    def shore_connected(self, wait: bool = False) -> None:
        """Shore power has just come on (stable for 30 s). Applies the chosen mode when this is switched on."""
        s = self.settings()
        if not s["on"]:
            return
        t = threading.Thread(target=self._apply, args=(s["mode"],), daemon=True, name="shore-auto-mode")
        t.start()
        if wait:
            t.join()

    def _apply(self, mode: str) -> None:
        name = MODES[mode]
        log.warning("Shore power ON: switching to %s mode (automatic)", name)
        try:
            self.apply_mode(mode)
        except Exception as exc:  # a failed or partly applied mode: said, never retried by itself
            self.last = {"t": self.clock(), "mode": mode, "ok": False, "error": str(exc)}
            log.error("Shore power ON: %s mode not (fully) applied: %s", name, exc)
            self.notify(f"Shore power ON, but {name} mode could not be switched on: {exc}")
            return
        self.last = {"t": self.clock(), "mode": mode, "ok": True, "error": None}
        log.info("Shore power ON: %s mode switched on (automatic)", name)
        self.notify(f"Shore power ON: {name} mode switched on automatically")
