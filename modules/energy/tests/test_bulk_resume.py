"""Bulk resume after Float accepts Absorption (the user's choice of 2026-12-08).

On 2026-12-08 the CombiMaster answered the Bulk event by going 3 -> 2 (Absorption, 101 A): its battery voltage was
already high, so it skipped Bulk. That is a successful resume; only a charger that stays in Float is a failure. No
hardware: a scripted state field and the real `BusIO.wait_for` on a fake clock.
"""

import threading
import unittest

from mastervolt.masterbus.float_policy import FloatProtection
from mastervolt.masterbus.io import BusIO
from mastervolt.masterbus.registry import COMBIMASTER
from tests.masterbus_fakes import FakeClock


class ScriptedIO:
    """The charger-state field: `before` until the Bulk event, then `after`."""

    wait_for = BusIO.wait_for

    def __init__(self, before, after):
        self.value, self.after, self.writes = before, after, []

    def read_field(self, addr, field, timeout=0.8):
        return self.value

    def write_bool(self, addr, field, commit, value):
        self.writes.append((addr, field, commit, value))
        self.value = self.after


def resume(before, after):
    io = ScriptedIO(before, after)
    settings = {"float_protection_enabled": True, "float_cell_trigger_mv": 3550.0, "float_cell_resume_mv": 3380.0}
    protection = FloatProtection(io, lambda: dict(settings), threading.Event())
    with FakeClock().installed():
        try:
            return io, protection.force_bulk("charger_house", COMBIMASTER, 38, 39, 1), None
        except RuntimeError as exc:
            return io, None, exc


class BulkResumeTest(unittest.TestCase):
    def test_bulk_is_a_resume(self):
        io, result, error = resume(3.0, 1.0)
        self.assertIsNone(error)
        self.assertEqual((result["changed"], result["state"]), (True, 1.0))
        self.assertEqual(io.writes, [(COMBIMASTER, 38, 39, True)])

    def test_absorption_is_a_resume_too(self):
        io, result, error = resume(3.0, 2.0)
        self.assertIsNone(error)
        self.assertEqual((result["changed"], result["state"]), (True, 2.0))
        self.assertEqual(len(io.writes), 1)

    def test_staying_in_float_still_fails(self):
        io, result, error = resume(3.0, 3.0)
        self.assertIsNone(result)
        self.assertIn("charger_house Bulk verify failed", str(error))

    def test_already_charging_sends_nothing(self):
        for state in (1.0, 2.0):
            io, result, error = resume(state, state)
            self.assertIsNone(error)
            self.assertEqual((result["changed"], io.writes), (False, []))

    def test_float_still_needs_float(self):
        """Absorption is accepted for Bulk only: forcing Float still verifies state 3."""
        io = ScriptedIO(1.0, 2.0)
        protection = FloatProtection(io, lambda: {"float_protection_enabled": True, "float_cell_trigger_mv": 3550.0,
                                                  "float_cell_resume_mv": 3380.0}, threading.Event())
        with FakeClock().installed(), self.assertRaises(RuntimeError):
            protection.force_float("charger_house", COMBIMASTER, 42, 43, 1)


if __name__ == "__main__":
    unittest.main()
