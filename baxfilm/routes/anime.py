"""Anime section: catalogue, detail and watch pages plus JSON endpoints backed by the Miruro service."""
from __future__ import annotations

import json

from urllib.parse import urlparse

from flask import Blueprint, current_app, Response, abort, jsonify, render_template, request, send_from_directory, stream_with_context, url_for
from flask_login import current_user, login_required

from i18n import current_lang, t
import math
import os
import re
from pathlib import Path

from extensions import db
from models import SiteSetting, UserSubtitle
from services import miruro_service
from services.miruro_service import MiruroError
from services.security import rate_limited, save_subtitle_upload, delete_upload

bp = Blueprint("anime", __name__)


def _api(fn):
    if rate_limited("anime_api", limit=240, window_seconds=300, identity=f"user{current_user.id}"):
        return jsonify(ok=False, message=t("err.rate_limited")), 429
    try:
        response = jsonify(ok=True, data=fn())
        response.headers["Cache-Control"] = "private, max-age=30"
        return response
    except MiruroError as exc:
        return jsonify(ok=False, message=t(exc.key), upstream=exc.upstream, path=request.path), exc.status


def _page_arg(name: str, default: int, low: int, high: int) -> int:
    return max(low, min(high, request.args.get(name, default, type=int) or default))



@bp.route("/anime")
@login_required
def catalog():
    return render_template("anime/catalog.html")


@bp.route("/api/anime/home")
@login_required
def api_home():
    return _api(lambda: miruro_service.home(_page_arg("per_page", 16, 1, 40)))


@bp.route("/anime/<int:anilist_id>")
@login_required
def detail(anilist_id: int):
    """Renders the anime at once; the episode list is loaded in the browser so slow providers never block the page."""
    try:
        media = miruro_service.info(anilist_id)
    except MiruroError as exc:
        if exc.key == "err.anime_not_found":
            abort(404)
        return render_template("anime/detail.html", media=None, error=exc.key, anilist_id=anilist_id)
    return render_template("anime/detail.html", media=media, error=None, anilist_id=anilist_id)


@bp.route("/anime/<int:anilist_id>/watch")
@login_required
def watch_page(anilist_id: int):
    media = None
    error = None
    try:
        media = miruro_service.info(anilist_id)
    except MiruroError as exc:
        error = exc.key
    return render_template(
        "anime/watch.html",
        media=media,
        error=error,
        anilist_id=anilist_id,
        start_episode=request.args.get("ep", type=int),
        start_provider=(request.args.get("provider") or "")[:30],
        start_category=request.args.get("cat") if request.args.get("cat") in ("sub", "dub") else None,
    )


@bp.route("/api/anime/search")
@login_required
def api_search():
    query = (request.args.get("q") or "").strip()
    return _api(lambda: miruro_service.search(query, _page_arg("page", 1, 1, 50), _page_arg("per_page", 20, 1, 30)))


@bp.route("/api/anime/trending")
@login_required
def api_trending():
    return _api(lambda: miruro_service.collection("trending", _page_arg("page", 1, 1, 50), _page_arg("per_page", 20, 1, 40)))


@bp.route("/api/anime/popular")
@login_required
def api_popular():
    return _api(lambda: miruro_service.collection("popular", _page_arg("page", 1, 1, 50), _page_arg("per_page", 20, 1, 40)))


@bp.route("/api/anime/airing")
@login_required
def api_airing():
    return _api(lambda: miruro_service.collection("airing", _page_arg("page", 1, 1, 50), _page_arg("per_page", 20, 1, 40)))


@bp.route("/api/anime/recent")
@login_required
def api_recent():
    return _api(lambda: miruro_service.collection("recent", _page_arg("page", 1, 1, 50), _page_arg("per_page", 20, 1, 40)))


@bp.route("/api/anime/spotlight")
@login_required
def api_spotlight():
    return _api(miruro_service.spotlight)


@bp.route("/api/anime/info/<int:anilist_id>")
@login_required
def api_info(anilist_id: int):
    return _api(lambda: miruro_service.info(anilist_id))


@bp.route("/api/anime/episodes/<int:anilist_id>")
@login_required
def api_episodes(anilist_id: int):
    """Episode metadata and references for configured players."""
    def _load():
        from services.episode_service import make_ani_ref

        data = miruro_service.episodes(anilist_id)
        episodes = []
        for ep in data.get("episodes") or []:
            number = ep.get("number")
            episodes.append({
                "number": number,
                "title": ep.get("title"),
                "image": ep.get("image"),
                "air_date": ep.get("air_date"),
                "duration": ep.get("duration"),
                "filler": bool(ep.get("filler")),
                "anime_watch_id": make_ani_ref(anilist_id, number) if number else None,
            })
        return {
            "anilist_id": anilist_id,
            "stale": bool(data.get("stale")),
            "episodes": episodes,
            "providers": data.get("providers") or [],
        }

    return _api(_load)


@bp.route("/api/anime/watch")
@login_required
def api_watch():
    """Embed address for one episode on AniFlow."""
    anilist_id = request.args.get("anilist_id", type=int)
    episode = request.args.get("ep", type=int) or request.args.get("episode", type=int)
    audio = (request.args.get("audio") or "english").strip().lower()
    if audio not in ("english", "japanese"):
        return jsonify(ok=False, message=t("err.anime_bad_request")), 400
    if not anilist_id or anilist_id < 1 or not episode or episode < 1 or episode > 10000:
        return jsonify(ok=False, message=t("err.anime_bad_request")), 400
    base = current_app.config["ANIFLOW_BASE_URL"]
    embed = f"{base}/embed/anime/ani/{anilist_id}/{episode}?audio={audio}"
    return jsonify(ok=True, data={"embed_url": embed, "audio": audio,
                                  "anilist_id": anilist_id, "episode": episode})


@bp.route("/api/anime/upcoming")
@login_required
def api_upcoming():
    page = _page_arg("page", 1, 1, 50)
    per_page = _page_arg("per_page", 20, 1, 40)
    return _api(lambda: miruro_service.collection("upcoming", page, per_page))


@bp.route("/api/anime/filter")
@login_required
def api_filter():
    params = {k: request.args.get(k) for k in miruro_service.FILTER_PARAMS}
    page = _page_arg("page", 1, 1, 50)
    per_page = _page_arg("per_page", 20, 1, 40)
    return _api(lambda: miruro_service.filter_anime(params, page, per_page))


@bp.route("/api/anime/suggestions")
@login_required
def api_suggestions():
    query = (request.args.get("query") or request.args.get("q") or "").strip()
    return _api(lambda: miruro_service.suggestions(query))


@bp.route("/api/anime/subtitle-upload", methods=["POST"])
@login_required
def api_subtitle_upload():
    """Upload a subtitle file for the current anime watch session. Returns a /media/subtitles/* URL."""
    try:
        fs = request.files.get("subtitle")
        if not fs or not getattr(fs, "filename", None):
            return jsonify(ok=False, message=t("err.file_required")), 400
        stored = save_subtitle_upload(fs)
        url = url_for("movies.media_subtitles", filename=stored)
        return jsonify(ok=True, url=url, message=t("js.ep.sub_ready"))
    except ValueError as exc:
        key = str(exc.args[0]) if exc.args else "err.subtitle_invalid"
        return jsonify(ok=False, message=t(key)), 400
    except Exception as exc:
        current_app.logger.exception("anime subtitle upload failed: %s", exc)
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 400


@bp.route("/api/anime/subtitle-settings", methods=["GET", "POST"])
@login_required
def api_subtitle_settings():
    """Store user-specific subtitle settings (size, color, background, offset)."""
    key = f"anime_subtitle_settings_{current_user.id}"
    if request.method == "POST":
        try:
            settings = request.get_json(silent=True) or {}
            allowed = {"fontSize", "color", "backgroundColor", "backgroundTransparent", "position", "offset"}
            cleaned = {k: v for k, v in settings.items() if k in allowed and v is not None}
            if "offset" in cleaned:
                try:
                    cleaned["offset"] = max(-4.0, min(4.0, float(cleaned["offset"])))
                except (TypeError, ValueError):
                    cleaned["offset"] = 0.0
            SiteSetting.put(key, json.dumps(cleaned))
            return jsonify(ok=True, data=cleaned)
        except Exception as exc:
            current_app.logger.exception("subtitle settings save failed: %s", exc)
            return jsonify(ok=False, message=t("err.code_500")), 500
    raw = SiteSetting.get(key, "{}")
    try:
        return jsonify(ok=True, data=json.loads(raw))
    except Exception:
        return jsonify(ok=True, data={})


# ---------------------------------------------------------------------------
# Persistent subtitle tracks and preferences (per user, per anime)
# ---------------------------------------------------------------------------
STORED_NAME_RE = re.compile(r"^[A-Za-z0-9_.-]{1,150}\.vtt$")
MAX_TRACKS_PER_ANIME = 8
PREF_SPEC = {
    "font": ("choice", {"system", "serif", "mono", "humanist"}),
    "size": ("num", 10, 60), "weight": ("num", 300, 900), "color": ("color",), "bg": ("color",),
    "bgOpacity": ("num", 0, 100), "outline": ("num", 0, 2), "shadow": ("bool",),
    "pos": ("choice", {"bottom", "middle", "top"}), "x": ("num", -40, 40), "y": ("num", -30, 30),
    "delay": ("num", -10, 10), "pad": ("num", 0, 24), "opacity": ("num", 20, 100),
}
_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def _sub_dir() -> Path:
    return Path(current_app.config["UPLOAD_FOLDER"]) / "subtitles"


def _parse_anilist(value):
    try:
        number = int(str(value))
    except (TypeError, ValueError):
        return None
    return number if 1 <= number <= 10 ** 9 else None


def _clean_label(raw) -> str:
    name = os.path.basename(str(raw or "subtitle"))
    name = os.path.splitext(name)[0]
    name = "".join(ch for ch in name if ch.isprintable()).strip()
    return (name or "subtitle")[:80]


def _remove_track_file(stored_name: str) -> None:
    if not STORED_NAME_RE.match(stored_name or ""):
        return
    try:
        (_sub_dir() / stored_name).unlink()
    except OSError:
        pass


def _serialize_track(row: UserSubtitle) -> dict:
    return {"id": row.id, "anilist_id": row.anilist_id, "label": row.label, "size": row.size_bytes,
            "created": row.created_at.isoformat() if row.created_at else None}


def _owned(sid):
    return UserSubtitle.query.filter_by(id=sid, user_id=current_user.id).first()


@bp.route("/api/anime/subtitles", methods=["GET"])
@login_required
def api_subtitles_list():
    aid = _parse_anilist(request.args.get("anilist_id"))
    if aid is None:
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 400
    rows = (UserSubtitle.query.filter_by(user_id=current_user.id, anilist_id=aid)
            .order_by(UserSubtitle.id).all())
    return jsonify(ok=True, data={"tracks": [_serialize_track(r) for r in rows]})


@bp.route("/api/anime/subtitles", methods=["POST"])
@login_required
def api_subtitles_create():
    aid = _parse_anilist(request.form.get("anilist_id"))
    if aid is None:
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 400
    fs = request.files.get("subtitle")
    if not fs or not getattr(fs, "filename", None):
        return jsonify(ok=False, message=t("err.file_required")), 400
    old = None
    replace_raw = request.form.get("replace_id")
    if replace_raw:
        try:
            old = UserSubtitle.query.filter_by(id=int(replace_raw), user_id=current_user.id, anilist_id=aid).first()
        except ValueError:
            old = None
        if old is None:
            return jsonify(ok=False, message=t("err.subtitle_invalid")), 404
    else:
        existing = UserSubtitle.query.filter_by(user_id=current_user.id, anilist_id=aid).count()
        if existing >= MAX_TRACKS_PER_ANIME:
            return jsonify(ok=False, message=t("err.subtitle_invalid")), 400
    try:
        stored = save_subtitle_upload(fs)
    except ValueError as exc:
        key = str(exc.args[0]) if exc.args else "err.subtitle_invalid"
        return jsonify(ok=False, message=t(key)), 400
    if not STORED_NAME_RE.match(stored or ""):
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 400
    try:
        size = (_sub_dir() / stored).stat().st_size
    except OSError:
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 400
    label = _clean_label(request.form.get("label") or fs.filename)
    if old is not None:
        _remove_track_file(old.stored_name)
        old.stored_name, old.label, old.size_bytes = stored, label, size
        row = old
    else:
        row = UserSubtitle(user_id=current_user.id, anilist_id=aid, label=label, stored_name=stored, size_bytes=size)
        db.session.add(row)
    db.session.commit()
    return jsonify(ok=True, data=_serialize_track(row))


@bp.route("/api/anime/subtitles/<int:sid>", methods=["DELETE"])
@login_required
def api_subtitles_delete(sid: int):
    row = _owned(sid)
    if row is None:
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 404
    _remove_track_file(row.stored_name)
    db.session.delete(row)
    db.session.commit()
    return jsonify(ok=True)


@bp.route("/api/anime/subtitles/<int:sid>/content", methods=["GET"])
@login_required
def api_subtitles_content(sid: int):
    row = _owned(sid)
    if row is None or not STORED_NAME_RE.match(row.stored_name or ""):
        abort(404)
    response = send_from_directory(_sub_dir(), row.stored_name, mimetype="text/vtt", conditional=True)
    response.headers["Cache-Control"] = "private, no-cache"
    return response


def _clean_prefs(data):
    if not isinstance(data, dict):
        return None
    out = {}
    for key, rule in PREF_SPEC.items():
        if key not in data:
            continue
        value = data[key]
        kind = rule[0]
        if kind == "choice" and value in rule[1]:
            out[key] = value
        elif kind == "num" and isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            out[key] = max(rule[1], min(rule[2], float(value)))
        elif kind == "color" and isinstance(value, str) and _HEX_RE.match(value):
            out[key] = value.lower()
        elif kind == "bool" and isinstance(value, bool):
            out[key] = 1 if value else 0
    return out


@bp.route("/api/anime/subtitle-prefs", methods=["GET", "POST"])
@login_required
def api_subtitle_prefs():
    key = f"anime_sub_prefs_{current_user.id}"
    if request.method == "POST":
        cleaned = _clean_prefs(request.get_json(silent=True))
        if cleaned is None:
            return jsonify(ok=False, message=t("err.subtitle_invalid")), 400
        SiteSetting.put(key, json.dumps(cleaned))
        return jsonify(ok=True, data=cleaned)
    try:
        stored = json.loads(SiteSetting.get(key, "{}"))
    except Exception:
        stored = {}
    return jsonify(ok=True, data=_clean_prefs(stored) or {})

