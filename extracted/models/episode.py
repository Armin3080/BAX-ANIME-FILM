"""Episodes attached to a watch room, grouped into seasons by season_number."""
from __future__ import annotations

from extensions import db, utcnow


class RoomEpisode(db.Model):
    __tablename__ = "room_episodes"

    id = db.Column(db.Integer, primary_key=True)
    room_id = db.Column(db.Integer, db.ForeignKey("watch_rooms.id"), nullable=False, index=True)
    season_number = db.Column(db.Integer, nullable=False, default=1)
    episode_number = db.Column(db.Integer, nullable=False, default=1)
    position = db.Column(db.Integer, nullable=False, default=0)
    title = db.Column(db.String(200))
    runtime_minutes = db.Column(db.Integer, nullable=False, default=0)
    video_url = db.Column(db.String(500))
    dub_url = db.Column(db.String(500))
    subtitle_url = db.Column(db.String(500))
    # Miruro watch id (e.g. watch/bee/178005/sub/anikoto-1); the stream is resolved at play time.
    anime_watch_id = db.Column(db.String(200))
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    @property
    def code(self) -> str:
        return f"S{self.season_number:02d}E{self.episode_number:02d}"
