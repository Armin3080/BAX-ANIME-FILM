"""User accounts, favourites, watch history and notifications."""
from __future__ import annotations

from flask import url_for
from flask_login import UserMixin
from werkzeug.security import check_password_hash, generate_password_hash

from extensions import db, utcnow

ROLE_USER = "user"
ROLE_ADMIN = "admin"


class User(UserMixin, db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(30), unique=True, nullable=False, index=True)
    email = db.Column(db.String(120), unique=True, nullable=False, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    display_name = db.Column(db.String(80))
    bio = db.Column(db.String(300))
    avatar = db.Column(db.String(255))
    role = db.Column(db.String(20), nullable=False, default=ROLE_USER)
    language = db.Column(db.String(5), nullable=False, default="fa")
    is_banned = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    last_login_at = db.Column(db.DateTime)

    def set_password(self, raw_password: str) -> None:
        self.password_hash = generate_password_hash(raw_password)

    def check_password(self, raw_password: str) -> bool:
        return bool(self.password_hash) and check_password_hash(self.password_hash, raw_password)

    @property
    def is_admin(self) -> bool:
        return self.role == ROLE_ADMIN

    @property
    def is_active(self) -> bool:  # Flask-Login hook: banned accounts cannot be active
        return not self.is_banned

    @property
    def name(self) -> str:
        return self.display_name or self.username

    @property
    def avatar_src(self) -> str:
        if self.avatar:
            return url_for("movies.media_avatars", filename=self.avatar)
        return url_for("static", filename="images/default-avatar.svg")


class Favorite(db.Model):
    __tablename__ = "favorites"
    __table_args__ = (db.UniqueConstraint("user_id", "movie_id", name="uq_favorite_user_movie"),)

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    movie_id = db.Column(db.Integer, db.ForeignKey("movies.id"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    movie = db.relationship("Movie", lazy="joined")


class WatchHistory(db.Model):
    __tablename__ = "watch_history"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    room_id = db.Column(db.Integer, index=True)
    room_code = db.Column(db.String(12))
    movie_id = db.Column(db.Integer, db.ForeignKey("movies.id"))
    title = db.Column(db.String(200), nullable=False)
    watched_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)


class Notification(db.Model):
    __tablename__ = "notifications"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False, index=True)
    title = db.Column(db.String(200), nullable=False)
    body = db.Column(db.String(500))
    param = db.Column(db.String(300))
    link = db.Column(db.String(300))
    kind = db.Column(db.String(20))  # info, success, warning, announcement (NULL = info)
    is_read = db.Column(db.Boolean, nullable=False, default=False, index=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
