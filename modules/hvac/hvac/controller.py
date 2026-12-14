"""The loop: every TICK_S read the sensor and the switch, decide (thermostat.py), switch and verify, log and push.

- It only switches when it knows the switch's state, and verifies every command by reading the switch back.
- A safety stop (no fresh reading, too warm, the maximum on time) and a switch that has not answered for
  SWITCH_SILENT_S are pushed once per episode; the frost guard switching on is pushed once per episode.
- A silent switch is not pushed while the energy module reports no shore power and the inverter off (the switch then
  has no power: the user's choice of 2026-12-14); asked only while the switch is silent. Once power is back the switch
  gets SWITCH_SILENT_S again before it is pushed. Unknown (energy module not answering) is pushed as before.
- The switch's state is followed even when someone uses the Tuya app: the times on/off count from what it really did.
- The switch's own power reading (the same read, no extra traffic) is shown and added up into Wh per hour: power x the
  time since the previous read, only when that read is at most METER_GAP_S old (a gap is not guessed).
- Never without both devices set up: until then nothing is sent and nothing is pushed.
"""
from __future__ import annotations

import logging, threading, time
from datetime import datetime

from common import pushover, timefmt
from hvac import shore as shore_io, tuya as tuya_io
from hvac.store import EVENTS, LIMITS, Store
from hvac.thermostat import decide

TICK_S = 10
SWITCH_SILENT_S = 300
METER_GAP_S = 60
EMERGENCY_RETRY_S, EMERGENCY_EXPIRE_S = 60, 3600
log = logging.getLogger("hvac")


def hour_start(t: float) -> float:
    return datetime.fromtimestamp(t).replace(minute=0, second=0, microsecond=0).timestamp()


def _num(x) -> float | None:
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else None


def meter(dev: dict, dps: dict) -> dict:
    """The switch's power (W), current (A) and voltage (V) from its data points; None where it has none."""
    p, a, v = (_num(dps.get(dev.get(k) or "")) for k in ("power_dp", "current_dp", "volt_dp"))
    return {"power_w": None if p is None else round(p / (dev.get("power_scale") or 10), 1),
            "current_a": None if a is None else round(a / 1000, 3), "voltage_v": None if v is None else round(v / 10, 1)}


NO_METER = {"power_w": None, "current_a": None, "voltage_v": None}


def local_minute(t: float) -> int:
    d = datetime.fromtimestamp(t)
    return d.hour * 60 + d.minute


class Notifier:
    """Pushover through the shared keys (<DRIFTER_DATA>\\pushover.json, the System page), from its own thread."""
    def __init__(self, shared):
        self.shared = shared

    def keys(self):
        found = pushover.find_keys(self.shared)
        return found[0] if found else None

    @property
    def configured(self) -> bool:
        return self.keys() is not None

    def send(self, title: str, message: str, priority: int = 0, sound: str = "", expire: int | None = None) -> None:
        k = self.keys()
        if not k: log.info("no Pushover keys, not sent: %s", title); return
        data = {"token": k["token"], "user": k["user"], "title": title, "message": message, "priority": priority, "timestamp": int(time.time())}
        if sound: data["sound"] = sound
        if priority == 2: data.update(retry=EMERGENCY_RETRY_S, expire=expire or EMERGENCY_EXPIRE_S)

        def post():
            err = None
            for attempt in range(5):
                try: pushover.post("messages.json", data, "Drifter HVAC"); log.info("notification sent: %s", title); return
                except pushover.PushoverError as e:
                    if e.code < 500: log.error("notification rejected by Pushover (%d): %s", e.code, e.detail); return
                    err = e
                except Exception as e: err = e
                time.sleep(min(60, 5 * 2 ** attempt))
            log.error("notification not sent after 5 tries: %s (%s)", title, err)
        threading.Thread(target=post, daemon=True, name="pushover").start()


class Controller:
    def __init__(self, store: Store, io=tuya_io, notifier: Notifier | None = None, clock=time.time, minute=local_minute, shore=shore_io.read,
                 supply=shore_io.supply):
        self.store, self.io, self.notifier, self.clock, self.minute, self.shore, self.supply = store, io, notifier, clock, minute, shore, supply
        self.no_power = False; self.power_back: float | None = None
        self.shore_state = {"connected": None, "read_at": None, "error": None}
        self.lock = threading.RLock(); self.wake = threading.Event(); self.stop = threading.Event()
        self.sensor = {"temp": None, "humidity": None, "read_at": None, "error": None}
        self.switch = {"on": None, "read_at": None, "error": None, "since_error": None, **NO_METER}
        self.last_power: tuple[float, float] | None = None
        self.decision = None; self.pushed: set[str] = set(); self.last_tick = None
        st = store.state()
        if st["mode"] == "on" and st["on_until"] and clock() >= st["on_until"]: store.update_state(mode="auto", on_until=None)

    # ---- the page's commands
    def set_mode(self, mode: str) -> dict:
        if mode not in ("off", "auto", "on"): raise ValueError("Mode must be off, auto or on")
        now = self.clock(); until = now + self.store.settings()["on_hold_s"] if mode == "on" else None
        with self.lock:
            st = self.store.update_state(mode=mode, on_until=until)
            self._event(now, f"Mode {mode.capitalize()} (app)" + (f" until {timefmt.hm(until)}" if until else ""))
        self.wake.set(); return st

    def notify_test(self, event: str, sound: str, priority) -> bool:
        if event not in EVENTS or sound not in pushover.SOUNDS: raise ValueError("Unknown notification or sound")
        if priority is not None and (isinstance(priority, bool) or priority not in pushover.PRIORITIES): raise ValueError("Unknown priority")
        if not (self.notifier and self.notifier.configured): raise ValueError("Pushover is not set up (System page)")
        p = self.store.notify()[event]["priority"] if priority is None else int(priority)
        self.notifier.send(f"Test: {EVENTS[event]}", f"Test: sound {sound or 'app default'}, priority {pushover.PRIORITIES[p]}.",
                           priority=p, sound=sound, expire=120 if p == 2 else None)
        return True

    # ---- the loop
    def run(self) -> None:
        while not self.stop.is_set():
            try: self.tick()
            except Exception: log.exception("tick failed")
            self.wake.wait(TICK_S); self.wake.clear()

    def configured(self) -> bool:
        return all(self.store.device(n).get("id") and self.store.device(n).get("key") for n in ("switch", "sensor"))

    def tick(self) -> None:
        with self.lock:
            now = self.clock(); s = self.store.settings(); self.last_tick = now
            self._read_sensor(now); is_on = self._read_switch(now); self._read_shore(now, s)
            st = self.store.state()
            if st["mode"] == "on" and st["on_until"] and now >= st["on_until"]:
                st = self.store.update_state(mode="auto", on_until=None); self._event(now, "On ended: back to Auto")
            if is_on is not None: st = self._follow(now, is_on, st)
            dec = decide(s, now=now, minute_of_day=self.minute(now), mode=st["mode"], on_until=st["on_until"], temp=self.sensor["temp"],
                         read_at=self.sensor["read_at"], is_on=bool(is_on), on_since=st["on_since"], off_since=st["off_since"], rest_until=st["rest_until"],
                         shore=self.shore_state["connected"])
            if dec.rest: st = self.store.update_state(rest_until=now + s["rest_s"])
            self.decision = dec
            if not self.configured(): return
            if is_on is not None and dec.on != is_on: self._switch(now, dec.on, dec.reason)
            self._episodes(now, dec)

    def _read_sensor(self, now: float) -> None:
        dev = self.store.device("sensor")
        try:
            dps = self.io.read(dev)
            raw = dps.get(dev["temp_dp"])
            if isinstance(raw, bool) or not isinstance(raw, (int, float)): raise tuya_io.TuyaError(f"no temperature in data point {dev['temp_dp']}")
            hum = dps.get(dev["hum_dp"]); hum = hum if isinstance(hum, (int, float)) and not isinstance(hum, bool) else None
            self.sensor = {"temp": raw / dev["temp_scale"], "humidity": hum, "read_at": now, "error": None}
            self.store.add_temp(now, self.sensor["temp"], hum)
        except tuya_io.TuyaError as e:
            self.sensor = {**self.sensor, "error": str(e)}

    def _read_shore(self, now: float, s: dict) -> None:
        """Only while *Shore power only* is on: asked of the energy module each tick (read-only)."""
        if not s.get("shore_only"): self.shore_state = {"connected": None, "read_at": None, "error": None}; return
        try:
            c = self.shore()
            self.shore_state = {"connected": c, "read_at": now, "error": None if c is not None else "the energy module has no shore power reading"}
        except shore_io.ShoreError as e:
            self.shore_state = {"connected": None, "read_at": self.shore_state.get("read_at"), "error": str(e)}

    def _read_switch(self, now: float) -> bool | None:
        dev = self.store.device("switch")
        try:
            dps = self.io.read(dev); v = dps.get(dev["switch_dp"])
            if not isinstance(v, bool): raise tuya_io.TuyaError(f"no switch state in data point {dev['switch_dp']}")
            self.switch = {"on": v, "read_at": now, "error": None, "since_error": None, **meter(dev, dps)}
            self._count(now, self.switch["power_w"])
            return v
        except tuya_io.TuyaError as e:
            self.switch = {**self.switch, "on": None, "error": str(e), "since_error": self.switch.get("since_error") or now, **NO_METER}
            self.last_power = None
            return None

    def _count(self, now: float, w: float | None) -> None:
        """Add the energy since the previous power reading (its power for the time between) to this hour."""
        last = self.last_power
        self.last_power = None if w is None else (now, w)
        if last and 0 < now - last[0] <= METER_GAP_S and last[1] > 0: self.store.add_energy(now, hour_start(now), last[1] * (now - last[0]) / 3600)

    def _follow(self, now: float, is_on: bool, st: dict) -> dict:
        """Keep on_since/off_since to what the switch really did (also when switched in the Tuya app)."""
        if is_on and st["on_since"] is None:
            self.store.add_switch(now, True); return self.store.update_state(on_since=now, off_since=None)
        if not is_on and st["on_since"] is not None:
            self.store.add_switch(now, False); return self.store.update_state(on_since=None, off_since=now)
        if st["on_since"] is None and st["off_since"] is None: return self.store.update_state(off_since=now - 86400)   # first start: no wait
        return st

    def _switch(self, now: float, on: bool, reason: str) -> None:
        dev = self.store.device("switch")
        try:
            self.io.set_switch(dev, on)
            got = self.io.read(dev).get(dev["switch_dp"])
        except tuya_io.TuyaError as e:
            log.error("could not switch %s: %s", "on" if on else "off", e); self._event(now, f"Switch {'on' if on else 'off'} failed: {e}"); return
        if got is not on:
            log.error("switch %s not confirmed (reads %r)", "on" if on else "off", got); self._event(now, f"Switch {'on' if on else 'off'} not confirmed"); return
        self.switch = {**self.switch, "on": on, "read_at": now, "error": None, "since_error": None}
        self.store.add_switch(now, on)
        self.store.update_state(**({"on_since": now, "off_since": None} if on else {"on_since": None, "off_since": now}))
        self._event(now, f"{'On' if on else 'Off'}: {reason}")

    def _episodes(self, now: float, dec) -> None:
        temp = self.sensor["temp"]
        if dec.safety in ("stale", "max_temp", "max_on"):
            key = "safety:" + dec.safety
            if key not in self.pushed:
                self.pushed.add(key); self._event(now, f"Safety stop: {dec.reason}")
                self._push("safety", f"Heater held OFF: {dec.reason}" + (f" ({temp:.1f} °C)" if temp is not None and dec.safety != "stale" else ""))
        elif dec.safety is None:
            self.pushed -= {"safety:stale", "safety:max_temp", "safety:max_on"}
        if dec.hold == "shore" and "shore" not in self.pushed: self.pushed.add("shore"); self._event(now, f"Held off: {dec.reason}")
        elif dec.hold != "shore" and "shore" in self.pushed: self.pushed.discard("shore"); self._event(now, "Shore power back: no longer held off" if self.store.settings().get("shore_only") else "Shore power only switched off")
        silent = self.switch.get("since_error")
        self._check_power(now, silent)
        if silent and not self.no_power and now - max(silent, self.power_back or 0) >= SWITCH_SILENT_S:
            if "switch" not in self.pushed:
                self.pushed.add("switch"); self._event(now, "Switch not answering")
                self._push("safety", f"The HVAC switch has not answered for {round((now - silent) / 60)} min: {self.switch.get('error')}")
        elif not silent: self.pushed.discard("switch")
        if dec.frost and dec.on and "frost" not in self.pushed:
            self.pushed.add("frost"); self._push("frost", f"Frost guard switched the heater on at {temp:.1f} °C")
        elif not dec.frost: self.pushed.discard("frost")

    def _check_power(self, now: float, silent: float | None) -> None:
        """While the switch is silent: has it any power? None without shore power and with the inverter off."""
        if not silent: self.no_power = False; self.power_back = None; return
        try: sup = self.supply()
        except shore_io.ShoreError: sup = {}
        off = sup.get("shore") is False and sup.get("inverter") is False
        if off and not self.no_power: self._event(now, "Switch has no power: no shore power and the inverter off (no alarm)")
        elif self.no_power and not off: self.power_back = now; self._event(now, "Power back for the switch: no alarm for another 5 min")
        self.no_power = off

    def _push(self, event: str, message: str) -> None:
        p = self.store.notify()[event]
        if not p.get("on", True) or not self.notifier: return
        try: self.notifier.send(EVENTS[event], message, priority=p["priority"], sound=p["sound"])
        except Exception: log.exception("notification failed")

    def _event(self, now: float, text: str) -> None:
        log.info("%s", text); self.store.add_event(now, text)

    # ---- what the page shows
    def snapshot(self) -> dict:
        with self.lock:
            now = self.clock(); st = self.store.state(); s = self.store.settings(); d = self.decision
            on_for = now - st["on_since"] if st["on_since"] else None
            return {"now": now, "mode": st["mode"], "on_until": st["on_until"], "rest_until": st["rest_until"] if st["rest_until"] and st["rest_until"] > now else None,
                    "sensor": dict(self.sensor), "switch": {**self.switch, "no_power": self.no_power}, "on_for_s": on_for, "configured": self.configured(),
                    "decision": None if d is None else {"on": d.on, "reason": d.reason, "safety": d.safety, "frost": d.frost, "period": d.period, "target": d.target, "hold": d.hold},
                    "shore": dict(self.shore_state), "energy": self._totals(now),
                    "settings": s, "limits": {k: [lo, hi] for k, (_n, lo, hi, _w) in LIMITS.items()}, "devices": self.store.devices_masked(), "notify": self.store.notify(), "events": EVENTS,
                    "notifications": bool(self.notifier and self.notifier.configured), "last_tick": self.last_tick,
                    "log": self.store.history()["events"][-60:][::-1]}

    def _totals(self, now: float) -> dict:
        """kWh today, yesterday and the last 7 days (today included), from the hourly Wh."""
        mid = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        E = self.store.history()["energy"]
        k = lambda a, b: round(sum(wh for t, wh in E if a <= t < b) / 1000, 3)
        return {"today_kwh": k(mid, mid + 86400), "yesterday_kwh": k(mid - 86400, mid), "week_kwh": k(mid - 6 * 86400, mid + 86400)}

    def history(self, span: str) -> dict:
        """Minutes on and kWh per hour (today, yesterday) or per day (week), the temperatures and the times the heater was on ([from, to])."""
        now = self.clock(); h = self.store.history(); S = h["switch"]
        mid = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        if span == "today": start, step, n = mid, 3600, 24
        elif span == "yesterday": start, step, n = mid - 86400, 3600, 24
        elif span == "week": start, step, n = mid - 6 * 86400, 86400, 7
        else: raise ValueError("range must be today, yesterday or week")
        end = start + step * n; on_s = [0.0] * n; switches = 0; spans = []
        for i, (t, on) in enumerate(S):
            if on and t >= start and t < end: switches += 1
            if not on: continue
            t1 = S[i + 1][0] if i + 1 < len(S) else now
            a, b = max(t, start), min(t1, end, now)
            if a < b: spans.append([round(a), round(b)])
            while a < b:
                k = int((a - start) // step); edge = min(b, start + (k + 1) * step); on_s[k] += edge - a; a = edge
        temps = [x for x in h["temps"] if start <= x[0] < end]
        kwh = [0.0] * n
        for t, wh in h["energy"]:
            if start <= t < end: kwh[int((t - start) // step)] += wh / 1000
        return {"kwh": [round(x, 3) for x in kwh], "range": span, "start": start, "step": step, "minutes": [round(x / 60) for x in on_s], "on_s": round(sum(on_s)),
                "switch_ons": switches, "temps": temps, "on": spans}
