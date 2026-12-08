"""Float starts kept in the history (the user's choice of 2026-12-08): History's Cell voltages chart marks when the float
limit was reached. They are rows of their own source, so the charts and totals never see them."""

import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from mastervolt.history.service import HistoryService
from mastervolt.runtime import Services


class FloatEventsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.history = HistoryService(Path(tmp.name) / "history.sqlite3")

    def test_a_float_start_is_kept_with_its_cell_and_trigger(self):
        fake = SimpleNamespace(history=self.history,
                               house_soc_details=lambda: {"max_cell_mv": 3552, "max_cell_battery": "BATTERY 2"},
                               masterbus=SimpleNamespace(get_settings=lambda: {"float_cell_trigger_mv": 3550.0}))
        Services._record_float_start(fake)
        got = self.history.float_events("2000-01-01T00:00:00Z", "2100-01-01T00:00:00Z")["events"]
        self.assertEqual(len(got), 1)
        self.assertEqual({k: got[0][k] for k in ("device", "event", "cell_mv", "trigger_mv")},
                         {"device": "BATTERY 2", "event": "start", "cell_mv": 3552, "trigger_mv": 3550.0})

    def test_only_the_period_asked_and_not_in_the_charts(self):
        self.history.record("float", {"event": "start", "cell_mv": 3551}, "BATTERY 1", "2026-12-08T10:00:00+00:00")
        self.history.record("float", {"event": "start", "cell_mv": 3553}, "BATTERY 3", "2026-12-08T14:00:00+00:00")
        self.history.record("bms", {"cells_mv": [3300] * 4}, "BATTERY 1", "2026-12-08T10:00:01+00:00")
        got = self.history.float_events("2026-12-08T09:00:00Z", "2026-12-08T12:00:00Z")["events"]
        self.assertEqual([e["device"] for e in got], ["BATTERY 1"])
        self.assertEqual(self.history.chart_data(24 * 3650)["dashboard"], [])
        with self.assertRaises(ValueError):
            self.history.float_events("2026-12-08T12:00:00Z", "2026-12-08T09:00:00Z")


if __name__ == "__main__":
    unittest.main()
