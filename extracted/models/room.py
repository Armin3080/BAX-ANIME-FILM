"""Watch rooms and their participants."""
from __future__ import annotations

import time

from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db, utcnow

ROLE_OWNER = "owner"
ROLE_MODERATOR = "moderator"
ROLE_MEMBER = "member"


class WatchRoom(db.Model):
    __tablename__ = "watch_rooms"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(12), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    description = db.Column(db.String(500))
    owner_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    movie_id = db.Column(db.Integer, db.ForeignKey("movies.id"))
    is_private = db.Column(db.Boolean, nullable=False, default=False)
    password_hash = db.Column(db.String(255))
    invite_token = db.Column(db.String(64), unique=True, nullable=False, index=True)
    video_type = db.Column(db.String(10), nullable=False, default="none")
    video_url = db.Column(db.String(500))
    video_title = db.Column(db.String(200))
    subtitle_url = db.Column(db.String(500))
    status = db.Column(db.String(10), nullable=False, default="open", index=True)
    max_participants = db.Column(db.Integer, nullable=False, default=50)
    playback_playing = db.Column(db.Boolean, nullable=False, default=False)
    playback_position = db.Column(db.Float, nullable=False, default=0.0)
    playback_rate = db.Column(db.Float, nullable=False, default=1.0)
    playback_updated_at = db.Column(db.Float, nullable=False, default=time.time)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    closed_at = db.Column(db.DateTime)

    owner = db.relationship("User", foreign_keys=[owner_id], lazy="joined")
    participants = db.relationship(
        "RoomParticipant",
        back_populates="room",
        cascade="all, delete-orphan",
        lazy="select",
    )

    def set_password(self, raw_password: str | None) -> None:
        self.password_hash = generate_password_hash(raw_password) if raw_password else None

    def check_password(self, raw_password: str | None) -> bool:
        if not self.password_hash or not raw_password:
            return False
        return check_password_hash(self.password_hash, raw_password)

    @property
    def has_password(self) -> bool:
        return bool(self.password_hash)

    @property
    def is_open(self) -> bool:
        return self.status == "open"


class RoomParticipant(db.Model):
    __tablename__ = "room_participants"
    __table_args__ = (db.UniqueConstraint("room_id", "user_id", name="uq_room_user"),)

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("watch_rooms.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    role = db.Column(db.String(15), nullable=False, default=ROLE_MEMBER)
    is_active = db.Column(db.Boolean, nullable=False, default=True, index=True)
    joined_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_seen_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    room = db.relationship("WatchRoom", back_populates="participants")
    user = db.relationship("User", lazy="joined")
