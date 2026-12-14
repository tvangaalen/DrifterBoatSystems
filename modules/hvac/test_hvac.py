"""HVAC: the thermostat's decisions (safety first), the controller with fake devices (switching, read-back, pushes once per
episode, the Tuya app followed), the files and the module contract. No test reaches a Tuya device, the network or Pushover."""
import json, tempfile, unittest
from pathlib import Path

from hvac import VERSION  # noqa: F401  (puts common/ on sys.path)
from fastapi.testclient import TestClient

from hvac import tuya
from hvac.api import create_app
from hvac.controller import SWITCH_SILENT_S, Controller
from hvac.shore import ShoreError, read as shore_read
from hvac.store import DEFAULTS, Store, clean_settings
from hvac.thermostat import decide, schedule

TOKEN = {"X-Drifter-Token": "t"}
S = dict(DEFAULTS)
KEY = "Kx9pq2Lm4Rt8vWzQ"


def dec(temp=18.0, *, now=10_000.0, minute=12 * 60, mode="auto", on_until=None, read_at=None, is_on=False, on_since=None, off_since=0.0, rest_until=None, s=S, shore=None):
    return decide(s, now=now, minute_of_day=minute, mode=mode, on_until=on_until, temp=temp, read_at=now if read_at is None else read_at,
                  is_on=is_on, on_since=on_since, off_since=off_since, rest_until=rest_until, shore=shore)


class ThermostatTest(unittest.TestCase):
    def test_schedule(self):
        self.assertEqual(schedule(S, 6 * 60 + 59), ("night", 16.0)); self.assertEqual(schedule(S, 7 * 60), ("day", 20.0))
        self.assertEqual(schedule(S, 23 * 60), ("night", 16.0))
        wrap = {**S, "day_from": "22:00", "night_from": "06:00"}           # a "day" across midnight
        self.assertEqual(schedule(wrap, 23 * 60)[0], "day"); self.assertEqual(schedule(wrap, 12 * 60)[0], "night")

    def test_auto_with_the_band(self):
        self.assertTrue(dec(19.4).on); self.assertFalse(dec(19.6).on)                     # on at 19.5 (20 - 0.5)
        self.assertTrue(dec(20.4, is_on=True, on_since=9000).on); self.assertFalse(dec(20.5, is_on=True, on_since=9000).on)   # off at 20.5
        self.assertFalse(dec(17.0, minute=2 * 60).on)                                      # night: 16.0, on at 15.5
        self.assertFalse(dec(19.0, off_since=9900).on)                                     # minimum off time (5 min)

    def test_safety_first(self):
        d = dec(15.0, read_at=10_000 - 1201); self.assertEqual((d.on, d.safety), (False, "stale"))
        d = dec(24.0, mode="on"); self.assertEqual((d.on, d.safety), (False, "max_temp"))
        d = dec(15.0, is_on=True, on_since=10_000 - 10800); self.assertEqual((d.on, d.safety, d.rest), (False, "max_on", True))
        d = dec(15.0, rest_until=10_500); self.assertEqual((d.on, d.safety), (False, "rest"))
        d = dec(4.0, mode="off"); self.assertTrue(d.on and d.frost)                        # frost guard, also in Off
        self.assertFalse(dec(4.0, mode="off", s={**S, "frost_on": False}).on)
        self.assertFalse(dec(4.0, mode="off", read_at=0).on)                               # but never on an old reading
        SO = {**S, "shore_only": True}
        for sh in (False, None): self.assertEqual((dec(4.0, mode="on", s=SO, shore=sh).on, dec(4.0, s=SO, shore=sh).hold), (False, "shore"))
        self.assertTrue(dec(15.0, s=SO, shore=True).on); self.assertTrue(dec(15.0, shore=False).on)   # only with the setting on
        self.assertEqual(dec(30.0, s=SO, shore=False).safety, "max_temp")                 # a real safety stop still comes first

    def test_modes(self):
        self.assertFalse(dec(10.0, mode="off").on)
        self.assertTrue(dec(22.0, mode="on", on_until=10_500).on)
        self.assertFalse(dec(22.0, mode="on", on_until=9_000).on)                          # On ended: Auto decides

    def test_settings_validation(self):
        with self.assertRaisesRegex(ValueError, "Never above"): clean_settings({"max_c": 20}, S)
        with self.assertRaisesRegex(ValueError, "HH:MM"): clean_settings({"day_from": "7:00"}, S)
        with self.assertRaisesRegex(ValueError, "frost guard"): clean_settings({"frost_c": 10, "night_c": 10}, S)
        with self.assertRaisesRegex(ValueError, "Unknown"): clean_settings({"x": 1}, S)
        self.assertEqual(clean_settings({"day_c": 21}, S)["day_c"], 21.0)
        self.assertIs(clean_settings({"shore_only": True}, S)["shore_only"], True); self.assertIs(S["shore_only"], False)
        with self.assertRaisesRegex(ValueError, "Shore power only"): clean_settings({"shore_only": 1}, S)


class FakeIO:
    TuyaError = tuya.TuyaError

    def __init__(self, temp=180, on=False):
        self.temp, self.on, self.sent, self.switch_down, self.sensor_down, self.ignore = temp, on, [], False, False, False

    def read(self, dev):
        if dev.get("switch_dp"):
            if self.switch_down: raise tuya.TuyaError("timeout")
            return {"1": self.on, "9": 0, "18": 7800 if self.on else 0, "19": 18400 if self.on else 0, "20": 2357}
        if self.sensor_down: raise tuya.TuyaError("timeout")
        return {"1": self.temp, "2": 55, "4": "high"}

    def set_switch(self, dev, on):
        self.sent.append(on)
        if not self.ignore: self.on = on


class Pushes:
    configured = True

    def __init__(self): self.sent = []
    def send(self, title, message, priority=0, sound="", expire=None): self.sent.append((title, message, priority))


class ControllerTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.store = Store(self.dir.name)
        for n in ("switch", "sensor"): self.store.set_device(n, {"id": "bf0123456789abcdef", "key": KEY})
        self.t = 1_000_000.0; self.io = FakeIO(); self.push = Pushes()
        self.shore = True
        self.supply = {"shore": True, "inverter": False}
        self.c = Controller(self.store, io=self.io, notifier=self.push, clock=lambda: self.t, minute=lambda t: 12 * 60, shore=lambda: self.shore,
                            supply=lambda: self.supply)
        self.c.set_mode("auto")

    def tearDown(self): self.dir.cleanup()

    def tick(self, dt=10): self.t += dt; self.c.tick()

    def test_heats_and_stops_with_read_back(self):
        self.tick(); self.assertEqual((self.io.sent, self.io.on), ([True], True))        # 18.0 < 19.5
        self.io.temp = 205; self.tick(); self.assertEqual(self.io.sent, [True, False])   # 20.5: off
        h = self.c.history("today"); self.assertEqual((h["switch_ons"], len(h["minutes"])), (1, 24))
        self.assertEqual(len(h["on"]), 1); self.assertLess(h["on"][0][0], h["on"][0][1])
        self.assertEqual([e[1].split(":")[0] for e in self.store.history()["events"]][-2:], ["On", "Off"])

    def test_nothing_without_keys(self):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        c = Controller(Store(d.name), io=self.io, notifier=self.push, clock=lambda: self.t, minute=lambda t: 720)
        c.set_mode("auto"); self.io.sent.clear(); c.tick()
        self.assertEqual((self.io.sent, self.push.sent), ([], [])); self.assertFalse(c.snapshot()["configured"])

    def test_power_and_energy(self):
        self.tick(); self.tick()                                                   # on; the next read sees 1840 W
        sw = self.c.snapshot()["switch"]; self.assertEqual((sw["power_w"], sw["current_a"], sw["voltage_v"]), (1840.0, 7.8, 235.7))
        for _ in range(6): self.tick()                                             # 60 s at 1840 W = 30.7 Wh
        e = self.c.snapshot()["energy"]; self.assertAlmostEqual(e["today_kwh"], 0.031, places=3); self.assertEqual(e["today_kwh"], e["week_kwh"])
        self.assertAlmostEqual(sum(self.c.history("today")["kwh"]), 0.031, places=3); self.assertAlmostEqual(sum(self.c.history("week")["kwh"]), 0.031, places=3)
        self.t += 120; self.tick()                                                 # a gap is not guessed
        self.assertAlmostEqual(sum(self.c.history("today")["kwh"]), 0.031, places=3)
        self.io.switch_down = True; self.tick(); self.assertIsNone(self.c.snapshot()["switch"]["power_w"])
        self.io.switch_down = False; self.tick(); self.tick()                       # the first read after an error starts again
        self.assertAlmostEqual(sum(self.c.history("today")["kwh"]), 0.036, places=3)
        self.assertEqual(Store(self.dir.name).history()["energy"], [])             # saved with the 5-minute history save
        self.t += 300; self.tick(); self.assertGreater(len(Store(self.dir.name).history()["energy"]), 0)

    def test_not_confirmed_is_logged(self):
        self.io.ignore = True; self.tick()
        self.assertEqual(self.io.sent, [True]); self.assertIn("not confirmed", self.store.history()["events"][-1][1])
        self.assertIsNone(self.store.state()["on_since"])

    def test_sensor_silent_stops_and_pushes_once(self):
        self.tick(); self.assertTrue(self.io.on)
        self.io.sensor_down = True
        for _ in range(130): self.tick()                                                  # 21+ minutes
        self.assertFalse(self.io.on)
        self.assertEqual([p[0] for p in self.push.sent], ["HVAC safety stop"]); self.assertEqual(self.push.sent[0][2], 1)
        self.io.sensor_down = False; self.tick(); self.io.sensor_down = True
        for _ in range(130): self.tick()
        self.assertEqual(len(self.push.sent), 2)                                          # a new episode: pushed again

    def test_max_on_time_then_rest(self):
        self.tick(); self.assertTrue(self.io.on)
        self.tick(10800); self.assertFalse(self.io.on); self.assertIn("Maximum on time", self.push.sent[0][1])
        self.tick(600); self.assertFalse(self.io.on)                                      # resting (15 min)
        self.tick(400); self.assertTrue(self.io.on)

    def test_switch_silent_pushed(self):
        self.io.switch_down = True
        for _ in range(SWITCH_SILENT_S // 10 + 1): self.tick()
        self.assertIn("switch has not answered", self.push.sent[-1][1])

    def test_switch_without_power_not_pushed(self):
        self.supply = {"shore": False, "inverter": False}; self.io.switch_down = True
        for _ in range(2 * SWITCH_SILENT_S // 10): self.tick()
        self.assertEqual(self.push.sent, []); self.assertTrue(self.c.snapshot()["switch"]["no_power"])
        self.assertIn("no power", self.store.history()["events"][-1][1])
        self.supply = {"shore": False, "inverter": True}                                  # inverter on: it gets 5 min again
        for _ in range(SWITCH_SILENT_S // 10 - 1): self.tick()
        self.assertEqual(self.push.sent, [])
        self.tick(20); self.assertIn("switch has not answered", self.push.sent[-1][1])
        self.io.switch_down = False; self.tick(); self.assertFalse(self.c.snapshot()["switch"]["no_power"])

    def test_switch_silent_pushed_when_power_unknown(self):
        def fail(): raise ShoreError("energy module not answering")
        for sup in ({"shore": None, "inverter": False}, {"shore": False, "inverter": None}, fail):
            self.c.pushed.clear(); self.push.sent.clear(); self.c.supply = sup if callable(sup) else (lambda sup=sup: sup)
            self.io.switch_down = False; self.tick(); self.io.switch_down = True
            for _ in range(SWITCH_SILENT_S // 10 + 1): self.tick()
            self.assertIn("switch has not answered", self.push.sent[-1][1])

    def test_follows_the_tuya_app_and_mode_off_switches_off(self):
        self.c.set_mode("off"); self.io.on = True; self.tick()
        self.assertEqual(self.io.sent, [False]); self.assertFalse(self.io.on)

    def test_on_lasts_then_auto(self):
        self.io.temp = 215; self.c.set_mode("on"); self.tick(); self.assertTrue(self.io.on)
        self.tick(3600); self.assertEqual(self.store.state()["mode"], "auto"); self.assertFalse(self.io.on)

    def test_frost_guard_pushes(self):
        self.c.set_mode("off"); self.io.temp = 40; self.tick()
        self.assertTrue(self.io.on); self.assertEqual(self.push.sent[-1][0], "HVAC frost guard on")

    def test_shore_power_only(self):
        self.store.set_settings({"shore_only": True}); self.shore = False; self.tick()
        self.assertEqual(self.io.sent, []); self.assertEqual(self.c.decision.hold, "shore"); self.assertEqual(self.push.sent, [])
        self.assertEqual(self.c.snapshot()["shore"]["connected"], False)
        self.io.temp = 40; self.c.set_mode("off"); self.tick(); self.assertEqual(self.io.sent, [])        # frost guard too: never on the inverter
        self.c.set_mode("on"); self.tick(); self.assertEqual(self.io.sent, [])
        self.shore = None; self.tick(); self.assertEqual(self.io.sent, [])                                 # unknown counts as none
        def fail(): raise ShoreError("energy module not answering")
        self.c.shore = fail; self.tick(); self.assertEqual(self.io.sent, []); self.assertIn("not answering", self.c.snapshot()["shore"]["error"])
        self.c.shore = lambda: True; self.tick(); self.assertEqual(self.io.sent, [True])
        self.io.on = True; self.c.shore = lambda: False; self.tick(); self.assertEqual(self.io.sent, [True, False])  # unplugged: off at once
        self.assertTrue(any("Held off" in e[1] for e in self.store.history()["events"]))

    def test_shore_not_asked_while_off(self):
        asked = []; self.c.shore = lambda: asked.append(1) or False; self.tick()
        self.assertEqual((asked, self.io.sent), ([], [True]))


class ShoreReadTest(unittest.TestCase):
    def test_unreachable_is_an_error(self):
        with self.assertRaises(ShoreError): shore_read("http://127.0.0.1:9", token="t", timeout=1)

    def test_supply_from_the_energy_status(self):
        from unittest import mock
        from hvac import shore
        cases = [({"sources": {"shore": {"voltage": 0.0, "connected": False}}, "combimaster": {"inverter_enabled": 0.0}}, {"shore": False, "inverter": False}),
                 ({"sources": {"shore": {"voltage": 231.0, "connected": True}}, "combimaster": {"inverter_enabled": 1.0}}, {"shore": True, "inverter": True}),
                 ({"sources": {"shore": {"voltage": None}}, "combimaster": {"inverter_enabled": None}}, {"shore": None, "inverter": None}), ({}, {"shore": None, "inverter": None})]
        for data, want in cases:
            with mock.patch.object(shore, "_energy", return_value=data): self.assertEqual(shore.supply(), want)
        with self.assertRaises(ShoreError): shore.supply("http://127.0.0.1:9", token="t", timeout=1)


class ApiTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.store = Store(self.dir.name); self.io = FakeIO()
        self.ctl = Controller(self.store, io=self.io, notifier=Pushes(), clock=lambda: 1_000_000.0, minute=lambda t: 720, shore=lambda: True,
                              supply=lambda: {"shore": True, "inverter": False})
        self.c = TestClient(create_app(self.ctl, token="t"))

    def tearDown(self): self.dir.cleanup()

    def post(self, path, body): return self.c.post(path, json=body, headers=TOKEN)

    def test_contract(self):
        self.assertEqual(self.c.get("/api/status").status_code, 403); self.assertEqual(self.c.get("/health").json()["module"], "hvac")

    def test_keys_never_leave(self):
        r = self.post("/api/devices/switch", {"id": "bf0123456789abcdef", "key": KEY, "version": "3.5"}); self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["key"], "…vWzQ")
        st = self.c.get("/api/status", headers=TOKEN).text; self.assertNotIn(KEY, st)
        self.assertEqual(self.post("/api/devices/switch", {"key": ""}).json()["key"], "…vWzQ")       # empty keeps it
        self.assertEqual(json.loads((Path(self.dir.name) / "devices.json").read_text())["switch"]["key"], KEY)
        self.assertEqual(self.post("/api/devices/switch", {"key": "short"}).status_code, 400)
        self.assertEqual(self.post("/api/devices/switch", {"ip": "8.8.8.8"}).status_code, 400)
        self.assertEqual(self.post("/api/devices/other", {}).status_code, 404)

    def test_mode_settings_history(self):
        self.assertEqual(self.post("/api/mode", {"mode": "on"}).json()["mode"], "on")
        self.assertEqual(self.post("/api/mode", {"mode": "heat"}).status_code, 400)
        r = self.post("/api/settings", {"day_c": 21, "notify": {"safety": {"priority": 2}}}); self.assertEqual(r.status_code, 400)   # no emergency
        r = self.post("/api/settings", {"day_c": 21, "notify": {"safety": {"priority": 0, "sound": "siren"}}}); self.assertEqual(r.json()["day_c"], 21.0)
        self.assertEqual(self.store.notify()["safety"]["sound"], "siren")
        self.assertEqual(self.c.get("/api/history?range=week", headers=TOKEN).json()["step"], 86400)
        self.assertEqual(self.c.get("/api/history?range=year", headers=TOKEN).status_code, 400)


if __name__ == "__main__":
    unittest.main()
