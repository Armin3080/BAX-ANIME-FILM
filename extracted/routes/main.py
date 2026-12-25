"""Public pages: homepage, static information pages, contact form, language switch, posters."""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from flask_login import current_user
from sqlalchemy import text

from extensions import db, utcnow
from forms import ContactForm, first_error
from i18n import DEFAULT_LANG, LANG_COOKIE, SUPPORTED_LANGS, current_lang
from models import Movie, SiteSetting, WatchRoom
from services import miruro_service, movie_service, notification_service
from services.security import rate_limited, safe_back_url

bp = Blueprint("main", __name__)


@bp.route("/")
def index():
    public_rooms = (
        WatchRoom.query.filter_by(is_private=False, status="open").order_by(WatchRoom.created_at.desc()).limit(3).all()
    )
    latest, latest_error = [], None
    try:
        latest = miruro_service.latest_airing(12)["items"]
        if not latest:
            latest_error = "err.anime_unreachable"
    except miruro_service.MiruroError as exc:
        latest_error = exc.key
    except Exception:
        latest_error = "err.anime_unreachable"
    return render_template(
        "index.html",
        latest_anime=latest,
        latest_error=latest_error,
        public_rooms=public_rooms,
    )


# ANIMEVERSE is a separate app by VENTEDA; this page only promotes it.
# Its download and GitHub links are set in the admin panel (Site settings).
@bp.route("/animeverse")
def animeverse():
    if SiteSetting.get("animeverse_button", "1") != "1":
        abort(404)
    return render_template(
        "animeverse.html",
        apk_url=SiteSetting.get("animeverse_apk_url") or SiteSetting.DEFAULTS["animeverse_apk_url"],
        github_url=SiteSetting.get("animeverse_github_url") or SiteSetting.DEFAULTS["animeverse_github_url"],
    )


@bp.route("/media/branding/<path:filename>")
def branding_media(filename: str):
    folder = Path(current_app.config["UPLOAD_FOLDER"]) / "branding"
    return send_from_directory(folder, os.path.basename(filename), conditional=True)


@bp.route("/about")
def about():
    return render_template("about.html")


@bp.route("/terms")
def terms():
    return render_template("terms.html")


@bp.route("/privacy")
def privacy():
    return render_template("privacy.html")


@bp.route("/contact", methods=["GET", "POST"])
def contact():
    form = ContactForm()
    if form.validate_on_submit():
        if rate_limited("contact", limit=5, window_seconds=600):
            flash("err.rate_limited", "error")
        else:
            notification_service.notify_admins(
                "notif.contact_title",
                form.message.data.strip(),
                param=f"{form.name.data.strip()} <{form.email.data}> — {form.subject.data.strip()}",
            )
            flash("msg.contact_sent", "success")
            return redirect(url_for("main.contact"))
    elif request.method == "POST":
        flash(first_error(form), "error")
    return render_template("contact.html", form=form)


@bp.route("/lang/<code>")
def set_language(code: str):
    if code not in SUPPORTED_LANGS:
        code = DEFAULT_LANG
    session["lang"] = code
    if current_user.is_authenticated and current_user.language != code:
        current_user.language = code
        db.session.commit()
    response = redirect(safe_back_url())
    response.set_cookie(LANG_COOKIE, code, max_age=60 * 60 * 24 * 365, samesite="Lax")
    return response


@bp.route("/poster/<int:movie_id>.svg")
def poster(movie_id: int):
    movie = db.get_or_404(Movie, movie_id)
    svg = movie_service.render_poster_svg(movie, wide=request.args.get("wide") == "1", lang=current_lang())
    return Response(svg, mimetype="image/svg+xml", headers={"Cache-Control": "public, max-age=3600"})


@bp.route("/api/health")
def health():
    db.session.execute(text("SELECT 1"))
    return jsonify(status="ok", app="BOZFILM", time=utcnow().isoformat() + "Z")
