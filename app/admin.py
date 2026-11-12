"""Espace d'administration sécurisé."""
import re
from datetime import datetime, timedelta, timezone

from flask import (Blueprint, abort, flash, redirect, render_template, request, session, url_for)

from . import services as sv
from .db import execute, get_db, get_settings, now_iso, q, set_setting
from .security import (EMAIL_RE, HEX_RE, admin_required, clean, clean_phone, delete_image, hash_password,
                       rate_limit, safe_next, save_image, slugify, to_int, verify_password)

bp = Blueprint("admin", __name__, url_prefix="/admin")


def page(template, **ctx):
    return render_template(template, **ctx)


def unique_slug(table, base, exclude_id=None):
    base = slugify(base)
    slug, n = base, 2
    while q(f"SELECT 1 FROM {table} WHERE slug = ? AND id != ?", (slug, exclude_id or 0), one=True):
        slug, n = f"{base}-{n}", n + 1
    return slug


# ---------------------------------------------------------------- Connexion

@bp.route("/connexion", methods=["GET", "POST"])
@rate_limit("admin-login", 8, 600)
def login():
    error = ""
    if request.method == "POST":
        email = clean(request.form.get("email"), 120).lower()
        row = q("SELECT * FROM admins WHERE email = ?", (email,), one=True)
        ok = verify_password(row["password_hash"], request.form.get("password", "")) if row else False
        if not row:
            verify_password(hash_password("x"), "y")  # temps de réponse homogène
        if ok:
            session.clear()
            session.permanent = True
            session["admin_id"] = row["id"]
            session["admin_email"] = row["email"]
            return redirect(safe_next(request.args.get("next"), url_for("admin.dashboard")))
        error = "Identifiants incorrects."
    return page("admin/login.html", error=error)


@bp.route("/deconnexion", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("admin.login"))


@bp.route("/mot-de-passe", methods=["GET", "POST"])
@admin_required
def password():
    error = ""
    if request.method == "POST":
        row = q("SELECT * FROM admins WHERE id = ?", (session["admin_id"],), one=True)
        new = request.form.get("new", "")
        if not verify_password(row["password_hash"], request.form.get("current", "")):
            error = "Mot de passe actuel incorrect."
        elif len(new) < 10:
            error = "Le nouveau mot de passe doit contenir au moins 10 caractères."
        elif new != request.form.get("confirm", ""):
            error = "La confirmation ne correspond pas."
        else:
            execute("UPDATE admins SET password_hash = ? WHERE id = ?", (hash_password(new), row["id"]))
            flash("Mot de passe modifié.", "success")
            return redirect(url_for("admin.dashboard"))
    return page("admin/password.html", error=error)


# ----------------------------------------------------------- Tableau de bord

@bp.route("/")
@admin_required
def dashboard():
    base = "FROM orders WHERE status != 'cancelled' AND is_test = 0"
    revenue = q(f"SELECT COALESCE(SUM(total), 0) AS v {base}", one=True)["v"]
    paid = q(f"SELECT COALESCE(SUM(total), 0) AS v {base} AND payment_status = 'paid'", one=True)["v"]
    count = q(f"SELECT COUNT(*) AS v {base}", one=True)["v"]
    pending = q("SELECT COUNT(*) AS v FROM orders WHERE status = 'pending' AND is_test = 0", one=True)["v"]
    since = (datetime.now(timezone.utc) - timedelta(days=29)).date()
    by_day = {r["d"]: (r["t"], r["n"]) for r in q(
        f"SELECT substr(created_at, 1, 10) AS d, SUM(total) AS t, COUNT(*) AS n {base} "
        "AND substr(created_at, 1, 10) >= ? GROUP BY d", (since.isoformat(),))}
    series = []
    for i in range(30):
        d = since + timedelta(days=i)
        t, n = by_day.get(d.isoformat(), (0, 0))
        series.append({"label": d.strftime("%d/%m"), "total": t, "n": n})
    top = q("SELECT oi.name, SUM(oi.qty) AS qty, SUM(oi.qty * oi.unit_price) AS rev FROM order_items oi "
            "JOIN orders o ON o.id = oi.order_id WHERE o.status != 'cancelled' AND o.is_test = 0 "
            "GROUP BY oi.name ORDER BY qty DESC LIMIT 5")
    recent = q("SELECT * FROM orders ORDER BY id DESC LIMIT 6")
    low = q("SELECT id, name, stock FROM products WHERE active = 1 AND track_stock = 1 AND stock <= 3 "
            "ORDER BY stock LIMIT 6")
    s = get_settings()
    alerts = []
    if not sv.wa_digits():
        alerts.append(("Numéro WhatsApp non configuré : les boutons WhatsApp sont masqués.", "admin.settings"))
    if s["demo_mode"] == "1":
        alerts.append(("Mode démonstration actif : le site affiche des données provisoires.", "admin.settings"))
    if q("SELECT 1 FROM delivery_zones WHERE fee IS NULL AND active = 1", one=True):
        alerts.append(("Des zones de livraison ont des frais « à confirmer ».", "admin.crud"))
    return page("admin/dashboard.html", revenue=revenue, paid=paid, count=count, pending=pending,
                series=series, max_total=max((x["total"] for x in series), default=0) or 1, top=top,
                recent=recent, low=low, alerts=alerts)


# ------------------------------------------------------------------ Produits

def _product_form(existing=None):
    f = request.form
    errors = {}
    data = {
        "name": clean(f.get("name"), 150),
        "category_id": to_int(f.get("category_id"), 0) or None,
        "short_desc": clean(f.get("short_desc"), 300),
        "description": clean(f.get("description"), 6000),
        "price": to_int(f.get("price"), -1),
        "promo_price": to_int(f.get("promo_price"), 0) or None,
        "stock": to_int(f.get("stock"), 0, 0, 1_000_000),
        "track_stock": 1 if f.get("track_stock") else 0,
        "featured": 1 if f.get("featured") else 0,
        "is_new": 1 if f.get("is_new") else 0,
        "active": 1 if f.get("active") else 0,
        "variant_label": clean(f.get("variant_label"), 40),
        "variant_values": ",".join(v.strip() for v in clean(f.get("variant_values"), 400).split(",") if v.strip()),
    }
    if len(data["name"]) < 2:
        errors["name"] = "Nom requis."
    if data["price"] < 0:
        errors["price"] = "Prix invalide."
    if data["promo_price"] is not None and data["price"] >= 0 and data["promo_price"] >= data["price"]:
        errors["promo_price"] = "Le prix promo doit être inférieur au prix normal."
    if data["category_id"] and not q("SELECT 1 FROM categories WHERE id = ?", (data["category_id"],), one=True):
        data["category_id"] = None
    return data, errors


@bp.route("/produits")
@admin_required
def products():
    term = clean(request.args.get("q"), 60)
    like = "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"
    rows = q(sv.PRODUCT_SELECT + " WHERE (p.name LIKE ? ESCAPE '\\') ORDER BY p.id DESC", (like,))
    return page("admin/products.html", products=rows, term=term)


@bp.route("/produits/nouveau", methods=["GET", "POST"])
@bp.route("/produits/<int:pid>", methods=["GET", "POST"])
@admin_required
def product_edit(pid=None):
    p = q("SELECT * FROM products WHERE id = ?", (pid,), one=True) if pid else None
    if pid and not p:
        abort(404)
    errors, data = {}, dict(p) if p else {"track_stock": 1, "active": 1, "stock": 0}
    if request.method == "POST":
        data, errors = _product_form(p)
        files = [f for f in request.files.getlist("images") if f and f.filename]
        existing_imgs = q("SELECT * FROM product_images WHERE product_id = ?", (pid,)) if pid else []
        if len(files) + len(existing_imgs) > 10:
            errors["images"] = "10 photos maximum par produit."
        if not errors:
            db = get_db()
            if p:
                slug = p["slug"]
                db.execute("UPDATE products SET category_id=?, name=?, short_desc=?, description=?, price=?, "
                           "promo_price=?, stock=?, track_stock=?, featured=?, is_new=?, variant_label=?, "
                           "variant_values=?, active=?, placeholder=0 WHERE id=?",
                           (data["category_id"], data["name"], data["short_desc"], data["description"], data["price"],
                            data["promo_price"], data["stock"], data["track_stock"], data["featured"], data["is_new"],
                            data["variant_label"], data["variant_values"], data["active"], p["id"]))
                db.commit()
                new_id = p["id"]
            else:
                new_id = execute(
                    "INSERT INTO products(category_id, name, slug, short_desc, description, price, promo_price, stock,"
                    " track_stock, featured, is_new, variant_label, variant_values, active, created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (data["category_id"], data["name"], unique_slug("products", data["name"]), data["short_desc"],
                     data["description"], data["price"], data["promo_price"], data["stock"], data["track_stock"],
                     data["featured"], data["is_new"], data["variant_label"], data["variant_values"], data["active"],
                     now_iso()))
            for img_id in request.form.getlist("delete_image"):
                row = q("SELECT * FROM product_images WHERE id = ? AND product_id = ?", (to_int(img_id), new_id), one=True)
                if row:
                    delete_image(row["path"])
                    execute("DELETE FROM product_images WHERE id = ?", (row["id"],))
            pos = (q("SELECT COALESCE(MAX(position), 0) AS m FROM product_images WHERE product_id = ?",
                     (new_id,), one=True)["m"])
            for f in files:
                try:
                    path = save_image(f)
                except ValueError as e:
                    flash(f"{f.filename} : {e}", "error")
                    continue
                pos += 1
                execute("INSERT INTO product_images(product_id, path, position) VALUES (?,?,?)", (new_id, path, pos))
            flash("Produit enregistré.", "success")
            return redirect(url_for("admin.product_edit", pid=new_id))
    cats = q("SELECT id, name FROM categories ORDER BY position, id")
    imgs = q("SELECT * FROM product_images WHERE product_id = ? ORDER BY position, id", (pid,)) if pid else []
    return page("admin/product_form.html", p=p, data=data, errors=errors, cats=cats, imgs=imgs)


@bp.route("/produits/<int:pid>/supprimer", methods=["POST"])
@admin_required
def product_delete(pid):
    for row in q("SELECT path FROM product_images WHERE product_id = ?", (pid,)):
        delete_image(row["path"])
    execute("DELETE FROM products WHERE id = ?", (pid,))
    flash("Produit supprimé.", "success")
    return redirect(url_for("admin.products"))


# ------------------------------------------------------------------ Commandes

def _wa_customer_link(order):
    digits = re.sub(r"\D", "", order["phone"])
    if len(digits) == 10:  # numéros ivoiriens à 10 chiffres : indicatif +225
        digits = "225" + digits
    return f"https://wa.me/{digits}" if digits else ""


@bp.route("/commandes")
@admin_required
def orders():
    a = request.args
    where, args = [], []
    status = a.get("statut", "")
    if status in sv.STATUS_LABEL:
        where.append("status = ?")
        args.append(status)
    if a.get("test") != "1":
        where.append("is_test = 0")
    term = clean(a.get("q"), 60)
    if term:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"
        where.append("(ref LIKE ? ESCAPE '\\' OR name LIKE ? ESCAPE '\\' OR phone LIKE ? ESCAPE '\\')")
        args += [like] * 3
    sql = "SELECT * FROM orders" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT 200"
    return page("admin/orders.html", orders=q(sql, args), status=status, term=term, show_test=a.get("test") == "1")


@bp.route("/commandes/<int:oid>", methods=["GET", "POST"])
@admin_required
def order_detail(oid):
    o = q("SELECT * FROM orders WHERE id = ?", (oid,), one=True)
    if not o:
        abort(404)
    if request.method == "POST":
        act = request.form.get("action")
        if act == "status":
            sv.set_order_status(o, request.form.get("status", ""), clean(request.form.get("note"), 300))
        elif act == "payment" and request.form.get("payment_status") in sv.PAYMENT_STATUS:
            ps = request.form["payment_status"]
            execute("UPDATE orders SET payment_status = ? WHERE id = ?", (ps, oid))
            execute("INSERT INTO order_events(order_id, label, created_at) VALUES (?,?,?)",
                    (oid, f"Paiement : {sv.PAYMENT_STATUS[ps]}", now_iso()))
        elif act == "fee":
            fee = to_int(request.form.get("fee"), -1, -1)
            if fee >= 0:
                total = o["subtotal"] - o["discount_amount"] + fee
                execute("UPDATE orders SET delivery_fee = ?, fee_confirmed = 1, total = ? WHERE id = ?", (fee, total, oid))
                execute("INSERT INTO order_events(order_id, label, created_at) VALUES (?,?,?)",
                        (oid, f"Frais de livraison confirmés : {sv.money(fee)}", now_iso()))
        elif act == "note":
            execute("UPDATE orders SET note = ? WHERE id = ?", (clean(request.form.get("note"), 500), oid))
        flash("Commande mise à jour.", "success")
        return redirect(url_for("admin.order_detail", oid=oid))
    return page("admin/order_detail.html", o=o, items=q("SELECT * FROM order_items WHERE order_id = ?", (oid,)),
                events=q("SELECT * FROM order_events WHERE order_id = ? ORDER BY id DESC", (oid,)),
                wa=_wa_customer_link(o))


@bp.route("/commandes/purger-tests", methods=["POST"])
@admin_required
def purge_test_orders():
    execute("DELETE FROM orders WHERE is_test = 1")
    flash("Commandes de test supprimées.", "success")
    return redirect(url_for("admin.orders"))


# ----------------------------------------------- Sections génériques (CRUD)

def F(name, label, kind="text", **kw):
    return {"name": name, "label": label, "kind": kind, **kw}


CRUD = {
    "categories": {
        "title": "Catégories", "table": "categories", "order": "position, id", "slug": "name",
        "note": "Les catégories alimentent la page d'accueil, le menu et les filtres.",
        "fields": [F("name", "Nom", required=True), F("description", "Description", "textarea"),
                   F("image", "Image", "image"), F("position", "Ordre", "int", default=0),
                   F("active", "Visible", "bool", default=1)],
    },
    "bannieres": {
        "title": "Bannières", "table": "banners", "order": "position, id",
        "note": "Affichées en haut de la page d'accueil, sous la section principale.",
        "fields": [F("title", "Titre", required=True), F("subtitle", "Sous-titre"),
                   F("image", "Image", "image"), F("cta", "Texte du bouton"),
                   F("link", "Lien du bouton (ex. /promotions)", "link"),
                   F("position", "Ordre", "int", default=0), F("active", "Visible", "bool", default=1)],
    },
    "livraison": {
        "title": "Zones de livraison", "table": "delivery_zones", "order": "position, id",
        "note": "Laissez les frais vides si le montant doit être confirmé par la boutique après la commande.",
        "fields": [F("name", "Zone", required=True), F("fee", "Frais (FCFA)", "intnull"),
                   F("position", "Ordre", "int", default=0), F("active", "Active", "bool", default=1)],
    },
    "reductions": {
        "title": "Codes de réduction", "table": "discount_codes", "order": "id DESC",
        "note": "Un code peut être un pourcentage ou un montant fixe. 0 = illimité / aucun minimum.",
        "fields": [F("code", "Code", "code", required=True),
                   F("kind", "Type", "select", choices=[("percent", "Pourcentage (%)"), ("fixed", "Montant fixe (FCFA)")]),
                   F("value", "Valeur", "int", required=True, minimum=1),
                   F("min_order", "Commande minimale", "int", default=0),
                   F("max_uses", "Utilisations max.", "int", default=0),
                   F("expires_at", "Expire le", "date"), F("active", "Actif", "bool", default=1)],
    },
    "temoignages": {
        "title": "Témoignages clients", "table": "testimonials", "order": "position, id",
        "note": "N'ajoutez que de vrais avis de vos clientes, avec leur accord. La section « Elles en parlent » "
                "n'apparaît sur l'accueil que s'il y en a au moins un.",
        "fields": [F("name", "Prénom (ou prénom + initiale)", required=True), F("city", "Ville / quartier"),
                   F("body", "Avis", "textarea", required=True),
                   F("position", "Ordre", "int", default=0), F("active", "Visible", "bool", default=1)],
    },
    "instagram": {
        "title": "Publications Instagram", "table": "instagram_posts", "order": "position, id",
        "note": "Ajoutez les visuels de vos publications avec le lien vers chaque post. "
                "La section Instagram de l'accueil les affiche.",
        "fields": [F("image", "Image", "image", required=True), F("url", "Lien de la publication", "link"),
                   F("caption", "Légende"), F("position", "Ordre", "int", default=0)],
    },
}


def _parse(spec, form, files, current=None):
    out, errors = {}, {}
    for f in spec["fields"]:
        n, kind = f["name"], f["kind"]
        raw = form.get(n, "")
        if kind in ("text", "link"):
            v = clean(raw, 200)
            if kind == "link" and v and not (v.startswith("/") and not v.startswith("//") or v.startswith("https://")):
                errors[n] = "Lien invalide (https://… ou /chemin)."
        elif kind == "textarea":
            v = clean(raw, 1000)
        elif kind == "int":
            v = to_int(raw, f.get("default", 0), f.get("minimum", 0))
        elif kind == "intnull":
            v = None if not clean(raw) else to_int(raw, 0, 0)
        elif kind == "bool":
            v = 1 if form.get(n) else 0
        elif kind == "code":
            v = re.sub(r"[^A-Z0-9_-]", "", clean(raw, 40).upper())
        elif kind == "select":
            v = raw if raw in dict(f["choices"]) else f["choices"][0][0]
        elif kind == "date":
            v = clean(raw, 10)
            if v:
                try:
                    datetime.fromisoformat(v)
                except ValueError:
                    errors[n] = "Date invalide."
        elif kind == "image":
            v = current[n] if current else ""
            up = files.get(n)
            if form.get(f"remove_{n}"):
                v = ""
            if up and up.filename:
                try:
                    v = save_image(up)
                except ValueError as e:
                    errors[n] = str(e)
        if f.get("required") and not v and v != 0:
            errors[n] = "Champ requis."
        out[n] = v
    return out, errors


@bp.route("/<section>", methods=["GET", "POST"])
@admin_required
def crud(section):
    spec = CRUD.get(section)
    if not spec:
        abort(404)
    errors = {}
    if request.method == "POST":
        data, errors = _parse(spec, request.form, request.files)
        if not errors:
            cols = list(data)
            if spec.get("slug"):
                cols.append("slug")
                data["slug"] = unique_slug(spec["table"], data[spec["slug"]])
            try:
                execute(f"INSERT INTO {spec['table']}({','.join(cols)}) VALUES ({','.join('?' * len(cols))})",
                        [data[c] for c in cols])
                flash("Ajouté.", "success")
                return redirect(url_for("admin.crud", section=section))
            except Exception:
                errors["_"] = "Enregistrement impossible (doublon ?)."
        else:
            for f in spec["fields"]:
                if f["kind"] == "image" and data.get(f["name"]):
                    delete_image(data[f["name"]])
    rows = q(f"SELECT * FROM {spec['table']} ORDER BY {spec['order']}")
    return page("admin/crud.html", spec=spec, section=section, rows=rows, errors=errors, row_errors={})


@bp.route("/<section>/<int:rid>", methods=["POST"])
@admin_required
def crud_update(section, rid):
    spec = CRUD.get(section)
    row = q(f"SELECT * FROM {spec['table']} WHERE id = ?", (rid,), one=True) if spec else None
    if not row:
        abort(404)
    data, errors = _parse(spec, request.form, request.files, row)
    if errors:
        flash("Modification refusée : " + " ".join(f"{k} — {v}" for k, v in errors.items()), "error")
    else:
        for f in spec["fields"]:
            if f["kind"] == "image" and data[f["name"]] != row[f["name"]]:
                delete_image(row[f["name"]])
        sets = ", ".join(f"{k} = ?" for k in data)
        try:
            execute(f"UPDATE {spec['table']} SET {sets} WHERE id = ?", [*data.values(), rid])
            if spec["table"] in ("categories",):
                execute("UPDATE categories SET placeholder = 0 WHERE id = ?", (rid,))
            flash("Modifié.", "success")
        except Exception:
            flash("Modification impossible (doublon ?).", "error")
    return redirect(url_for("admin.crud", section=section))


@bp.route("/<section>/<int:rid>/supprimer", methods=["POST"])
@admin_required
def crud_delete(section, rid):
    spec = CRUD.get(section)
    row = q(f"SELECT * FROM {spec['table']} WHERE id = ?", (rid,), one=True) if spec else None
    if not row:
        abort(404)
    for f in spec["fields"]:
        if f["kind"] == "image":
            delete_image(row[f["name"]])
    execute(f"DELETE FROM {spec['table']} WHERE id = ?", (rid,))
    flash("Supprimé.", "success")
    return redirect(url_for("admin.crud", section=section))


# ---------------------------------------------------------------- Paramètres

TEXT_SETTINGS = ["site_name", "tagline", "phone", "email", "address", "city", "opening_hours", "instagram_handle",
                 "hero_title", "hero_text", "about_text", "promo_headline", "seo_description", "currency"]
URL_SETTINGS = ["instagram_url", "facebook_url", "tiktok_url"]
FLAGS = ["demo_mode", "pay_whatsapp", "pay_cod", "pay_orange", "pay_mtn", "pay_wave"]
PHONES = ["whatsapp_number", "pay_orange_number", "pay_mtn_number", "pay_wave_number"]


@bp.route("/parametres", methods=["GET", "POST"])
@admin_required
def settings():
    errors = {}
    if request.method == "POST":
        f = request.form
        for k in TEXT_SETTINGS:
            set_setting(k, clean(f.get(k), 600 if k in ("hero_text", "about_text", "seo_description") else 120))
        if not get_settings()["site_name"]:
            set_setting("site_name", "R&S BOUTIQUES")
        for k in URL_SETTINGS:
            v = clean(f.get(k), 200)
            if v and not re.match(r"^https://[^\s]+$", v):
                errors[k] = "L'adresse doit commencer par https://"
            else:
                set_setting(k, v)
        for k in PHONES:
            v = clean(f.get(k), 30)
            if v and not clean_phone(v):
                errors[k] = "Numéro invalide (8 à 15 chiffres, indicatif pays inclus pour WhatsApp)."
            else:
                set_setting(k, clean_phone(v) if v else "")
        for k in ("color_primary", "color_accent", "color_bg"):
            v = clean(f.get(k), 7)
            if HEX_RE.match(v):
                set_setting(k, v)
            else:
                errors[k] = "Couleur invalide."
        set_setting("free_delivery_threshold", str(to_int(f.get("free_delivery_threshold"), 0, 0)))
        for k in FLAGS:
            set_setting(k, "1" if f.get(k) else "0")
        for key in ("logo", "hero_image"):
            if f.get(f"remove_{key}"):
                delete_image(get_settings()[key])
                set_setting(key, "")
            up = request.files.get(key)
            if up and up.filename:
                try:
                    old = get_settings()[key]
                    set_setting(key, save_image(up))
                    delete_image(old)
                except ValueError as e:
                    errors[key] = str(e)
        if not errors:
            flash("Paramètres enregistrés.", "success")
            return redirect(url_for("admin.settings"))
        flash("Certains champs n'ont pas été enregistrés.", "error")
    return page("admin/settings.html", errors=errors)


@bp.route("/parametres/purger-demo", methods=["POST"])
@admin_required
def purge_demo():
    """Supprime les données provisoires (produits/catégories de démonstration) et quitte le mode démo."""
    for row in q("SELECT pi.path FROM product_images pi JOIN products p ON p.id = pi.product_id WHERE p.placeholder = 1"):
        delete_image(row["path"])
    for row in q("SELECT image FROM categories WHERE placeholder = 1 AND image != ''"):
        delete_image(row["image"])
    execute("DELETE FROM products WHERE placeholder = 1")
    execute("DELETE FROM categories WHERE placeholder = 1")
    execute("DELETE FROM orders WHERE is_test = 1")
    set_setting("demo_mode", "0")
    flash("Données provisoires supprimées. Le mode démonstration est désactivé.", "success")
    return redirect(url_for("admin.settings"))


# ------------------------------------------------------- Pages légales, messages

@bp.route("/pages", methods=["GET", "POST"])
@admin_required
def pages():
    if request.method == "POST":
        slug = request.form.get("slug", "")
        if q("SELECT 1 FROM pages WHERE slug = ?", (slug,), one=True):
            execute("UPDATE pages SET title = ?, body = ?, updated_at = ? WHERE slug = ?",
                    (clean(request.form.get("title"), 120) or slug, clean(request.form.get("body"), 20000),
                     now_iso(), slug))
            flash("Page enregistrée.", "success")
        return redirect(url_for("admin.pages"))
    return page("admin/pages.html", pages=q("SELECT * FROM pages ORDER BY slug"))


@bp.route("/messages", methods=["GET", "POST"])
@admin_required
def messages():
    if request.method == "POST":
        mid = to_int(request.form.get("id"))
        if request.form.get("action") == "delete":
            execute("DELETE FROM messages WHERE id = ?", (mid,))
        else:
            execute("UPDATE messages SET handled = 1 - handled WHERE id = ?", (mid,))
        return redirect(url_for("admin.messages"))
    return page("admin/messages.html", messages=q("SELECT * FROM messages ORDER BY handled, id DESC LIMIT 200"))
