"""Gateway tests: route allowlist, host/origin/CSRF checks and passing requests on. Fake upstreams only, no boat."""
import os
import http.client, json, threading, unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import drifter


class Recorder(BaseHTTPRequestHandler):
    seen = []

    def log_message(self, *a): pass

    def _reply(self, body=None):
        n = int(self.headers.get("Content-Length") or 0); data = self.rfile.read(n) if n else b""
        Recorder.seen.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": data})
        b = json.dumps(body or {"ok": True, "path": self.path}).encode()
        self.send_response(200); self.send_header("Content-Type", "application/json"); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def do_GET(self): self._reply()
    def do_POST(self): self._reply()


class GatewayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        os.environ["DRIFTER_TOKEN"] = "gw-test-token"           # as drifterd gives it to the gateway
        cls.up = ThreadingHTTPServer(("127.0.0.1", 0), Recorder); threading.Thread(target=cls.up.serve_forever, daemon=True).start()
        u = f"http://127.0.0.1:{cls.up.server_address[1]}"
        cfg = drifter.load_config(drifter.Path("does-not-exist.json"))
        cfg.update(bind="127.0.0.1", port=0)
        for m in cfg["modules"].values(): m["url"] = u
        cfg["modules"]["anchor"]["url"] = "http://127.0.0.1:9"   # nothing listens: upstream down
        cls.gw = drifter.serve(cfg); threading.Thread(target=cls.gw.serve_forever, daemon=True).start()
        cls.port = cls.gw.server_address[1]

    @classmethod
    def tearDownClass(cls): cls.gw.shutdown(); cls.up.shutdown()

    def req(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=20)
        h = {"Host": f"127.0.0.1:{self.port}", **(headers or {})}
        if body is not None and "Content-Type" not in h: h["Content-Type"] = "application/json"
        c.request(method, path, body=None if body is None else json.dumps(body), headers=h)
        r = c.getresponse(); data = r.read(); c.close(); return r.status, data

    def post(self, path, body=None, **extra):
        return self.req("POST", path, body if body is not None else {}, {"X-Drifter-Request": "1", **extra})

    def setUp(self): Recorder.seen.clear()

    def test_allowed_get_passes_on(self):
        code, data = self.req("GET", "/api/power/api/energy")
        self.assertEqual(code, 200); self.assertEqual(Recorder.seen[-1]["path"], "/api/energy")

    def test_unknown_route_is_404_and_not_sent(self):
        for path in ("/api/power/api/history/export", "/api/power/local-ca.cer", "/api/power/manual", "/api/guard/", "/api/washer/api/program/abc", "/api/nope/x"):
            code, _ = self.req("GET", path); self.assertEqual(code, 404, path)
        code, _ = self.post("/api/power/api/bms/4/set-soc-100"); self.assertEqual(code, 404)   # only batteries 1-3
        code, _ = self.post("/api/power/api/bms/1/set-soc-50"); self.assertEqual(code, 404)    # a value goes in the body
        code, _ = self.post("/api/power/api/control/device/other"); self.assertEqual(code, 404)
        self.assertEqual(Recorder.seen, [])

    def test_soc_calibration_and_reports_pass(self):
        for path in ("/api/power/api/bms/2/set-soc-charge", "/api/power/api/bms/set-all-soc/value", "/api/power/api/reports/battery-health"):
            code, _ = self.post(path, {"percent": 80} if path.endswith("value") else {}); self.assertEqual(code, 200, path)
        self.assertEqual(self.post("/api/power/api/notifications", {"float_notification": False})[0], 200)
        self.assertEqual(self.post("/api/guard/api/camera", {"armed": True})[0], 200)            # BoatGuard's arm/disarm by hand
        self.assertEqual(self.post("/api/guard/api/camera/x", {"armed": True})[0], 404)
        self.assertEqual(self.post("/api/washer/api/power-start")[0], 200)                         # the washer tile's Power on & start
        self.assertEqual(self.post("/api/power/api/notifications/test", {"event": "float"})[0], 200)
        self.assertEqual(self.post("/api/power/api/shore-auto", {"on": True, "mode": "generator"})[0], 200)   # automatic mode at shore power
        self.assertEqual(self.req("GET", "/api/power/api/shore-auto")[0], 200)
        self.assertEqual(self.req("GET", "/api/power/api/masterbus-devices")[0], 200)   # which MasterBus device answers
        self.assertEqual(self.post("/api/power/api/shore-auto/x", {})[0], 404)
        self.assertEqual(self.post("/api/power/api/mode-settings", {"generator_ac_limit": 8})[0], 200)   # Generator mode's AC limit
        self.assertEqual(self.req("GET", "/api/power/api/mode-settings")[0], 200)
        self.assertEqual(self.post("/api/power/api/mode-settings/x", {})[0], 404)
        for path in ("/api/power/api/notifications", "/api/power/api/history/status", "/api/power/api/version",
                     "/api/power/api/history/alarms?start=2026-10-01T00:00:00Z&end=2026-10-02T00:00:00Z",
                     "/api/power/api/history/float-events?start=2026-10-01T00:00:00Z&end=2026-10-02T00:00:00Z"):
            self.assertEqual(self.req("GET", path)[0], 200, path)

    def test_get_is_not_a_command(self):
        code, _ = self.req("GET", "/api/power/api/control/inverter"); self.assertEqual(code, 404)

    def test_post_needs_marker_header(self):
        code, _ = self.req("POST", "/api/guard/api/test", {}); self.assertEqual(code, 403); self.assertEqual(Recorder.seen, [])

    def test_backup_only_on_the_live_gateway(self):
        code, _ = self.req("POST", "/api/backup/now", {}); self.assertEqual(code, 403)             # the app's header is required
        for what in ("now", "settings", "restore"):                                             # supervise is off here: never copies
            code, data = self.post(f"/api/backup/{what}"); self.assertEqual(code, 409); self.assertIn(b"live app", data)
        self.assertEqual(self.post("/api/backup-keys")[0], 404)
        j = json.loads(self.req("GET", "/api/systems")[1]); self.assertIsNone(j["backup"])

    def test_backup_routes(self):
        import tempfile, backup
        tmp = drifter.Path(tempfile.mkdtemp()); (tmp / "data" / "enginelog").mkdir(parents=True)
        (tmp / "data" / "enginelog" / "log.json").write_text("{}")
        bk = backup.Backups(tmp / "data", [], ["enginelog/log.json"], tmp / "data" / "gateway" / "backup.json", tmp / "dest")
        cfg = drifter.load_config(drifter.Path("does-not-exist.json")); cfg.update(bind="127.0.0.1", port=0)
        gw = drifter.serve(cfg, backups=bk); threading.Thread(target=gw.serve_forever, daemon=True).start()
        port, self.port = self.port, gw.server_address[1]
        try:
            code, data = self.post("/api/backup/now"); r = json.loads(data)
            self.assertEqual((code, r["copied"]), (200, ["enginelog/log.json"]))
            self.assertEqual(self.post("/api/backup/settings", {"keep": 0})[0], 400)
            code, data = self.post("/api/backup/settings", {"at": "04:00"}); self.assertEqual(json.loads(data)["settings"]["at"], "04:00")
            j = json.loads(self.req("GET", "/api/systems")[1])["backup"]
            self.assertEqual((j["at"], j["backups"][0]["name"]), ("04:00", r["name"]))
            self.assertEqual(self.post("/api/backup/restore", {"name": "nope"})[0], 400)
        finally: gw.shutdown(); gw.server_close(); self.port = port

    def test_post_needs_json(self):
        code, _ = self.req("POST", "/api/guard/api/test", None, {"X-Drifter-Request": "1", "Content-Type": "text/plain"}); self.assertEqual(code, 415)
        c = http.client.HTTPConnection("127.0.0.1", self.port); c.request("POST", "/api/guard/api/test", body=b"not json",
            headers={"Host": f"127.0.0.1:{self.port}", "Content-Type": "application/json", "X-Drifter-Request": "1"})
        self.assertEqual(c.getresponse().status, 400); self.assertEqual(Recorder.seen, [])

    def test_cross_origin_post_rejected(self):
        code, _ = self.post("/api/guard/api/enabled", {"enabled": False}, Origin="http://evil.example"); self.assertEqual(code, 403)
        code, _ = self.post("/api/guard/api/enabled", {"enabled": False}, Origin=f"http://127.0.0.1:{self.port}"); self.assertEqual(code, 200)

    def test_rebinding_host_rejected(self):
        code, _ = self.req("GET", "/api/power/api/energy", headers={"Host": "attacker.example"}); self.assertEqual(code, 403)
        code, _ = self.req("GET", "/", headers={"Host": "attacker.example"}); self.assertEqual(code, 403)
        self.assertEqual(Recorder.seen, [])

    def test_upstream_host_and_washer_marker(self):
        self.post("/api/washer/api/start")
        h = Recorder.seen[-1]["headers"]
        self.assertEqual(h["Host"], f"127.0.0.1:{self.up.server_address[1]}"); self.assertEqual(h["X-Drifter-Token"], "gw-test-token")
        self.assertNotIn("Origin", h); self.assertNotIn("X-Drifter-Request", h)
        self.post("/api/guard/api/test"); self.assertEqual(Recorder.seen[-1]["headers"]["X-Drifter-Token"], "gw-test-token")   # every module

    def test_body_and_query_passed(self):
        self.post("/api/power/api/control/ac-limit", {"amps": 8})
        self.assertEqual(json.loads(Recorder.seen[-1]["body"]), {"amps": 8})
        self.req("GET", "/api/anchor/api/track?since=5&gen=2")   # anchor is down here
        self.req("GET", "/api/guard/api/log?n=50"); self.assertEqual(Recorder.seen[-1]["path"], "/api/log?n=50")

    def test_gzip_passed_through(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("GET", "/api/power/api/energy", headers={"Host": f"127.0.0.1:{self.port}", "Accept-Encoding": "gzip, br"}); c.getresponse().read(); c.close()
        self.assertEqual(Recorder.seen[-1]["headers"].get("Accept-Encoding"), "gzip")
        self.req("GET", "/api/power/api/energy"); self.assertNotEqual(Recorder.seen[-1]["headers"].get("Accept-Encoding"), "gzip")   # http.client sends identity

    def test_upstream_down_is_502(self):
        code, data = self.req("GET", "/api/anchor/api/state")
        self.assertEqual(code, 502); self.assertTrue(json.loads(data)["upstream_down"])
        code, data = self.req("GET", "/api/systems"); st = json.loads(data)["upstream"]
        self.assertFalse(st["anchor"]["ok"])

    def test_static_files_and_no_traversal(self):
        code, data = self.req("GET", "/"); self.assertEqual(code, 200); self.assertIn(b"Drifter", data)
        for p in ("/../drifter.py", "/%2e%2e/drifter.py", "/static/../drifter.py", "/config.json"):
            code, _ = self.req("GET", p); self.assertEqual(code, 404, p)

    def test_sw_cache_name_follows_the_files(self):
        import tempfile
        code, data = self.req("GET", "/sw.js"); self.assertEqual(code, 200)
        self.assertNotIn(b"__BUILD__", data); self.assertIn(f'"drifter-v{drifter.VERSION}-{drifter.web_build()}-shell"'.encode(), data)
        d = drifter.Path(tempfile.mkdtemp()); (d / "a.js").write_text("1"); before = drifter.web_build(d)
        self.assertEqual(drifter.web_build(d), before)
        (d / "a.js").write_text("22"); self.assertNotEqual(drifter.web_build(d), before)        # a deploy changes it

    def test_check_bind(self):
        for ok in ("127.0.0.1", "192.168.1.166", "10.0.0.2"): drifter.check_bind(ok)
        for bad in ("0.0.0.0", "8.8.8.8", "169.254.1.1"):
            with self.assertRaises(SystemExit): drifter.check_bind(bad)

    def test_host_allowed(self):
        self.assertTrue(drifter.host_allowed("192.168.1.166:8100", [])); self.assertTrue(drifter.host_allowed("localhost:8100", []))
        self.assertTrue(drifter.host_allowed("[::1]:8100", [])); self.assertTrue(drifter.host_allowed("boat.lan", ["boat.lan"]))
        self.assertFalse(drifter.host_allowed("boat.lan", [])); self.assertFalse(drifter.host_allowed("", []))


class EngineLogRoutesTest(unittest.TestCase):
    def test_engine_log_routes(self):
        ok = drifter.route_allowed
        self.assertTrue(ok("enginelog", "GET", "/api/log")); self.assertFalse(ok("enginelog", "GET", "/api/lookup"))   # the lookup is gone
        self.assertTrue(ok("enginelog", "POST", "/api/alarms/0123456789ab/delete"))
        self.assertFalse(ok("enginelog", "POST", "/api/alarms/0123456789ab")); self.assertFalse(ok("enginelog", "POST", "/api/alarms"))
        self.assertFalse(ok("enginelog", "POST", "/api/alarms/../x/delete"))
        self.assertTrue(ok("hvac", "GET", "/api/status")); self.assertTrue(ok("hvac", "GET", "/api/history"))
        for p in ("/api/mode", "/api/settings", "/api/notify-test", "/api/devices/switch", "/api/devices/sensor"): self.assertTrue(ok("hvac", "POST", p))
        self.assertFalse(ok("hvac", "POST", "/api/devices/other")); self.assertFalse(ok("hvac", "GET", "/api/devices/switch")); self.assertFalse(ok("hvac", "POST", "/api/status"))


if __name__ == "__main__":
    unittest.main()
