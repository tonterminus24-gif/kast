import os
import secrets
import shutil
from datetime import timedelta

from flask import Flask, session

from . import app_helpers, security
from .db import close_db, init_db


def _secret_key(app, folder):
    """Clé de session : variable d'environnement, sinon fichier privé généré une fois."""
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    path = os.path.join(folder, "secret_key")
    if not os.path.exists(path):
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(secrets.token_hex(32))
    with open(path) as fh:
        return fh.read().strip()


def _link_uploads(app, data_dir):
    """Place les photos téléversées sur le disque persistant (DATA_DIR/uploads)."""
    target = os.path.join(data_dir, "uploads")
    os.makedirs(target, exist_ok=True)
    link = os.path.join(app.static_folder, "uploads")
    if os.path.islink(link):
        if os.readlink(link) == target:
            return
        os.remove(link)
    elif os.path.isdir(link):
        for name in os.listdir(link):
            if name != ".gitkeep":
                shutil.move(os.path.join(link, name), os.path.join(target, name))
        shutil.rmtree(link)
    os.symlink(target, link)


def _bootstrap(app):
    """Premier démarrage sans terminal : compte admin (ADMIN_EMAIL/ADMIN_PASSWORD) et démo (SEED_DEMO=1)."""
    from .db import get_db, get_settings, now_iso, set_setting
    from .seed import seed_demo, seed_media
    email = os.environ.get("ADMIN_EMAIL", "").strip().lower()
    password = os.environ.get("ADMIN_PASSWORD", "")
    with app.app_context():
        db = get_db()
        if email and password and not db.execute("SELECT 1 FROM admins LIMIT 1").fetchone():
            if security.EMAIL_RE.match(email) and len(password) >= 10:
                db.execute("INSERT INTO admins(email, password_hash, created_at) VALUES (?,?,?)",
                           (email, security.hash_password(password), now_iso()))
                db.commit()
                app.logger.warning("Compte administrateur créé pour %s. Supprimez ADMIN_PASSWORD de l'environnement.", email)
            else:
                app.logger.error("ADMIN_EMAIL invalide ou ADMIN_PASSWORD < 10 caractères : compte non créé.")
        st = get_settings()
        # Démo : créée une seule fois (SEED_DEMO=1 la force ; sinon automatique au tout premier démarrage
        # tant que le mode démonstration est actif). Le drapeau évite qu'elle ne réapparaisse après suppression.
        if os.environ.get("SEED_DEMO") == "1" or (st.get("demo_mode") == "1" and st.get("demo_seeded") != "1"):
            seed_demo()
            set_setting("demo_seeded", "1")
        # Tant que le mode démonstration est actif, complète les produits provisoires sans photo
        # (idempotent : n'écrase rien ; désactivé après « Supprimer les données provisoires »).
        if get_settings().get("demo_mode") == "1":
            seed_media()


def create_app(test_config=None):
    app = Flask(__name__, instance_relative_config=True)
    data_dir = os.environ.get("DATA_DIR", "")
    state_dir = data_dir or app.instance_path
    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(state_dir, exist_ok=True)
    app.config.update(
        DATABASE=os.environ.get("DATABASE_PATH") or os.path.join(state_dir, "rs_boutiques.sqlite3"),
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
    app.config["SECRET_KEY"] = app.config.get("SECRET_KEY") or _secret_key(app, state_dir)
    if data_dir and not test_config:
        _link_uploads(app, data_dir)
    if os.environ.get("TRUST_PROXY") == "1":  # derrière le proxy HTTPS de l'hébergeur
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    init_db(app)
    app.teardown_appcontext(close_db)
    app.before_request(security.check_csrf)
    app.after_request(security.add_security_headers)
    app_helpers.register(app)

    from . import account, admin, shop
    app.register_blueprint(shop.bp)
    app.register_blueprint(account.bp)
    app.register_blueprint(admin.bp)
    if not test_config:
        _bootstrap(app)
    return app
