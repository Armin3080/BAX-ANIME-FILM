"""Registration, login and logout."""
from __future__ import annotations

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func

from extensions import db, utcnow
from forms import LoginForm, RegisterForm, first_error
from i18n import current_lang
from models import SiteSetting, User
from services import notification_service
from services.security import is_safe_next, rate_limited

bp = Blueprint("auth", __name__)


@bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.dashboard"))
    form = LoginForm()
    if form.validate_on_submit():
        if rate_limited("login", limit=10, window_seconds=300):
            flash("err.rate_limited", "error")
        else:
            identifier = form.identifier.data.strip().lower()
            user = User.query.filter(
                (func.lower(User.username) == identifier) | (func.lower(User.email) == identifier)
            ).first()
            if user is None or not user.check_password(form.password.data):
                flash("err.invalid_credentials", "error")
            elif user.is_banned:
                flash("err.account_banned", "error")
            else:
                login_user(user, remember=bool(form.remember.data))
                session.permanent = True
                session["lang"] = user.language or current_lang()
                user.last_login_at = utcnow()
                db.session.commit()
                flash("msg.welcome_back", "success")
                next_url = request.args.get("next")
                return redirect(next_url if is_safe_next(next_url) else url_for("dashboard.dashboard"))
    elif request.method == "POST":
        flash(first_error(form), "error")
    return render_template("login.html", form=form)


@bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("dashboard.dashboard"))
    registration_open = SiteSetting.get("allow_registration", "1") == "1"
    form = RegisterForm()
    if not registration_open:
        return render_template("register.html", form=form, closed=True)
    if form.validate_on_submit():
        if rate_limited("register", limit=5, window_seconds=3600):
            flash("err.rate_limited", "error")
        else:
            user = User(
                username=form.username.data,
                email=form.email.data,
                display_name=(form.display_name.data or "").strip() or None,
                language=current_lang(),
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            notification_service.notify(user.id, "notif.welcome_title", "notif.welcome_body", link=url_for("rooms.listing"))
            login_user(user)
            session.permanent = True
            session["lang"] = user.language
            flash("msg.registered", "success")
            return redirect(url_for("dashboard.dashboard"))
    elif request.method == "POST":
        flash(first_error(form), "error")
    return render_template("register.html", form=form, closed=False)


@bp.route("/logout", methods=["POST"])
@login_required
def logout():
    logout_user()
    flash("msg.logged_out", "info")
    return redirect(url_for("main.index"))
