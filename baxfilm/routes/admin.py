"""Administrator area: statistics, users, rooms, movies, site settings and system status."""
from __future__ import annotations

import importlib.metadata
import platform
import re
import time
from functools import wraps
from pathlib import Path

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import text

from extensions import db
from forms import AdminMessageForm, SiteSettingsForm, first_error
from i18n import t_msg
from models import ChatMessage, SiteSetting, User, WatchHistory, WatchRoom
from models.user import ROLE_ADMIN, ROLE_USER
from services import notification_service, room_service
from services import miruro_service, security
from sockets import state

bp = Blueprint("admin", __name__, url_prefix="/admin")
COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
SOCIAL_KEYS = ("social_x", "social_instagram", "social_telegram", "social_github")


def admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view(*args, **kwargs)
    return wrapper


def _directory_size_mb(path: Path) -> float:
    total = 0
    if path.exists():
        for item in path.rglob("*"):
            if item.is_file():
                total += item.stat().st_size
    return round(total / (1024 * 1024), 2)


def _uptime_text() -> str:
    seconds = int(time.time() - current_app.config["STARTED_AT"])
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    return f"{hours}h {minutes}m {secs}s"


def _db_ok() -> bool:
    try:
        db.session.execute(text("SELECT 1"))
        return True
    except Exception:  # noqa: BLE001 - report any failure as "not ok"
        return False


@bp.route("")
@admin_required
def index():
    stats = {
        "users": User.query.count(),
        "banned": User.query.filter_by(is_banned=True).count(),
        "rooms_open": WatchRoom.query.filter_by(status="open").count(),
        "rooms_total": WatchRoom.query.count(),
        "messages": ChatMessage.query.count(),
        "history": WatchHistory.query.count(),
    }
    status = {
        "db_ok": _db_ok(),
        "db_engine": db.engine.dialect.name,
        "online_users": state.presence_count(),
        "voice_members": state.voice_count(),
        "uptime": _uptime_text(),
        "python": platform.python_version(),
        "flask": importlib.metadata.version("flask"),
        "os": platform.system(),
        "uploads_mb": _directory_size_mb(Path(current_app.config["UPLOAD_FOLDER"])),
        "ice_servers": len(current_app.config["ICE_SERVERS"]),
        "max_upload_mb": current_app.config["MAX_UPLOAD_MB"],
    }
    recent_users = User.query.order_by(User.created_at.desc()).limit(6).all()
    return render_template("admin/index.html", stats=stats, status=status, recent_users=recent_users)


@bp.route("/users")
@admin_required
def users():
    q = (request.args.get("q") or "").strip()[:80]
    query = User.query
    if q:
        like = f"%{q.lower()}%"
        query = query.filter((User.username.ilike(like)) | (User.email.ilike(like)) | (User.display_name.ilike(like)))
    items = query.order_by(User.created_at.desc()).limit(300).all()
    return render_template("admin/users.html", users=items, q=q)


@bp.route("/users/<int:user_id>/ban", methods=["POST"])
@admin_required
def toggle_ban(user_id: int):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("err.cannot_modify_self", "error")
        return redirect(url_for("admin.users"))
    user.is_banned = not user.is_banned
    db.session.commit()
    if user.is_banned:
        state.disconnect_user(user.id)
        flash("msg.user_banned", "success")
    else:
        flash("msg.user_unbanned", "success")
    return redirect(url_for("admin.users"))


@bp.route("/users/<int:user_id>/role", methods=["POST"])
@admin_required
def toggle_role(user_id: int):
    user = db.get_or_404(User, user_id)
    if user.id == current_user.id:
        flash("err.cannot_modify_self", "error")
        return redirect(url_for("admin.users"))
    user.role = ROLE_USER if user.role == ROLE_ADMIN else ROLE_ADMIN
    db.session.commit()
    flash("msg.role_updated", "success")
    return redirect(url_for("admin.users"))


@bp.route("/rooms")
@admin_required
def rooms():
    items = WatchRoom.query.order_by(WatchRoom.created_at.desc()).limit(300).all()
    online = state.online_counts()
    return render_template("admin/rooms.html", rooms=items, online=online)


@bp.route("/rooms/<int:room_id>/close", methods=["POST"])
@admin_required
def close_room(room_id: int):
    room = db.get_or_404(WatchRoom, room_id)
    room_service.close_room(room)
    state.close_room_channel(room)
    flash("msg.room_closed", "success")
    return redirect(url_for("admin.rooms"))


@bp.route("/rooms/<int:room_id>/delete", methods=["POST"])
@admin_required
def delete_room(room_id: int):
    room = db.get_or_404(WatchRoom, room_id)
    state.close_room_channel(room)
    room_service.delete_room(room)
    flash("msg.room_deleted", "success")
    return redirect(url_for("admin.rooms"))


@bp.route("/settings", methods=["GET", "POST"])
@admin_required
def settings():
    if request.method == "GET":
        data = SiteSetting.as_dict()
        form = SiteSettingsForm(
            data={
                "site_name": data.get("site_name", "BOZFILM"),
                "announcement": data.get("announcement", ""),
                "allow_registration": data.get("allow_registration") == "1",
                "max_room_participants": int(data.get("max_room_participants") or 50),
                "social_x": data.get("social_x", ""),
                "social_instagram": data.get("social_instagram", ""),
                "social_telegram": data.get("social_telegram", ""),
                "social_github": data.get("social_github", ""),
                "hero_overlay": int(data.get("hero_overlay") or 70),
                "animeverse_button": data.get("animeverse_button") == "1",
                "animeverse_apk_url": data.get("animeverse_apk_url", ""),
                "animeverse_github_url": data.get("animeverse_github_url", ""),
            }
        )
    else:
        form = SiteSettingsForm()
    if form.validate_on_submit():
        SiteSetting.put("site_name", form.site_name.data.strip())
        SiteSetting.put("announcement", (form.announcement.data or "").strip())
        SiteSetting.put("allow_registration", "1" if form.allow_registration.data else "0")
        SiteSetting.put("max_room_participants", str(form.max_room_participants.data))
        for key in SOCIAL_KEYS:
            SiteSetting.put(key, (getattr(form, key).data or "").strip())
        SiteSetting.put("hero_overlay", str(form.hero_overlay.data if form.hero_overlay.data is not None else 70))
        SiteSetting.put("animeverse_button", "1" if form.animeverse_button.data else "0")
        SiteSetting.put("animeverse_apk_url", (form.animeverse_apk_url.data or "").strip())
        SiteSetting.put("animeverse_github_url", (form.animeverse_github_url.data or "").strip())
        old_hero = SiteSetting.get("hero_background", "")
        upload = form.hero_image.data
        if upload and upload.filename:
            try:
                stored = security.save_branding_upload(upload)
            except ValueError as exc:
                flash(str(exc.args[0]), "error")
                return redirect(url_for("admin.settings"))
            SiteSetting.put("hero_background", stored)
            security.delete_upload("branding", old_hero)
        elif form.hero_remove.data:
            SiteSetting.put("hero_background", "")
            security.delete_upload("branding", old_hero)
        flash("msg.settings_saved", "success")
        return redirect(url_for("admin.settings"))
    if request.method == "POST":
        flash(first_error(form), "error")
    return render_template("admin/settings.html", form=form)


@bp.route("/messages", methods=["GET", "POST"])
@admin_required
def messages():
    form = AdminMessageForm()
    if form.validate_on_submit():
        if form.target.data == "user":
            user = User.query.filter_by(username=form.username.data.strip()).first()
            if user is None:
                flash("admin.msg_user_not_found", "error")
                return redirect(url_for("admin.messages"))
            recipients = [user.id]
        else:
            recipients = [row.id for row in User.query.with_entities(User.id).filter_by(is_banned=False).all()]
        sent = notification_service.broadcast(
            recipients,
            form.title.data.strip(),
            (form.body.data or "").strip(),
            (form.link.data or "").strip(),
            form.kind.data,
        )
        flash(f"msg.admin_message_sent|{sent}", "success")
        return redirect(url_for("admin.messages"))
    if request.method == "POST":
        flash(first_error(form), "error")
    return render_template("admin/messages.html", form=form)


@bp.route("/anime", methods=["GET", "POST"])
@admin_required
def anime_settings():
    test_result = None
    cleared = None
    if request.method == "POST":
        action = request.form.get("action", "")
        if action == "save":
            SiteSetting.put("miruro_enabled", "1" if request.form.get("enabled") == "1" else "0")
            flash("msg.settings_saved", "success")
            return redirect(url_for("admin.anime_settings"))
        elif action == "test":
            test_result = miruro_service.test_connection()
        elif action == "clear":
            cleared = miruro_service.clear_cache()
    cfg = miruro_service.settings()
    return render_template(
        "admin/anime.html",
        cfg=cfg,
        health=miruro_service.health(),
        errors=miruro_service.recent_errors(),
        test_result=test_result,
        cleared=cleared,
    )


