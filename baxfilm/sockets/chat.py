"""Realtime room chat (text) and timeline reactions.

Reactions are not stored. Each one carries the playback position it was sent at, so every
viewer sees it on the film at the same moment.
"""
from __future__ import annotations

import math
import re
import threading
import time

from flask import request
from flask_login import current_user
from flask_socketio import emit

from extensions import db, socketio
from models import ChatMessage, RoomParticipant
from services import room_service
from sockets import state

CONTROL_CHARS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
MAX_LENGTH = 500
REACTIONS = frozenset({"clap", "gasp", "laugh", "tear", "fear"})
REACTION_GAP = 0.6
MAX_POSITION = 86400.0

_reaction_lock = threading.Lock()
_last_reaction: dict[str, float] = {}


@socketio.on("chat_send")
def handle_chat_send(data=None):
    sid = request.sid
    info = state.sid_info(sid)
    if info is None:
        emit("chat_error", {"key": "err.not_in_room"})
        return
    payload = data or {}
    kind = "user"
    content = CONTROL_CHARS.sub("", str(payload.get("text", ""))).strip()
    if not content:
        emit("chat_error", {"key": "err.message_empty"})
        return
    if len(content) > MAX_LENGTH:
        emit("chat_error", {"key": "err.message_too_long"})
        return
    if not state.rate_ok(sid):
        emit("chat_error", {"key": "err.rate_limited"})
        return
    membership = RoomParticipant.query.filter_by(room_id=info["room_id"], user_id=current_user.id, is_active=True).first()
    if membership is None:
        emit("chat_error", {"key": "err.not_participant"})
        return
    message = ChatMessage(room_id=info["room_id"], user_id=current_user.id, kind=kind, content=content)
    db.session.add(message)
    db.session.commit()
    socketio.emit(
        "chat_message",
        {"message": room_service.serialize_message(message)},
        to=state.channel(info["room_id"]),
    )


@socketio.on("reaction")
def handle_reaction(data=None):
    sid = request.sid
    info = state.sid_info(sid)
    if info is None:
        emit("chat_error", {"key": "err.not_in_room"})
        return
    payload = data if isinstance(data, dict) else {}
    kind = str(payload.get("kind") or "")
    if kind not in REACTIONS:
        emit("chat_error", {"key": "err.reaction_invalid"})
        return
    try:
        position = float(payload.get("t", 0))
    except (TypeError, ValueError):
        position = 0.0
    if not math.isfinite(position):
        position = 0.0
    position = round(min(max(position, 0.0), MAX_POSITION), 1)
    now = time.monotonic()
    with _reaction_lock:
        if now - _last_reaction.get(sid, 0.0) < REACTION_GAP:
            emit("chat_error", {"key": "err.rate_limited"})
            return
        if len(_last_reaction) > 10000:
            _last_reaction.clear()
        _last_reaction[sid] = now
    membership = RoomParticipant.query.filter_by(room_id=info["room_id"], user_id=current_user.id, is_active=True).first()
    if membership is None:
        emit("chat_error", {"key": "err.not_participant"})
        return
    socketio.emit(
        "reaction",
        {"kind": kind, "t": position, "user_id": current_user.id, "username": current_user.name},
        to=state.channel(info["room_id"]),
    )
