"""Synchronised playback: controllers (owner/moderators/admins) drive play, pause, seek and rate.

Every change is stored on the room, so late joiners receive the exact current position.
"""
from __future__ import annotations

import math
import time

from flask import request
from flask_login import current_user
from flask_socketio import emit

from extensions import db, socketio
from models import WatchRoom
from services import room_service
from services.room_service import RoomError
from sockets import state


def _number(value):
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


@socketio.on("time_sync")
def handle_time_sync(_data=None):
    """Acknowledge with the server clock so clients can measure round-trip time and offset."""
    return {"server": time.time()}


@socketio.on("playback_control")
def handle_playback_control(data=None):
    data = data or {}
    info = state.sid_info(request.sid)
    if info is None:
        emit("room_error", {"key": "err.not_in_room"})
        return
    if not state.rate_ok("pb:" + request.sid, limit=40, window=10.0):
        emit("room_error", {"key": "err.rate_limited"})
        return
    room = db.session.get(WatchRoom, info["room_id"])
    if room is None or not room.is_open:
        emit("room_error", {"key": "err.room_closed"})
        return
    if not room_service.can_control(room, current_user):
        emit("room_error", {"key": "err.not_controller"})
        return
    action = str(data.get("action", ""))
    try:
        room_service.apply_playback_action(
            room, action, _number(data.get("position")), _number(data.get("rate")), _number(data.get("sent_at"))
        )
    except RoomError as exc:
        emit("room_error", {"key": exc.key})
        return
    socketio.emit(
        "playback_update",
        {"playback": room_service.playback_snapshot(room), "action": action, "by": current_user.name,
         "by_id": current_user.id},
        to=state.channel(room.id),
    )


@socketio.on("playback_state")
def handle_playback_state(_data=None):
    info = state.sid_info(request.sid)
    if info is None:
        return
    room = db.session.get(WatchRoom, info["room_id"])
    if room is None:
        return
    emit(
        "playback_update",
        {"playback": room_service.playback_snapshot(room), "action": "state", "by": None},
        to=request.sid,
    )
