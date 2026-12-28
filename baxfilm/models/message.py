"""Persisted room chat messages (user messages and system notices)."""
from __future__ import annotations

from extensions import db, utcnow


class ChatMessage(db.Model):
    __tablename__ = "chat_messages"

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("watch_rooms.id"), nullable=False, index=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), index=True)
    # "user" for normal chat, "system" for join/leave/notice messages.
    kind = db.Column(db.String(10), nullable=False, default="user")
    # For system messages this is a translation key; for user messages the text itself.
    content = db.Column(db.String(500), nullable=False)
    # Optional parameter inserted into system messages (usually a username).
    param = db.Column(db.String(80))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    user = db.relationship("User", lazy="joined")
