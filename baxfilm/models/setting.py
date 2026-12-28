"""Key/value website configuration editable from the admin panel."""
from __future__ import annotations

from extensions import db, utcnow


class SiteSetting(db.Model):
    __tablename__ = "site_settings"

    DEFAULTS = {
        "site_name": "BAXFILM",
        "announcement": "",
        "allow_registration": "1",
        "max_room_participants": "50",
        "social_x": "https://x.com/",
        "social_instagram": "https://www.instagram.com/",
        "social_telegram": "https://t.me/",
        "social_github": "https://github.com/",
        "miruro_enabled": "1",
        "hero_background": "",
        "hero_overlay": "70",
        "animeverse_button": "1",
        "animeverse_apk_url": "https://github.com/Armin3080",
        "animeverse_github_url": "https://github.com/Armin3080",
    }

    id = db.Column(db.Integer, primary_key=True)
    key = db.Column(db.String(80), unique=True, nullable=False, index=True)
    value = db.Column(db.Text, nullable=False, default="")
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    @classmethod
    def as_dict(cls) -> dict[str, str]:
        data = dict(cls.DEFAULTS)
        for row in cls.query.all():
            data[row.key] = row.value
        return data

    @classmethod
    def get(cls, key: str, default: str | None = None) -> str | None:
        row = cls.query.filter_by(key=key).first()
        if row is not None:
            return row.value
        return cls.DEFAULTS.get(key, default)

    @classmethod
    def put(cls, key: str, value: str) -> None:
        row = cls.query.filter_by(key=key).first()
        if row is None:
            row = cls(key=key, value=value)
            db.session.add(row)
        else:
            row.value = value
        db.session.commit()
