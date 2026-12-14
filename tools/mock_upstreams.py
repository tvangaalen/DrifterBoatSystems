"""Fake module servers with made-up data, for developing and testing the Drifter page without the boat.

Never point this at, or run it instead of, the real servers: it only simulates. Commands change the fake state so
the page's controls can be tried. Positions are a made-up spot, not an anchorage of this boat.
Usage: py tools/mock_upstreams.py  (ports 18000 power, 18766 anchor, 18095 guard, 18080 washer, 18097 enginelog, 18098 hvac, localhost only)
       --offset N moves every port up by N (the browser tests use 1000, so they never meet a mock someone left running)
"""
from __future__ import annotations

import json, math, os, random, sys, threading, time
from datetime import datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import importlib.util as _ilu

# the engine log's maintenance schedule (stdlib only): the mock works out what is due the way the server does
_spec = _ilu.spec_from_file_location("enginelog_schedule", Path(__file__).resolve().parent.parent / "modules" / "enginelog" / "enginelog" / "schedule.py")
SCHEDULE = _ilu.module_from_spec(_spec); _spec.loader.exec_module(SCHEDULE)

ROOT = Path(__file__).resolve().parent.parent
LAT0, LON0 = 50.0, -30.0          # mid-Atlantic: obviously not a real anchorage
T0 = time.time()


def wobble(a, b, period=40.0):
    return a + (b - a) * (0.5 + 0.5 * math.sin((time.time() - T0) / period))


class Power:
    def __init__(self):
        self.c = {"inverter": 0.0, "charger": 1.0, "support": 0.0, "limit": 10.0, "alt": False,
                  "dev": {"solar": True, "charger_start": True, "charger_bow": False, "engine_ecu": True}}
        self.mos = {n: {"c": True, "d": True} for n in (1, 2, 3)}
        self.settings = {"default_ac_limit": 10, "float_protection_enabled": True, "float_cell_trigger_mv": 3550.0, "float_cell_resume_mv": 3375.0,
                         "bms_refresh_interval": 30, "bms_popup_seconds": 5, "bms_connection_retry_seconds": 5, "balancer_refresh_interval": 60,
                         "balancer_connection_retry_seconds": 30, "history_retention_days": 31}   # the v2 settings table
        self.shore_auto = {"on": False, "mode": "generator", "modes": {"generator": "Generator", "marina": "Marina"}, "last": None}
        self.mode_settings = {"generator_ac_limit": 8}
        self.mb_devices = {"devices": [{"address": "1B7CE1", "name": "CMR Charge house", "silent": False, "silent_s": None}, {"address": "329B8C", "name": "APR Alpha Pro MB", "silent": False, "silent_s": None}]}
        self.notif = {"float_notification": True, "shore_notification": True, "devices_notification": True, "battery_notification": True, "prefs": {"float": {"on": True, "priority": 0, "sound": ""}, "shore": {"on": True, "priority": 0, "sound": ""}, "devices": {"on": True, "priority": 0, "sound": ""}, "battery": {"on": True, "priority": 1, "sound": ""}},
                      "events": {"float": "Chargers switched to float", "shore": "Shore power ON / OFF", "devices": "MasterBus device silent / back", "battery": "House battery low / switched off"}, "pushover_configured": True, "shore_connected": False, "last_sent": None, "last_error": None}
        self.active_mode = None; self.report = {"state": "idle", "days": None, "started_at": None, "finished_at": None, "duration_seconds": None, "markdown": None, "error": None}

    def energy(self):
        solar = wobble(80, 420); soc = wobble(71, 74, 300); hv = 13.1 + soc / 1000
        dc = lambda label, w, v=13.2, **k: {"label": label, "kind": "DC", "voltage": v, "current": w / v, "power": w, **k}
        loads = {"house_ac": {"label": "AC Loads", "kind": "AC", "voltage": 230.0, "current": 0.4, "power": 92.0, "output_frequency": 50.0},
                 "inverter": dc("Inverter", 0.0, inverting=False, supporting=False, enabled=self.c["inverter"] >= .5),
                 "charger_start": dc("Charger Start", 6.0, charge_state="Float"), "charger_bow": dc("Charger Bow", 0.0, charge_state="Off"),
                 "engine_ecu": dc("Engine ECU power", 4.2), "alternator_field": dc("Alternator", 0.0, state="Stop Charge"),
                 "other_dc": dc("Other DC Loads", wobble(60, 140, 17), estimated=False)}
        total = sum(x["power"] for x in loads.values() if x["kind"] == "DC"); batt_w = solar - total
        return {
            "sources": {"shore": {"label": "Shore Power", "kind": "AC", "voltage": 0.0, "current": 0.0, "power": 0.0, "input_frequency": None, "connected": False},
                        "charger_house": dc("Charger House", 0.0, charge_state="Off"),
                        "alternator": {**dc("Alternator", 0.0, 13.9), "running": False, "shaft_running": False, "estimated": False, "temperature": 31.0, "state": "Stop Charge", "control_on": self.c["alt"]},
                        "solar": {**dc("Solar", solar, hv), "panel_voltage": 38.4, "state": "Bulk"}},
            "storage": {"house": {"label": "House Battery", "soc": round(soc, 1), "voltage": hv, "current": batt_w / hv, "power": batt_w, "temperature": 21.5,
                                  "battery_type": "MLI", "capacity": 960.0, "capacity_unit": "Ah", "soc_source": "daly_bms_average", "soc_age_seconds": 12, "max_cell_mv": 3341, "max_cell_battery": "BATTERY 1",
                                  "max_spread_mv": 18, "max_spread_battery": "BATTERY 1"},
                        "start": {"label": "Start Battery", "soc": None, "voltage": 13.4, "current": 0.4, "power": 5.4, "battery_type": "AGM", "capacity": 110.0, "capacity_unit": "Ah"},
                        "bow": {"label": "Bow Battery", "soc": None, "voltage": 12.9, "current": 0.0, "power": 0.0, "battery_type": "AGM", "capacity": 70.0, "capacity_unit": "Ah"}},
            "consumers": loads, "totals": {"dc_input_power": solar, "consumer_power": total, "ac_consumer_power": 92.0},
            "settings": self.settings,
            "high_soc_float_policy": {"enabled": self.settings["float_protection_enabled"], "cell_trigger_mv": self.settings["float_cell_trigger_mv"],
                                      "cell_resume_mv": self.settings["float_cell_resume_mv"], "active": False, "trigger": None, "max_cell_mv": 3341,
                                      "float_latched": False, "last_check_at": time.time()},
            "active_mode": self.active_mode,
            "combimaster": {"inverter_enabled": self.c["inverter"], "charger_enabled": self.c["charger"], "ac_input_limit": self.c["limit"],
                            "ac_support_enabled": self.c["support"], "inverting": 0.0, "charging": 0.0, "supporting": 0.0, "ac_input_present": 0.0, "alarms": 0.0},
            "controls": {k: {"verified": True, "current": v} for k, v in self.c["dev"].items()},
        }

    def bms(self):
        bats = {}
        for n in (1, 2, 3):
            cells = [3330 + random.randint(-6, 6) + (12 if (n == 1 and i == 2) else 0) for i in range(4)]
            bats[f"BATTERY {n}"] = {"state": "connected", "battery": f"BATTERY {n}", "captured_at": datetime.utcnow().isoformat() + "+00:00",
                                    "pack_voltage_v": sum(cells) / 1000, "current_a": wobble(-4, 8) / 3, "state_of_charge_percent": wobble(70, 75, 300) + n,
                                    "remaining_capacity_ah": 210.0 + n, "temperatures_c": [20 + n], "cells_mv": cells, "cell_spread_mv": max(cells) - min(cells),
                                    "charge_mosfet_on": self.mos[n]["c"], "discharge_mosfet_on": self.mos[n]["d"], "balancing_cells": [3] if n == 1 else [],
                                    "alarms": [], "cycles": 40 + n, "error": None,
                                    "soc_charge_curve_percent": 55.0 + n, "soc_discharge_curve_percent": 75.0 + n}   # made up; the server works these out
        return {"busy": False, "control_status": {"busy": False, "phase": "idle", "message": ""}, "batteries": bats, "connected_count": 3,
                "refresh_interval_seconds": self.settings["bms_refresh_interval"]}

    def balancers(self):
        return {"devices": {f"DL-BAL{n}": {"name": f"DL-BAL{n}", "state": "connected", "stale": False, "error": None, "last_success_age_seconds": 20 + n,
                                           "values": [{"service": "00001800-0000-1000-8000-00805f9b34fb"}],   # v2: the GATT services, not readings
                                           "status": {"balance_active": n == 1, "balance_position": 3 if n == 1 else None, "pack_voltage_v": 13.33, "reported_current_a": 0.4 if n == 1 else 0.0,
                                                      "cells_mv": [3331, 3335, 3329 + n, 3333], "cell_delta_mv": 6 + n, "average_cell_mv": 3332, "temperatures_c": [22],
                                                      "alarms": [], "valid_frame_count": 6}} for n in (1, 2, 3)}}

    def chart_data(self, hours):
        """A made-up history sample in the shape of MasterVolt 2.x /api/history/chart-data."""
        now = time.time(); n = 400; dash, bms = [], []
        for i in range(n):
            t = now - hours * 3600 * (1 - i / (n - 1)); day = math.sin((t % 86400) / 86400 * 2 * math.pi - math.pi / 2)
            solar = max(0.0, 380 * day); alt = 600.0 if 0.30 < (i / n) % 0.5 < 0.36 else 0.0; ch = 0.0 if alt else (120.0 if (i // 40) % 3 == 0 else 0.0)
            iso = datetime.fromtimestamp(t).astimezone().isoformat()
            dash.append({"id": i, "captured_at": iso, "source_power": [ch, alt, solar], "source_current": [ch / 13.3, alt / 13.9, solar / 13.3],
                         "load_power": [0.0, 6.0, 0.0, 4.2, 9.0 if alt else 0.0, 80 + 40 * math.sin(i / 7)], "shore_power": ch * 1.1, "shore_connected": ch > 0})
            for b in (1, 2, 3):
                cur = (solar + alt + ch - 140) / 13.3 / 3 + (b - 2) * 0.4; sp = 8 + b * 3 + (6 if alt else 0); base = 3325 + round(20 * day)
                bms.append({"id": i * 3 + b, "captured_at": iso, "battery": f"BATTERY {b}", "voltage": 13.3, "current": round(cur, 1),
                            "remaining": 240 + 50 * math.sin(i / 60) + b * 3, "cell_spread": sp, "cells": [base, base + 2, base - 1, base + 2 - sp]})
        cut = datetime.fromtimestamp(now - hours * 3600).astimezone().isoformat()
        return {"bms": bms, "dashboard": dash, "bms_count": len(bms), "dashboard_count": n, "latest": datetime.fromtimestamp(now).astimezone().isoformat(),
                "cutoff": cut, "zoom_hours": hours, "max_hours": 744.0, "server_cached": True}

    def contributions(self, start, end):
        span = max(1.0, (datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds()); k = span / 86400
        src = [("charger_house", 1164.2), ("alternator", 3417.4), ("solar", 1520.4)]; loads = [("inverter", 0.0), ("charger_start", 90.0), ("charger_bow", 103.4),
                                                                                               ("engine_ecu", 327.6), ("alternator_field", 152.9), ("other_dc", 2624.5)]
        e = lambda key, wh: {"key": key, "wh": wh * k, "avg_w": wh / 24}
        return {"start": start, "end": end, "span_seconds": span, "sources": [e(*x) for x in src], "shore": e("shore", 1978.3), "sources_covered_seconds": span * 0.97,
                "consumers": [e(*x) for x in loads], "consumers_covered_seconds": span * 0.97,
                "batteries": [{"key": f"BATTERY {b}", "charge_wh": 950 * k, "discharge_wh": 578 * k, "covered_seconds": span} for b in (1, 2, 3)]}

    def alarms(self, start, end):
        a, b = datetime.fromisoformat(start), datetime.fromisoformat(end); span = (b - a).total_seconds()
        ep = [("BATTERY 1", "Cell voltage high", 1, .10, .17), ("BATTERY 1", "Cell voltage high", 2, .39, .42), ("BATTERY 1", "Cell voltage high", 1, .67, .71),
              ("BATTERY 2", "Cell voltage high", 1, .40, .42), ("BATTERY 3", "Charge temperature low", 1, .20, .22), ("BATTERY 1", "Cell voltage high", 1, .87, .89)]
        at = lambda f: (a + timedelta(seconds=span * f)).isoformat()
        rows = [{"battery": n, "type": k, "level": lv, "start": at(s), "end": at(e)} for n, k, lv, s, e in ep]
        sec = lambda i, v: sum(span * (e - s) for *x, s, e in ep if x[i] == v)
        return {"start": start, "end": end, "episodes": rows,
                "batteries": [{"key": f"BATTERY {n}", "episodes": sum(1 for x in ep if x[0] == f"BATTERY {n}"), "seconds": sec(0, f"BATTERY {n}")} for n in (1, 2, 3)],
                "types": [{"type": k, "episodes": sum(1 for x in ep if x[1] == k), "seconds": sec(1, k)} for k in sorted({x[1] for x in ep})]}

    def coordinator(self):
        return {"active": None, "active_for_seconds": None, "waiting": {"bms_control": 0, "bms_manual_read": 0, "bms": 0, "balancer": 0}, "connected_bms": 3,
                "refreshed_bms": 3, "bms_stable_seconds": 8600, "balancers_allowed": True, "degraded": False, "forced_releases": 0}

    def ble_events(self):
        now = time.time(); t = lambda s: datetime.fromtimestamp(now - s).astimezone().isoformat()
        dev = lambda ok: {"events": {"read_ok": 240}, "failures": {}, "consecutive_failures": 0 if ok else 3, "last_success_epoch": now - 20, "last_error": None if ok else "not found; retrying automatically",
                          "timings": {"connect": {"count": 1, "avg_ok_seconds": 4.9}, "radio_wait": {"count": 200, "p95_ok_seconds": 4.6}}, "signal": {"rssi": -71}}
        return {"counters": {"BATTERY 1": dev(True), "BATTERY 2": dev(True), "BATTERY 3": dev(True), "DL-BAL2": dev(False), "balancers": {}},
                "events": [{"time": t(300), "device": "DL-BAL2", "kind": "connect_failed", "detail": "RuntimeError: DL-BAL2 not found; retrying automatically"},
                           {"time": t(120), "device": "DL-BAL1", "kind": "slow_connect", "detail": "connected after 8.6 s"}]}

    def history_status(self):
        return {"file": "history.sqlite3", "size_bytes": 1768214528, "reusable_bytes": 19922944, "disk_free_bytes": 290960031744, "records": 541557,
                "oldest": "2026-10-01T22:40:20+00:00", "newest": datetime.now().astimezone().isoformat(), "span_days": 31.0, "retention_days": self.settings["history_retention_days"],
                "records_per_day": 17469.3, "projected_bytes_at_retention": 1748263719}

    def float_events(self, start, end):
        """One made-up Float start, 9 hours before the end (the float limit reached by Battery 2's cell)."""
        t = datetime.fromisoformat(end) - timedelta(hours=9)
        return {"events": [{"captured_at": t.isoformat(), "device": "BATTERY 2", "event": "start", "cell_mv": 3552, "trigger_mv": self.settings["float_cell_trigger_mv"]}]}

    def post(self, path, body):
        if path == "/api/mode-settings":
            v = body.get("generator_ac_limit")
            if not isinstance(v, int) or not 3 <= v <= 15: return 400, {"detail": "Generator AC limit must be a whole number from 3 to 15 A"}
            self.mode_settings["generator_ac_limit"] = v; return 200, self.mode_settings
        if path == "/api/shore-auto":
            if body.get("mode") not in (None, "generator", "marina") or ("on" in body and not isinstance(body["on"], bool)): return 400, {"detail": "on and mode (generator or marina)"}
            self.shore_auto.update({k: v for k, v in body.items() if k in ("on", "mode")}); return 200, self.shore_auto
        if path == "/api/notifications":
            self.notif.update({k: bool(v) for k, v in body.items() if k in ("float_notification", "shore_notification")})
            if body.get("prefs"): self.notif["prefs"] = {e: {**self.notif["prefs"][e], **v} for e, v in body["prefs"].items()}
            return 200, self.notif
        if path == "/api/control/inverter": self.c["inverter"] = 1.0 if body["enabled"] else 0.0
        elif path == "/api/control/charger": self.c["charger"] = 1.0 if body["enabled"] else 0.0
        elif path == "/api/control/ac-support": self.c["support"] = 1.0 if body["enabled"] else 0.0
        elif path == "/api/control/ac-limit":
            if not 3 <= body.get("amps", 0) <= 15: return 422, {"detail": "amps must be 3-15"}
            self.c["limit"] = float(body["amps"])
        elif path == "/api/control/alternator": self.c["alt"] = bool(body["enabled"])
        elif path.startswith("/api/control/device/"): self.c["dev"][path.rsplit("/", 1)[1]] = bool(body["enabled"])
        elif path == "/api/control/mode": time.sleep(1.5); self.active_mode = body["mode"]; return 200, {"mode": body["mode"], "ok": True, "actions": []}
        elif path == "/api/settings":
            missing = [k for k in self.settings if k not in body]
            if missing: return 422, {"detail": f"missing: {', '.join(missing)}"}       # like the v2 SettingsReq
            if body["float_cell_resume_mv"] > body["float_cell_trigger_mv"] - 30: return 400, {"detail": "Resume level must be at least 30 mV below the trigger"}
            self.settings.update({k: body[k] for k in self.settings}); return 200, self.settings
        elif path == "/api/reports/battery-health":
            days = body.get("days"); started = datetime.now().astimezone()
            self.report = {"state": "running", "days": days, "started_at": started.isoformat(), "finished_at": None, "duration_seconds": None, "markdown": None, "error": None}
            def done():
                time.sleep(4)
                self.report = {**self.report, "state": "idle", "finished_at": datetime.now().astimezone().isoformat(), "duration_seconds": 4.0,
                               "markdown": f"# Battery health ({days} days, mock)\n\n## Verdict\n- **Battery 1**: OK\n- **Battery 2**: OK\n- **Battery 3**: cell 3 a little high\n\n| Battery | Resistance | Cycles |\n|---|---|---|\n| 1 | 0.42 mΩ | 87 |\n| 2 | 0.45 mΩ | 86 |\n| 3 | 0.51 mΩ | 85 |\n\nNot from real data: `mock`."}
            threading.Thread(target=done, daemon=True).start(); return 200, self.report
        elif "/set-soc-" in path or path.startswith("/api/bms/set-all-soc/"):
            # like MasterVolt's SocValueReq: a body must hold the percent ({} is a 422); no value is JSON null
            if body is not None and not (isinstance(body, dict) and isinstance(body.get("percent"), (int, float)) and 0 <= body["percent"] <= 100):
                return 422, {"detail": [{"type": "missing", "loc": ["body", "percent"], "msg": "Field required", "input": body}]}
            if path.endswith("value") and body is None: return 400, {"detail": "Missing percent"}
            time.sleep(1); return 200, {"ok": True, "path": path, "percent": (body or {}).get("percent")}
        elif path.endswith(("/charge", "/discharge")):
            n = int(path.split("/")[3]); self.mos[n]["c" if path.endswith("/charge") else "d"] = bool(body["enabled"]); time.sleep(1)
        elif path.startswith("/api/bms/set-all/"):
            what, state = path.rsplit("/", 1)[1].split("-")
            for n in self.mos: self.mos[n]["c" if what == "charge" else "d"] = state == "on"
        return 200, {"ok": True}


# made-up GPS devices: each once (by its NMEA 2000 NAME), with the address it has now; one in Deleted GPS sources
GPS_ROWS = [{"source": "254", "addr": "254", "name": "Orca Core 2", "status": "in_use", "sats": 11, "hdop": 0.8, "last_seen": None, "listed": True},
            {"source": "n1000000000000000001", "addr": "2", "name": "B&G ZG100", "status": "active", "sats": 9, "hdop": 1.1, "last_seen": None, "listed": False},
            {"source": "300", "addr": "300", "name": "Network GPS 192.0.2.30", "status": "inactive", "sats": None, "hdop": None, "last_seen": 3600, "listed": False}]
GPS_DELETED = [{"source": "n1000000000000000002", "addr": "5", "name": "Mock Marine AIS GPS", "status": "inactive", "sats": None, "hdop": None, "last_seen": 86400, "listed": False}]


class Anchor:
    def __init__(self):
        self.anchor = None; self.alarms = {}; self.silenced = 0; self.events = [{"t": time.time() - 600, "text": "Anchor watch started (mock)", "kind": "info"}]
        self.settings = {"default_radius": 40.0, "confirm_s": 10, "gps_timeout_s": 30, "core_timeout_s": 30, "min_depth": 0.0, "max_wind_kn": 0.0,
                         "bow_offset": 0.0, "gps_sources": "254", "own_mmsi": "", "pc_sound": True, "push_alerts": True, "alive_minutes": 60.0,
                         "internet_ais": True, "nfl_tracking": False, "nfl_on_anchor": False, "track_hours": 24, "bow_height": 1.2, "chain_formula": "5*(D+B)",
                         "loa": 11.5, "min_ais_dist": 0.0, "pos_format": "dmm", "draught": 1.6, "transducer_depth": 0.4, "nmea_port": 10110, "nmea_out": True, "nmea_out_ais": True, "nmea_out_port": 10111,
                         "col_track_light": "#d1009a", "col_track_dark": "#ff3bd4", "col_limit_light": "#1b8a4b", "col_limit_dark": "#47c07a",
                         "col_swing_light": "#d1009a", "col_swing_dark": "#ff3bd4",
                         "push_prio_drag": 2, "push_sound_drag": "persistent", "push_prio_gps": 1, "push_sound_gps": "", "push_prio_core": 1, "push_sound_core": "", "push_prio_depth": 1, "push_sound_depth": "",
                         "push_prio_wind": 1, "push_sound_wind": "", "push_prio_ais": 1, "push_sound_ais": "", "push_prio_cleared": 0, "push_sound_cleared": ""}
        self.track = []; self.gen = 1; self.forgotten = set(); self.restored = set(); self.pending_mock = False

    def pos(self):
        a = (time.time() - T0) / 60
        return {"lat": LAT0 + 0.00018 * math.sin(a), "lon": LON0 + 0.00025 * math.cos(a * .8), "source": "254", "name": "Orca Core"}

    def state(self):
        p = self.pos(); now = time.time()
        if not self.track or now - self.track[-1][0] > 5: self.track.append([round(now, 1), p["lat"], p["lon"]])
        out = {"time": now, "core": {"connected": True, "last_error": None, "last_message_age": 0.4},
               "ais_stream": {"connected": True, "last_error": None, "last_message_age": 3.0},
               "boat": {"pos": {**p, "sats": 11, "hdop": 0.8, "hold": int(now // 120) % 2 == 1}, "heading": (now * 2) % 360, "depth": 6.4, "tws": 12.3, "twd": 230, "sog": 0.3, "depth_offset": 0.4, "depth_offset_src": "sounder"},
               "gps_rows": [r for r in GPS_ROWS if r["source"] not in self.forgotten] + [r for r in GPS_DELETED if r["source"] in self.restored],
               "gps_deleted": [r for r in GPS_DELETED if r["source"] not in self.restored] + [{**r, "listed": False} for r in GPS_ROWS if r["source"] in self.forgotten],
               "gps_default": "254", "track_start": self.track[0][0] if self.track else None,
               "own_candidate": {"mmsi": "000000002", "name": "MOCK OWN BOAT", "dist": 4.0},
               "anchor": self.anchor, "settings": self.settings,
               "alarms": [{"id": k, "text": {"drag": "Anchor drag"}.get(k, k), "detail": v, "since": now - 20} for k, v in self.alarms.items()],
               "pending": {"drag": 4.0} if self.anchor and self.alarms == {} and self.pending_mock else {}, "sounding": bool(self.alarms) and now > self.silenced, "silenced_until": self.silenced if self.alarms else 0,
               "max_dist": 18.0, "events": self.events[-40:], "track_gen": self.gen,
               "push": {"configured": True, "last_error": None, "last_sent": now - 900}, "alive": {"configured": True, "last_ok": now - 300, "last_error": None, "note": None, "every_s": 300},
               "nfl": {"configured": True, "last_ok": now - 4000, "last_count": 12, "last_error": None, "sent_t": now - 4000}, "nmea": {"on": False, "port": 10110, "error": None}, "nmea_out": {"on": True, "port": 10111, "error": None, "clients": ["192.168.1.50"], "source": "Orca Core", "heading": True, "cog": True, "ais": 3}, "track_points": len(self.track), "version": "mock", "gps_age": 0.6,
               "ais": [{"mmsi": "000000001", "name": "MOCK VESSEL", "lat": LAT0 + 0.002, "lon": LON0 + 0.001, "length": 14, "heading": 90, "cog": 90, "sog": 0.0, "age": 30,
                        "src": "local", "dist": 240.0, "bearing": 18}],
               "net_ais": {"configured": True, "connected": True, "ships": 4, "last_error": None},
               "tide": {"available": True, "level": 0.42, "trend": "rising", "range": 1.9, "next": [{"type": "high", "t": now + 7200, "h": 1.1}, {"type": "low", "t": now + 29000, "h": -0.8}],
                        "curve": [[now + h * 3600, 0.95 * math.sin((h + 1.7) / 12.42 * 2 * math.pi)] for h in range(-6, 25)]},
               "depth_plan": {"available": True, "now": 6.4, "min": 5.6, "min_t": now + 29000, "max": 7.4, "max_t": now + 7200, "source": "sounder", "chain": 43, "formula": "5*(D+B)",
                              "bow_height": 1.2, "loa": 11.5, "draught": 1.6, "clearance_min": 4.0, "reading_t": now,
                              "curve": [[now + h * 3600, 6.4 + 0.95 * math.sin((h + 1.7) / 12.42 * 2 * math.pi)] for h in range(-6, 25)]}}
        if self.anchor:
            dy = (p["lat"] - self.anchor["lat"]) * 111320; dx = (p["lon"] - self.anchor["lon"]) * 111320 * math.cos(math.radians(LAT0))
            out["distance"], out["bearing"] = math.hypot(dx, dy), math.degrees(math.atan2(dx, dy)) % 360
        return out

    def command(self, c):
        a = c.get("action"); now = time.time()
        if a == "drop":
            p = self.pos(); self.anchor = {"lat": p["lat"] - 0.0001, "lon": p["lon"], "radius": float(c.get("radius") or 40), "set_at": now, "depth": 6.4}
            self.events.append({"t": now, "text": f"Anchor down, radius {self.anchor['radius']:.0f} m", "kind": "info"})
        elif a == "raise": self.anchor = None; self.alarms.clear(); self.events.append({"t": now, "text": "Anchor up – watch stopped", "kind": "info"})
        elif a == "radius":
            if not self.anchor: raise ValueError("Anchor is not set")
            self.anchor["radius"] = float(c["radius"])
        elif a == "move": self.anchor.update(lat=float(c["lat"]), lon=float(c["lon"]))
        elif a == "silence": self.silenced = now + float(c["minutes"]) * 60
        elif a == "settings": self.settings.update(c.get("settings") or {})
        elif a == "mock_alarm": self.alarms["drag"] = "Boat 52 m from the anchor (radius 40 m)"
        elif a == "mock_pending": self.pending_mock = True
        elif a == "clear_track": self.track = []; self.gen += 1; self.events.append({"t": now, "text": "New track started (old track and max swing deleted)", "kind": "info"})
        elif a == "gps_forget": self.forgotten.add(c["source"]); self.restored.discard(c["source"])
        elif a == "gps_restore": self.restored.add(c["source"]); self.forgotten.discard(c["source"])
        elif a in ("push_test", "push_alarm_test", "push_alarm_stop", "alive_check", "net_ais_check", "nfl_send"): self.events.append({"t": now, "text": f"{a} (mock)", "kind": "info"})
        elif a == "mock_clear": self.alarms.clear()


class Guard:
    def __init__(self):
        self.enabled = True; self.present = True; self.armed = False; self.test = False; self.last_test = None
        self.cfg = {"away_after_s": 120, "poll_s": 60, "sounds": {"armed": "pushover", "disarmed": "falling", "unguarded": "siren"},
                    "priorities": {"armed": 0, "disarmed": 0, "unguarded": 1}}
        self.log = [f"{datetime.now():%Y-%m-%d %H:%M:%S} INFO BoatGuard started (mock)", f"{datetime.now():%Y-%m-%d %H:%M:%S} INFO phone on board"]

    def status(self):
        now = time.time()
        return {"enabled": self.enabled, "present": self.present, "router_ok": True, "router_error": None, "router_down_since": None, "last_poll": now - 12,
                "last_seen": now - 12, "away_after_s": self.cfg["away_after_s"], "poll_s": self.cfg["poll_s"], "now": now, "armed_by_us": self.armed,
                "arm_at": None, "test_running": self.test, "limits": {"away_after_s": [30, 3600], "poll_s": [10, 300]}, "notifications": True,
                "sounds": self.cfg["sounds"], "sound_options": ["", "pushover", "bike", "falling", "siren", "none"],
                "events": {"armed": "Camera armed", "disarmed": "Camera disarmed", "unguarded": "Left the boat, monitoring OFF"},
                "priorities": self.cfg["priorities"], "priority_options": {"-2": "Lowest", "-1": "Quiet", "0": "Normal", "1": "High", "2": "Emergency"},
                "emergency": {"retry_s": 60, "expire_s": 3600},
                "camera": {"armed": self.armed, "battery": 97, "online": True, "checked": now - 30, "error": None, "pending": False}, "last_test": self.last_test}

    def post(self, path, body):
        if path == "/api/enabled": self.enabled = bool(body.get("enabled")); self.log.append(f"{datetime.now():%Y-%m-%d %H:%M:%S} INFO monitoring {'ON' if self.enabled else 'OFF'}"); return 200, {"enabled": self.enabled}
        if path == "/api/settings":
            if body.get("poll_s", 0) > body.get("away_after_s", 1e9): return 400, {"error": "poll_s may not exceed away_after_s"}
            self.cfg.update(body); return 200, self.status()
        if path == "/api/notify-test": return 200, {"sent": True}
        if path == "/api/camera":                     # by hand from the Overview: armed by hand is not armed by BoatGuard
            if not isinstance(body, dict) or not isinstance(body.get("armed"), bool): return 400, {"error": "armed must be true or false"}
            self.armed = body["armed"]; self.log.append(f"{datetime.now():%Y-%m-%d %H:%M:%S} INFO camera {'ARMED' if self.armed else 'disarmed'} (by hand in the app)")
            return 200, {"armed": self.armed, "held": False}
        if path == "/api/test":
            self.test = True
            def done(): time.sleep(4); self.test = False; self.last_test = {"ok": True, "finished": time.time()}
            threading.Thread(target=done, daemon=True).start(); return 200, {"started": True}
        return 404, {"error": "not found"}


class Washer:
    def __init__(self):
        self.d = {"power": True, "status": 1, "mode": 13, "fault": 0, "left_time": 58, "temperature": 40, "spin": 700, "rinses": 2, "locked": False}
        self.schedule = None; self.events = [{"time": datetime.now().strftime("%H:%M:%S"), "event": "MOCK", "detail": "started"}]

    MODES = {0: "Golden Wash", 16: "Antibacterial", 4: "Spin", 13: "Underwear", 22: "Rinse + Spin", 23: "Drum Clean", 29: "Boil Wash", 31: "Delicate",
             36: "New Clothes", 37: "Socks", 38: "Bra", 39: "Towel Boil Wash", 40: "Gloves"}
    SPIN = {31: 600, 38: 400}

    def status(self):
        d = dict(self.d); st = {0: "Standby", 1: "Standby", 7: "Washing", 9: "Rinsing", 11: "Spinning", 17: "Finished", 26: "Paused"}
        d.update(power_text="On" if d["power"] else "Off", status_text=st.get(d["status"], "?"), mode_text=self.MODES.get(d["mode"], "?"),
                 fault_text="No fault", locked_text="No", errors={}, schedule=self.schedule)
        return d

    def post(self, path, body):
        p = path.split("/"); self.events.insert(0, {"time": datetime.now().strftime("%H:%M:%S"), "event": path, "detail": ""})
        if path == "/api/power/on": self.d["power"] = True
        elif path == "/api/power/off": self.d.update(power=False, status=0)
        elif path == "/api/start": self.d.update(status=7, locked=True)
        elif path == "/api/power-start": self.d.update(power=True, status=7, locked=True)
        elif path == "/api/pause": self.d.update(status=26)
        elif p[2] == "program": self.d.update(mode=int(p[3]), spin=self.SPIN.get(int(p[3]), 700))
        elif p[2] == "temperature": self.d["temperature"] = int(p[3])
        elif p[2] == "rinses": self.d["rinses"] = int(p[3])
        elif path == "/api/schedule/cancel": self.schedule = None
        elif path == "/api/schedule":
            hh, mm = map(int, body["time"].split(":")); now = datetime.now().astimezone(); t = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
            if t <= now: t += timedelta(days=1)
            start = t if body["mode"] == "start" else t - timedelta(minutes=self.d["left_time"])
            self.schedule = {"status": "pending", "mode": body["mode"], "start_at": start.isoformat(), "finish_at": (start + timedelta(minutes=self.d["left_time"])).isoformat(),
                             "program_name": self.MODES[self.d["mode"]]}
            return 200, {"ok": True, "schedule": self.schedule}
        return 200, {"ok": True}


class HVAC:
    """The real HVAC controller (modules/hvac) on made-up devices in a temp folder: a heater that warms the cabin by
    0.4 °C per tick while on and lets it cool 0.1 °C otherwise, and a week of made-up history. Nothing reaches Tuya."""
    def __init__(self, clock=time.time):
        import tempfile
        sys.path.insert(0, str(ROOT / "modules" / "hvac"))
        from hvac.controller import Controller
        from hvac.store import Store
        mock = self

        class IO:
            from hvac.tuya import TuyaError
            def read(self, dev): return {"1": mock.on, "9": 0, "18": 7810 if mock.on else 0, "19": 18390 if mock.on else 0, "20": 2357} if dev.get("switch_dp") else {"1": round(mock.temp * 10), "2": 54, "4": "high"}
            def set_switch(self, dev, on): mock.on = on

        class Push:
            configured = True
            def send(self, *a, **k): pass
        self.clock, self.temp, self.on = clock, 17.4, True
        store = Store(Path(tempfile.mkdtemp()) / "hvac")
        for n in ("switch", "sensor"): store.set_device(n, {"id": "bf00mock00device0" + n[:2], "key": "MockLocalKey0000"})
        now = clock(); day0 = datetime.fromtimestamp(now).replace(hour=0, minute=0, second=0, microsecond=0).timestamp() - 7 * 86400
        for d in range(8):                                   # a week of made-up on/off periods: mornings and evenings
            for h0, mins in ((6.5, 35 + 5 * (d % 3)), (8.0, 20), (18.0, 25 + 4 * (d % 4)), (21.5, 30)):
                t = day0 + d * 86400 + h0 * 3600
                if t + mins * 60 < now - 600: store.add_switch(t, True); store.add_switch(t + mins * 60, False)
        S = store._hist["switch"]; c = 17.0
        for k in range(int((now - day0) // 300)):           # the cabin warms while the heater is on and cools otherwise; humidity falls as it warms
            t = day0 + k * 300; on = any(S[i][1] and S[i][0] <= t < S[i + 1][0] for i in range(len(S) - 1))
            c = min(22.0, c + 0.32) if on else max(15.5, c - 0.05 - 0.02 * (c - 16))
            store._hist["temps"].append([round(t), round(c + 0.05 * math.sin(t / 900), 2), round(60 - 2.5 * (c - 16) + 2 * math.sin(t / 7200))])
        E = store._hist["energy"]                            # the heater's energy per hour from those on times, at 1.84 kW
        for i in range(len(S) - 1):
            if not S[i][1]: continue
            a = S[i][0]
            while a < S[i + 1][0]:
                h = datetime.fromtimestamp(a).replace(minute=0, second=0, microsecond=0).timestamp(); b = min(S[i + 1][0], h + 3600)
                if E and E[-1][0] == round(h): E[-1][1] = round(E[-1][1] + 1839 * (b - a) / 3600, 3)
                else: E.append([round(h), round(1839 * (b - a) / 3600, 3)])
                a = b
        store.add_switch(now - 1500, True); store.update_state(mode="auto", on_since=now - 1500, off_since=None)
        store.add_event(now - 1500, "On: Below 19.5 °C"); store.add_event(now - 4000, "Off: Reached 20.5 °C"); store.add_event(now - 9000, "Mode Auto (app)")
        self.ctl = Controller(store, io=IO(), notifier=Push(), clock=clock, shore=lambda: True,
                              supply=lambda: {"shore": True, "inverter": False})   # never the real energy module
        self.ctl.tick()

    def get(self, path, q):
        if path == "/api/status": self.ctl.tick(); return 200, self.ctl.snapshot()
        if path == "/api/history":
            try: return 200, self.ctl.history(dict(x.split("=", 1) for x in q.split("&") if "=" in x).get("range", "today"))
            except ValueError as e: return 400, {"detail": str(e)}
        return 404, {"detail": "not found"}

    def post(self, path, body):
        try:
            if path == "/api/mode": return 200, self.ctl.set_mode(str(body.get("mode")))
            if path == "/api/settings": return 200, self.ctl.store.set_settings(body)
            if path in ("/api/devices/switch", "/api/devices/sensor"): return 200, self.ctl.store.set_device(path.rsplit("/", 1)[1], body)
            if path == "/api/notify-test": return 200, {"sent": True}
        except ValueError as e: return 400, {"detail": str(e)}
        return 404, {"detail": "not found"}


class EngineLog:
    """Made-up fills, maintenance, engine alarms and engine data (no real position); create, change and delete work in memory."""
    def __init__(self):
        now = datetime.now().astimezone()
        at = lambda d: (now - timedelta(days=d)).replace(second=0, microsecond=0).isoformat(timespec="minutes")
        self.fuel = [{"id": "a1b2c3d4e5f6", "date": at(1)[:10], "engine_hours": 2315.0, "litres": 182.0, "amount": 301.95, "lat": 10.5, "lon": -20.25},
                     {"id": "b2c3d4e5f6a1", "date": at(17)[:10], "engine_hours": 2288.0, "litres": 205.0, "amount": None, "lat": 10.2, "lon": -20.6},
                     {"id": "c3d4e5f6a1b2", "date": at(38)[:10], "engine_hours": 2251.0, "litres": 160.0, "amount": 248.0, "lat": None, "lon": None}]
        self.settings = {"tank_capacity_l": 400.0, "fuel_margin_pct": 115.0, "temp_high_c": 95.0, "oil_low_bar": 1.0}
        self.alarms = [{"id": "f6a1b2c3d4e5", "name": "High coolant temperature", "detail": "97 °C (limit 95 °C)", "engine_hours": 2309.4,
                        "start": at(3)[:16] + ":05", "end": at(3)[:11] + "23:59:00"}]
        self.engine = {"connected": True, "error": None, "fresh": True, "running": True, "age_s": 0.4, "source": "3.0", "rpm": 1800, "temp_c": 80.0,
                       "oil_bar": 3.5, "alt_v": 14.1, "fuel_lph": 3.2, "load": 40, "boost_bar": 0.0, "hours": 2321.37, "last_hours": 2321.37,
                       "last_hours_at": at(0)[:16] + ":00", "other": {}, "alarms_open": [], "alarm_source": {"device": "YDEN-02", "host": "192.0.2.10", "listening": True, "error": None, "fresh": True, "age_s": 0.3, "source": "3.0", "status": []}}
        self.maint = [{"id": "d4e5f6a1b2c3", "date": at(5)[:10], "engine_hours": 2300.0, "text": "Oil and oil filter changed", "items": ["fuel_separator", "engine_oil", "oil_filter", "gear_oil"]},
                      {"id": "e5f6a1b2c3d4", "date": at(22)[:10], "engine_hours": None, "text": "Impeller replaced", "items": ["impeller_check", "impeller"]},
                      {"id": "f1a2b3c4d5e6", "date": at(400)[:10], "engine_hours": 2050.0, "text": "", "items": ["fuel_filter", "coolant"]}]

    def log(self):
        f = sorted(self.fuel, key=lambda e: e["date"]); span = f[-1]["engine_hours"] - f[0]["engine_hours"] if f else 0
        stats = {"last_litres": f[-1]["litres"] if f else None, "last_date": f[-1]["date"] if f else None, "amount_total": sum(e.get("amount") or 0 for e in f), "avg_price": round(sum(e["amount"] for e in f if e.get("amount") is not None) / (sum(e["litres"] for e in f if e.get("amount") is not None) or 1), 3), "last_hours": f[-1]["engine_hours"] if f else None,
                 "avg_l_per_h": round(sum(e["litres"] for e in f[1:]) / span, 2) if span > 0 else None, "fills": len(f), "litres_total": sum(e["litres"] for e in f)}
        return {"fuel": sorted(self.fuel, key=lambda e: e["date"], reverse=True), "maintenance": sorted(self.maint, key=lambda e: e["date"], reverse=True), "stats": stats,
                "settings": self.settings, "alarms": self.alarms, "engine": self.engine,
                "schedule": SCHEDULE.status(self.maint, self.engine["hours"], datetime.now().date())}

    def post(self, path, body):
        parts = path.strip("/").split("/")[1:]
        if parts == ["settings"]: self.settings = {**self.settings, **{k: v for k, v in body.items() if k in self.settings}}; return 200, self.settings
        if parts[0] == "alarms" and len(parts) == 3:
            a = next((x for x in self.alarms if x["id"] == parts[1]), None)
            if a is None: return 404, {"detail": "No such entry (deleted?)"}
            self.alarms.remove(a); return 200, {"ok": True}
        lst = self.fuel if parts[0] == "fuel" else self.maint if parts[0] == "maintenance" else None
        if lst is None: return 404, {"detail": "Unknown entry kind"}
        if len(parts) == 1:
            e = {"id": f"{random.getrandbits(48):012x}", **body}; lst.append(e); return 200, e
        e = next((x for x in lst if x["id"] == parts[1]), None)
        if e is None: return 404, {"detail": "No such entry (deleted?)"}
        if len(parts) == 3: lst.remove(e); return 200, {"ok": True}
        e.update(body); return 200, e


def make(name, obj):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def _j(self, code, o):
            b = json.dumps(o).encode(); self.send_response(code); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

        def do_GET(self):
            path, _, q = self.path.partition("?")
            if name == "enginelog":
                if path == "/api/log": return self._j(200, obj.log())
            if name == "hvac": return self._j(*obj.get(path, q))
            if name == "power":
                qs = dict(x.split("=", 1) for x in q.split("&") if "=" in x)
                if path == "/api/history/chart-data": return self._j(200, obj.chart_data(float(qs.get("hours", 24))))
                if path == "/api/history/alarms":
                    from urllib.parse import unquote
                    return self._j(200, obj.alarms(unquote(qs["start"]).replace("Z", "+00:00"), unquote(qs["end"]).replace("Z", "+00:00")))
                if path == "/api/history/float-events":
                    from urllib.parse import unquote
                    return self._j(200, obj.float_events(unquote(qs["start"]).replace("Z", "+00:00"), unquote(qs["end"]).replace("Z", "+00:00")))
                if path == "/api/history/contributions":
                    from urllib.parse import unquote
                    return self._j(200, obj.contributions(unquote(qs["start"]).replace("Z", "+00:00"), unquote(qs["end"]).replace("Z", "+00:00")))
                r = {"/api/energy": obj.energy, "/api/bms": obj.bms, "/api/balancers": obj.balancers, "/api/settings": lambda: obj.settings,
                     "/api/bluetooth-coordinator": obj.coordinator, "/api/bluetooth-events": obj.ble_events, "/api/history/status": obj.history_status,
                     "/api/reports/battery-health": lambda: obj.report, "/api/notifications": lambda: obj.notif, "/api/shore-auto": lambda: obj.shore_auto, "/api/mode-settings": lambda: obj.mode_settings, "/api/masterbus-devices": lambda: obj.mb_devices, "/api/version": lambda: {"version": "2.1.2 (mock)"}}.get(path)
                return self._j(200, r()) if r else self._j(404, {"detail": "not found"})
            if name == "anchor":
                if path == "/api/state": return self._j(200, obj.state())
                if path == "/api/track": return self._j(200, {"gen": obj.gen, "points": obj.track})
                if path.startswith("/tiles/"):   # no map tiles in the mock
                    self.send_response(404); self.send_header("Content-Length", "0"); self.end_headers(); return
            if name == "guard":
                if path == "/api/status": return self._j(200, obj.status())
                if path == "/api/log": return self._j(200, {"lines": obj.log})
            if name == "washer":
                if path in ("/api/status", "/api/start-check"): return self._j(200, obj.status())
                if path == "/api/schedule": return self._j(200, {"ok": True, "schedule": obj.schedule})
                if path == "/diagnostics/export": return self._j(200, {"recent_events": obj.events})
                if path == "/api/diagnostics":
                    if "recheck=1" in q: obj.events.insert(0, {"time": datetime.now().strftime("%H:%M:%S"), "event": "DIAGNOSTICS", "detail": "OK", "duration_ms": 812})
                    checks = [{"name": n, "ok": ok, "detail": d, "severity": sev} for n, ok, d, sev in (
                        ("Python runtime", True, "3.12 (mock)", "critical"), ("python-miio", True, "0.5.12", "critical"), ("Configuration file", True, "viomi_config.json", "critical"),
                        ("Washer IP", True, "192.0.2.10", "critical"), ("MIoT token", True, "32 hex characters", "critical"), ("Windows PC network", True, "192.0.2.20", "critical"),
                        ("UDP handshake", True, "192.0.2.10 · 31 ms", "critical"), ("Washer identity", True, "viomi.washer.w1 · firmware 1.0.0 · 140 ms", "critical"),
                        ("MIoT communication", False, "mock warning: slow reply (2100 ms)", "warning"))]
                    return self._j(200, {"checks": checks, "ok": True, "critical_count": 0, "warning_count": 1, "pc_ip": "192.0.2.20", "summary": "Ready with 1 warning(s)",
                                         "summary_class": "warn", "controller_version": "3.8-v59 (mock)", "uptime": "2 h 14 min", "washer_ip": "192.0.2.10",
                                         "expected_model": "viomi.washer.w1", "model": "viomi.washer.w1", "firmware": "1.0.0", "timings_ms": {"UDP handshake": 31}})
            self._j(404, {"error": "not found"})

        def do_POST(self):
            n = int(self.headers.get("Content-Length") or 0); body = json.loads(self.rfile.read(n) or b"{}")
            if name in ("washer", "guard", "anchor", "power", "enginelog", "hvac") and self.headers.get("X-Drifter-Token") != os.environ.get("DRIFTER_TOKEN"):   # the module contract
                return self._j(403, {"ok": False, "error": "Request not sent by the Drifter gateway"})
            if name == "anchor":
                try: obj.command(body); return self._j(200, {"ok": True, "state": obj.state()})
                except ValueError as e: return self._j(400, {"ok": False, "error": str(e)})
            code, out = obj.post(self.path, body); self._j(code, out)
    return H


if __name__ == "__main__":
    OFF = int(sys.argv[sys.argv.index("--offset") + 1]) if "--offset" in sys.argv else 0
    for name, port, obj in (("power", 18000, Power()), ("anchor", 18766, Anchor()), ("guard", 18095, Guard()), ("washer", 18080, Washer()), ("enginelog", 18097, EngineLog()), ("hvac", 18098, HVAC())):
        port += OFF
        s = ThreadingHTTPServer(("127.0.0.1", port), make(name, obj)); s.daemon_threads = True
        threading.Thread(target=s.serve_forever, daemon=True).start(); print(f"mock {name} on http://127.0.0.1:{port}")
    os.environ.setdefault("DRIFTER_TOKEN", "mock-token")        # as drifterd gives it: the mock modules check it
    if "--gateway" in sys.argv:          # also run the Drifter gateway against these mocks (config.mock.json, port 8101)
        import logging; sys.path.insert(0, str(ROOT)); import drifter
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
        # A supervisor that only watches the mock ports and only pretends to stop/start: it can never touch a real server.
        # "Switch all systems off" runs through, but the mock gateway stays up. Logs are made-up files in a temp folder.
        import supervisor, tempfile
        tmp = Path(tempfile.mkdtemp()); logs = {}
        for n in supervisor.LOG_NAMES:
            logs[n] = tmp / "logs" / f"{n}.console.log"; logs[n].parent.mkdir(exist_ok=True)
            logs[n].write_text("".join(f"2026-11-02 09:{i // 60:02d}:{i % 60:02d} INFO mock {n}: line {i}\n" for i in range(300)), encoding="utf-8")

        class MockSupervisor(supervisor.Supervisor):
            def shutdown_all(self, on_done=None): super().shutdown_all(None)
        fake = MockSupervisor(ports={"energy": 18000 + OFF, "anchor": 18766 + OFF, "guard": 18095 + OFF, "washer": 18080 + OFF, "enginelog": 18097 + OFF, "hvac": 18098 + OFF}, data=tmp, logs=logs,
                              start=lambda n: logging.info("mock supervisor: would start %s", n),
                              stop=lambda n: (logging.info("mock supervisor: would stop %s", n), time.sleep(1)))
        fake.start_thread()
        cfg = drifter.load_config(Path(__file__).resolve().parent / "config.mock.json")
        if OFF:
            cfg["port"] = int(cfg["port"]) + OFF
            for mod in cfg["modules"].values(): host, port = mod["url"].rsplit(":", 1); mod["url"] = f"{host}:{int(port) + OFF}"
        # Back-up and restore on made-up files in the temp folder: never the real keys or engine log.
        import backup
        for rel in ("pushover.json", "anchor/pushover.json", "guard/ezviz_token.json", "enginelog/log.json"):
            (tmp / "data" / rel).parent.mkdir(parents=True, exist_ok=True); (tmp / "data" / rel).write_text('{"mock": true}', encoding="utf-8")
        bk = backup.Backups(tmp / "data", ["pushover.json", "anchor/pushover.json", "guard/ezviz_token.json"], ["enginelog/log.json"],
                            tmp / "data" / "gateway" / "backup.json", tmp / "backups", restart=fake.restart)
        bk.run("daily"); bk.start()
        drifter.serve(cfg, supervisor=fake, backups=bk).serve_forever()
    threading.Event().wait()
