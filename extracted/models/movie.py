"""Movie catalogue entries."""
from __future__ import annotations

from extensions import db, utcnow


class Movie(db.Model):
    __tablename__ = "movies"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(200), nullable=False)
    title_fa = db.Column(db.String(200))
    year = db.Column(db.Integer)
    genres = db.Column(db.String(200), nullable=False, default="")
    rating = db.Column(db.Float, nullable=False, default=0.0)
    duration_minutes = db.Column(db.Integer, nullable=False, default=0)
    director = db.Column(db.String(120))
    synopsis = db.Column(db.Text)
    synopsis_fa = db.Column(db.Text)
    poster_url = db.Column(db.String(500))
    backdrop_url = db.Column(db.String(500))
    # Only an admin-provided, directly playable URL counts as a playback source.
    video_url = db.Column(db.String(500))
    color_a = db.Column(db.String(7), nullable=False, default="#7c3aed")
    color_b = db.Column(db.String(7), nullable=False, default="#22d3ee")
    external_id = db.Column(db.String(40), index=True)
    is_sample = db.Column(db.Boolean, nullable=False, default=False)
    is_featured = db.Column(db.Boolean, nullable=False, default=False, index=True)
    is_published = db.Column(db.Boolean, nullable=False, default=True, index=True)
    view_count = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow, index=True)

    @property
    def genre_list(self) -> list[str]:
        return [g.strip() for g in (self.genres or "").split(",") if g.strip()]

    @property
    def primary_genre(self) -> str:
        return self.genre_list[0] if self.genre_list else ""

    @property
    def has_source(self) -> bool:
        return bool(self.video_url)

    def title_for(self, lang: str) -> str:
        if lang == "fa" and self.title_fa:
            return self.title_fa
        return self.title

    def synopsis_for(self, lang: str) -> str:
        if lang == "fa" and self.synopsis_fa:
            return self.synopsis_fa
        return self.synopsis or ""
