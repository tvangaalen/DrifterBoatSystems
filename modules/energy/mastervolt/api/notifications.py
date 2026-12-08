"""Phone notifications: the Float protection and shore power notification switches, priority and sound (data/notifications.json, see
mastervolt/notify.py)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from ..runtime import Services
from .deps import services

router = APIRouter(tags=["notifications"])


class NotificationsReq(BaseModel):
    float_notification: bool | None = None
    shore_notification: bool | None = None
    devices_notification: bool | None = None
    battery_notification: bool | None = None
    prefs: dict | None = None        # {"float"|"shore"|"devices": {"priority": -2..2, "sound": a Pushover sound}}


class NotificationTestReq(BaseModel):
    event: str
    sound: str | None = None
    priority: int | None = None


@router.post("/api/notifications/test")
def test_notification(req: NotificationTestReq, svc: Services = Depends(services)):
    """A test of one notification with the sound and priority chosen on the page (sent even when it is switched off)."""
    try:
        return svc.notifier.test(req.event, req.sound, req.priority)
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


class ShoreAutoReq(BaseModel):
    on: bool | None = None
    mode: str | None = None          # generator or marina


@router.get("/api/shore-auto")
def get_shore_auto(svc: Services = Depends(services)):
    """The mode switched on by itself when shore power comes on (shore_auto.py), off by default."""
    return svc.shore_auto.status()


@router.post("/api/shore-auto")
def set_shore_auto(req: ShoreAutoReq, svc: Services = Depends(services)):
    try:
        return svc.shore_auto.set(req.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


class ModeSettingsReq(BaseModel):
    generator_ac_limit: int | None = None


@router.get("/api/mode-settings")
def get_mode_settings(svc: Services = Depends(services)):
    """Settings of the operating modes outside the settings table (mode_settings.py): Generator mode's AC limit."""
    return svc.mode_settings.get()


@router.post("/api/mode-settings")
def set_mode_settings(req: ModeSettingsReq, svc: Services = Depends(services)):
    try:
        return svc.mode_settings.set(req.model_dump(exclude_none=True))
    except ValueError as e:
        raise HTTPException(400, str(e)) from None


@router.get("/api/masterbus-devices")
def get_masterbus_devices(svc: Services = Depends(services)):
    """Per MasterBus device whether it answers (masterbus/watch.py): {"devices": [{address, name, silent, silent_s}]}."""
    return {"devices": svc.device_watch.status()}


@router.get("/api/notifications")
def get_notifications(svc: Services = Depends(services)):
    return svc.notifier.status()


@router.post("/api/notifications")
def set_notifications(req: NotificationsReq, svc: Services = Depends(services)):
    if req.prefs is not None:
        try:
            svc.notifier.set_prefs(req.prefs)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None
    for key, value in req.model_dump(exclude={"prefs"}).items():
        if value is not None:
            svc.notifier.set_enabled(key, value)
    return svc.notifier.status()
