import os
import secrets
from datetime import timedelta

from flask import Flask, session

from . import app_helpers, security
from .db import close_db, init_db


def _secret_key(app):
    """Clé de session : variable d'environnement, sinon fichier privé généré une fois."""
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = os.path.join(app.instance_path, "secret_key")
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32))
    with open(path) as fh:
        return fh.read().strip()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    os.makedirs(app.instance_path, exist_ok=True)
    app.config.update(
        DATABASE=os.environ.get("DATABASE_PATH") or os.path.join(app.instance_path, "rs_boutiques.sqlite3"),
        MAX_CONTENT_LENGTH=12 * 1024 * 1024,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("FORCE_HTTPS", "0") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=14),
        SITE_URL=os.environ.get("SITE_URL", "").rstrip("/"),
        UPLOAD_DIR=os.path.join(app.static_folder, "uploads"),
        SEND_FILE_MAX_AGE_DEFAULT=timedelta(days=30),
        JSON_AS_ASCII=False,
    )
    if test_config:
        app.config.update(test_config)
    app.config["SECRET_KEY"] = app.config.get("SECRET_KEY") or _secret_key(app)

    init_db(app)
    app.teardown_appcontext(close_db)
    app.before_request(security.check_csrf)
    app.after_request(security.add_security_headers)
    app_helpers.register(app)

    from . import account, admin, shop
    app.register_blueprint(shop.bp)
    app.register_blueprint(account.bp)
    app.register_blueprint(admin.bp)
    return app
