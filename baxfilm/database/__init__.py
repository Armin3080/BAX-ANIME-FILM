"""Database bootstrap: create tables, apply safe additive upgrades, and seed defaults.

The SQLite file lives in this folder (database/bozfilm.db) unless DATABASE_URL is set.
"""
from __future__ import annotations

import logging

from flask import current_app
from sqlalchemy import inspect, text

from extensions import db
from models import SiteSetting, User  # noqa: F401 — register tables on metadata
from models.user import ROLE_ADMIN

log = logging.getLogger("bozfilm.database")


def _add_missing_columns() -> None:
    """Additive upgrade: add nullable columns that exist in the models but not in the DB.

    Adding NOT NULL columns to existing tables needs a manual migration and is only logged.
    """
    inspector = inspect(db.engine)
    existing_tables = set(inspector.get_table_names())
    for table in db.metadata.sorted_tables:
        if table.name not in existing_tables:
            continue
        existing_cols = {col["name"] for col in inspector.get_columns(table.name)}
        for column in table.columns:
            if column.name in existing_cols or column.primary_key:
                continue
            if not column.nullable:
                log.warning("Skipping NOT NULL column %s.%s - manual migration required", table.name, column.name)
                continue
            col_type = column.type.compile(dialect=db.engine.dialect)
            with db.engine.begin() as conn:
                conn.execute(text(f'ALTER TABLE "{table.name}" ADD COLUMN "{column.name}" {col_type}'))
            log.info("Added column %s.%s", table.name, column.name)


def _ensure_site_defaults() -> None:
    existing = {row.key for row in SiteSetting.query.all()}
    for key, value in SiteSetting.DEFAULTS.items():
        if key not in existing:
            db.session.add(SiteSetting(key=key, value=value))


def _ensure_admin() -> None:
    if User.query.filter_by(role=ROLE_ADMIN).first() is not None:
        return
    cfg = current_app.config
    user = User.query.filter(
        (User.username == cfg["DEFAULT_ADMIN_USERNAME"]) | (User.email == cfg["DEFAULT_ADMIN_EMAIL"])
    ).first()
    if user is None:
        user = User(
            username=cfg["DEFAULT_ADMIN_USERNAME"],
            email=cfg["DEFAULT_ADMIN_EMAIL"].lower(),
            display_name="Administrator",
            language="en",
        )
        user.set_password(cfg["DEFAULT_ADMIN_PASSWORD"])
        db.session.add(user)
    user.role = ROLE_ADMIN
    log.warning("Administrator account ready: %s (change ADMIN_PASSWORD in .env)", user.username)


def init_database() -> None:
    """Idempotent startup routine. Safe to run on every boot."""
    db.create_all()
    _add_missing_columns()
    _ensure_site_defaults()
    _ensure_admin()
    from services.movie_service import seed_sample_movies

    seed_sample_movies()
    db.session.commit()
