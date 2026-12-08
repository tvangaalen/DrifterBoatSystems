"""The thermostat's decision, a pure function: whether the heater should be on, and why. No I/O, no clock of its own.

Safety first, in this order (the user's choice of mockup 4, 2026-12-08):
  1. no fresh reading (older than `stale_s`)      -> off  (nothing is decided on an old temperature)
  2. at or above `max_c`                           -> off
  3. resting after the maximum on time             -> off
  4. on for `max_on_s` in one go                   -> off, and a rest of `rest_s` starts (the controller keeps it)
  4b. *Shore power only* and no shore power (or unknown) -> off, also the frost guard and mode On (never on the inverter)
  5. frost guard: below `frost_c`                  -> on, also in mode Off
  6. mode Off -> off; mode On (until `on_until`)   -> on
  7. Auto: the target of the day/night schedule; on at target - hysteresis, off at target + hysteresis
  8. never on again within `min_off_s` of switching off (a heater or compressor should not cycle)
"""
from __future__ import annotations

from dataclasses import dataclass

MODES = ("off", "auto", "on")


def minutes(hhmm: str) -> int:
    h, m = str(hhmm).split(":")
    return int(h) * 60 + int(m)


def schedule(settings: dict, minute_of_day: int) -> tuple[str, float]:
    """("day" or "night", its target) at a local minute of the day (0..1439)."""
    day, night = minutes(settings["day_from"]), minutes(settings["night_from"])
    in_day = day <= minute_of_day < night if day < night else not (night <= minute_of_day < day)
    return ("day", settings["day_c"]) if in_day else ("night", settings["night_c"])


@dataclass
class Decision:
    on: bool
    reason: str          # a short text for the page and the log
    safety: str | None = None   # "stale", "max_temp", "max_on", "rest": a safety stop (pushed by the controller)
    frost: bool = False
    rest: bool = False   # True: start the rest after the maximum on time now
    period: str = ""     # "day" or "night"
    target: float | None = None
    hold: str | None = None  # "shore": held off by *Shore power only* (not a fault: not pushed)


def decide(s: dict, *, now: float, minute_of_day: int, mode: str, on_until: float | None, temp: float | None,
           read_at: float | None, is_on: bool, on_since: float | None, off_since: float | None, rest_until: float | None, shore: bool | None = None) -> Decision:
    period, target = schedule(s, minute_of_day)
    d = lambda on, reason, **kw: Decision(on, reason, period=period, target=target, **kw)
    if temp is None or read_at is None or now - read_at > s["stale_s"]:
        return d(False, "No fresh temperature reading", safety="stale")
    if temp >= s["max_c"]:
        return d(False, f"At or above the maximum of {s['max_c']:g} °C", safety="max_temp")
    if rest_until is not None and now < rest_until:
        return d(False, "Resting after the maximum on time", safety="rest")
    if is_on and on_since is not None and now - on_since >= s["max_on_s"]:
        return d(False, "Maximum on time reached", safety="max_on", rest=True)
    if s.get("shore_only") and shore is not True:
        return d(False, "Shore power only: no shore power" if shore is False else "Shore power only: shore power unknown", hold="shore")
    wait = not is_on and off_since is not None and now - off_since < s["min_off_s"]
    if s["frost_on"] and temp < s["frost_c"]:
        return d(False, "Frost guard: minimum off time", frost=True) if wait else d(True, f"Frost guard: below {s['frost_c']:g} °C", frost=True)
    if mode == "off":
        return d(False, "Mode Off")
    if mode == "on" and (on_until is None or now < on_until):
        return d(False, "On: minimum off time") if wait else d(True, "Mode On")
    hyst = s["hysteresis_c"]
    if is_on:
        return d(temp < target + hyst, f"Heating to {target + hyst:.1f} °C" if temp < target + hyst else f"Reached {target + hyst:.1f} °C")
    if temp <= target - hyst:
        return d(False, "Minimum off time") if wait else d(True, f"Below {target - hyst:.1f} °C")
    return d(False, f"Idle: on below {target - hyst:.1f} °C")
