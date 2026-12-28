"""In-memory realtime state (presence, voice membership, rate limits) and broadcast helpers.

BOZFILM runs as one Flask-SocketIO process, so this state lives in memory and is
rebuilt as users reconnect. Persistent data (messages, playback position, members)
is always stored in the database.
"""
from __future__ import annotations

import threading
import time
from collections import deque

from extensions import db, socketio
from models import WatchRoom
from services import room_service

LOCK = threading.RLock()
SID_INFO: dict[str, dict] = {}  # sid -> {room_id, room_code, user_id, username}
PRESENCE: dict[int, dict[int, set[str]]] = {}  # room_id -> user_id -> {sid}
VOICE: dict[int, dict[str, dict]] = {}  # room_id -> sid -> {user_id, username, avatar, muted}
RATE: dict[str, deque] = {}


def channel(room_id: int) -> str:
    return f"room:{room_id}"


# ------------------------------------------------------------------ sid bookkeeping
def set_sid_info(sid: str, info: dict) -> None:
    with LOCK:
        SID_INFO[sid] = info


def sid_info(sid: str) -> dict | None:
    with LOCK:
        info = SID_INFO.get(sid)
        return dict(info) if info else None


def add_presence(room_id: int, user_id: int, sid: str) -> bool:
    """Register a socket. Returns True when this is the user's first socket in the room."""
    with LOCK:
        users = PRESENCE.setdefault(room_id, {})
        sids = users.setdefault(user_id, set())
        first = not sids
        sids.add(sid)
        return first


def remove_sid(sid: str) -> tuple[dict | None, bool, bool]:
    """Forget a socket. Returns (info, user_went_offline_in_room, was_in_voice)."""
    with LOCK:
        info = SID_INFO.pop(sid, None)
        RATE.pop(sid, None)
        if not info:
            return None, False, False
        room_id, user_id = info["room_id"], info["user_id"]
        offline = False
        users = PRESENCE.get(room_id, {})
        sids = users.get(user_id, set())
        sids.discard(sid)
        if not sids:
            users.pop(user_id, None)
            offline = True
        if not users:
            PRESENCE.pop(room_id, None)
        members = VOICE.get(room_id, {})
        in_voice = members.pop(sid, None) is not None
        if not members:
            VOICE.pop(room_id, None)
    return info, offline, in_voice


def online_user_ids(room_id: int) -> set[int]:
    with LOCK:
        return set(PRESENCE.get(room_id, {}).keys())


def online_counts() -> dict[int, int]:
    with LOCK:
        return {room_id: len(users) for room_id, users in PRESENCE.items()}


def presence_count() -> int:
    with LOCK:
        return sum(len(users) for users in PRESENCE.values())


def voice_count() -> int:
    with LOCK:
        return sum(len(members) for members in VOICE.values())


def voice_members(room_id: int) -> list[dict]:
    with LOCK:
        return [{"sid": sid, **meta} for sid, meta in VOICE.get(room_id, {}).items()]


def voice_user_ids(room_id: int) -> set[int]:
    with LOCK:
        return {meta["user_id"] for meta in VOICE.get(room_id, {}).values()}


def rate_ok(sid: str, limit: int = 8, window: float = 10.0) -> bool:
    now = time.monotonic()
    with LOCK:
        hits = RATE.setdefault(sid, deque())
        while hits and now - hits[0] > window:
            hits.popleft()
        if len(hits) >= limit:
            return False
        hits.append(now)
        return True


# ------------------------------------------------------------------ broadcasts
def room_participants_payload(room: WatchRoom) -> list[dict]:
    online = online_user_ids(room.id)
    in_voice = voice_user_ids(room.id)
    return [
        room_service.serialize_participant(p, p.user_id in online, p.user_id in in_voice)
        for p in room_service.active_participants(room)
    ]


def broadcast_participants(room: WatchRoom) -> None:
    socketio.emit("participants", {"participants": room_participants_payload(room)}, to=channel(room.id))


def broadcast_room_update(room: WatchRoom) -> None:
    socketio.emit(
        "room_updated",
        {"room": room_service.serialize_room(room), "playback": room_service.playback_snapshot(room)},
        to=channel(room.id),
    )


def announce(room: WatchRoom, key: str, param: str | None = None, skip_sid: str | None = None) -> None:
    message = room_service.add_system_message(room, key, param)
    socketio.emit(
        "chat_message",
        {"message": room_service.serialize_message(message)},
        to=channel(room.id),
        skip_sid=skip_sid,
    )


def evict_user(room_id: int, user_id: int, notify: bool = True) -> None:
    """Remove every socket of a user from a room (kick, leave, or ownership changes)."""
    with LOCK:
        sids = list(PRESENCE.get(room_id, {}).get(user_id, set()))
        PRESENCE.get(room_id, {}).pop(user_id, None)
        for sid in sids:
            SID_INFO.pop(sid, None)
        members = VOICE.get(room_id, {})
        gone = [sid for sid, meta in members.items() if meta["user_id"] == user_id]
        for sid in gone:
            members.pop(sid, None)
    for sid in sids:
        if notify:
            socketio.emit("kicked", {"user_id": user_id, "room_id": room_id}, to=sid)
        try:
            socketio.server.leave_room(sid, channel(room_id), namespace="/")
        except KeyError:
            pass
    for sid in gone:
        socketio.emit("voice_peer_left", {"sid": sid}, to=channel(room_id))


def close_room_channel(room: WatchRoom) -> None:
    room_id = room.id
    socketio.emit("room_closed", {"code": room.code, "key": "js.room.closed"}, to=channel(room_id))
    with LOCK:
        for sid in [s for s, info in SID_INFO.items() if info["room_id"] == room_id]:
            SID_INFO.pop(sid, None)
        PRESENCE.pop(room_id, None)
        VOICE.pop(room_id, None)
    try:
        socketio.close_room(channel(room_id), namespace="/")
    except KeyError:
        pass


def disconnect_user(user_id: int) -> None:
    """Disconnect every live socket of a user (used when an admin bans them)."""
    with LOCK:
        sids = [sid for sid, info in SID_INFO.items() if info["user_id"] == user_id]
    for sid in sids:
        socketio.server.disconnect(sid, namespace="/")
