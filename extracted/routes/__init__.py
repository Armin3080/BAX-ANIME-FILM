"""Flask blueprints. ``register_blueprints`` is called from app.py."""
from routes.admin import bp as admin_bp
from routes.anime import bp as anime_bp
from routes.auth import bp as auth_bp
from routes.dashboard import bp as dashboard_bp
from routes.main import bp as main_bp
from routes.movies import bp as movies_bp
from routes.rooms import bp as rooms_bp


def register_blueprints(app) -> None:
    for blueprint in (main_bp, auth_bp, dashboard_bp, movies_bp, rooms_bp, anime_bp, admin_bp):
        app.register_blueprint(blueprint)
