"""GIFs uploaded by a user for their personal chat library."""
from __future__ import annotations

from extensions import db, utcnow


class UserGif(db.Model):
    __tablename__ = "user_gifs"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    filename = db.Column(db.String(40), nullable=False, unique=True)
    original_name = db.Column(db.String(120))
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
