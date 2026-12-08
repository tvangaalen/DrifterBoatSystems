"""Operating modes: Generator is Anchor with the house charger on, at the generator's own AC limit (mode_settings.py)."""
import tempfile
import unittest
from pathlib import Path

from mastervolt.masterbus.controls import DeviceControls
from mastervolt.mode_settings import ModeSettings


def plan(mode, limit=8):
    c = DeviceControls.__new__(DeviceControls)     # only the plan is built here: nothing is written
    c.generator_ac_limit = lambda: limit
    return [(label, enabled) for label, _action, enabled in c._mode_plan(mode)]


class GeneratorModeTest(unittest.TestCase):
    def test_generator_is_anchor_with_the_house_charger_on_at_its_ac_limit(self):
        anchor = dict(plan("anchor"))
        generator = dict(plan("generator"))
        self.assertEqual(anchor.pop("Charger House OFF"), False)
        self.assertEqual(generator.pop("Charger House ON"), True)
        self.assertEqual(generator.pop("AC limit 8 A"), 8)
        self.assertEqual(anchor, generator)

    def test_the_ac_limit_is_set_before_the_charger_starts(self):
        labels = [label for label, _ in plan("generator", 6)]
        self.assertLess(labels.index("AC limit 6 A"), labels.index("Charger House ON"))

    def test_generator_leaves_the_engine_ecu_alone(self):
        self.assertFalse(any("ECU" in label for label, _ in plan("generator")))


class ModeSettingsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_default_8_kept_and_checked(self):
        s = ModeSettings(self.dir)
        self.assertEqual(s.get(), {"generator_ac_limit": 8})
        self.assertEqual(s.set({"generator_ac_limit": 6}), {"generator_ac_limit": 6})
        self.assertEqual(ModeSettings(self.dir).get(), {"generator_ac_limit": 6}, "kept over a restart")
        for bad in (2, 16, 7.5, True, "8"):
            with self.assertRaises(ValueError):
                s.set({"generator_ac_limit": bad})
        with self.assertRaises(ValueError):
            s.set({"marina_ac_limit": 10})
        self.assertEqual(s.get(), {"generator_ac_limit": 6})

    def test_a_broken_file_gives_the_default(self):
        (self.dir / "mode_settings.json").write_text('{"generator_ac_limit": 99}', encoding="utf-8")
        self.assertEqual(ModeSettings(self.dir).get(), {"generator_ac_limit": 8})


if __name__ == "__main__":
    unittest.main()
