"""Anime section: catalogue, detail and watch pages plus JSON endpoints backed by the Miruro service."""
from __future__ import annotations

import json

from urllib.parse import urlparse

from flask import Blueprint, current_app, Response, abort, jsonify, render_template, request, stream_with_context, url_for
from flask_login import current_user, login_required

from i18n import current_lang, t
from models import SiteSetting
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
