"""AIS of the Orca Core 2's own receiver as NMEA 0183 (!AIVDM) for the NMEA output (nmeaout.py), e.g. for Navionics.

The Core only gives the decoded targets (ais.x.<mmsi>.position.<field>, see ais.read_ais), not the radio sentences, so
they are encoded again here: a type 1 position report (position, SOG, COG, true heading; navigation status and rate of
turn "not available") and a type 5 static report (name, length, destination; the rest "not available"). Only what the
Core reported is sent: an unknown value goes out as "not available", never as a guess. Only the Core's receiver, never
internet AIS, and never My MMSI (without a My MMSI, a target within OWN_M of our own position is taken to be us)."""
from orca_reader import KN, RAD

from anchor.geo import dist_bearing_m, num

POS_EVERY_S = 10        # a target's position report, at most this often
STATIC_EVERY_S = 60     # its name, length and destination
MAX_AGE_S = 360         # a position older than this is not sent (a ship at anchor reports every 3 min)
OWN_M = 10


def core_targets(ais, now, own_mmsi="", own_pos=None):
    """The Core's AIS targets (Store key -> (value, time)) as {mmsi, t, lat, lon, sog (kn), cog, heading (deg true),
    name, length, destination}; only fresh positions, without ourselves."""
    tg = {}
    for k, (v, t) in ais.items():
        p = k.split(".")                                  # ais.x.<mmsi>.position.<field>
        if len(p) < 5 or not (p[2].isdigit() and len(p[2]) == 9) or (own_mmsi and p[2] == own_mmsi): continue
        r = tg.setdefault(p[2], {"mmsi": p[2], "t": 0.0}); r[p[-1]] = v
        if p[-1] in ("latitude", "longitude"): r["t"] = max(r["t"], t)
    out = []
    for r in tg.values():
        lat, lon = r.get("latitude"), r.get("longitude")
        if not (num(lat) and num(lon)) or not (-90 <= lat <= 90 and -180 <= lon <= 180) or now - r["t"] > MAX_AGE_S: continue
        if not own_mmsi and own_pos and dist_bearing_m(own_pos[0], own_pos[1], lat, lon)[0] < OWN_M: continue
        hdg = r.get("headingTrue")
        out.append({"mmsi": r["mmsi"], "t": r["t"], "lat": lat, "lon": lon,
                    "sog": r["SOG"] * KN if num(r.get("SOG")) and r["SOG"] >= 0 else None,
                    "cog": r["COG"] * RAD % 360 if num(r.get("COG")) else None,
                    "heading": round(hdg * RAD) % 360 if num(hdg) and 0 <= hdg < 6.3 else None,   # 6.3 rad and up: "not available"
                    "name": str(r.get("name") or "").strip(), "length": r["length"] if num(r.get("length")) and r["length"] > 0 else None,
                    "destination": str(r.get("destination") or "").strip()})
    return out


# ---------------------------------------------------------------- AIVDM encoding (ITU-R M.1371, NMEA 0183 armoring)

def _bits(v, n): return format(int(v) & ((1 << n) - 1), f"0{n}b")


def _text(s, n):
    """n six-bit characters: upper case, '@' (padding) for what is missing, '?' for what AIS cannot carry."""
    out = ""
    for ch in str(s).upper()[:n].ljust(n, "@"):
        c = ord(ch)
        out += _bits(c - 64 if 64 <= c < 96 else c if 32 <= c < 64 else ord("?"), 6)
    return out


def _armor(bits):
    fill = -len(bits) % 6; bits += "0" * fill
    return "".join(chr(v + 48 if v < 40 else v + 56) for v in (int(bits[i:i + 6], 2) for i in range(0, len(bits), 6))), fill


def _checksum(body):
    x = 0
    for ch in body: x ^= ord(ch)
    return f"{x:02X}"


def _sentences(bits, seq):
    payload, fill = _armor(bits)
    parts = [payload[i:i + 60] for i in range(0, len(payload), 60)]
    out = []
    for i, p in enumerate(parts, 1):
        body = f"AIVDM,{len(parts)},{i},{seq if len(parts) > 1 else ''},A,{p},{fill if i == len(parts) else 0}"
        out.append(f"!{body}*{_checksum(body)}\r\n")
    return out


def position_report(t):
    """Type 1: position, SOG, COG and true heading of one target (core_targets)."""
    sog = 1023 if t["sog"] is None else min(1022, round(t["sog"] * 10))
    cog = 3600 if t["cog"] is None else round(t["cog"] * 10) % 3600
    hdg = 511 if t["heading"] is None else t["heading"]
    bits = (_bits(1, 6) + _bits(0, 2) + _bits(t["mmsi"], 30) + _bits(15, 4) + _bits(-128, 8) + _bits(sog, 10) + _bits(0, 1)
            + _bits(round(t["lon"] * 600000), 28) + _bits(round(t["lat"] * 600000), 27) + _bits(cog, 12) + _bits(hdg, 9)
            + _bits(60, 6) + _bits(0, 2) + _bits(0, 3) + _bits(0, 1) + _bits(0, 19))
    return _sentences(bits, None)


def static_report(t, seq):
    """Type 5: name, length (all of it given as "to bow", the antenna place being unknown) and destination."""
    ln = min(511, round(t["length"])) if t["length"] else 0
    bits = (_bits(5, 6) + _bits(0, 2) + _bits(t["mmsi"], 30) + _bits(0, 2) + _bits(0, 30) + _text("", 7) + _text(t["name"], 20)
            + _bits(0, 8) + _bits(ln, 9) + _bits(0, 9) + _bits(0, 6) + _bits(0, 6) + _bits(0, 4)
            + _bits(0, 4) + _bits(0, 5) + _bits(24, 5) + _bits(60, 6) + _bits(0, 8) + _text(t["destination"], 20) + _bits(1, 1) + _bits(0, 1))
    return _sentences(bits, seq % 10)


class AisSchedule:
    """Which AIS sentences are due now: each target's position at most every POS_EVERY_S (and only when it is new or
    the last one is that old), its static report every STATIC_EVERY_S when it has a name, length or destination."""

    def __init__(self):
        self.pos_sent, self.static_sent, self.seq = {}, {}, 0

    def due(self, targets, now):
        out = []
        for t in targets:
            m = t["mmsi"]; last = self.pos_sent.get(m)
            if last is None or now - last[0] >= POS_EVERY_S or (t["t"] != last[1] and now - last[0] >= 2):
                out += position_report(t); self.pos_sent[m] = (now, t["t"])
            if (t["name"] or t["length"] or t["destination"]) and now - self.static_sent.get(m, -1e9) >= STATIC_EVERY_S:
                out += static_report(t, self.seq); self.seq += 1; self.static_sent[m] = now
        live = {t["mmsi"] for t in targets}
        for d in (self.pos_sent, self.static_sent):
            for m in [m for m in d if m not in live]: del d[m]
        return out
