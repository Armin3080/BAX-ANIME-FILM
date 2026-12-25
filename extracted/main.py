"""BOZFILM - Flask application factory and entry point.

Start the platform with:  python app.py
"""
from __future__ import annotations

import os
import time
from pathlib import Path

from flask import Flask, flash, jsonify, redirect, render_template, request
from flask_login import current_user
from flask_wtf.csrf import CSRFError
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge

from config import Config
from database import init_database
from extensions import csrf, db, login_manager, socketio
from i18n import current_lang, js_strings, t, t_msg, tp, text_direction
from models import Notification, SiteSetting, User
from services.movie_service import poster_url_for
from services.security import safe_back_url, wants_json

ERROR_CODES = {400, 403, 404, 405, 413, 500}


def _error_key(code: int) -> str:
    return f"err.code_{code}" if code in ERROR_CODES else "err.code_500"


def create_app(config_class=Config) -> Flask:
    app = Flask(__name__, template_folder="templates", static_folder="static")
    app.config.from_object(config_class)
    app.config["STARTED_AT"] = time.time()

    upload_root = Path(app.config["UPLOAD_FOLDER"])
    for sub in ("videos", "subtitles", "avatars", "branding"):
        (upload_root / sub).mkdir(parents=True, exist_ok=True)

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    # WebSocket upgrades crash the Werkzeug development server on some Windows / newer-library
    # installs (write() before start_response). Long-polling works everywhere; set
    # SOCKETIO_WEBSOCKET=1 to allow the WebSocket upgrade once the server runs behind a production WSGI server.
    allow_ws = os.environ.get("SOCKETIO_WEBSOCKET", "0") == "1"
    socketio.init_app(app, async_mode="threading", logger=False, engineio_logger=False, allow_upgrades=allow_ws)

    login_manager.login_view = "auth.login"
    login_manager.login_message = "err.login_required"
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id: str):
        try:
            user = db.session.get(User, int(user_id))
        except (TypeError, ValueError):
            return None
        if user is None or user.is_banned:
            return None
        return user

    from routes import register_blueprints
    register_blueprints(app)

    from sockets import register_socket_handlers
    register_socket_handlers()

    app.jinja_env.globals.update(t=t, tp=tp, t_msg=t_msg, poster_src=poster_url_for)
    app.jinja_env.filters["datefmt"] = lambda d, fmt="%Y-%m-%d %H:%M": d.strftime(fmt) if d else ""

    @app.context_processor
    def inject_globals():
        lang = current_lang()
        unread = 0
        if current_user.is_authenticated:
            unread = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        return {
            "lang": lang,
            "dir": text_direction(lang),
            "js_i18n": js_strings(lang),
            "site": SiteSetting.as_dict(),
            "unread_count": unread,
            "nav_notifications": (
                Notification.query.filter_by(user_id=current_user.id).order_by(Notification.created_at.desc()).limit(6).all()
                if current_user.is_authenticated else []
            ),
            "now_year": time.strftime("%Y"),
        }

    @app.errorhandler(CSRFError)
    def handle_csrf_error(err):
        if wants_json():
            return jsonify(ok=False, message=t("err.csrf")), 400
        flash("err.csrf", "error")
        return redirect(safe_back_url())

    @app.errorhandler(RequestEntityTooLarge)
    def handle_too_large(err):
        if wants_json():
            return jsonify(ok=False, message=t("err.file_too_large")), 413
        flash("err.file_too_large", "error")
        return redirect(safe_back_url())

    @app.errorhandler(HTTPException)
    def handle_http_error(err):
        code = err.code or 500
        if wants_json() or request.path.startswith("/api/"):
            return jsonify(ok=False, message=t(_error_key(code))), code
        return render_template("error.html", code=code, message_key=_error_key(code)), code

    @app.errorhandler(Exception)
    def handle_unexpected(err):
        db.session.rollback()
        app.logger.exception("Unhandled error: %s", err)
        if wants_json():
            return jsonify(ok=False, message=t("err.code_500")), 500
        return render_template("error.html", code=500, message_key="err.code_500"), 500

    try:
        from pathlib import Path as _Path
        root = _Path(app.config["UPLOAD_FOLDER"])
        for sub in ("subtitles", "videos", "avatars", "branding"):
            (root / sub).mkdir(parents=True, exist_ok=True)
    except Exception:
        app.logger.exception("could not create upload folders")

    with app.app_context():
        init_database()

    return app


app = create_app()


if __name__ == "__main__":
    host = app.config["HOST"]
    port = app.config["PORT"]
    print(f"BOZFILM is running at http://{host}:{port}  (Ctrl+C to stop)")
    socketio.run(
        app,
        host=host,
        port=port,
        debug=app.config["DEBUG"],
        allow_unsafe_werkzeug=True,
        use_reloader=False,
    )
