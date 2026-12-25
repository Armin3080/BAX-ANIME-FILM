"""Flask-WTF forms. Validation messages are translation keys, translated at render time."""
from __future__ import annotations

from flask_login import current_user
from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from sqlalchemy import func
from wtforms import (
    BooleanField,
    FloatField,
    IntegerField,
    PasswordField,
    SelectField,
    StringField,
    TextAreaField,
)
from wtforms.validators import DataRequired, EqualTo, Length, NumberRange, Optional, ValidationError

from models import Movie, User
from services.security import USERNAME_RE, is_strong_password, is_valid_email, is_valid_http_url


def first_error(form) -> str:
    for field in form._fields.values():
        if field.errors:
            return field.errors[0]
    return "err.invalid_form"


class LoginForm(FlaskForm):
    identifier = StringField("form.username_or_email", validators=[DataRequired(message="err.required"), Length(max=120, message="err.too_long")])
    password = PasswordField("form.password", validators=[DataRequired(message="err.required"), Length(max=128, message="err.too_long")])
    remember = BooleanField("form.remember_me")


class RegisterForm(FlaskForm):
    username = StringField("form.username", validators=[DataRequired(message="err.required"), Length(min=3, max=30, message="err.username_length")])
    email = StringField("form.email", validators=[DataRequired(message="err.required"), Length(max=120, message="err.too_long")])
    display_name = StringField("form.display_name", validators=[Optional(), Length(max=80, message="err.too_long")])
    password = PasswordField("form.password", validators=[DataRequired(message="err.required"), Length(min=8, max=128, message="err.password_short")])
    confirm = PasswordField("form.confirm_password", validators=[DataRequired(message="err.required"), EqualTo("password", message="err.password_mismatch")])

    def validate_username(self, field):
        if not USERNAME_RE.match(field.data or ""):
            raise ValidationError("err.username_chars")
        if User.query.filter(func.lower(User.username) == field.data.lower()).first():
            raise ValidationError("err.username_taken")

    def validate_email(self, field):
        value = (field.data or "").strip().lower()
        field.data = value
        if not is_valid_email(value):
            raise ValidationError("err.email_invalid")
        if User.query.filter(func.lower(User.email) == value).first():
            raise ValidationError("err.email_taken")

    def validate_password(self, field):
        if not is_strong_password(field.data or ""):
            raise ValidationError("err.password_weak")


class ProfileForm(FlaskForm):
    display_name = StringField("form.display_name", validators=[Optional(), Length(max=80, message="err.too_long")])
    bio = TextAreaField("form.bio", validators=[Optional(), Length(max=300, message="err.too_long")])


class AccountForm(FlaskForm):
    email = StringField("form.email", validators=[DataRequired(message="err.required"), Length(max=120, message="err.too_long")])
    language = SelectField("form.language", choices=[("fa", "فارسی"), ("en", "English")])

    def validate_email(self, field):
        value = (field.data or "").strip().lower()
        field.data = value
        if not is_valid_email(value):
            raise ValidationError("err.email_invalid")
        clash = User.query.filter(func.lower(User.email) == value, User.id != current_user.id).first()
        if clash:
            raise ValidationError("err.email_taken")


class PasswordForm(FlaskForm):
    current_password = PasswordField("form.current_password", validators=[DataRequired(message="err.required")])
    new_password = PasswordField("form.new_password", validators=[DataRequired(message="err.required"), Length(min=8, max=128, message="err.password_short")])
    confirm_password = PasswordField("form.confirm_password", validators=[DataRequired(message="err.required"), EqualTo("new_password", message="err.password_mismatch")])

    def validate_new_password(self, field):
        if not is_strong_password(field.data or ""):
            raise ValidationError("err.password_weak")


class ContactForm(FlaskForm):
    name = StringField("form.name", validators=[DataRequired(message="err.required"), Length(max=80, message="err.too_long")])
    email = StringField("form.email", validators=[DataRequired(message="err.required"), Length(max=120, message="err.too_long")])
    subject = StringField("form.subject", validators=[DataRequired(message="err.required"), Length(max=120, message="err.too_long")])
    message = TextAreaField("form.message", validators=[DataRequired(message="err.required"), Length(min=10, max=2000, message="err.message_length")])

    def validate_email(self, field):
        value = (field.data or "").strip()
        field.data = value
        if not is_valid_email(value):
            raise ValidationError("err.email_invalid")


class RoomForm(FlaskForm):
    name = StringField("form.room_name", validators=[DataRequired(message="err.room_name_required"), Length(max=120, message="err.too_long")])
    description = TextAreaField("form.description", validators=[Optional(), Length(max=500, message="err.too_long")])
    is_private = BooleanField("form.private_room")
    password = StringField("form.room_password", validators=[Optional(), Length(max=64, message="err.too_long")])


class MovieForm(FlaskForm):
    title = StringField("form.title", validators=[DataRequired(message="err.required"), Length(max=200, message="err.too_long")])
    title_fa = StringField("form.title_fa", validators=[Optional(), Length(max=200, message="err.too_long")])
    year = IntegerField("form.year", validators=[Optional(), NumberRange(min=1880, max=2100, message="err.invalid_number")])
    genres = StringField("form.genres", validators=[Optional(), Length(max=200, message="err.too_long")])
    rating = FloatField("form.rating", validators=[Optional(), NumberRange(min=0, max=10, message="err.invalid_number")])
    duration_minutes = IntegerField("form.duration", validators=[Optional(), NumberRange(min=0, max=1000, message="err.invalid_number")])
    director = StringField("form.director", validators=[Optional(), Length(max=120, message="err.too_long")])
    synopsis = TextAreaField("form.synopsis", validators=[Optional(), Length(max=3000, message="err.too_long")])
    synopsis_fa = TextAreaField("form.synopsis_fa", validators=[Optional(), Length(max=3000, message="err.too_long")])
    poster_url = StringField("form.poster_url", validators=[Optional(), Length(max=500, message="err.too_long")])
    backdrop_url = StringField("form.backdrop_url", validators=[Optional(), Length(max=500, message="err.too_long")])
    video_url = StringField("form.video_url", validators=[Optional(), Length(max=500, message="err.too_long")])
    color_a = StringField("form.color_a", validators=[Optional(), Length(max=7, message="err.too_long")])
    color_b = StringField("form.color_b", validators=[Optional(), Length(max=7, message="err.too_long")])
    is_featured = BooleanField("form.featured")
    is_published = BooleanField("form.published")

    def validate_poster_url(self, field):
        if field.data and not is_valid_http_url(field.data):
            raise ValidationError("err.url_invalid")

    def validate_backdrop_url(self, field):
        if field.data and not is_valid_http_url(field.data):
            raise ValidationError("err.url_invalid")

    def validate_video_url(self, field):
        if field.data:
            from services.security import validate_video_url

            try:
                validate_video_url(field.data)
            except ValueError as exc:
                raise ValidationError(str(exc.args[0])) from exc


class SiteSettingsForm(FlaskForm):
    site_name = StringField("form.site_name", validators=[DataRequired(message="err.required"), Length(max=40, message="err.too_long")])
    announcement = StringField("form.announcement", validators=[Optional(), Length(max=300, message="err.too_long")])
    allow_registration = BooleanField("form.allow_registration")
    max_room_participants = IntegerField("form.max_participants", validators=[DataRequired(message="err.required"), NumberRange(min=2, max=200, message="err.invalid_number")])
    social_x = StringField("form.social_x", validators=[Optional(), Length(max=300, message="err.too_long")])
    social_instagram = StringField("form.social_instagram", validators=[Optional(), Length(max=300, message="err.too_long")])
    social_telegram = StringField("form.social_telegram", validators=[Optional(), Length(max=300, message="err.too_long")])
    social_github = StringField("form.social_github", validators=[Optional(), Length(max=300, message="err.too_long")])
    hero_image = FileField("form.hero_image", validators=[FileAllowed(["png", "jpg", "jpeg", "webp", "gif"], "err.image_format")])
    hero_remove = BooleanField("form.hero_remove")
    hero_overlay = IntegerField("form.hero_overlay", validators=[Optional(), NumberRange(min=0, max=100, message="err.invalid_number")])
    animeverse_button = BooleanField("form.animeverse_button")
    animeverse_apk_url = StringField("form.animeverse_apk_url", validators=[Optional(), Length(max=300, message="err.too_long")])
    animeverse_github_url = StringField("form.animeverse_github_url", validators=[Optional(), Length(max=300, message="err.too_long")])

    def validate_animeverse_apk_url(self, field):
        self._check_url(field)

    def validate_animeverse_github_url(self, field):
        self._check_url(field)

    def validate_social_x(self, field):
        self._check_url(field)

    def validate_social_instagram(self, field):
        self._check_url(field)

    def validate_social_telegram(self, field):
        self._check_url(field)

    def validate_social_github(self, field):
        self._check_url(field)

    @staticmethod
    def _check_url(field):
        if field.data and not is_valid_http_url(field.data):
            raise ValidationError("err.url_invalid")


class AdminMessageForm(FlaskForm):
    target = SelectField(
        "admin.msg_target",
        choices=[("all", "admin.msg_target_all"), ("user", "admin.msg_target_user")],
        default="all",
    )
    username = StringField("admin.msg_username", validators=[Optional(), Length(max=80, message="err.too_long")])
    kind = SelectField(
        "admin.msg_type",
        choices=[
            ("info", "admin.msg_type_info"),
            ("success", "admin.msg_type_success"),
            ("warning", "admin.msg_type_warning"),
            ("announcement", "admin.msg_type_announcement"),
        ],
        default="info",
    )
    title = StringField("admin.msg_title", validators=[DataRequired(message="err.required"), Length(max=200, message="err.too_long")])
    body = TextAreaField("admin.msg_body", validators=[Optional(), Length(max=500, message="err.too_long")])
    link = StringField("admin.msg_link", validators=[Optional(), Length(max=300, message="err.too_long")])

    def validate_username(self, field):
        if self.target.data == "user" and not (field.data or "").strip():
            raise ValidationError("err.required")

    def validate_link(self, field):
        value = (field.data or "").strip()
        if not value:
            return
        if value.startswith("/") and not value.startswith("//"):
            return
        if not is_valid_http_url(value):
            raise ValidationError("err.url_invalid")
