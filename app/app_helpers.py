"""Filtres Jinja, variables globales de templates et gestion des erreurs."""
import os
import re
from datetime import datetime
from urllib.parse import quote

from flask import current_app, g, render_template, request, session, url_for
from markupsafe import Markup, escape

from . import payments, services as sv
from .db import get_settings, q
from .security import csrf_token


def img_url(path, label="", thumb=False):
    """URL d'une image : téléversée, externe (https) ou placeholder généré."""
    if path and re.fullmatch(r"uploads/[0-9a-f]{16}\.webp", path):
        name = f"uploads/t_{os.path.basename(path)}" if thumb else path
        return url_for("static", filename=name)
    if path and path.startswith("https://"):
        return path
    label = re.sub(r"[/\\?#%]", " ", label or "R&S Boutiques").strip() or "R&S Boutiques"
    return url_for("shop.placeholder", label=label[:40])


def static_v(filename):
    full = os.path.join(current_app.static_folder, filename)
    try:
        v = int(os.path.getmtime(full))
    except OSError:
        v = 0
    return url_for("static", filename=filename, v=v)


def paragraphs(text):
    parts = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    return Markup("".join(f"<p>{escape(p).replace(chr(10), Markup('<br>'))}</p>" for p in parts))


def fmt_date(value, with_time=True):
    try:
        d = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return value or ""
    return d.strftime("%d/%m/%Y %H:%M" if with_time else "%d/%m/%Y")


def register(app):
    app.jinja_env.filters.update(money=sv.money, paragraphs=paragraphs, fmt_date=fmt_date)
    app.jinja_env.globals.update(img=img_url, static_v=static_v, csrf_token=csrf_token,
                                 STATUSES=sv.STATUSES, STATUS_LABEL=sv.STATUS_LABEL,
                                 PAYMENT_STATUS=sv.PAYMENT_STATUS, quote=quote)

    @app.context_processor
    def inject_year():
        return {"now_year": datetime.now().year}

    @app.context_processor
    def inject():
        s = get_settings()
        if request.path.startswith("/admin"):
            return {"site": s}
        return {
            "site": s,
            "cart_count": sv.cart_count(),
            "nav_categories": q("SELECT name, slug FROM categories WHERE active = 1 ORDER BY position, id"),
            "customer_name": session.get("customer_name"),
            "wa_float": sv.wa_link("Bonjour, j'ai une question."),
            "wa_enabled": bool(sv.wa_digits()),
            "base_url": current_app.config["SITE_URL"] or request.url_root.rstrip("/"),
        }

    @app.errorhandler(400)
    def bad_request(e):
        return render_template("error.html", code=400, title="Requête invalide",
                               message=getattr(e, "description", "")), 400

    @app.errorhandler(404)
    def not_found(e):
        return render_template("error.html", code=404, title="Page introuvable",
                               message="Cette page n'existe pas ou n'est plus disponible."), 404

    @app.errorhandler(413)
    def too_large(e):
        return render_template("error.html", code=413, title="Fichier trop volumineux",
                               message="Le fichier envoyé dépasse la taille autorisée (12 Mo)."), 413

    @app.errorhandler(429)
    def too_many(e):
        return render_template("error.html", code=429, title="Trop de requêtes",
                               message="Veuillez patienter quelques instants avant de réessayer."), 429

    @app.errorhandler(500)
    def server_error(e):
        return render_template("error.html", code=500, title="Erreur du serveur",
                               message="Une erreur est survenue. Réessayez dans un instant."), 500
