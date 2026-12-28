"""Per-user subtitle tracks for the anime watch page (files live in UPLOAD_FOLDER/subtitles)."""
from extensions import db, utcnow


class UserSubtitle(db.Model):
    __tablename__ = "user_subtitles"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    anilist_id = db.Column(db.Integer, nullable=False, index=True)
    label = db.Column(db.String(80), nullable=False)
    stored_name = db.Column(db.String(160), nullable=False)
    size_bytes = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
