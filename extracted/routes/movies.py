"""Login-protected delivery of uploaded room media (videos and subtitles).

The movie catalogue itself has been removed from the site.
"""
from __future__ import annotations

from pathlib import Path

from flask import Blueprint, current_app, send_from_directory
from flask_login import login_required

bp = Blueprint("movies", __name__)


def _media_dir(kind: str) -> Path:
    return Path(current_app.config["UPLOAD_FOLDER"]) / kind


@bp.route("/media/videos/<path:filename>")
@login_required
def media_videos(filename: str):
    return send_from_directory(_media_dir("videos"), filename, conditional=True)


@bp.route("/media/subtitles/<path:filename>")
@login_required
def media_subtitles(filename: str):
    response = send_from_directory(_media_dir("subtitles"), filename, mimetype="text/vtt", conditional=True)
    response.headers["Content-Type"] = "text/vtt; charset=utf-8"
    return response


@bp.route("/media/avatars/<path:filename>")
@login_required
def media_avatars(filename: str):
    return send_from_directory(_media_dir("avatars"), filename, conditional=True)
