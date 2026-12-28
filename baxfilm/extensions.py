"""Shared Flask extension instances. They are bound to the app inside create_app()."""
from __future__ import annotations

from datetime import datetime, timezone

from flask_login import LoginManager
from flask_socketio import SocketIO
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect

db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()
socketio = SocketIO()


def utcnow() -> datetime:
    """Naive UTC timestamp used by every datetime column."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
