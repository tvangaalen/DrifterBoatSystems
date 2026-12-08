"""The running application: every service, created once and wired together.

`Services` is what the API routes talk to. Wiring that crosses subsystems lives here and nowhere else:

* Float protection (MasterBus) reads its cell voltages from the BMS units (Bluetooth) through `house_soc_details`,
* a fresh Float start sets every battery's SOC to 100% once,
* the history recorder samples all of them,
* no battery read for 15 min restarts the PC's Bluetooth adapter (bluetooth/recovery.py).
"""

from __future__ import annotations

import importlib.util
import logging
import threading
import time

from . import logs
from .bluetooth.balancers import DalyBalancerService
from .bluetooth.battery_alerts import BatteryAlerts
from .bluetooth.bms import DalyBmsService
from .bluetooth.coordinator import bluetooth_coordinator
from .bluetooth.events import ble_log
from .bluetooth.recovery import BluetoothRecovery
from .config import PATHS, Paths
from .history.recorder import HistoryRecorder
from .history.service import HistoryService
from .masterbus.service import POLLED_FIELDS, MasterBusService
from .masterbus.watch import DeviceWatch
from .mode_settings import ModeSettings
from .notify import Notifier
from .reports.service import BatteryHealthReports
from .shore_auto import ShoreAuto
from .soc import cell_voltage_stats, house_soc, max_age_seconds

log = logging.getLogger("mastervolt")


class Services:
    def __init__(self, paths: Paths = PATHS, bus=None, coordinator=None):
        logs.configure(paths.logs / "server.log")
        ble_log.configure(paths.bluetooth_log)
        self.paths = paths
        self.masterbus = MasterBusService(paths, bus=bus)
        self.coordinator = coordinator or bluetooth_coordinator  # the one gate to the Bluetooth radio, shared by BMS and balancers
        self.bms = DalyBmsService(paths, coordinator=self.coordinator)
        self.balancers = DalyBalancerService(coordinator=self.coordinator)
        self.history = HistoryService(paths.history_db)
        self.reports = BatteryHealthReports(paths.runtime_base)
        # live: the shared Pushover keys (DRIFTER_DATA/pushover.json, the System page), else the anchor watch's older
        # file (DRIFTER_DATA/anchor/pushover.json); never in a test or a checkout
        self.notifier = Notifier(paths.data, paths.runtime.parent / "anchor" / "pushover.json" if paths.runtime else None,
                                 shared=paths.runtime.parent / "pushover.json" if paths.runtime else None)
        # shore power on: the chosen mode (off by default), through the same verified path as the Control page's buttons
        self.mode_settings = ModeSettings(paths.data)
        self.masterbus.controls.generator_ac_limit = lambda: self.mode_settings.get()["generator_ac_limit"]
        self.shore_auto = ShoreAuto(paths.data, lambda mode: self.masterbus.controls.set_operating_mode(mode), self.notifier.shore_auto_result)
        # no battery read for 15 min: the PC's Bluetooth adapter restarted by itself (what fixed the outage of 2026-12-06)
        self.bt_recovery = BluetoothRecovery(lambda: self.bms.last_read_ok, notify=self.notifier.bluetooth_problem, busy=self.bms.control_busy)
        # a MasterBus device that stops answering (e.g. the Alpha Pro switched off) is told to the phone
        self.device_watch = DeviceWatch(lambda: self.masterbus.last_answer, POLLED_FIELDS, paths.data, self.notifier.device_silent)
        # a house battery nearly empty or switched off by its BMS is told to the phone
        self.battery_alerts = BatteryAlerts(lambda: self.bms.snapshot().get("batteries", {}), paths.data, self.notifier.battery_low,
                                            last_control=lambda: dict(self.bms.last_control))
        self._stop = threading.Event()
        self._recorder_thread: threading.Thread | None = None
        float_protection = self.masterbus.float_protection
        float_protection.details_getter = self.house_soc_details
        float_protection.soc_getter = self.house_soc
        float_protection.started_callback = self._float_started

    # ---- House SOC from the three BMS units -----------------------------------------------------------------
    def house_soc_details(self) -> dict:
        """Average SOC plus the highest single cell and worst cell spread, all from the same *fresh* DALY readings.

        A reading older than max(120 s, 4 refresh intervals) is not used: Float protection must not act on a value the
        Bluetooth link stopped updating. The three BMS units form one bank; the cell figures exist because the average
        SOC can lag badly behind one battery's own cell (soc.py, CHANGELOG 1.13.0).
        """
        batteries = self.bms.snapshot().get("batteries", {})
        now = time.time()
        max_age = max_age_seconds(self.masterbus.get_settings()["bms_refresh_interval"])
        details = house_soc(batteries, now, max_age)
        details.update(cell_voltage_stats(batteries, now, max_age))
        return details

    def house_soc(self) -> float | None:
        return self.house_soc_details()["soc"]

    def _dashboard_seen(self, data: dict) -> None:
        """Each dashboard reading of the history recorder: the shore power notification, and the automatic mode when
        shore power has just come on."""
        if self.notifier.shore_seen(((data.get("sources") or {}).get("shore") or {}).get("connected")) is True:
            self.shore_auto.shore_connected()

    def _float_started(self) -> None:
        """Float protection freshly latched: every battery to 100 % and the phone notification, each in its own thread."""
        self._start_soc_100()
        self.notifier.float_started()
        threading.Thread(target=self._record_float_start, daemon=True, name="float-event").start()

    def _record_float_start(self) -> None:
        """Keep the Float start in the history (source "float"), for History's Cell voltages chart: when the float limit
        was reached, by which battery's cell and at what trigger (the user's choice of 2026-12-08)."""
        try:
            details = self.house_soc_details()
            trigger = self.masterbus.get_settings()["float_cell_trigger_mv"]
            self.history.record("float", {"event": "start", "cell_mv": details.get("max_cell_mv"), "trigger_mv": trigger},
                                device=details.get("max_cell_battery"))
        except Exception as exc:
            log.warning("Keeping the Float start in the history failed: %s", exc)

    def _start_soc_100(self) -> None:
        """Called once when Float protection freshly latches: the triggering cell is at the Float voltage, so the battery
        is effectively full - bring every battery's reported SOC to 100% instead of a stale coulomb-counted value.
        Runs in its own thread so a slow Bluetooth write cannot delay the 3 s Float loop."""
        threading.Thread(target=self._set_all_soc_100, daemon=True, name="float-soc-100").start()

    def _set_all_soc_100(self) -> None:
        try:
            self.bms.control_all("set_soc_100")
        except Exception as exc:
            log.warning("Setting every battery to 100%% after the Float start failed: %s", exc)

    # ---- lifecycle ------------------------------------------------------------------------------------------
    def start(self) -> None:
        """Open the hardware and start every background job. A subsystem that fails to start never stops the others."""
        self.masterbus.start()
        try:
            self.bms.start(self.masterbus.get_settings)
        except Exception as exc:
            log.warning("BMS Bluetooth did not start: %s", exc)
        try:
            self.balancers.start(self.masterbus.get_settings)
        except Exception as exc:
            log.warning("Balancer Bluetooth did not start: %s", exc)
        self._stop.clear()
        recorder = HistoryRecorder(self.history, self.masterbus, self.bms, self.balancers, self.house_soc, self._stop,
                                   on_dashboard=self._dashboard_seen)
        self._recorder_thread = threading.Thread(target=recorder.run, daemon=True, name="measurement-history")
        self._recorder_thread.start()
        threading.Thread(target=self.history.refresh_chart_cache, daemon=True, name="history-chart-cache").start()
        threading.Thread(target=self.battery_alerts.run, args=(self._stop,), daemon=True, name="battery-alerts").start()
        threading.Thread(target=self.device_watch.run, args=(self._stop,), daemon=True, name="masterbus-device-watch").start()
        if self.paths.runtime and importlib.util.find_spec("bleak") is not None:   # live only: never restarts a test PC's radio
            threading.Thread(target=self.bt_recovery.run, args=(self._stop,), daemon=True, name="bluetooth-recovery").start()

    def stop(self) -> None:
        self._stop.set()
        if self._recorder_thread:
            self._recorder_thread.join(timeout=3)
        for name, action in (("MasterBus", self.masterbus.close), ("BMS", self.bms.stop), ("balancers", self.balancers.stop)):
            try:
                action()
            except Exception as exc:
                log.warning("Stopping %s failed: %s", name, exc)
