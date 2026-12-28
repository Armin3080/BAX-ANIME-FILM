"""Watch-room business logic: creation, access rules, membership, ownership and playback state."""
from __future__ import annotations

import math
import secrets
import time

from extensions import db, utcnow
from models import ChatMessage, RoomParticipant, SiteSetting, WatchHistory, WatchRoom
from models.room import ROLE_MEMBER, ROLE_MODERATOR, ROLE_OWNER

CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
MIN_RATE = 0.25
MAX_RATE = 2.0
MAX_POSITION = 86400.0 * 4


class RoomError(Exception):
    """Business-rule failure. ``key`` is a translation key shown to the user."""

    def __init__(self, key: str):
        super().__init__(key)
        self.key = key


# ---------------------------------------------------------------- creation / lookup
def generate_room_code() -> str:
    while True:
        code = "".join(secrets.choice(CODE_ALPHABET) for _ in range(8))
        if not WatchRoom.query.filter_by(code=code).first():
            return code


def _max_participants() -> int:
    try:
        value = int(SiteSetting.get("max_room_participants", "50") or 50)
    except ValueError:
        value = 50
    return max(2, min(value, 200))


def create_room(owner, name: str, description: str | None, is_private: bool, password: str | None, movie=None) -> WatchRoom:
    name = (name or "").strip()
    if not name:
        raise RoomError("err.room_name_required")
    room = WatchRoom(
        code=generate_room_code(),
        name=name[:120],
        description=(description or "").strip()[:500] or None,
        owner_id=owner.id,
        is_private=bool(is_private),
        invite_token=secrets.token_urlsafe(24),
        status="open",
        max_participants=_max_participants(),
        playback_updated_at=time.time(),
    )
    room.set_password((password or "").strip() or None)
    if movie is not None:
        room.movie_id = movie.id
        room.video_title = movie.title
        if movie.video_url:
            room.video_type = "url"
            room.video_url = movie.video_url
    db.session.add(room)
    db.session.flush()
    db.session.add(RoomParticipant(room_id=room.id, user_id=owner.id, role=ROLE_OWNER, is_active=True))
    db.session.commit()
    return room


def get_participant(room: WatchRoom, user_id: int) -> RoomParticipant | None:
    return RoomParticipant.query.filter_by(room_id=room.id, user_id=user_id).first()


def active_participants(room: WatchRoom) -> list[RoomParticipant]:
    rows = RoomParticipant.query.filter_by(room_id=room.id, is_active=True).all()
    order = {ROLE_OWNER: 0, ROLE_MODERATOR: 1, ROLE_MEMBER: 2}
    return sorted(rows, key=lambda p: (order.get(p.role, 3), p.joined_at))


def role_of(room: WatchRoom, user) -> str | None:
    if room.owner_id == user.id:
        return ROLE_OWNER
    participant = get_participant(room, user.id)
    if participant and participant.is_active:
        return participant.role
    return None


def can_control(room: WatchRoom, user) -> bool:
    """Owners, moderators and site admins may control playback and manage members."""
    if getattr(user, "is_admin", False):
        return True
    return role_of(room, user) in (ROLE_OWNER, ROLE_MODERATOR)


def is_owner(room: WatchRoom, user) -> bool:
    return room.owner_id == user.id or getattr(user, "is_admin", False)


# ---------------------------------------------------------------- membership
def join_room(room: WatchRoom, user, password: str | None = None, invite_token: str | None = None):
    """Join a room. Returns (participant, newly_joined). Raises RoomError on failure."""
    if not room.is_open:
        raise RoomError("err.room_closed")

    existing = get_participant(room, user.id)
    if existing and existing.is_active:
        existing.last_seen_at = utcnow()
        db.session.commit()
        return existing, False

    invited = bool(invite_token) and secrets.compare_digest(invite_token, room.invite_token)
    if not invited:
        if room.has_password:
            if not password:
                raise RoomError("err.room_password_required")
            if not room.check_password(password):
                raise RoomError("err.room_password_wrong")
        elif room.is_private:
            raise RoomError("err.room_private")

    active_count = RoomParticipant.query.filter_by(room_id=room.id, is_active=True).count()
    if active_count >= min(room.max_participants or 50, _max_participants()):
        raise RoomError("err.room_full")

    if existing:
        existing.is_active = True
        existing.joined_at = utcnow()
        existing.last_seen_at = utcnow()
        participant = existing
    else:
        participant = RoomParticipant(room_id=room.id, user_id=user.id, role=ROLE_MEMBER, is_active=True)
        db.session.add(participant)
    db.session.commit()
    return participant, True


def _pick_successor(room: WatchRoom, exclude_user_id: int) -> RoomParticipant | None:
    candidates = [p for p in active_participants(room) if p.user_id != exclude_user_id]
    candidates.sort(key=lambda p: (0 if p.role == ROLE_MODERATOR else 1, p.joined_at))
    return candidates[0] if candidates else None


def leave_room(room: WatchRoom, user) -> str:
    """Leave a room. Returns 'noop', 'left', 'transferred' or 'closed'."""
    participant = get_participant(room, user.id)
    if participant is None or not participant.is_active:
        return "noop"
    participant.is_active = False
    result = "left"
    if room.owner_id == user.id:
        successor = _pick_successor(room, exclude_user_id=user.id)
        if successor is not None:
            room.owner_id = successor.user_id
            successor.role = ROLE_OWNER
            result = "transferred"
        else:
            close_room(room, commit=False)
            result = "closed"
    db.session.commit()
    return result


def transfer_ownership(room: WatchRoom, new_owner_id: int) -> None:
    target = get_participant(room, new_owner_id)
    if target is None or not target.is_active:
        raise RoomError("err.participant_not_found")
    if room.owner_id == new_owner_id:
        raise RoomError("err.already_owner")
    previous = get_participant(room, room.owner_id)
    if previous is not None:
        previous.role = ROLE_MODERATOR if previous.is_active else ROLE_MEMBER
    room.owner_id = new_owner_id
    target.role = ROLE_OWNER
    db.session.commit()


def set_member_role(room: WatchRoom, user_id: int, role: str) -> None:
    if role not in (ROLE_MODERATOR, ROLE_MEMBER):
        raise RoomError("err.invalid_role")
    if room.owner_id == user_id:
        raise RoomError("err.cannot_change_owner")
    participant = get_participant(room, user_id)
    if participant is None or not participant.is_active:
        raise RoomError("err.participant_not_found")
    participant.role = role
    db.session.commit()


def kick_participant(room: WatchRoom, user_id: int) -> None:
    participant = get_participant(room, user_id)
    if participant is None or not participant.is_active:
        raise RoomError("err.participant_not_found")
    if room.owner_id == user_id:
        raise RoomError("err.cannot_kick_owner")
    participant.is_active = False
    db.session.commit()



def _purge_room_media(room: WatchRoom) -> None:
    """Remove local subtitle/video files belonging to a room and its episodes."""
    from models import RoomEpisode
    from services.security import delete_upload

    def _local_name(url: str | None, kind: str) -> str | None:
        if not url:
            return None
        marker = f"/media/{kind}/"
        if marker not in url:
            return None
        return url.split(marker, 1)[-1].split("?", 1)[0]

    delete_upload("subtitles", _local_name(room.subtitle_url, "subtitles"))
    if room.video_type == "upload":
        delete_upload("videos", _local_name(room.video_url, "videos"))

    for ep in RoomEpisode.query.filter_by(room_id=room.id).all():
        delete_upload("subtitles", _local_name(ep.subtitle_url, "subtitles"))
        delete_upload("videos", _local_name(ep.video_url, "videos"))
        delete_upload("videos", _local_name(ep.dub_url, "videos"))


def close_room(room: WatchRoom, commit: bool = True) -> None:
    _purge_room_media(room)
    room.status = "closed"
    room.closed_at = utcnow()
    for participant in RoomParticipant.query.filter_by(room_id=room.id, is_active=True).all():
        participant.is_active = False
    if commit:
        db.session.commit()


def delete_room(room: WatchRoom) -> None:
    """Delete room, participants, messages, episodes, and local media files."""
    from models import RoomEpisode

    _purge_room_media(room)
    RoomEpisode.query.filter_by(room_id=room.id).delete()
    ChatMessage.query.filter_by(room_id=room.id).delete()
    RoomParticipant.query.filter_by(room_id=room.id).delete()
    db.session.delete(room)
    db.session.commit()



def set_invite_token(room: WatchRoom) -> str:
    room.invite_token = secrets.token_urlsafe(24)
    db.session.commit()
    return room.invite_token


# ---------------------------------------------------------------- messages / history
def add_system_message(room: WatchRoom, key: str, param: str | None = None) -> ChatMessage:
    message = ChatMessage(room_id=room.id, user_id=None, kind="system", content=key, param=(param or "")[:80] or None)
    db.session.add(message)
    db.session.commit()
    return message


def record_history(user, room: WatchRoom) -> None:
    if not room.video_url:
        return
    title = (room.video_title or room.name)[:200]
    entry = WatchHistory.query.filter_by(user_id=user.id, room_id=room.id).first()
    if entry is None:
        db.session.add(WatchHistory(user_id=user.id, room_id=room.id, room_code=room.code, title=title))
    else:
        entry.title = title
        entry.room_code = room.code
        entry.watched_at = utcnow()
    db.session.commit()


# ---------------------------------------------------------------- playback
def current_position(room: WatchRoom, now: float | None = None) -> float:
    now = now or time.time()
    if room.playback_playing:
        return max(0.0, room.playback_position + (now - room.playback_updated_at) * room.playback_rate)
    return max(0.0, room.playback_position)


def playback_snapshot(room: WatchRoom) -> dict:
    now = time.time()
    return {
        "playing": bool(room.playback_playing),
        "position": round(current_position(room, now), 3),
        "rate": float(room.playback_rate or 1.0),
        "updated_at": float(room.playback_updated_at),
        "server_time": now,
    }


def _clean_position(value, fallback: float) -> float:
    if value is None:
        return max(0.0, float(fallback))
    if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or value > MAX_POSITION:
        raise RoomError("err.invalid_position")
    return float(value)


# A command's position was sampled on the sender's device before it reached the server.
# The delay (one-way latency) is added back when the resulting state is playing, so
# guests land on the frame the controller was showing, not the frame from one trip ago.
MAX_LATENCY_COMPENSATION = 1.5  # seconds; larger gaps are clock or network noise


def _latency_seconds(sent_at, now: float) -> float:
    if sent_at is None or not isinstance(sent_at, (int, float)) or not math.isfinite(sent_at):
        return 0.0
    return min(max(now - float(sent_at), 0.0), MAX_LATENCY_COMPENSATION)


def apply_playback_action(room: WatchRoom, action: str, position=None, rate=None, sent_at=None) -> None:
    now = time.time()
    current = current_position(room, now)
    lag = _latency_seconds(sent_at, now) if action in ("play", "seek", "sync") else 0.0
    if action == "play":
        room.playback_position = _clean_position(position, current)
        room.playback_playing = True
    elif action == "pause":
        room.playback_position = _clean_position(position, current)
        room.playback_playing = False
    elif action == "seek":
        if position is None:
            raise RoomError("err.invalid_position")
        room.playback_position = _clean_position(position, current)
    elif action == "rate":
        if rate is None or not isinstance(rate, (int, float)) or not (MIN_RATE <= rate <= MAX_RATE):
            raise RoomError("err.invalid_rate")
        room.playback_position = current
        room.playback_rate = float(rate)
    elif action == "sync":
        room.playback_position = _clean_position(position, current)
    else:
        raise RoomError("err.invalid_action")
    if lag and room.playback_playing:
        room.playback_position = min(room.playback_position + lag * float(room.playback_rate or 1.0), MAX_POSITION)
    room.playback_updated_at = now
    db.session.commit()


def set_video(room: WatchRoom, video_type: str, video_url: str | None, video_title: str | None, subtitle_url: str | None) -> None:
    room.video_type = video_type
    room.video_url = video_url or None
    room.video_title = (video_title or "").strip()[:200] or None
    room.subtitle_url = subtitle_url or None
    room.playback_playing = False
    room.playback_position = 0.0
    room.playback_updated_at = time.time()
    db.session.commit()


# ---------------------------------------------------------------- serialisation
def serialize_room(room: WatchRoom) -> dict:
    return {
        "id": room.id,
        "code": room.code,
        "name": room.name,
        "description": room.description or "",
        "owner_id": room.owner_id,
        "owner_name": room.owner.name if room.owner else "",
        "is_private": bool(room.is_private),
        "has_password": room.has_password,
        "status": room.status,
        "video_type": room.video_type,
        "video_title": room.video_title or "",
        "video_src": room.video_url or "",
        "subtitle_src": room.subtitle_url or "",
        "max_participants": room.max_participants,
    }


def serialize_message(message: ChatMessage) -> dict:
    user = message.user
    return {
        "id": message.id,
        "kind": message.kind,
        "content": message.content,
        "param": message.param or "",
        "user_id": message.user_id,
        "username": user.name if user else "",
        "avatar": user.avatar_src if user else "",
        "time": message.created_at.strftime("%H:%M"),
        "ts": message.created_at.isoformat(),
    }


def serialize_participant(participant: RoomParticipant, online: bool, in_voice: bool) -> dict:
    user = participant.user
    return {
        "user_id": participant.user_id,
        "username": user.username,
        "name": user.name,
        "avatar": user.avatar_src,
        "role": participant.role,
        "online": online,
        "in_voice": in_voice,
    }
