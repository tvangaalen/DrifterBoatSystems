"""Settings of the operating modes that are not in the settings table (whose API is pinned to 1.22.2 by the golden test).

* `generator_ac_limit` (the user's choice of 2026-12-08): the CombiMaster's AC input limit that Generator mode sets, 8 A by
  default, apart from the Default AC limit that Marina mode sets (shore power can give more than the generator).

Kept in data/mode_settings.json; a missing or unreadable file, or a value out of range, gives the default.
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

DEFAULTS = {"generator_ac_limit": 8}
LIMITS = {"generator_ac_limit": (3, 15, "Generator AC limit must be a whole number from 3 to 15 A")}


def _ok(name: str, value) -> bool:
    low, high, _ = LIMITS[name]
    return isinstance(value, int) and not isinstance(value, bool) and low <= value <= high


class ModeSettings:
    def __init__(self, data_dir: Path):
        self.file = Path(data_dir) / "mode_settings.json"
        self._lock = threading.Lock()

    def get(self) -> dict:
        try:
            saved = json.loads(self.file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            saved = {}
        out = dict(DEFAULTS)
        if isinstance(saved, dict):
            for name in DEFAULTS:
                if _ok(name, saved.get(name)):
                    out[name] = saved[name]
        return out

    def set(self, body) -> dict:
        if not isinstance(body, dict):
            raise ValueError("settings expected")
        unknown = set(body) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"unknown setting {sorted(unknown)[0]}")
        for name, value in body.items():
            if isinstance(value, float) and value.is_integer():
                value = int(value)
                body[name] = value
            if not _ok(name, value):
                raise ValueError(LIMITS[name][2])
        with self._lock:
            new = {**self.get(), **body}
            self.file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.file.with_suffix(".tmp")
            tmp.write_text(json.dumps(new, indent=2) + "\n", encoding="utf-8")
            tmp.replace(self.file)
        return new
