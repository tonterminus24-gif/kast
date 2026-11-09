"""Sécurité : CSRF, limitation de débit, en-têtes HTTP, mots de passe, images."""
import hmac
import os
import re
import secrets
import time
import uuid
from collections import defaultdict, deque
from functools import wraps

from flask import abort, current_app, g, jsonify, redirect, request, session, url_for
from PIL import Image, ImageOps, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

# ----------------------------------------------------------------- CSRF

def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def check_csrf():
    """Vérifie le jeton sur toute requête qui modifie des données."""
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    sent = request.headers.get("X-CSRF-Token") or request.form.get("_csrf", "")
    expected = session.get("_csrf", "")
    if not expected or not hmac.compare_digest(sent, expected):
        abort(400, "Jeton de sécurité invalide. Rechargez la page et réessayez.")


# ------------------------------------------------------- Limitation de débit

_hits = defaultdict(deque)


def client_ip():
    return request.remote_addr or "?"


def rate_limited(key, limit, window):
    """True si `limit` appels ont déjà eu lieu pour `key` sur `window` secondes."""
    now = time.monotonic()
    bucket = _hits[key]
    while bucket and now - bucket[0] > window:
        bucket.popleft()
    if len(bucket) >= limit:
        return True
    bucket.append(now)
    return False


def rate_limit(name, limit, window):
    def deco(fn):
        @wraps(fn)
        def wrapper(*a, **kw):
            if current_app.config.get("TESTING_NO_LIMIT"):
                return fn(*a, **kw)
            if rate_limited(f"{name}:{client_ip()}", limit, window):
                if request.path.startswith("/api/"):
                    return jsonify(error="Trop de requêtes, réessayez dans un instant."), 429
                abort(429)
            return fn(*a, **kw)
        return wrapper
    return deco


def reset_rate_limits():
    _hits.clear()


# ------------------------------------------------------------ En-têtes HTTP

CSP = (
    "default-src 'self'; "
    "img-src 'self' data: https:; "
    "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
    "font-src 'self' https://fonts.gstatic.com; "
    "script-src 'self'; "
    "connect-src 'self'; "
    "frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)


def add_security_headers(resp):
    resp.headers.setdefault("Content-Security-Policy", CSP)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "DENY")
    resp.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    resp.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if current_app.config.get("SESSION_COOKIE_SECURE"):
        resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    if request.path.startswith(("/admin", "/compte", "/panier", "/commande", "/api")):
        resp.headers["Cache-Control"] = "no-store"
    return resp


# ------------------------------------------------------------ Authentification

def hash_password(pw):
    return generate_password_hash(pw)


def verify_password(hashed, pw):
    return check_password_hash(hashed, pw)


def admin_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not session.get("admin_id"):
            return redirect(url_for("admin.login", next=request.path))
        return fn(*a, **kw)
    return wrapper


def customer_required(fn):
    @wraps(fn)
    def wrapper(*a, **kw):
        if not session.get("customer_id"):
            return redirect(url_for("account.login", next=request.path))
        return fn(*a, **kw)
    return wrapper


def safe_next(target, default):
    """N'accepte que des chemins internes (évite les redirections ouvertes)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return default


# --------------------------------------------------------------- Validation

EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,255}\.[^@\s]{2,}$")
HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def clean(value, maxlen=200):
    return (value or "").replace("\x00", "").strip()[:maxlen]


def clean_phone(value):
    """Garde chiffres, +, espaces ; exige 8 à 15 chiffres."""
    v = re.sub(r"[^\d+ ]", "", value or "").strip()
    digits = re.sub(r"\D", "", v)
    return v if 8 <= len(digits) <= 15 else ""


def to_int(value, default=0, minimum=None, maximum=None):
    try:
        n = int(str(value).replace(" ", "").replace(" ", ""))
    except (TypeError, ValueError):
        return default
    if minimum is not None:
        n = max(minimum, n)
    if maximum is not None:
        n = min(maximum, n)
    return n


def slugify(text):
    import unicodedata
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    text = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    return text[:80] or "item"


# ------------------------------------------------------------- Images

ALLOWED_FORMATS = {"JPEG", "PNG", "WEBP", "GIF"}


def save_image(file_storage, max_side=1600, thumb_side=640):
    """Valide (contenu réel, pas l'extension), redimensionne et convertit en WebP.

    Retourne le chemin relatif à /static (ex. 'uploads/ab12.webp') ou None.
    """
    if not file_storage or not file_storage.filename:
        return None
    try:
        img = Image.open(file_storage.stream)
        if img.format not in ALLOWED_FORMATS:
            raise ValueError("format")
        img = ImageOps.exif_transpose(img)
        img.load()
    except (UnidentifiedImageError, ValueError, OSError, Image.DecompressionBombError):
        raise ValueError("Image invalide (formats acceptés : JPEG, PNG, WebP, GIF).")
    if img.mode not in ("RGB", "RGBA"):
        img = img.convert("RGBA" if "transparency" in img.info else "RGB")
    name = uuid.uuid4().hex[:16]
    folder = current_app.config["UPLOAD_DIR"]
    os.makedirs(folder, exist_ok=True)
    big = img.copy()
    big.thumbnail((max_side, max_side))
    big.save(os.path.join(folder, f"{name}.webp"), "WEBP", quality=82, method=4)
    small = img.copy()
    small.thumbnail((thumb_side, thumb_side))
    small.save(os.path.join(folder, f"t_{name}.webp"), "WEBP", quality=78, method=4)
    return f"uploads/{name}.webp"


def delete_image(path):
    """Supprime une image téléversée (et sa miniature). Ignore tout autre chemin."""
    if not path or not re.fullmatch(r"uploads/[0-9a-f]{16}\.webp", path):
        return
    folder = current_app.config["UPLOAD_DIR"]
    base = os.path.basename(path)
    for f in (base, f"t_{base}"):
        try:
            os.remove(os.path.join(folder, f))
        except OSError:
            pass
