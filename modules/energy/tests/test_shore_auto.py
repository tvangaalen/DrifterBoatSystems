"""Shore power on: the chosen mode switched on by itself (mastervolt/shore_auto.py). Off by default; only on a real change
from off to on that has lasted 30 s, never for the state found after a start; through the mode path given (here a fake:
nothing reaches the bus); the result to the phone, also when it fails."""
import json
import tempfile
import unittest
from pathlib import Path

from mastervolt.notify import Notifier
from mastervolt.shore_auto import ShoreAuto


class ShoreAutoTest(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.applied, self.told, self.fail = [], [], None

        def apply(mode):
            if self.fail:
                raise RuntimeError(self.fail)
            self.applied.append(mode)
            return {"mode": mode, "ok": True}
        self.auto = ShoreAuto(self.dir, apply, self.told.append, clock=lambda: 1000.0)
        self.notes = Notifier(self.dir, post=lambda fields: None)

    def feed(self, connected, t):
        """As the runtime does with each dashboard reading."""
        if self.notes.shore_seen(connected, now=t) is True:
            self.auto.shore_connected(wait=True)

    def test_off_by_default_and_saved(self):
        self.assertEqual(self.auto.status(), {"on": False, "mode": "generator", "modes": {"generator": "Generator", "marina": "Marina"}, "last": None})
        self.auto.shore_connected(wait=True)
        self.assertEqual(self.applied, [])
        self.auto.set({"on": True, "mode": "marina"})
        self.assertEqual(json.loads((self.dir / "shore_auto.json").read_text()), {"on": True, "mode": "marina"})
        self.assertEqual(ShoreAuto(self.dir, None).settings(), {"on": True, "mode": "marina"})
        for bad in ({"mode": "motor"}, {"mode": "anchor"}, {"on": "yes"}, {"colour": 1}, []):
            with self.assertRaises(ValueError, msg=bad):
                self.auto.set(bad)

    def test_only_a_real_change_to_on_that_lasts(self):
        self.auto.set({"on": True})
        self.feed(True, 0); self.feed(True, 40)                     # on at the start: the baseline, nothing switched
        self.assertEqual(self.applied, [])
        self.feed(False, 50); self.feed(False, 90)                  # off for 40 s
        self.feed(True, 100); self.feed(False, 110)                  # a 10 s flicker: ignored
        self.feed(True, 120); self.feed(True, 140)
        self.assertEqual(self.applied, [])                          # not yet 30 s
        self.feed(True, 151)
        self.assertEqual(self.applied, ["generator"])
        self.assertEqual(self.told, ["Shore power ON: Generator mode switched on automatically"])
        self.feed(True, 200); self.feed(True, 400)                  # stays on: once only
        self.assertEqual(self.applied, ["generator"])
        self.assertEqual(self.auto.status()["last"], {"t": 1000.0, "mode": "generator", "ok": True, "error": None})

    def test_a_failure_is_told_and_not_retried(self):
        self.auto.set({"on": True, "mode": "marina"})
        self.fail = "Marina mode partially applied; Charger House ON: no read-back"
        self.feed(False, 0); self.feed(False, 40); self.feed(True, 50); self.feed(True, 81)
        self.assertEqual(self.told, ["Shore power ON, but Marina mode could not be switched on: " + self.fail])
        self.assertFalse(self.auto.status()["last"]["ok"])
        self.feed(True, 200)
        self.assertEqual(len(self.told), 1)

    def test_switched_off_does_nothing(self):
        self.auto.set({"on": False})
        self.feed(False, 0); self.feed(False, 40); self.feed(True, 50); self.feed(True, 81)
        self.assertEqual((self.applied, self.told), ([], []))


if __name__ == "__main__":
    unittest.main()
