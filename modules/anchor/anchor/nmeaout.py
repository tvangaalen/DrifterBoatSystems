"""NMEA 0183 output: the active GPS (the one the watch uses, see read_boat) for a chart app on the LAN, e.g. Navionics.

Every second the watch's latest navigation values (`nav_values`, made in AnchorWatch.tick) go out as RMC, GGA and VTG,
plus HDT/HDG when the active GPS also reports a heading (the Orca Core 2, source 254, does). Position, COG, SOG and
heading all come from that one source: the source the watch's failover picked (frozen and "away" sources are already
skipped there). With no usable position nothing is sent: an app then shows its own GPS as lost instead of an old fix.

Two ways out on the same port (setting nmea_out_port): a TCP server (the app connects to this PC's LAN address) and a
UDP broadcast on the LAN. Output only: what a TCP client sends is read and thrown away, nothing goes to the Core or the
NMEA 2000 network. Private-LAN clients only, at most MAX_CLIENTS at a time.

With `ais_now` (setting nmea_out_ais) the Core's own AIS targets go out on the same port as !AIVDM (aisout.py), also
when there is no position of our own."""
import asyncio, ipaddress, socket, time
from datetime import datetime, timezone

from orca_reader import KN, RAD

from anchor.aisout import AisSchedule
from anchor.geo import num
from anchor.settings import FRESH_S, log

MAX_CLIENTS = 8
GNSS_QUALITY = {1: 1, 2: 2, 3: 3, 4: 4, 5: 5, 6: 6, 7: 7, 8: 8}   # N2K GNSS method -> GGA fix quality (0 = no fix is never sent)


def nav_values(sensors, now, pos):
    """The values to send for the active position `pos` (read_boat's pos) from the Store's sensor map (key -> (value, t)):
    COG, SOG and heading only from that same source and only when fresh; angles true in degrees, SOG in knots.
    None when there is no position."""
    if not pos: return None
    src = str(pos["source"])

    def val(k):
        v = sensors.get(k)
        return v[0] if v and num(v[0]) and now - v[1] <= FRESH_S else None

    var = val(f"navigation.heading.{src}.variation")
    if var is None: var = val(f"navigation.magvar.{src}.variation")
    if var is None: var = val("navigation.magvar.254.variation")      # the Core's variation: it depends on the place, not the receiver
    var_deg = var * RAD if var is not None else None

    def true_of(rad, ref):
        """True angle in degrees; a magnetic one only with a known variation."""
        if rad is None: return None
        d = rad * RAD
        if ref == 1:
            if var_deg is None: return None
            d += var_deg
        return d % 360

    sog = val(f"navigation.cogsog.{src}.speed")
    cog = val(f"navigation.cogsog.{src}.course")
    cog_t = true_of(cog, val(f"navigation.cogsog.{src}.headingReference"))
    hdg = val(f"navigation.heading.{src}.heading")
    href = val(f"navigation.heading.{src}.reference")
    hdg_t = true_of(hdg, href)
    if hdg is None: hdg_m = None
    elif href == 1: hdg_m = hdg * RAD % 360
    else: hdg_m = (hdg_t - var_deg) % 360 if var_deg is not None else None
    method = val(f"navigation.gnss.{src}.method")
    return {"t": now - pos["age"], "lat": pos["lat"], "lon": pos["lon"], "source": src,
            "sats": pos.get("sats"), "hdop": pos.get("hdop"), "quality": GNSS_QUALITY.get(int(method), 1) if method is not None else 1,
            "sog": sog * KN if sog is not None else None, "cog": cog_t, "heading": hdg_t, "heading_mag": hdg_m, "variation": var_deg}


def checksum(body):
    x = 0
    for ch in body: x ^= ord(ch)
    return f"{x:02X}"


def _s(body): return f"${body}*{checksum(body)}\r\n"


def _lat(v): d = int(abs(v)); return f"{d:02d}{(abs(v) - d) * 60:07.4f}", "N" if v >= 0 else "S"


def _lon(v): d = int(abs(v)); return f"{d:03d}{(abs(v) - d) * 60:07.4f}", "E" if v >= 0 else "W"


def _f(v, fmt="{:.1f}"): return "" if v is None else fmt.format(v)


def sentences(nav):
    """nav_values -> the NMEA 0183 sentences (CR LF ended) to send, or [] without a position."""
    if not nav or not (num(nav.get("lat")) and num(nav.get("lon"))): return []
    t = datetime.fromtimestamp(nav["t"], timezone.utc)
    hms, dmy = t.strftime("%H%M%S.") + f"{t.microsecond // 10000:02d}", t.strftime("%d%m%y")
    (la, ns), (lo, ew) = _lat(nav["lat"]), _lon(nav["lon"])
    var = nav.get("variation")
    vtxt, vdir = (_f(abs(var)), "E" if var >= 0 else "W") if var is not None else ("", "")
    sog, cog = nav.get("sog"), nav.get("cog")
    out = [_s(f"GPRMC,{hms},A,{la},{ns},{lo},{ew},{_f(sog, '{:.2f}')},{_f(cog)},{dmy},{vtxt},{vdir},A")]
    sats = nav.get("sats")
    sats = f"{int(sats):02d}" if num(sats) and 0 <= sats < 100 else ""
    out.append(_s(f"GPGGA,{hms},{la},{ns},{lo},{ew},{nav.get('quality') or 1},{sats},{_f(nav.get('hdop'))},,M,,M,,"))
    if sog is not None or cog is not None:
        cog_m = (cog - var) % 360 if cog is not None and var is not None else None
        out.append(_s(f"GPVTG,{_f(cog)},T,{_f(cog_m)},M,{_f(sog, '{:.2f}')},N,{_f(sog * 1.852 if sog is not None else None, '{:.2f}')},K,A"))
    if nav.get("heading") is not None: out.append(_s(f"IIHDT,{_f(nav['heading'])},T"))
    if nav.get("heading_mag") is not None: out.append(_s(f"IIHDG,{_f(nav['heading_mag'])},,,{vtxt},{vdir}"))
    return out


class NmeaOut:
    """Sends the watch's active GPS once a second to TCP clients and as a UDP broadcast on the same port. The port and
    the on/off switch are read every second (settings nmea_out / nmea_out_port): a change moves or closes the server."""

    def __init__(self, nav_now, on_event=None, ais_now=None):
        self.nav_now, self.on_event, self.ais_now = nav_now, on_event, ais_now   # ais_now() -> aisout.core_targets, or None when off
        self.ais = AisSchedule(); self.ais_ships = None
        self.clients = set()                  # StreamWriters of the connected apps
        self.port, self.error, self.sent = None, None, 0

    def client_ips(self):
        """The connected apps per device: its address, with how many when one device has more than one app connected."""
        n = {}
        for w in self.clients:
            p = w.get_extra_info("peername")
            if p: n[p[0]] = n.get(p[0], 0) + 1
        return [ip if k == 1 else f"{ip} ×{k}" for ip, k in sorted(n.items())]

    async def _client(self, reader, writer):
        peer = writer.get_extra_info("peername") or ("?",)
        try: ok = ipaddress.ip_address(peer[0]).is_private
        except ValueError: ok = False
        if not ok or len(self.clients) >= MAX_CLIENTS:
            writer.close(); return
        self.clients.add(writer); log.info("NMEA output: %s connected", peer[0])
        self.ais = AisSchedule()                          # a new app gets every ship with its name at the next second
        try:
            while await reader.read(1024): pass          # output only: anything a client sends is thrown away
        except (ConnectionError, OSError): pass
        finally:
            self.clients.discard(writer); writer.close(); log.info("NMEA output: %s left", peer[0])

    def _broadcast_socket(self, bind):
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); u.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        u.setblocking(False)
        try: u.bind((bind, 0))
        except OSError: u.close(); raise
        return u

    def send(self, data, udp, port, dest="255.255.255.255"):
        for w in list(self.clients):
            if w.is_closing() or w.transport.get_write_buffer_size() > 64 * 1024:     # a stalled app is dropped, not buffered
                self.clients.discard(w); w.close(); continue
            w.write(data)
        if udp is not None and dest:
            try: udp.sendto(data, (dest, port))
            except OSError as e:
                if self.error != f"UDP: {e.strerror or e}": log.warning("NMEA output UDP: %s", e)
                self.error = f"UDP: {e.strerror or e}"; return
        self.sent += 1; self.error = None

    async def run(self, bind, on_now, port_now, udp_dest="255.255.255.255"):
        """bind: this PC's LAN address (the TCP server listens there and the broadcast leaves from it)."""
        while True:
            if not on_now(): await asyncio.sleep(1); continue
            port = port_now(); server = udp = None
            try:
                server = await asyncio.start_server(self._client, bind, port)
                udp = self._broadcast_socket(bind) if udp_dest and not ipaddress.ip_address(bind).is_loopback else None   # no LAN on localhost
                self.port, self.error = port, None
                log.info("NMEA 0183 output: TCP %s:%d%s", bind, port, f" and UDP broadcast on port {port}" if udp else " (no UDP broadcast on localhost)")
            except OSError as e:
                if server: server.close()
                self.port, self.error = None, f"port {port} could not be opened: {e.strerror or e}"
                log.warning("NMEA output: %s", self.error)
                if self.on_event: self.on_event(f"NMEA output: {self.error}", "warn")
            try:
                waited = 0
                while on_now() and port_now() == port and (server or waited < 30):
                    if server:
                        out = sentences(self.nav_now())
                        tg = self.ais_now() if self.ais_now else None
                        self.ais_ships = None if tg is None else len(tg)
                        if tg: out += self.ais.due(tg, time.time())
                        data = "".join(out).encode("ascii")
                        if data: self.send(data, udp, port, udp_dest)
                    await asyncio.sleep(1 - time.time() % 1 + 0.05); waited += 1
            finally:
                for w in list(self.clients): w.close()
                self.clients.clear()
                if udp: udp.close()
                if server: server.close(); await server.wait_closed()
                self.port = None

