import os

from flask import Flask
from flask_cors import CORS

from app.models.models import db
from app.routes.auth import auth_bp, bcrypt, login_manager
from app.routes.positions import positions_bp
from app.routes.sources import sources_bp
from app.services.seed import seed_global_sources


def create_app(config_class=None):
    app = Flask(__name__)

    if config_class:
        app.config.from_object(config_class)
    elif os.environ.get("FLASK_ENV") == "production":
        from config import ProdConfig
        app.config.from_object(ProdConfig)
    else:
        from config import DevConfig
        app.config.from_object(DevConfig)

    # extensions
    db.init_app(app)
    bcrypt.init_app(app)
    login_manager.init_app(app)
    allowed = [
        "http://localhost:5173",
        "https://phd-tracker-public.vercel.app",
        os.environ.get("FRONTEND_URL", ""),
    ]
    CORS(app, supports_credentials=True, origins=[u for u in allowed if u])

    # blueprints
    app.register_blueprint(auth_bp)
    app.register_blueprint(sources_bp)
    app.register_blueprint(positions_bp)

    # health check
    @app.route("/api/health")
    def health():
        return {"status": "ok"}, 200

    # create tables and seed on first run
    with app.app_context():
        db.create_all()
        n = seed_global_sources()
        if n:
            app.logger.info(f"Seeded {n} global sources")

    return app
