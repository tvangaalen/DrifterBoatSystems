"""MasterBus device watch (masterbus/watch.py) with a fake clock: a device without an answer for 5 min is told once, its
return once, nothing while the whole bus is silent, Solar may sleep 14 h, and a restart does not tell it again."""

import tempfile
import unittest
from pathlib import Path

from mastervolt.masterbus.registry import ALTERNATOR, COMBIMASTER, SOLAR
from mastervolt.masterbus.watch import DeviceWatch


class WatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.now, self.seen, self.sent = 1000.0, {}, []

    def make(self):
        return DeviceWatch(lambda: self.seen, [COMBIMASTER, ALTERNATOR, SOLAR], Path(self.tmp.name), self.sent.append, clock=lambda: self.now)

    def step(self, w, minutes, answering):
        for _ in range(minutes * 2):
            self.now += 30
            for a in answering:
                self.seen[a] = self.now
            w.tick()

    def test_silent_device_told_once_and_its_return(self):
        w = self.make()
        self.step(w, 4, [COMBIMASTER, SOLAR]); self.assertEqual(self.sent, [], "not before 5 min")
        self.step(w, 1, [COMBIMASTER, SOLAR])
        self.assertEqual(len(self.sent), 1); self.assertIn("APR Alpha Pro MB (the Alpha Pro alternator regulator) gives no answer", self.sent[0])
        self.step(w, 60, [COMBIMASTER, SOLAR]); self.assertEqual(len(self.sent), 1, "told once")
        self.assertEqual([d["name"] for d in w.status() if d["silent"]], ["APR Alpha Pro MB"])
        self.step(w, 1, [COMBIMASTER, SOLAR, ALTERNATOR])
        self.assertEqual(len(self.sent), 2); self.assertIn("answers again", self.sent[1])
        self.assertFalse(any(d["silent"] for d in w.status()))

    def test_whole_bus_silent_judges_nothing(self):
        w = self.make()
        self.step(w, 30, [])
        self.assertEqual((self.sent, w.silent()), ([], {}))

    def test_solar_may_sleep_through_the_night(self):
        w = self.make()
        self.step(w, 13 * 60, [COMBIMASTER, ALTERNATOR]); self.assertEqual(self.sent, [])
        self.step(w, 61, [COMBIMASTER, ALTERNATOR]); self.assertEqual(len(self.sent), 1); self.assertIn("Solar", self.sent[0])

    def test_a_restart_does_not_tell_it_again(self):
        w = self.make(); self.step(w, 6, [COMBIMASTER, SOLAR]); self.assertEqual(len(self.sent), 1)
        self.seen = {}; w2 = self.make()                     # a new start: nothing seen yet
        self.step(w2, 10, [COMBIMASTER, SOLAR]); self.assertEqual(len(self.sent), 1)
        self.step(w2, 1, [COMBIMASTER, SOLAR, ALTERNATOR]); self.assertIn("answers again", self.sent[-1])


if __name__ == "__main__":
    unittest.main()
