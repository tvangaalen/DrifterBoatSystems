"""House battery alerts (bluetooth/battery_alerts.py), replaying the morning of 2026-12-07: a low-cell warning per level
once, a BMS cut-off once (not when the app switched the MOS), nothing from stale readings, armed again after 30 min."""

import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path

from mastervolt.bluetooth.battery_alerts import BatteryAlerts, low_level


def reading(t, cells, dis=True, alarms=()):
    return {"captured_at": datetime.fromtimestamp(t, UTC).isoformat(), "cells_mv": cells, "discharge_mosfet_on": dis, "alarms": list(alarms)}


class AlertsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.t, self.bats, self.sent, self.ctl = 1_800_000_000.0, {}, [], {}

    def make(self):
        return BatteryAlerts(lambda: self.bats, Path(self.tmp.name), self.sent.append, last_control=lambda: self.ctl,
                             clock=lambda: self.t, wall=lambda: self.t)

    def set(self, name, *a, **k):
        self.bats[name] = reading(self.t, *a, **k)

    def test_levels(self):
        self.assertEqual(low_level(["SOC low – level 1", "Cell voltage low – level 2"]), 2)
        self.assertEqual(low_level(["Cell voltage low � level 1"]), 1)
        self.assertEqual(low_level(["Cell voltage difference – level 2"]), 0)

    def test_the_morning_of_7_december(self):
        a = self.make()
        for b in ("BATTERY 1", "BATTERY 2", "BATTERY 3"):
            self.set(b, [3100, 3080, 3020, 2900], alarms=["SOC low – level 1"])
        a.tick(); self.assertEqual(self.sent, [], "SOC alarms alone say nothing (the SOC drifts)")
        self.t += 60; self.set("BATTERY 3", [3128, 3124, 2804, 3133], dis=False, alarms=["Cell voltage low – level 2"]); a.tick()
        self.assertEqual(len(self.sent), 2)
        self.assertIn("Battery 3: cell voltage about to switch itself off (lowest cell 2.80 V)", self.sent[0])
        self.assertIn("Battery 3 switched itself off (discharge), lowest cell 2.80 V; 2 other batteries still carry the load", self.sent[1])
        for _ in range(10):
            self.t += 20; self.bats["BATTERY 3"]["captured_at"] = reading(self.t, [])["captured_at"]; a.tick()
        self.assertEqual(len(self.sent), 2, "told once")
        self.t += 60; self.set("BATTERY 1", [3098, 3076, 3016, 2803], dis=False, alarms=["Cell voltage low – level 2"])
        self.set("BATTERY 2", [3142, 3112, 3143, 2806], dis=False, alarms=["Cell voltage low – level 2"]); a.tick()
        self.assertIn("no battery carries the load any more", self.sent[-1])

    def test_app_switch_is_not_a_cut_off_and_stale_readings_are_ignored(self):
        a = self.make(); self.set("BATTERY 1", [3300] * 4); a.tick()
        self.t += 30; self.ctl["BATTERY 1"] = self.t - 10; self.set("BATTERY 1", [3300] * 4, dis=False); a.tick()
        self.assertEqual(self.sent, [])
        self.bats["BATTERY 2"] = reading(self.t - 3600, [2700] * 4, dis=False, alarms=["Cell voltage low – level 2"]); a.tick()
        self.assertEqual(self.sent, [], "an hour-old reading is not acted on")

    def test_armed_again_after_30_min_healthy_and_kept_over_a_restart(self):
        a = self.make(); self.set("BATTERY 1", [2950] * 4, alarms=["Cell voltage low – level 1"]); a.tick()
        self.assertEqual(len(self.sent), 1)
        b = self.make(); self.t += 20; self.set("BATTERY 1", [2950] * 4, alarms=["Cell voltage low – level 1"]); b.tick()
        self.assertEqual(len(self.sent), 1, "a restart does not tell it again")
        for _ in range(31 * 3):
            self.t += 20; self.set("BATTERY 1", [3300] * 4); b.tick()
        self.t += 20; self.set("BATTERY 1", [2950] * 4, alarms=["Cell voltage low – level 1"]); b.tick()
        self.assertEqual(len(self.sent), 2)


if __name__ == "__main__":
    unittest.main()
