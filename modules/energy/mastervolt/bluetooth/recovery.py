"""Bluetooth that got stuck recovers by itself: the PC's Bluetooth adapter restarted when no battery was read for a while.

On 2026-12-06 none of the three DALY BMS units could be found from 11:49 to 22:58, while they were fine before and after;
what brought them back was the adapter starting again (Windows event BTHUSB 18 at 22:58:29, Battery 3 read 19 s later).
So (the user's request of 2026-12-07): when no BMS status has been read for `after_s` (15 min, counted from the start
too, so a fresh start gets its time), the adapter is restarted (`pnputil /restart-device`, the same as switching
Bluetooth off and on; the BMS workers' supervisor rebuilds their links). Still nothing `after_s` later: once more, and
the phone is told; after that at most once every `retry_s` (1 h). When readings come back after that message, the phone
hears that too. Every step goes to bluetooth.log. Never while a BMS control (MOS/SOC) is running.
"""

from __future__ import annotations

import logging
import subprocess
import threading
import time
from collections.abc import Callable

from .events import ble_log

log = logging.getLogger("mastervolt")
FIND_ADAPTERS = ("Get-PnpDevice -Class Bluetooth -PresentOnly | Where-Object { $_.InstanceId -match '^(USB|PCI)\\\\' } "
                 "| Select-Object -ExpandProperty InstanceId")


def restart_adapter(run=subprocess.run) -> str:
    """Restarts the PC's Bluetooth radio(s) (USB or PCI devices of class Bluetooth); the instance ids restarted."""
    found = run(["powershell", "-NoProfile", "-NonInteractive", "-Command", FIND_ADAPTERS], capture_output=True, text=True, timeout=60)
    ids = [line.strip() for line in (found.stdout or "").splitlines() if line.strip()]
    if not ids:
        raise RuntimeError("no Bluetooth adapter found")
    for instance in ids:
        r = run(["pnputil", "/restart-device", instance], capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            raise RuntimeError(f"pnputil /restart-device {instance}: exit {r.returncode} {(r.stdout or r.stderr or '').strip()[:200]}")
    return ", ".join(ids)


class BluetoothRecovery:
    def __init__(self, last_ok: Callable[[], float | None], restart: Callable[[], str] = restart_adapter,
                 notify: Callable[[str], None] | None = None, busy: Callable[[], bool] = lambda: False,
                 clock=time.monotonic, after_s: float = 900, retry_s: float = 3600):
        self.last_ok, self.restart, self.notify, self.busy, self.clock = last_ok, restart, notify or (lambda text: None), busy, clock
        self.after_s, self.retry_s = after_s, retry_s
        self.started = clock()
        self.attempts = 0                    # restarts since the last good read
        self.last_attempt: float | None = None
        self.told = False                    # the phone was told that a restart did not help
        self.last: dict | None = None        # {"t", "ok", "detail"}: the last restart (wall clock)

    def _quiet(self, now: float) -> float:
        ok = self.last_ok()
        return now - max(ok if ok is not None else self.started, self.started)

    def tick(self) -> None:
        now, ok = self.clock(), self.last_ok()
        if self.attempts and ok is not None and self.last_attempt is not None and ok > self.last_attempt:
            mins = round((ok - self.last_attempt) / 60)
            log.warning("Bluetooth back: battery readings again %d min after restarting the adapter", mins)
            ble_log.log("BLUETOOTH", "recovered", f"battery readings again after {self.attempts} adapter restart(s)", success=True)
            if self.told:
                self.notify(f"Bluetooth back: the batteries are read again (after {self.attempts} automatic restarts of the Bluetooth adapter)")
            self.attempts, self.last_attempt, self.told = 0, None, False
        if self._quiet(now) < self.after_s or self.busy():
            return
        if self.last_attempt is not None and now - self.last_attempt < (self.after_s if self.attempts < 2 else self.retry_s):
            return
        quiet_min = round(self._quiet(now) / 60)
        self.attempts += 1
        self.last_attempt = now
        try:
            detail = self.restart()
            self.last = {"t": time.time(), "ok": True, "detail": detail}
            log.warning("Bluetooth: no battery read for %d min; adapter restarted (%s), attempt %d", quiet_min, detail, self.attempts)
            ble_log.log("BLUETOOTH", "adapter_restart", f"no battery read for {quiet_min} min; restarted {detail} (attempt {self.attempts})", failure=True)
        except Exception as exc:   # said, and tried again later
            self.last = {"t": time.time(), "ok": False, "detail": str(exc)}
            log.error("Bluetooth: adapter restart failed: %s", exc)
            ble_log.log("BLUETOOTH", "adapter_restart_failed", str(exc), failure=True)
        if self.attempts == 2 and not self.told:
            self.told = True
            how = "restarted twice" if self.last and self.last["ok"] else f"could not be restarted ({self.last['detail'] if self.last else '?'})"
            self.notify(f"No battery (BMS) readings for {quiet_min} min. The Bluetooth adapter was {how} automatically; "
                        "it is tried again every hour. Check that the BMS units are awake and the DALY phone app is closed.")

    def run(self, stop: threading.Event, every_s: float = 60) -> None:
        while not stop.wait(every_s):
            try:
                self.tick()
            except Exception:   # never let the watcher die
                log.exception("Bluetooth recovery check failed")

    def status(self) -> dict:
        return {"attempts": self.attempts, "last": self.last}
