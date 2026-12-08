"""python -m hvac: the HVAC controller on http://127.0.0.1:8098 (HVAC_BIND may name another private address). Started by
drifterd, which gives it DRIFTER_DATA and DRIFTER_TOKEN; its files are in <DRIFTER_DATA>\\hvac (or ./data)."""
import os, threading
from pathlib import Path

from hvac import VERSION        # first: it puts the repository root (common/) on sys.path
from common import logs, pushover
from common.service import run
from hvac.api import create_app
from hvac.controller import Controller, Notifier
from hvac.store import Store

if __name__ == "__main__":
    logs.setup()
    data = Path(os.environ["DRIFTER_DATA"]) / "hvac" if os.environ.get("DRIFTER_DATA") else Path(__file__).resolve().parents[1] / "data"
    print(f"HVAC {VERSION}: API on port 8098 for the Drifter gateway; files in {data}", flush=True)
    ctl = Controller(Store(data), notifier=Notifier(pushover.shared_file(data)))
    threading.Thread(target=ctl.run, name="controller", daemon=True).start()
    run(create_app(ctl), 8098, "HVAC_BIND")
