"""The house-bus balance (masterbus/energy.py) with the Alpha Pro silent: on 2026-12-07 09:31-14:37 it was switched off
and gave no answer at all, and Other DC stayed empty for five hours. A silent regulator feeds nothing, so the balance
counts it as stopped; one that answers keeps its own state."""

import tempfile
import unittest
from pathlib import Path

from mastervolt.masterbus.energy import EnergyModel
from mastervolt.masterbus.registry import ALTERNATOR, COMBIMASTER, HOUSE_SHUNT
from mastervolt.masterbus.shunt_config import MasterShuntConfig


class FakeIO:
    def __init__(self, values):
        self.values = values

    def cached(self, addr, field):
        return self.values.get((addr, field))


def model(values):
    io = FakeIO(values)
    return EnergyModel(io, MasterShuntConfig(io, Path(tempfile.gettempdir()) / "no-such-shunt-config.json"))   # read only, never written


# shore charging: Charger House 100 A at 13.5 V, 80 A into the house bank, so 20 A of loads
BASE = {(HOUSE_SHUNT, 1): 13.5, (HOUSE_SHUNT, 2): 80.0, (COMBIMASTER, 11): 13.5, (COMBIMASTER, 12): 100.0}


class BalanceTest(unittest.TestCase):
    def test_silent_alpha_pro_still_gives_other_dc(self):
        m = model(dict(BASE))
        other = m.measure()["consumers"]["other_dc"]
        self.assertAlmostEqual(other["current"], 20.0)
        self.assertAlmostEqual(other["power"], 270.0)
        self.assertIsNone(m.measure()["sources"]["alternator"]["power"], "no answer: no alternator power is made up")

    def test_answering_alpha_pro_keeps_its_own_state(self):
        charging = model({**BASE, (ALTERNATOR, 14): 13.5, (ALTERNATOR, 5): 1.0})   # Bulk: the load is held, not learned
        self.assertIsNone(charging.measure()["consumers"]["other_dc"]["current"])
        stopped = model({**BASE, (ALTERNATOR, 14): 13.5, (ALTERNATOR, 5): 0.0})
        self.assertAlmostEqual(stopped.measure()["consumers"]["other_dc"]["current"], 20.0)


if __name__ == "__main__":
    unittest.main()
