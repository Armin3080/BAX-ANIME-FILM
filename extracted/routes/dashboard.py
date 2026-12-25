"""Authenticated user pages: dashboard, profile, settings, history, favourites, notifications."""
from __future__ import annotations

from flask import Blueprint, abort, flash, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from extensions import db
from forms import AccountForm, PasswordForm, ProfileForm, RoomForm, first_error
from models import Notification, RoomParticipant, WatchHistory, WatchRoom
from services import notification_service, room_service
from services.room_service import RoomError
from services.security import save_video_upload
from sockets import state
from services.security import delete_upload, rate_limited, safe_back_url, save_avatar_upload
from i18n import LANG_COOKIE

bp = Blueprint("dashboard", __name__)


def _owned_room(code):
    room = WatchRoom.query.filter_by(code=code.upper(), owner_id=current_user.id).first()
    if room is None:
        abort(404)
    return room


@bp.route("/dashboard/rooms")
@login_required
def room_management():
    rooms = WatchRoom.query.filter_by(owner_id=current_user.id).order_by(WatchRoom.created_at.desc()).all()
    counts = dict(db.session.query(RoomParticipant.room_id, db.func.count(RoomParticipant.id))
                  .filter(RoomParticipant.is_active.is_(True), RoomParticipant.room_id.in_([r.id for r in rooms]))
                  .group_by(RoomParticipant.room_id).all()) if rooms else {}
    return render_template("dashboard_rooms.html", rooms=rooms, counts=counts,
                           personal_count=sum(r.is_open and r.video_type == "upload" for r in rooms))


@bp.route("/dashboard/rooms/personal", methods=["GET", "POST"])
@login_required
def personal_room():
    form = RoomForm()
    if form.validate_on_submit():
        upload = request.files.get("video")
        if not upload or not upload.filename:
            flash("err.file_required", "error")
        elif rate_limited("room_create", limit=10, window_seconds=3600, identity=f"user{current_user.id}"):
            flash("err.rate_limited", "error")
        else:
            try:
                stored, title = save_video_upload(upload)
                room = room_service.create_room(current_user, form.name.data, form.description.data,
                                                bool(form.is_private.data), form.password.data)
                room_service.set_video(room, "upload", url_for("movies.media_videos", filename=stored), title, None)
                flash("msg.room_created", "success")
                return redirect(url_for("dashboard.room_management"))
            except (ValueError, RoomError) as exc:
                flash(exc.key if isinstance(exc, RoomError) else str(exc.args[0]), "error")
    elif request.method == "POST":
        flash(first_error(form), "error")
    return render_template("dashboard_room_form.html", form=form, room=None)


@bp.route("/dashboard/rooms/<code>/edit", methods=["GET", "POST"])
@login_required
def edit_room(code):
    room = _owned_room(code)
    form = RoomForm()
    if request.method == "GET":
        form.name.data, form.description.data, form.is_private.data = room.name, room.description, room.is_private
    elif form.validate_on_submit():
        room.name = form.name.data.strip()
        room.description = (form.description.data or "").strip() or None
        room.is_private = bool(form.is_private.data)
        if request.form.get("clear_password") == "1":
            room.set_password(None)
        elif form.password.data:
            room.set_password(form.password.data.strip())
        db.session.commit()
        state.broadcast_room_update(room)
        flash("msg.room_updated", "success")
        return redirect(url_for("dashboard.room_management"))
    else:
        flash(first_error(form), "error")
    return render_template("dashboard_room_form.html", form=form, room=room)


@bp.route("/dashboard/rooms/<code>/toggle", methods=["POST"])
@login_required
def toggle_room(code):
    room = _owned_room(code)
    if room.is_open:
        from extensions import utcnow
        room.status, room.closed_at = "closed", utcnow()
        RoomParticipant.query.filter_by(room_id=room.id, is_active=True).update({"is_active": False})
        db.session.commit()
        state.close_room_channel(room)
        flash("msg.room_closed", "success")
    else:
        room.status, room.closed_at = "open", None
        participant = room_service.get_participant(room, current_user.id)
        if participant:
            participant.is_active = True
        else:
            db.session.add(RoomParticipant(room_id=room.id, user_id=current_user.id, role="owner", is_active=True))
        db.session.commit()
        flash("dashrooms.reopened", "success")
    return redirect(url_for("dashboard.room_management"))


@bp.route("/dashboard/rooms/<code>/delete", methods=["POST"])
@login_required
def delete_room(code):
    room = _owned_room(code)
    state.close_room_channel(room)
    room_service.delete_room(room)
    flash("msg.room_deleted", "success")
    return redirect(url_for("dashboard.room_management"))


@bp.route("/dashboard")
@login_required
def dashboard():
    memberships = (
        RoomParticipant.query.filter_by(user_id=current_user.id, is_active=True)
        .order_by(RoomParticipant.joined_at.desc())
        .limit(30)
        .all()
    )
    active_rooms = [m for m in memberships if m.room and m.room.is_open][:6]
    room_history = (
        RoomParticipant.query.filter_by(user_id=current_user.id)
        .order_by(RoomParticipant.joined_at.desc())
        .limit(8)
        .all()
    )
    history = WatchHistory.query.filter_by(user_id=current_user.id).order_by(WatchHistory.watched_at.desc()).limit(6).all()
    stats = {
        "rooms": RoomParticipant.query.filter_by(user_id=current_user.id).count(),
        "watched": WatchHistory.query.filter_by(user_id=current_user.id).count(),
    }
    return render_template(
        "dashboard.html",
        active_rooms=active_rooms,
        room_history=room_history,
        history=history,
        notifications=notification_service.recent(current_user.id, 8),
        stats=stats,
    )


@bp.route("/notifications/read", methods=["POST"])
@login_required
def mark_notifications_read():
    notification_service.mark_all_read(current_user.id)
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify(ok=True)
    flash("msg.notifications_read", "success")
    return redirect(safe_back_url("dashboard.dashboard"))


@bp.route("/notifications/delete", methods=["POST"])
@login_required
def delete_notifications():
    notification_service.delete_all(current_user.id)
    if request.headers.get("X-Requested-With") == "fetch":
        return jsonify(ok=True)
    flash("notif.deleted", "success")
    return redirect(safe_back_url("dashboard.dashboard"))


def _notification_query(view):
    query = Notification.query.filter_by(user_id=current_user.id)
    if view == "read":
        query = query.filter_by(is_read=True)
    elif view == "unread":
        query = query.filter_by(is_read=False)
    return query.order_by(Notification.created_at.desc(), Notification.id.desc())


@bp.route("/notifications")
@login_required
def notifications():
    view = request.args.get("view", "all")
    if view not in ("all", "read", "unread"):
        view = "all"
    page = _notification_query(view).paginate(page=request.args.get("page", 1, type=int), per_page=20, error_out=False)
    return render_template("notifications.html", page=page, view=view)


@bp.route("/notifications/panel")
@login_required
def notification_panel():
    view = request.args.get("view", "all")
    items = _notification_query(view).limit(20).all()
    return render_template("partials/_notification_items.html", items=items)


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    form = ProfileForm(obj=current_user)
    if form.validate_on_submit():
        current_user.display_name = (form.display_name.data or "").strip() or None
        current_user.bio = (form.bio.data or "").strip() or None
        avatar = request.files.get("avatar")
        if avatar and avatar.filename:
            try:
                stored = save_avatar_upload(avatar)
            except ValueError as exc:
                flash(str(exc.args[0]), "error")
                return redirect(url_for("dashboard.profile"))
            delete_upload("avatars", current_user.avatar)
            current_user.avatar = stored
        db.session.commit()
        flash("msg.profile_saved", "success")
        return redirect(url_for("dashboard.profile"))
    elif request.method == "POST":
        flash(first_error(form), "error")
    stats = {
        "rooms": RoomParticipant.query.filter_by(user_id=current_user.id).count(),
        "watched": WatchHistory.query.filter_by(user_id=current_user.id).count(),
    }
    return render_template("profile.html", form=form, stats=stats)


@bp.route("/settings", methods=["GET", "POST"])
@login_required
def settings():
    account_form = AccountForm(prefix="acc", obj=current_user)
    password_form = PasswordForm(prefix="pwd")
    action = request.form.get("action")

    if action == "account":
        if account_form.validate_on_submit():
            current_user.email = account_form.email.data
            current_user.language = account_form.language.data or current_user.language
            db.session.commit()
            session["lang"] = current_user.language
            flash("msg.settings_saved", "success")
            response = redirect(url_for("dashboard.settings"))
            response.set_cookie(LANG_COOKIE, current_user.language, max_age=60 * 60 * 24 * 365, samesite="Lax")
            return response
        flash(first_error(account_form), "error")

    elif action == "password":
        if rate_limited("password_change", limit=5, window_seconds=900, identity=str(current_user.id)):
            flash("err.rate_limited", "error")
        elif password_form.validate_on_submit():
            if not current_user.check_password(password_form.current_password.data):
                flash("err.current_password_wrong", "error")
            else:
                current_user.set_password(password_form.new_password.data)
                db.session.commit()
                flash("msg.password_changed", "success")
                return redirect(url_for("dashboard.settings"))
        else:
            flash(first_error(password_form), "error")

    return render_template("settings.html", account_form=account_form, password_form=password_form)


@bp.route("/history")
@login_required
def history():
    items = WatchHistory.query.filter_by(user_id=current_user.id).order_by(WatchHistory.watched_at.desc()).limit(100).all()
    room_codes = {h.room_code for h in items if h.room_code}
    open_rooms = {r.code for r in WatchRoom.query.filter(WatchRoom.code.in_(room_codes), WatchRoom.status == "open").all()} if room_codes else set()
    return render_template("history.html", items=items, open_rooms=open_rooms)


@bp.route("/history/clear", methods=["POST"])
@login_required
def clear_history():
    WatchHistory.query.filter_by(user_id=current_user.id).delete()
    db.session.commit()
    flash("msg.history_cleared", "success")
    return redirect(url_for("dashboard.history"))
