"""The anchor's position and the alarm radius estimated from how the boat lies to it (the user's choice of 2026-11-30).

While the watch runs it keeps a sample every SAMPLE_EVERY_S of the GPS position and the heading (AnchorWatch.swing). With
the chain taut the bow points at the anchor, so the lines from the bow (GPS + bow_offset) along the heading meet at the
anchor: a least-squares crossing of those lines, held weakly to the position set at the drop so that lines that hardly
differ in direction cannot run off. Only taut samples count (at least TAUT of the far ones): a slack chain lets the boat
lie anywhere inside the circle. Without a heading there is no estimate: a circle through the positions alone was tried
and is unsafe (on a short arc its centre moves into the arc, and the swing it then claims gives too small a radius).

The swing is how far the GPS got from the estimated anchor (95th percentile, so one GPS jump does not count); the
suggested radius is the swing plus the margin (setting estimate_margin, 10 m), rounded up. The estimate only becomes
"ready" after MIN_S of samples and NEED_DEG of swing; it is only ever applied when the user confirms it on the page
(command apply_estimate), never by itself: a dragging anchor would otherwise carry the estimate, and the alarm, with it."""
import math

SAMPLE_EVERY_S = 10
WINDOW_S = 3 * 3600       # the samples used: the last 3 hours (the tide changes the circle)
MIN_S = 30 * 60
NEED_DEG = 60.0
MIN_SAMPLES = 20
TAUT = 0.6                # a sample counts as taut at this share of the far distance (95th percentile) or more
GOOD_M, FAIR_M = 5.0, 10.0    # spread (RMS) up to: good, fair; above FAIR_M no suggestion is offered
PRIOR = 0.02              # weight of the drop position, per sample
EARTH_R = 6371000.0


def _xy(lat, lon, lat0, lon0):
    k = math.radians(1) * EARTH_R
    return (lon - lon0) * k * math.cos(math.radians(lat0)), (lat - lat0) * k


def _latlon(x, y, lat0, lon0):
    k = math.radians(1) * EARTH_R
    return lat0 + y / k, lon0 + x / (k * math.cos(math.radians(lat0)))


def _pct(vals, p):
    v = sorted(vals)
    return v[min(len(v) - 1, max(0, math.ceil(p / 100 * len(v)) - 1))] if v else 0.0


def _coverage(angles):
    """Degrees of the circle the angles cover: 360 minus the largest gap between them."""
    a = sorted(x % 360 for x in angles)
    if len(a) < 2: return 0.0
    gaps = [b - c for c, b in zip(a, a[1:])] + [a[0] + 360 - a[-1]]
    return 360 - max(gaps)


def _fit_lines(pts, ax, ay, n_all):
    """The point closest (least squares) to the lines through each bow along its heading, held to (ax, ay) with PRIOR."""
    lam = PRIOR * n_all
    sxx = syy = sxy = bx = by = 0.0
    for x, y, h in pts:
        r = math.radians(h); nx, ny = math.cos(r), -math.sin(r)       # normal of the line (heading clockwise from north)
        d = nx * x + ny * y
        sxx += nx * nx; syy += ny * ny; sxy += nx * ny; bx += nx * d; by += ny * d
    sxx += lam; syy += lam; bx += lam * ax; by += lam * ay
    det = sxx * syy - sxy * sxy
    if abs(det) < 1e-9: return None
    return (bx * syy - by * sxy) / det, (by * sxx - bx * sxy) / det


def estimate(samples, anchor, bow_offset, margin, now):
    """samples: [t, lat, lon, heading or None]; anchor: the watch's anchor. Returns None without an anchor, else
    {state: learning | ready | poor | no_heading, progress 0..1, minutes, need_minutes, swing_deg, need_deg, samples, method, and when
    there is an estimate: lat, lon, shift_m, shift_bearing, swing_m, radius, spread_m, quality}."""
    if not anchor: return None
    lat0, lon0 = anchor["lat"], anchor["lon"]
    s = [x for x in samples if now - x[0] <= WINDOW_S and x[0] >= anchor.get("set_at", 0)]
    minutes = (s[-1][0] - s[0][0]) / 60 if len(s) > 1 else 0.0
    out = {"state": "learning", "progress": 0.0, "minutes": round(minutes, 1), "need_minutes": MIN_S / 60, "swing_deg": 0.0,
           "need_deg": NEED_DEG, "samples": len(s), "method": None}
    if len(s) < MIN_SAMPLES:
        out["progress"] = round(min(1.0, minutes * 60 / MIN_S) * 0.5, 2); return out
    gps = [(*_xy(t[1], t[2], lat0, lon0), t[3]) for t in s]
    if sum(h is not None for *_, h in gps) < 0.8 * len(gps):
        out["state"] = "no_heading"; return out
    off = float(bow_offset or 0)
    bows = [(x + off * math.sin(math.radians(h)), y + off * math.cos(math.radians(h)), h) for x, y, h in gps if h is not None]
    ax, ay = 0.0, 0.0
    taut = bows
    for _ in range(3):
        r = [math.hypot(x - ax, y - ay) for x, y, _ in bows]
        far = _pct(r, 95)
        taut = [p for p, d in zip(bows, r) if d >= TAUT * far] if far >= 3 else bows
        fit = _fit_lines(taut, 0.0, 0.0, len(bows))
        if fit is None: break
        ax, ay = fit
    res = [math.cos(math.radians(h)) * (ax - x) - math.sin(math.radians(h)) * (ay - y) for x, y, h in taut]
    swing_deg = _coverage([h for *_, h in taut])
    spread = math.sqrt(sum(v * v for v in res) / len(res)) if res else 0.0
    swing_m = _pct([math.hypot(x - ax, y - ay) for x, y, _ in gps], 95)
    lat, lon = _latlon(ax, ay, lat0, lon0)
    ready = minutes * 60 >= MIN_S and swing_deg >= NEED_DEG
    out.update(progress=round(min(1.0, minutes * 60 / MIN_S, swing_deg / NEED_DEG), 2), swing_deg=round(swing_deg), method="heading",
               lat=round(lat, 7), lon=round(lon, 7), shift_m=round(math.hypot(ax, ay), 1),
               shift_bearing=round(math.degrees(math.atan2(ax, ay)) % 360), swing_m=round(swing_m, 1),
               radius=float(math.ceil(swing_m + float(margin))), spread_m=round(spread, 1),
               quality="good" if spread <= GOOD_M else "fair" if spread <= FAIR_M else "poor")
    out["state"] = "learning" if not ready else "poor" if spread > FAIR_M else "ready"
    return out
