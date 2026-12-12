"""The HTTP API (behind the gateway's allowlist, `hvac` in drifter.py ROUTES):

    GET  /api/status                       mode, sensor, switch (with its power), kWh today/yesterday/7 days, the decision, settings, devices (keys masked), log
    GET  /api/history?range=today|yesterday|week   minutes on and kWh per hour/day, the temperatures and the heater's on times
    POST /api/mode                         {"mode": "off" | "auto" | "on"} (On lasts `on_hold_s`, then Auto)
    POST /api/settings                     thermostat, safety and {"notify": {...}}
    POST /api/devices/switch|sensor        {"ip", "id", "key", "version", data points}; an empty key keeps the saved one
    POST /api/notify-test                  {"event", "sound", "priority"}

Wrong input answers 400 with a readable message.
"""
from __future__ import annotations

from fastapi import Body, FastAPI, HTTPException

from common.service import contract
from hvac import VERSION
from hvac.controller import Controller

JSON_BODY = Body(...)


def create_app(ctl: Controller, token: str | None = None) -> FastAPI:
    app = FastAPI(title="HVAC", version=VERSION, docs_url=None, redoc_url=None, openapi_url=None)
    contract(app, "hvac", VERSION, token)

    def guarded(fn):
        try: return fn()
        except ValueError as e: raise HTTPException(400, str(e)) from None

    @app.get("/api/status")
    def status():
        return ctl.snapshot()

    @app.get("/api/history")
    def history(range: str = "today"):   # noqa: A002 (the query's name)
        return guarded(lambda: ctl.history(range))

    @app.post("/api/mode")
    def mode(body: dict = JSON_BODY):
        return guarded(lambda: ctl.set_mode(str(body.get("mode"))))

    @app.post("/api/settings")
    def settings(body: dict = JSON_BODY):
        r = guarded(lambda: ctl.store.set_settings(body)); ctl.wake.set(); return r

    @app.post("/api/devices/{name}")
    def device(name: str, body: dict = JSON_BODY):
        if name not in ("switch", "sensor"): raise HTTPException(404, "Unknown device")
        r = guarded(lambda: ctl.store.set_device(name, body)); ctl.wake.set(); return r

    @app.post("/api/notify-test")
    def notify_test(body: dict = JSON_BODY):
        return {"sent": guarded(lambda: ctl.notify_test(str(body.get("event")), str(body.get("sound", "")), body.get("priority")))}

    return app
