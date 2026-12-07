"""Bluetooth recovery (bluetooth/recovery.py) with a fake clock and a fake adapter: when it restarts, how often, what the
phone hears, and how the adapter restart itself is called."""

import subprocess
import unittest

from mastervolt.bluetooth.recovery import BluetoothRecovery, restart_adapter


class Fake:
    def __init__(self):
        self.now, self.ok, self.restarts, self.sent, self.busy, self.fail = 0.0, None, 0, [], False, False

    def restart(self):
        if self.fail:
            raise RuntimeError("access denied")
        self.restarts += 1
        return "USB\\VID_8087"

    def make(self):
        return BluetoothRecovery(lambda: self.ok, self.restart, self.sent.append, lambda: self.busy, clock=lambda: self.now)


class RecoveryTest(unittest.TestCase):
    def run_minutes(self, f, r, minutes):
        for _ in range(minutes):
            f.now += 60
            r.tick()

    def test_readings_keep_it_quiet(self):
        f = Fake(); r = f.make()
        for _ in range(120):
            f.now += 60; f.ok = f.now; r.tick()
        self.assertEqual((f.restarts, f.sent), (0, []))

    def test_restart_after_15_min_then_again_then_hourly_and_told_once(self):
        f = Fake(); f.ok = 0.0; r = f.make()
        self.run_minutes(f, r, 14); self.assertEqual(f.restarts, 0, "not before 15 min without a reading")
        self.run_minutes(f, r, 1); self.assertEqual(f.restarts, 1)
        self.assertEqual(f.sent, [], "the first restart is not told: it usually helps")
        self.run_minutes(f, r, 15); self.assertEqual(f.restarts, 2)
        self.assertEqual(len(f.sent), 1); self.assertIn("No battery (BMS) readings for 30 min", f.sent[0])
        self.run_minutes(f, r, 59); self.assertEqual(f.restarts, 2, "then at most once an hour")
        self.run_minutes(f, r, 1); self.assertEqual(f.restarts, 3); self.assertEqual(len(f.sent), 1, "told once")
        f.now += 60; f.ok = f.now; r.tick()
        self.assertEqual(len(f.sent), 2); self.assertIn("Bluetooth back", f.sent[1])
        self.assertEqual(r.attempts, 0)

    def test_back_after_first_restart_is_not_told(self):
        f = Fake(); f.ok = 0.0; r = f.make()
        self.run_minutes(f, r, 15); self.assertEqual(f.restarts, 1)
        f.now += 60; f.ok = f.now; r.tick()
        self.assertEqual((r.attempts, f.sent), (0, []))
        self.run_minutes(f, r, 14); self.assertEqual(f.restarts, 1, "a new 15 min from the last reading")
        self.run_minutes(f, r, 1); self.assertEqual(f.restarts, 2)

    def test_a_fresh_start_gets_its_15_min_and_controls_are_never_interrupted(self):
        f = Fake(); f.now = 10_000; r = f.make()      # never read since this start
        self.run_minutes(f, r, 14); self.assertEqual(f.restarts, 0)
        f.busy = True; self.run_minutes(f, r, 5); self.assertEqual(f.restarts, 0, "not during a MOS/SOC control")
        f.busy = False; self.run_minutes(f, r, 1); self.assertEqual(f.restarts, 1)

    def test_a_failed_restart_is_logged_and_told_on_the_second(self):
        f = Fake(); f.ok = 0.0; f.fail = True; r = f.make()
        self.run_minutes(f, r, 30)
        self.assertEqual(r.last["ok"], False); self.assertEqual(len(f.sent), 1); self.assertIn("could not be restarted (access denied)", f.sent[0])


class AdapterCommandTest(unittest.TestCase):
    def test_finds_the_radio_and_restarts_it(self):
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            out = "USB\\VID_8087&PID_0A2B\\5&252364F3&1&14\r\n" if cmd[0] == "powershell" else "Restarted"
            return subprocess.CompletedProcess(cmd, 0, out, "")
        self.assertEqual(restart_adapter(run), "USB\\VID_8087&PID_0A2B\\5&252364F3&1&14")
        self.assertEqual(calls[1], ["pnputil", "/restart-device", "USB\\VID_8087&PID_0A2B\\5&252364F3&1&14"])

    def test_no_radio_or_a_refusal_raises(self):
        with self.assertRaisesRegex(RuntimeError, "no Bluetooth adapter"):
            restart_adapter(lambda cmd, **kw: subprocess.CompletedProcess(cmd, 0, "", ""))
        def run(cmd, **kw):
            return subprocess.CompletedProcess(cmd, 0 if cmd[0] == "powershell" else 5, "USB\\X\n" if cmd[0] == "powershell" else "Access is denied.", "")
        with self.assertRaisesRegex(RuntimeError, "exit 5 Access is denied"):
            restart_adapter(run)


if __name__ == "__main__":
    unittest.main()
