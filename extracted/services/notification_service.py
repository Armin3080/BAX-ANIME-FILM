"""In-app notifications: welcome messages, room invitations, contact-form alerts."""
from __future__ import annotations

from flask import url_for

from extensions import db
from models import Notification, User, WatchRoom
from models.user import ROLE_ADMIN


def notify(user_id: int, title: str, body: str | None = None, link: str | None = None, param: str | None = None) -> None:
    db.session.add(Notification(user_id=user_id, title=title, body=body, link=link, param=(param or "")[:300] or None))
    db.session.commit()


def notify_admins(title: str, body: str | None = None, link: str | None = None, param: str | None = None) -> None:
    for admin in User.query.filter_by(role=ROLE_ADMIN).all():
        db.session.add(Notification(user_id=admin.id, title=title, body=body, link=link, param=(param or "")[:300] or None))
    db.session.commit()


MESSAGE_KINDS = ("info", "success", "warning", "announcement")


def broadcast(user_ids: list[int], title: str, body: str | None = None, link: str | None = None, kind: str = "info") -> int:
    """Send one admin message to every listed user. Returns how many notifications were created."""
    kind = kind if kind in MESSAGE_KINDS else "info"
    rows = [
        Notification(user_id=uid, title=title[:200], body=(body or None), link=(link or None), kind=kind)
        for uid in user_ids
    ]
    db.session.add_all(rows)
    db.session.commit()
    return len(rows)


def invite_user(room: WatchRoom, inviter: User, target: User) -> None:
    link = url_for("rooms.invite", token=room.invite_token, _external=True)
    notify(
        target.id,
        "notif.invite_title",
        "notif.invite_body",
        link=link,
        param=f"{inviter.name} · {room.name}",
    )


def unread_count(user_id: int) -> int:
    return Notification.query.filter_by(user_id=user_id, is_read=False).count()


def recent(user_id: int, limit: int = 8) -> list[Notification]:
    return Notification.query.filter_by(user_id=user_id).order_by(Notification.created_at.desc()).limit(limit).all()


def mark_all_read(user_id: int) -> None:
    Notification.query.filter_by(user_id=user_id, is_read=False).update({"is_read": True})
    db.session.commit()


def delete_all(user_id: int) -> None:
    Notification.query.filter_by(user_id=user_id).delete()
    db.session.commit()
