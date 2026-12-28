"""Socket.IO connection lifecycle and room presence (room_join / room_leave / disconnect)."""
from __future__ import annotations

from flask import request
from flask_login import current_user
from flask_socketio import emit, join_room

from extensions import db, socketio
from models import ChatMessage, RoomParticipant, WatchRoom
from services import room_service
from sockets import state


@socketio.on("connect")
def handle_connect(auth=None):
    if not current_user.is_authenticated:
        return False
    return None


@socketio.on("disconnect")
def handle_disconnect(*_args):
    _leave_current(request.sid)


@socketio.on("room_leave")
def handle_room_leave(_data=None):
    _leave_current(request.sid)


@socketio.on("room_join")
def handle_room_join(data=None):
    sid = request.sid
    code = str((data or {}).get("code", "")).strip().upper()
    room = WatchRoom.query.filter_by(code=code).first() if code else None
    if room is None or not room.is_open:
        emit("room_error", {"key": "err.room_closed"})
        return
    membership = RoomParticipant.query.filter_by(room_id=room.id, user_id=current_user.id, is_active=True).first()
    if membership is None:
        emit("room_error", {"key": "err.not_participant"})
        return

    current = state.sid_info(sid)
    if current and current["room_id"] != room.id:
        _leave_current(sid)
    join_room(state.channel(room.id))
    first_socket = state.add_presence(room.id, current_user.id, sid)
    state.set_sid_info(
        sid,
        {"room_id": room.id, "room_code": room.code, "user_id": current_user.id, "username": current_user.name},
    )
    if first_socket:
        state.announce(room, "js.sys.joined", current_user.name, skip_sid=sid)

    emit("room_state", _room_state(room), to=sid)
    state.broadcast_participants(room)


def _room_state(room: WatchRoom) -> dict:
    messages = (
        ChatMessage.query.filter_by(room_id=room.id).order_by(ChatMessage.id.desc()).limit(100).all()
    )
    messages.reverse()
    return {
        "room": room_service.serialize_room(room),
        "playback": room_service.playback_snapshot(room),
        "participants": state.room_participants_payload(room),
        "messages": [room_service.serialize_message(m) for m in messages],
        "role": room_service.role_of(room, current_user),
        "can_control": room_service.can_control(room, current_user),
        "voice": state.voice_members(room.id),
        "sid": request.sid,
        "me": current_user.id,
    }


def _leave_current(sid: str) -> None:
    info, went_offline, in_voice = state.remove_sid(sid)
    if info is None:
        return
    room_id = info["room_id"]
    try:
        socketio.server.leave_room(sid, state.channel(room_id), namespace="/")
    except KeyError:
        pass
    if in_voice:
        socketio.emit("voice_peer_left", {"sid": sid}, to=state.channel(room_id))
    room = db.session.get(WatchRoom, room_id)
    if room is None:
        return
    if went_offline:
        state.announce(room, "js.sys.left", info["username"])
    state.broadcast_participants(room)
