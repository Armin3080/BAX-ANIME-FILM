"""WebRTC voice signalling over Socket.IO.

The server never touches audio. It only:
  * tracks which sockets are in the voice channel of a room,
  * relays SDP descriptions (offers/answers) and ICE candidates between two members,
  * broadcasts join / leave / mute state so every client can build or tear down peer connections.
Peer connections are created in the browser (voice.js) with the perfect-negotiation pattern.
"""
from __future__ import annotations

import json

from flask import request
from flask_login import current_user
from flask_socketio import emit

from extensions import socketio
from services.security import rate_limited
from sockets import state

MAX_SIGNAL_BYTES = 20000
DESCRIPTION_TYPES = {"offer", "answer", "pranswer", "rollback"}


def _public_meta(sid: str, meta: dict) -> dict:
    return {
        "sid": sid,
        "user_id": meta["user_id"],
        "username": meta["username"],
        "avatar": meta.get("avatar", ""),
        "muted": bool(meta.get("muted", False)),
    }


@socketio.on("voice_join")
def handle_voice_join(_data=None):
    sid = request.sid
    info = state.sid_info(sid)
    if info is None:
        emit("room_error", {"key": "err.not_in_room"})
        return
    room_id = info["room_id"]
    if rate_limited("voice_join", limit=20, window_seconds=60, identity=sid):
        emit("room_error", {"key": "err.rate_limited"})
        return
    meta = {
        "user_id": current_user.id,
        "username": current_user.name,
        "avatar": current_user.avatar_src,
        "muted": False,
    }
    with state.LOCK:
        members = state.VOICE.setdefault(room_id, {})
        already = sid in members
        if not already:
            members[sid] = meta
        peers = [_public_meta(s, m) for s, m in members.items() if s != sid]
    emit("voice_peers", {"self": sid, "peers": peers}, to=sid)
    if not already:
        socketio.emit(
            "voice_peer_joined",
            {"peer": _public_meta(sid, meta)},
            to=state.channel(room_id),
            skip_sid=sid,
        )


@socketio.on("voice_leave")
def handle_voice_leave(_data=None):
    sid = request.sid
    info = state.sid_info(sid)
    if info is None:
        return
    room_id = info["room_id"]
    with state.LOCK:
        members = state.VOICE.get(room_id, {})
        removed = members.pop(sid, None) is not None
        if not members:
            state.VOICE.pop(room_id, None)
    if removed:
        socketio.emit("voice_peer_left", {"sid": sid}, to=state.channel(room_id))


@socketio.on("voice_signal")
def handle_voice_signal(data=None):
    data = data or {}
    sid = request.sid
    target = str(data.get("to", ""))
    kind = data.get("kind")
    payload = data.get("payload")
    info = state.sid_info(sid)
    if info is None or not target or kind not in ("description", "candidate"):
        return
    with state.LOCK:
        members = state.VOICE.get(info["room_id"], {})
        if sid not in members or target not in members:
            return
    if kind == "description":
        if not isinstance(payload, dict) or payload.get("type") not in DESCRIPTION_TYPES:
            return
    elif not isinstance(payload, dict) or "candidate" not in payload:
        return
    if len(json.dumps(payload)) > MAX_SIGNAL_BYTES:
        return
    socketio.emit("voice_signal", {"from": sid, "kind": kind, "payload": payload}, to=target)


@socketio.on("voice_state")
def handle_voice_state(data=None):
    sid = request.sid
    info = state.sid_info(sid)
    if info is None:
        return
    muted = bool((data or {}).get("muted", False))
    with state.LOCK:
        member = state.VOICE.get(info["room_id"], {}).get(sid)
        if member is None:
            return
        member["muted"] = muted
    socketio.emit("voice_state", {"sid": sid, "muted": muted}, to=state.channel(info["room_id"]))
