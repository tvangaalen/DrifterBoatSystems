# Changelog

### Unreleased

- *Shore power only* (off by default): the heater only runs while the energy module reports shore power, never on
  the inverter; no shore power or unknown holds it off, the frost guard and mode On included. Switching it off asks first.
- The thermostat is drawn as a round dial (mockup 2): a dark face where only the ticks between room and target light up.
- `GET /api/history` also gives the times the heater was on (`on`: `[from, to]`), for the page's Temperature chart.

### 1.0.0 (2026-12-08)

- First version (mockup 4): the thermostat with a day/night schedule, Off/Auto/On (On for a set time, then Auto), the
  frost guard, the safety stops (stale reading, too warm, maximum on time with a rest, the switch not answering), the
  minutes on per hour (today, yesterday, 7 days) and two notifications (safety stop, frost guard on).
