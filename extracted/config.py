"""BAXFILM configuration.

All secrets and deployment settings come from environment variables.
A ``.env`` file placed next to this file is loaded automatically.
"""
from __future__ import annotations

import json
import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


PLACEHOLDER_SECRET = "change-me-to-a-long-random-string"


def load_secret_key() -> str:
    """Use SECRET_KEY from the environment; otherwise create and persist a random key once.

    The generated key lives in database/.secret_key so sessions survive restarts without
    shipping a known default secret.
    """
    value = os.environ.get("SECRET_KEY", "").strip()
    if value and value != PLACEHOLDER_SECRET:
        return value
    key_file = BASE_DIR / "database" / ".secret_key"
    try:
        if key_file.exists():
            stored = key_file.read_text(encoding="utf-8").strip()
            if stored:
                return stored
        key_file.parent.mkdir(parents=True, exist_ok=True)
        generated = secrets.token_hex(32)
        key_file.write_text(generated, encoding="utf-8")
        return generated
    except OSError:
        return secrets.token_hex(32)


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


def build_ice_servers() -> list[dict]:
    """Return the WebRTC ICE server list (STUN plus optional TURN).

    ICE_SERVERS_JSON may contain a full JSON list, for example:
    [{"urls": ["stun:stun.example.com:3478"]}, {"urls": ["turn:turn.example.com:3478"],
      "username": "u", "credential": "p"}]
    """
    raw = os.environ.get("ICE_SERVERS_JSON", "").strip()
    servers: list[dict] = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                servers = [s for s in parsed if isinstance(s, dict) and s.get("urls")]
        except json.JSONDecodeError:
            servers = []
    if not servers:
        stun = os.environ.get("STUN_URL", "stun:stun.l.google.com:19302")
        servers.append({"urls": [u.strip() for u in stun.split(",") if u.strip()]})
    turn_urls = [u.strip() for u in os.environ.get("TURN_URL", "").split(",") if u.strip()]
    if turn_urls:
        servers.append(
            {
                "urls": turn_urls,
                "username": os.environ.get("TURN_USERNAME", ""),
                "credential": os.environ.get("TURN_CREDENTIAL", ""),
            }
        )
    return servers


DATABASE_URL = os.environ.get("DATABASE_URL", "").strip() or (
    f"sqlite:///{(BASE_DIR / 'database' / 'bozfilm.db').as_posix()}"
)




ANIFLOW_BASE_URL = os.environ.get("ANIFLOW_BASE_URL", "https://api.aniflow.cc").rstrip("/")

class Config:
    ANIFLOW_BASE_URL = ANIFLOW_BASE_URL
    APP_NAME = "BAXFILM"
    SECRET_KEY = load_secret_key()

    SQLALCHEMY_DATABASE_URI = DATABASE_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    SQLALCHEMY_ENGINE_OPTIONS = (
        {"connect_args": {"check_same_thread": False}} if DATABASE_URL.startswith("sqlite") else {}
    )

    SESSION_COOKIE_NAME = "bozfilm_session"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", False)
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_DURATION = timedelta(days=14)
    REMEMBER_COOKIE_SECURE = env_bool("SESSION_COOKIE_SECURE", False)

    WTF_CSRF_TIME_LIMIT = 4 * 60 * 60

    MAX_UPLOAD_MB = env_int("MAX_UPLOAD_MB", 1024)
    MAX_CONTENT_LENGTH = MAX_UPLOAD_MB * 1024 * 1024
    UPLOAD_FOLDER = str(BASE_DIR / "uploads")
    VIDEO_EXTENSIONS = (".mp4", ".webm", ".ogv", ".ogg", ".m4v")
    SUBTITLE_EXTENSIONS = (".vtt", ".srt", ".ass", ".ssa", ".sbv", ".sub")
    IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
    AVATAR_MAX_BYTES = 2 * 1024 * 1024
    BRANDING_MAX_BYTES = 5 * 1024 * 1024
    SUBTITLE_MAX_BYTES = 1024 * 1024

    GIF_API_KEY = os.environ.get("GIF_API_KEY", "").strip()
    GIF_API_BASE_URL = os.environ.get("GIF_API_BASE_URL", "https://tenor.googleapis.com/v2").rstrip("/")


    ICE_SERVERS = build_ice_servers()
    MAX_ROOM_PARTICIPANTS = env_int("MAX_ROOM_PARTICIPANTS", 50)

    DEFAULT_ADMIN_USERNAME = os.environ.get("ADMIN_USERNAME", "venteda")
    DEFAULT_ADMIN_EMAIL = os.environ.get("ADMIN_EMAIL", "venteda@bozfilm.local")
    DEFAULT_ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", "venteda@9351738")

    HOST = os.environ.get("HOST", "127.0.0.1")
    PORT = env_int("PORT", 5000)
    DEBUG = env_bool("FLASK_DEBUG", False)
