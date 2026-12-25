"""Watch rooms: listing, creation, joining (code or invitation link), the room page,
and host actions (video source, invitations, moderation, ownership, closing).

Actions answer with JSON when requested via fetch (X-Requested-With: fetch) and
with a redirect + flash message for ordinary form posts.
"""
from __future__ import annotations

import urllib.error

from flask import Blueprint, abort, current_app, flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy import func

from extensions import db
from forms import RoomForm, first_error
from i18n import t
from models import RoomEpisode, RoomParticipant, User, WatchRoom
from models.room import ROLE_MODERATOR, ROLE_OWNER
from services import episode_service, notification_service, room_service
from services.room_service import RoomError
from services.security import (
    rate_limited,
    save_subtitle_upload,
    save_video_upload,
    validate_video_url,
    wants_json,
)
from sockets import state

bp = Blueprint("rooms", __name__)


def _respond(ok: bool, key: str, redirect_to: str, **extra):
    if wants_json():
        payload = {"ok": ok, "message": t(key.split("|", 1)[0]), **extra}
        return jsonify(payload), (200 if ok else 400)
    flash(key, "success" if ok else "error")
    return redirect(redirect_to)


def _room_or_404(code: str) -> WatchRoom:
    room = WatchRoom.query.filter_by(code=(code or "").strip().upper()).first()
    if room is None:
        abort(404)
    return room


def _require_member(room: WatchRoom) -> None:
    if room_service.role_of(room, current_user) is None:
        abort(403)


def _require_controller(room: WatchRoom) -> None:
    if not room_service.can_control(room, current_user):
        abort(403)


def _require_owner(room: WatchRoom) -> None:
    if not room_service.is_owner(room, current_user):
        abort(403)


def _room_url(code: str) -> str:
    return url_for("rooms.room", code=code)


@bp.route("/rooms")
@login_required
def listing():
    if request.args.get("create") == "1":
        return redirect(url_for("rooms.wizard_page"))
    public_rooms = (
        WatchRoom.query.filter_by(is_private=False, status="open").order_by(WatchRoom.created_at.desc()).limit(40).all()
    )
    my_rooms = [
        p.room
        for p in RoomParticipant.query.filter_by(user_id=current_user.id, is_active=True).all()
        if p.room is not None and p.room.is_open
    ]
    return render_template(
        "rooms.html",
        public_rooms=public_rooms,
        my_rooms=my_rooms,
        form=RoomForm(),
        prefill_code=(request.args.get("code") or "").upper()[:12],
    )


@bp.route("/rooms/create", methods=["POST"])
@login_required
def create():
    form = RoomForm()
    if not form.validate_on_submit():
        flash(first_error(form), "error")
        return redirect(url_for("rooms.wizard_page"))
    if rate_limited("room_create", limit=10, window_seconds=3600, identity=f"user{current_user.id}"):
        flash("err.rate_limited", "error")
        return redirect(url_for("rooms.listing"))
    try:
        room = room_service.create_room(
            current_user,
            form.name.data,
            form.description.data,
            bool(form.is_private.data),
            form.password.data,
        )
    except RoomError as exc:
        flash(exc.key, "error")
        return redirect(url_for("rooms.wizard_page"))
    flash("msg.room_created", "success")
    return redirect(_room_url(room.code))


@bp.route("/rooms/join", methods=["POST"])
@login_required
def join_by_code():
    code = (request.form.get("code") or "").strip().upper()
    password = request.form.get("password") or ""
    if not code:
        flash("err.room_code_required", "error")
        return redirect(url_for("rooms.listing"))
    if rate_limited("room_join", limit=30, window_seconds=300, identity=f"user{current_user.id}"):
        flash("err.rate_limited", "error")
        return redirect(url_for("rooms.listing"))
    room = WatchRoom.query.filter_by(code=code).first()
    if room is None:
        flash("err.room_not_found", "error")
        return redirect(url_for("rooms.listing"))
    try:
        room_service.join_room(room, current_user, password=password)
    except RoomError as exc:
        flash(exc.key, "error")
        return redirect(url_for("rooms.listing", code=code))
    flash("msg.joined", "success")
    return redirect(_room_url(room.code))


@bp.route("/invite/<token>")
@login_required
def invite(token: str):
    room = WatchRoom.query.filter_by(invite_token=token).first()
    if room is None:
        flash("err.invite_invalid", "error")
        return redirect(url_for("rooms.listing"))
    try:
        room_service.join_room(room, current_user, invite_token=token)
    except RoomError as exc:
        flash(exc.key, "error")
        return redirect(url_for("rooms.listing"))
    flash("msg.joined", "success")
    return redirect(_room_url(room.code))


@bp.route("/room/<code>")
@login_required
def room(code: str):
    room_obj = _room_or_404(code)
    if not room_obj.is_open:
        flash("err.room_closed", "error")
        return redirect(url_for("rooms.listing"))
    if room_service.role_of(room_obj, current_user) is None:
        flash("err.join_first", "warning")
        return redirect(url_for("rooms.listing", code=room_obj.code))
    room_service.record_history(current_user, room_obj)
    role = room_service.role_of(room_obj, current_user)
    controller = room_service.can_control(room_obj, current_user)
    owner = room_service.is_owner(room_obj, current_user)
    invite_url = url_for("rooms.invite", token=room_obj.invite_token)
    room_cfg = {
        "code": room_obj.code,
        "roomId": room_obj.id,
        "userId": current_user.id,
        "username": current_user.name,
        "isOwner": owner,
        "isController": controller,
        "role": role,
        "videoTitle": room_obj.video_title or "",
        "base": _room_url(room_obj.code),
        "inviteUrl": invite_url,
        "iceUrl": url_for("rooms.rtc_config"),
        "listUrl": url_for("rooms.listing"),
        "avatar": current_user.avatar_src,
        "defaultAvatar": url_for("static", filename="images/default-avatar.svg"),
        "episodes": episode_service.serialize_seasons(room_obj),
    }
    return render_template(
        "room.html",
        room=room_obj,
        role=role,
        is_controller=controller,
        is_owner=owner,
        invite_url=invite_url,
        room_cfg=room_cfg,
    )


@bp.route("/room/<code>/leave", methods=["POST"])
@login_required
def leave(code: str):
    room_obj = _room_or_404(code)
    result = room_service.leave_room(room_obj, current_user)
    if result == "closed":
        state.close_room_channel(room_obj)
    elif result != "noop":
        state.evict_user(room_obj.id, current_user.id, notify=False)
        state.announce(room_obj, "js.sys.left", current_user.name)
        state.broadcast_participants(room_obj)
        if result == "transferred":
            state.broadcast_room_update(room_obj)
    return _respond(True, "msg.left_room", url_for("rooms.listing"))


@bp.route("/room/<code>/video", methods=["POST"])
@login_required
def set_video(code: str):
    room_obj = _room_or_404(code)
    _require_controller(room_obj)
    back = _room_url(room_obj.code)
    video_type = request.form.get("video_type", "url")
    subtitle_url = room_obj.subtitle_url
    if request.form.get("clear_subtitle") == "1":
        subtitle_url = None
    subtitle_file = request.files.get("subtitle")
    try:
        if subtitle_file and subtitle_file.filename:
            stored_sub = save_subtitle_upload(subtitle_file)
            subtitle_url = url_for("movies.media_subtitles", filename=stored_sub)
        if video_type == "url":
            url = validate_video_url(request.form.get("video_url"))
            title = (request.form.get("video_title") or "").strip() or url.rsplit("/", 1)[-1].split("?")[0]
            video_url, final_type = url, "url"
        elif video_type == "upload":
            upload = request.files.get("video")
            if upload is None or not upload.filename:
                raise ValueError("err.file_required")
            stored, detected_title = save_video_upload(upload)
            video_url = url_for("movies.media_videos", filename=stored)
            title = (request.form.get("video_title") or "").strip() or detected_title
            final_type = "upload"
        elif video_type == "none":
            video_url, title, final_type = None, None, "none"
        else:
            raise ValueError("err.invalid_action")
    except ValueError as exc:
        return _respond(False, str(exc.args[0]), back)

    room_service.set_video(room_obj, final_type, video_url, title, subtitle_url)
    state.broadcast_room_update(room_obj)
    state.announce(room_obj, "js.sys.video_changed", current_user.name)
    return _respond(True, "msg.video_updated", back)


@bp.route("/room/<code>/settings", methods=["POST"])
@login_required
def update_settings(code: str):
    room_obj = _room_or_404(code)
    _require_owner(room_obj)
    back = _room_url(room_obj.code)
    name = (request.form.get("name") or "").strip()
    if not name:
        return _respond(False, "err.room_name_required", back)
    room_obj.name = name[:120]
    room_obj.description = (request.form.get("description") or "").strip()[:500] or None
    room_obj.is_private = request.form.get("is_private") == "1"
    if request.form.get("clear_password") == "1":
        room_obj.set_password(None)
    else:
        new_password = (request.form.get("password") or "").strip()
        if new_password:
            room_obj.set_password(new_password)
    db.session.commit()
    state.broadcast_room_update(room_obj)
    return _respond(True, "msg.room_updated", back)


@bp.route("/room/<code>/invite-link/reset", methods=["POST"])
@login_required
def reset_invite(code: str):
    room_obj = _room_or_404(code)
    _require_owner(room_obj)
    room_service.set_invite_token(room_obj)
    invite_url = url_for("rooms.invite", token=room_obj.invite_token)
    return _respond(True, "msg.invite_reset", _room_url(room_obj.code), invite_url=invite_url)


@bp.route("/room/<code>/invite", methods=["POST"])
@login_required
def invite_user(code: str):
    room_obj = _room_or_404(code)
    _require_controller(room_obj)
    back = _room_url(room_obj.code)
    username = (request.form.get("username") or "").strip()
    target = User.query.filter(func.lower(User.username) == username.lower()).first() if username else None
    if target is None or target.is_banned:
        return _respond(False, "err.user_not_found", back)
    if target.id == current_user.id:
        return _respond(False, "err.cannot_invite_self", back)
    existing = room_service.get_participant(room_obj, target.id)
    if existing is not None and existing.is_active:
        return _respond(False, "err.already_member", back)
    notification_service.invite_user(room_obj, current_user, target)
    return _respond(True, "msg.invite_sent", back)


@bp.route("/room/<code>/participants/<int:user_id>/kick", methods=["POST"])
@login_required
def kick(code: str, user_id: int):
    room_obj = _room_or_404(code)
    _require_controller(room_obj)
    back = _room_url(room_obj.code)
    target = room_service.get_participant(room_obj, user_id)
    if target is None or not target.is_active:
        return _respond(False, "err.participant_not_found", back)
    if target.role in (ROLE_OWNER, ROLE_MODERATOR) and not room_service.is_owner(room_obj, current_user):
        return _respond(False, "err.need_owner", back)
    target_name = target.user.name
    try:
        room_service.kick_participant(room_obj, user_id)
    except RoomError as exc:
        return _respond(False, exc.key, back)
    state.evict_user(room_obj.id, user_id, notify=True)
    state.announce(room_obj, "js.sys.kicked", target_name)
    state.broadcast_participants(room_obj)
    return _respond(True, "msg.participant_removed", back)


@bp.route("/room/<code>/participants/<int:user_id>/role", methods=["POST"])
@login_required
def set_role(code: str, user_id: int):
    room_obj = _room_or_404(code)
    _require_owner(room_obj)
    back = _room_url(room_obj.code)
    try:
        room_service.set_member_role(room_obj, user_id, request.form.get("role", ""))
    except RoomError as exc:
        return _respond(False, exc.key, back)
    state.broadcast_participants(room_obj)
    return _respond(True, "msg.role_updated", back)


@bp.route("/room/<code>/transfer", methods=["POST"])
@login_required
def transfer(code: str):
    room_obj = _room_or_404(code)
    _require_owner(room_obj)
    back = _room_url(room_obj.code)
    try:
        new_owner_id = int(request.form.get("user_id", "0"))
    except ValueError:
        new_owner_id = 0
    try:
        room_service.transfer_ownership(room_obj, new_owner_id)
    except RoomError as exc:
        return _respond(False, exc.key, back)
    new_owner = db.session.get(User, new_owner_id)
    state.broadcast_room_update(room_obj)
    state.broadcast_participants(room_obj)
    if new_owner is not None:
        state.announce(room_obj, "js.sys.transferred", new_owner.name)
    return _respond(True, "msg.ownership_transferred", back)


@bp.route("/room/<code>/close", methods=["POST"])
@login_required
def close(code: str):
    room_obj = _room_or_404(code)
    _require_owner(room_obj)
    room_service.close_room(room_obj)
    state.close_room_channel(room_obj)
    return _respond(True, "msg.room_closed", url_for("rooms.listing"))


@bp.route("/api/rtc-config")
@login_required
def rtc_config():
    return jsonify(iceServers=current_app.config["ICE_SERVERS"])


def _lookup(fn):
    """Run an external lookup and map failures to JSON responses."""
    if rate_limited("lookup", limit=120, window_seconds=300, identity=f"user{current_user.id}"):
        return jsonify(ok=False, message=t("err.rate_limited")), 429
    try:
        return jsonify(ok=True, data=fn())
    except ValueError as exc:
        key = str(exc.args[0]) if exc.args else ""
        return jsonify(ok=False, message=t(key if key.startswith("err.") else "err.lookup_failed")), 400
    except (urllib.error.URLError, TimeoutError, KeyError):
        return jsonify(ok=False, message=t("err.lookup_failed")), 502


@bp.route("/rooms/new")
@login_required
def wizard_page():
    anime_id = request.args.get("anime", type=int)
    return render_template(
        "rooms_new.html",
        anime_id=anime_id if anime_id and anime_id > 0 else None,
    )


@bp.route("/rooms/wizard", methods=["POST"])
@login_required
def wizard_create():
    payload = request.get_json(silent=True) or {}
    if rate_limited("room_create", limit=10, window_seconds=3600, identity=f"user{current_user.id}"):
        return jsonify(ok=False, message=t("err.rate_limited")), 429
    try:
        rows = episode_service.normalize_seasons(payload.get("seasons") or [])
        room = room_service.create_room(
            current_user,
            payload.get("name"),
            payload.get("description") or None,
            bool(payload.get("is_private")),
            payload.get("password") or None,
        )
    except RoomError as exc:
        return jsonify(ok=False, message=t(exc.key)), 400
    except ValueError as exc:
        return jsonify(ok=False, message=t(str(exc.args[0]))), 400
    episode_service.store_episodes(room, rows)
    episode_service.start_first(room, rows)
    return jsonify(ok=True, message=t("js.wizard.created"), redirect=_room_url(room.code))




@bp.route("/rooms/subtitle-upload", methods=["POST"])
@login_required
def upload_subtitle_temp():
    """Upload a subtitle before a room exists (wizard) or without binding to an episode."""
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
        current_app.logger.exception("subtitle temp upload failed: %s", exc)
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 400


@bp.route("/room/<code>/episodes/subtitle", methods=["POST"])
@login_required
def upload_episode_subtitle(code: str):
    """Upload a per-episode subtitle file. Returns a media URL (always WebVTT on disk)."""
    try:
        room_obj = _room_or_404(code)
        _require_controller(room_obj)
        fs = request.files.get("subtitle")
        if not fs or not getattr(fs, "filename", None):
            return jsonify(ok=False, message=t("err.file_required")), 400
        stored = save_subtitle_upload(fs)
        url = url_for("movies.media_subtitles", filename=stored)
        episode_id = request.form.get("episode_id", type=int)
        if episode_id:
            episode = RoomEpisode.query.filter_by(id=episode_id, room_id=room_obj.id).first()
            if episode is not None:
                old = episode.subtitle_url or ""
                if "/media/subtitles/" in old:
                    from services.security import delete_upload
                    delete_upload("subtitles", old.rsplit("/", 1)[-1].split("?", 1)[0])
                # Store same-origin path so later validation accepts it.
                episode.subtitle_url = url if url.startswith("/") else url
                # Prefer path form
                if url.startswith("http"):
                    from urllib.parse import urlparse
                    path = urlparse(url).path
                    if path.startswith("/media/subtitles/"):
                        episode.subtitle_url = path
                else:
                    episode.subtitle_url = url
                db.session.commit()
                activated = episode_service.sync_active_subtitle(room_obj)
                if activated:
                    state.broadcast_room_update(room_obj)
        # Always return path form for the client
        if url.startswith("http"):
            from urllib.parse import urlparse
            path = urlparse(url).path
            if path.startswith("/media/subtitles/"):
                url = path
        is_active = bool(episode_id and (room_obj.subtitle_url == url))
        return jsonify(ok=True, url=url, is_active=is_active, message=t("js.ep.sub_ready"))
    except ValueError as exc:
        key = str(exc.args[0]) if exc.args else "err.subtitle_invalid"
        return jsonify(ok=False, message=t(key)), 400
    except Exception as exc:
        current_app.logger.exception("episode subtitle upload failed: %s", exc)
        db.session.rollback()
        return jsonify(ok=False, message=t("err.subtitle_invalid")), 400


@bp.route("/room/<code>/episodes", methods=["POST"])
@login_required
def save_episodes(code: str):
    room_obj = _room_or_404(code)
    _require_controller(room_obj)
    try:
        rows = episode_service.normalize_seasons((request.get_json(silent=True) or {}).get("seasons"))
    except ValueError as exc:
        return jsonify(ok=False, message=t(str(exc.args[0]))), 400
    episode_service.store_episodes(room_obj, rows)
    if episode_service.sync_active_subtitle(room_obj):
        state.broadcast_room_update(room_obj)
    return jsonify(
        ok=True,
        message=t("js.ep.saved"),
        seasons=episode_service.serialize_seasons(room_obj),
        active_subtitle=room_obj.subtitle_url or "",
    )


@bp.route("/room/<code>/episodes/<int:episode_id>/play", methods=["POST"])
@login_required
def play_room_episode(code: str, episode_id: int):
    room_obj = _room_or_404(code)
    _require_controller(room_obj)
    episode = RoomEpisode.query.filter_by(id=episode_id, room_id=room_obj.id).first_or_404()
    payload = request.get_json(silent=True) or {}
    version = payload.get("version") or "main"
    try:
        episode_service.play_episode(room_obj, episode, version)
    except ValueError as exc:
        return jsonify(ok=False, message=t(str(exc.args[0]))), 400
    state.broadcast_room_update(room_obj)
    state.announce(room_obj, "js.sys.video_changed", current_user.name)
    return jsonify(
        ok=True,
        message=t("js.ep.played"),
        data={
            "video_url": room_obj.video_url or "",
            "video_type": room_obj.video_type,
            "subtitle_src": room_obj.subtitle_url or "",
            "video_title": room_obj.video_title or "",
            "episode_id": episode.id,
        },
    )
