"""Pages publiques : accueil, boutique, produit, panier, commande, contact, SEO."""
import hashlib
import html
import re
from math import ceil

from flask import (Blueprint, Response, abort, flash, jsonify, redirect, render_template,
                   request, session, url_for)

from . import payments, services as sv
from .db import execute, get_settings, now_iso, q
from .security import (EMAIL_RE, clean, clean_phone, rate_limit, to_int)

bp = Blueprint("shop", __name__)
PAGE_SIZE = 12


# ------------------------------------------------------------------ Accueil

@bp.route("/")
def home():
    s = get_settings()
    categories = q("""SELECT c.*, COALESCE(NULLIF(c.image, ''),
                        (SELECT pi.path FROM product_images pi JOIN products p ON p.id = pi.product_id
                         WHERE p.category_id = c.id AND p.active = 1 ORDER BY pi.position LIMIT 1), '') AS cover,
                        (SELECT COUNT(*) FROM products p WHERE p.category_id = c.id AND p.active = 1) AS n
                     FROM categories c WHERE c.active = 1 ORDER BY c.position, c.id""")
    popular = sv.list_products(order="p.featured DESC, " + sv.SORTS["popularite"], limit=8)
    newest = sv.list_products(order="p.is_new DESC, p.created_at DESC", limit=8)
    promos = sv.list_products("eff_price < p.price", order="(p.price - eff_price) DESC", limit=4)
    banners = q("SELECT * FROM banners WHERE active = 1 ORDER BY position, id")
    posts = q("SELECT * FROM instagram_posts ORDER BY position, id LIMIT 6")
    testimonials = q("SELECT * FROM testimonials WHERE active = 1 ORDER BY position, id LIMIT 4")
    ld = {"@context": "https://schema.org", "@type": "Store", "name": s["site_name"],
          "url": request.url_root, "sameAs": [u for u in (s["instagram_url"], s["facebook_url"], s["tiktok_url"]) if u]}
    if s["phone"]:
        ld["telephone"] = s["phone"]
    return render_template("home.html", categories=categories, popular=popular, newest=newest,
                           promos=promos, banners=banners, posts=posts, testimonials=testimonials, ld=ld)


# ----------------------------------------------------------------- Catalogue

def _catalog(base_where="", base_args=(), title="Boutique", heading=None, intro="", category=None,
             promo_only=False, endpoint="shop.shop", **url_kwargs):
    a = request.args
    where, args = [base_where] if base_where else [], list(base_args)
    term = clean(a.get("q"), 80)
    if term:
        like = "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"
        where.append("(p.name LIKE ? ESCAPE '\\' OR p.short_desc LIKE ? ESCAPE '\\' OR c.name LIKE ? ESCAPE '\\')")
        args += [like, like, like]
    cat_slug = category["slug"] if category else clean(a.get("categorie"), 80)
    if cat_slug and not category:
        where.append("c.slug = ?")
        args.append(cat_slug)
    pmin, pmax = to_int(a.get("min"), 0, 0), to_int(a.get("max"), 0, 0)
    if pmin:
        where.append("eff_price >= ?")
        args.append(pmin)
    if pmax:
        where.append("eff_price <= ?")
        args.append(pmax)
    if promo_only or a.get("promo") == "1":
        where.append("eff_price < p.price")
    if a.get("dispo") == "1":
        where.append("(p.track_stock = 0 OR p.stock > 0)")
    sort = a.get("tri") if a.get("tri") in sv.SORTS else ("nouveautes" if endpoint == "shop.news" else "popularite")
    page = max(1, to_int(a.get("page"), 1))
    cond = " AND ".join(where)
    total = q("SELECT COUNT(*) AS n FROM (" + sv.PRODUCT_SELECT + " WHERE p.active = 1 AND (c.id IS NULL OR c.active = 1)"
              + (" AND " + cond if cond else "") + ")", args, one=True)["n"]
    products = sv.list_products(cond, args, order=sv.SORTS[sort], limit=PAGE_SIZE, offset=(page - 1) * PAGE_SIZE)
    pages = max(1, ceil(total / PAGE_SIZE))
    if request.args.get("partial") == "1":
        resp = Response(render_template("_cards.html", products=products), mimetype="text/html")
        resp.headers["X-Has-More"] = "1" if page < pages else "0"
        return resp
    cats = q("SELECT c.*, (SELECT COUNT(*) FROM products p WHERE p.category_id = c.id AND p.active = 1) AS n "
             "FROM categories c WHERE c.active = 1 ORDER BY c.position, c.id")
    price_max = q("SELECT MAX(CASE WHEN promo_price IS NOT NULL AND promo_price > 0 AND promo_price < price "
                  "THEN promo_price ELSE price END) AS m FROM products WHERE active = 1", one=True)["m"] or 0
    return render_template("shop.html", products=products, total=total, page=page, pages=pages,
                           cats=cats, term=term, cat_slug=cat_slug, pmin=pmin, pmax=pmax, sort=sort,
                           title=title, heading=heading or title, intro=intro, category=category,
                           endpoint=endpoint, url_kwargs=url_kwargs, price_max=price_max,
                           page_url=lambda n: url_for(endpoint, **{**url_kwargs, **request.args.to_dict(), "page": n}),
                           only_avail=a.get("dispo") == "1", promo_only=promo_only or a.get("promo") == "1",
                           noindex=bool(term or pmin or pmax or page > 1 or a.get("tri") or a.get("dispo")))


@bp.route("/boutique")
def shop():
    return _catalog(title="Boutique", heading="Toute la boutique")


@bp.route("/categories")
def categories():
    cats = q("""SELECT c.*, COALESCE(NULLIF(c.image, ''),
                  (SELECT pi.path FROM product_images pi JOIN products p ON p.id = pi.product_id
                   WHERE p.category_id = c.id AND p.active = 1 ORDER BY pi.position LIMIT 1), '') AS cover,
                  (SELECT COUNT(*) FROM products p WHERE p.category_id = c.id AND p.active = 1) AS n
               FROM categories c WHERE c.active = 1 ORDER BY c.position, c.id""")
    return render_template("categories.html", categories=cats)


@bp.route("/categorie/<slug>")
def category(slug):
    cat = q("SELECT * FROM categories WHERE slug = ? AND active = 1", (slug,), one=True)
    if not cat:
        abort(404)
    return _catalog("c.slug = ?", (slug,), title=cat["name"], heading=cat["name"], intro=cat["description"],
                    category=cat, endpoint="shop.category", slug=slug)


@bp.route("/nouveautes")
def news():
    return _catalog(title="Nouveautés", heading="Nouveautés", endpoint="shop.news",
                    intro="Les derniers produits ajoutés à la boutique.")


@bp.route("/promotions")
def promotions():
    return _catalog(title="Promotions", heading=get_settings()["promo_headline"], promo_only=True,
                    endpoint="shop.promotions", intro="Les produits actuellement en promotion.")


@bp.route("/api/search")
@rate_limit("search", 120, 60)
def api_search():
    term = clean(request.args.get("q"), 80)
    if len(term) < 2:
        return jsonify(results=[])
    like = "%" + re.sub(r"([\\%_])", r"\\\1", term) + "%"
    rows = sv.list_products("(p.name LIKE ? ESCAPE '\\' OR p.short_desc LIKE ? ESCAPE '\\' OR c.name LIKE ? ESCAPE '\\')",
                            (like, like, like), order=sv.SORTS["popularite"], limit=6)
    from .app_helpers import img_url
    return jsonify(results=[{
        "name": r["name"], "url": url_for("shop.product", slug=r["slug"]),
        "price": sv.money(r["eff_price"]), "category": r["category_name"] or "",
        "image": img_url(r["image"], r["name"], thumb=True)} for r in rows])


# ------------------------------------------------------------------ Produit

@bp.route("/produit/<slug>")
def product(slug):
    p = sv.get_product(slug=slug)
    if not p:
        abort(404)
    execute("UPDATE products SET views = views + 1 WHERE id = ?", (p["id"],))
    images = sv.product_images(p["id"])
    similar = sv.list_products("p.id != ? AND p.category_id IS ?", (p["id"], p["category_id"]),
                               order=sv.SORTS["popularite"], limit=4) if p["category_id"] else []
    if len(similar) < 4:
        ids = [p["id"]] + [r["id"] for r in similar]
        more = sv.list_products("p.id NOT IN (%s)" % ",".join("?" * len(ids)), ids,
                                order=sv.SORTS["popularite"], limit=4 - len(similar))
        similar = list(similar) + list(more)
    s = get_settings()
    from .app_helpers import img_url
    ld = {"@context": "https://schema.org", "@type": "Product", "name": p["name"],
          "description": p["short_desc"] or p["description"][:300],
          "image": [img_url(i, p["name"]) for i in images] or [img_url("", p["name"])],
          "offers": {"@type": "Offer", "priceCurrency": "XOF", "price": p["eff_price"],
                     "availability": "https://schema.org/InStock" if p["in_stock"] else "https://schema.org/OutOfStock",
                     "url": request.base_url}}
    wa_text = f"Bonjour {s['site_name']}, je suis intéressé(e) par : {p['name']} ({sv.money(p['eff_price'])}). Est-il disponible ?"
    return render_template("product.html", p=p, images=images, similar=similar, ld=ld,
                           variants=sv.variants_of(p), wa_text=wa_text)


# ------------------------------------------------------------------- Panier

def cart_state():
    from .app_helpers import img_url
    lines = sv.cart_lines()
    sub = sv.subtotal(lines)
    disc, err, _row = sv.check_discount(session.get("discount_code"), sub)
    if err:
        session.pop("discount_code", None)
    return {
        "count": sv.cart_count(),
        "subtotal": sub, "subtotal_label": sv.money(sub),
        "discount": disc, "discount_label": sv.money(disc) if disc else "",
        "code": session.get("discount_code", ""),
        "total": sub - disc, "total_label": sv.money(sub - disc),
        "items": [{
            "key": l["key"], "name": l["product"]["name"], "variant": l["variant"], "qty": l["qty"],
            "unit": sv.money(l["unit"]), "total": sv.money(l["total"]),
            "url": url_for("shop.product", slug=l["product"]["slug"]),
            "image": img_url(l["product"]["image"], l["product"]["name"], thumb=True),
            "max": l["product"]["stock"] if l["product"]["track_stock"] else 99,
        } for l in lines],
    }


@bp.route("/api/panier")
def api_cart():
    return jsonify(cart_state())


@bp.route("/api/panier/ajouter", methods=["POST"])
@rate_limit("cart", 120, 60)
def api_cart_add():
    d = request.get_json(silent=True) or {}
    err = sv.cart_add(to_int(d.get("product_id")), clean(d.get("variant"), 80), to_int(d.get("qty"), 1, 1, 20))
    if err:
        return jsonify(error=err), 400
    return jsonify(cart_state())


@bp.route("/api/panier/maj", methods=["POST"])
@rate_limit("cart", 120, 60)
def api_cart_update():
    d = request.get_json(silent=True) or {}
    sv.cart_set(clean(d.get("key"), 100), to_int(d.get("qty"), 0, 0, 99))
    return jsonify(cart_state())


@bp.route("/api/panier/code", methods=["POST"])
@rate_limit("code", 20, 60)
def api_cart_code():
    d = request.get_json(silent=True) or {}
    code = clean(d.get("code"), 40).upper()
    lines = sv.cart_lines()
    if not code:
        session.pop("discount_code", None)
        return jsonify(cart_state())
    _amount, err, row = sv.check_discount(code, sv.subtotal(lines))
    if err:
        session.pop("discount_code", None)
        return jsonify(error=err), 400
    session["discount_code"] = row["code"]
    return jsonify(cart_state())


@bp.route("/panier")
def cart():
    st = cart_state()
    msg = ""
    if st["items"] and sv.wa_digits():
        lines = sv.cart_lines()
        msg = sv.order_message(lines, st["subtotal"], st["discount"], "", st["total"])
    return render_template("cart.html", st=st, wa_link=sv.wa_link(msg) if msg else "")


# ----------------------------------------------------------------- Commande

def _checkout_context():
    st = cart_state()
    zones = sv.delivery_zones()
    methods = payments.enabled_methods()
    return st, zones, methods


@bp.route("/commande", methods=["GET", "POST"])
@rate_limit("checkout", 30, 600)
def checkout():
    st, zones, methods = _checkout_context()
    if not st["items"]:
        flash("Votre panier est vide.", "info")
        return redirect(url_for("shop.cart"))
    customer = None
    if session.get("customer_id"):
        customer = q("SELECT * FROM customers WHERE id = ?", (session["customer_id"],), one=True)
    form = {"name": customer["name"] if customer else "", "phone": customer["phone"] if customer else "",
            "address": "", "city": "", "zone_id": "", "payment_method": methods[0].code if methods else "",
            "note": ""}
    errors = {}
    if request.method == "POST":
        f = request.form
        form.update(name=clean(f.get("name"), 100), address=clean(f.get("address"), 250),
                    city=clean(f.get("city"), 80), note=clean(f.get("note"), 500),
                    zone_id=clean(f.get("zone_id"), 10), payment_method=clean(f.get("payment_method"), 20),
                    phone=clean(f.get("phone"), 30))
        if len(form["name"]) < 3:
            errors["name"] = "Indiquez vos nom et prénom."
        phone = clean_phone(form["phone"])
        if not phone:
            errors["phone"] = "Numéro de téléphone invalide."
        form["phone"] = phone or form["phone"]
        if len(form["address"]) < 5:
            errors["address"] = "Indiquez votre adresse de livraison."
        if len(form["city"]) < 2:
            errors["city"] = "Indiquez votre ville."
        zone = next((z for z in zones if str(z["id"]) == form["zone_id"]), None)
        if zones and not zone:
            errors["zone_id"] = "Choisissez votre zone de livraison."
        if form["payment_method"] not in [m.code for m in methods]:
            errors["payment_method"] = "Choisissez un mode de paiement."
        if not errors:
            lines = sv.cart_lines()
            sub = sv.subtotal(lines)
            disc, derr, drow = sv.check_discount(session.get("discount_code"), sub)
            try:
                ref = sv.create_order(form, lines, zone, drow, disc, session.get("customer_id"))
            except ValueError as e:
                flash(str(e), "error")
                return redirect(url_for("shop.cart"))
            sv.cart_clear()
            session.setdefault("my_orders", []).append(ref)
            session["my_orders"] = session["my_orders"][-20:]
            return redirect(url_for("shop.thanks", ref=ref))
    return render_template("checkout.html", st=st, zones=zones, methods=methods, form=form, errors=errors,
                           threshold=int(get_settings().get("free_delivery_threshold") or 0))


@bp.route("/commande/merci/<ref>")
def thanks(ref):
    order = q("SELECT * FROM orders WHERE ref = ?", (ref,), one=True)
    if not order or (ref not in session.get("my_orders", [])
                     and not (session.get("customer_id") and order["customer_id"] == session["customer_id"])):
        abort(404)
    items = q("SELECT * FROM order_items WHERE order_id = ?", (order["id"],))
    lines = [{"qty": i["qty"], "variant": i["variant"], "total": i["qty"] * i["unit_price"],
              "product": {"name": i["name"]}} for i in items]
    fee_label = ("à confirmer par la boutique" if not order["fee_confirmed"]
                 else (sv.money(order["delivery_fee"]) if order["delivery_fee"] else "offerte"))
    msg = sv.order_message(lines, order["subtotal"], order["discount_amount"], fee_label, order["total"],
                           ref=order["ref"], customer=order)
    method = payments.BY_CODE.get(order["payment_method"])
    return render_template("thanks.html", order=order, items=items, method=method,
                           pay_number=payments.payment_number(order["payment_method"]),
                           wa_link=sv.wa_link(msg), status_label=sv.STATUS_LABEL[order["status"]])


# ------------------------------------------------------- Contact et pages

@bp.route("/contact", methods=["GET", "POST"])
@rate_limit("contact", 10, 600)
def contact():
    form, errors = {"name": "", "phone": "", "email": "", "body": ""}, {}
    if request.method == "POST":
        f = request.form
        if clean(f.get("website")):  # champ piège anti-robots
            return redirect(url_for("shop.contact"))
        form = {k: clean(f.get(k), 1500 if k == "body" else 120) for k in form}
        if len(form["name"]) < 2:
            errors["name"] = "Indiquez votre nom."
        if form["email"] and not EMAIL_RE.match(form["email"]):
            errors["email"] = "Adresse e-mail invalide."
        form["phone"] = clean_phone(form["phone"]) if form["phone"] else ""
        if not form["phone"] and not form["email"]:
            errors["phone"] = "Indiquez un téléphone ou un e-mail pour que nous puissions vous répondre."
        if len(form["body"]) < 5:
            errors["body"] = "Écrivez votre message."
        if not errors:
            execute("INSERT INTO messages(name, phone, email, body, created_at) VALUES (?,?,?,?,?)",
                    (form["name"], form["phone"], form["email"], form["body"], now_iso()))
            flash("Merci ! Votre message a bien été envoyé.", "success")
            return redirect(url_for("shop.contact"))
    return render_template("contact.html", form=form, errors=errors)


@bp.route("/page/<slug>")
def page(slug):
    row = q("SELECT * FROM pages WHERE slug = ?", (slug,), one=True)
    if not row:
        abort(404)
    return render_template("page.html", page=row)


# ---------------------------------------------------------------------- SEO

def _base_url():
    from flask import current_app
    return current_app.config["SITE_URL"] or request.url_root.rstrip("/")


@bp.route("/robots.txt")
def robots():
    txt = ("User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /compte\nDisallow: /panier\n"
           "Disallow: /commande\nDisallow: /api/\n\n" f"Sitemap: {_base_url()}/sitemap.xml\n")
    return Response(txt, mimetype="text/plain")


@bp.route("/sitemap.xml")
def sitemap():
    base = _base_url()
    urls = ["/", "/boutique", "/categories", "/nouveautes", "/promotions", "/contact"]
    urls += [f"/categorie/{r['slug']}" for r in q("SELECT slug FROM categories WHERE active = 1")]
    urls += [f"/produit/{r['slug']}" for r in q("SELECT slug FROM products WHERE active = 1")]
    urls += [f"/page/{r['slug']}" for r in q("SELECT slug FROM pages WHERE body != ''")]
    body = "".join(f"<url><loc>{html.escape(base + u)}</loc></url>" for u in urls)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>'
           f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>')
    return Response(xml, mimetype="application/xml")


@bp.route("/placeholder/<label>.svg")
def placeholder(label):
    """Image provisoire générée (aux couleurs configurées) quand aucune photo n'existe."""
    s = get_settings()
    label = html.escape(re.sub(r"[^\w \-'’&.]", "", label)[:40])
    h = int(hashlib.md5(label.encode()).hexdigest()[:2], 16) / 255
    a, b = s["color_bg"], s["color_accent"]
    angle = int(h * 90) + 20
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 1000" role="img" aria-label="{label}">
<defs><linearGradient id="g" gradientTransform="rotate({angle})"><stop offset="0" stop-color="{b}" stop-opacity=".55"/>
<stop offset="1" stop-color="{a}"/></linearGradient>
<radialGradient id="r" cx=".3" cy=".2" r=".8"><stop offset="0" stop-color="#fff" stop-opacity=".28"/><stop offset="1" stop-color="#fff" stop-opacity="0"/></radialGradient></defs>
<rect width="800" height="1000" fill="url(#g)"/><rect width="800" height="1000" fill="url(#r)"/>
<circle cx="400" cy="430" r="150" fill="none" stroke="#fff" stroke-opacity=".35" stroke-width="2"/>
<text x="400" y="460" text-anchor="middle" font-family="Georgia,serif" font-size="110" fill="#fff" fill-opacity=".9">R&amp;S</text>
<text x="400" y="840" text-anchor="middle" font-family="Georgia,serif" font-size="34" fill="#fff" fill-opacity=".85">{label}</text>
<text x="400" y="890" text-anchor="middle" font-family="sans-serif" font-size="20" letter-spacing="6" fill="#fff" fill-opacity=".55">IMAGE PROVISOIRE</text></svg>"""
    resp = Response(svg, mimetype="image/svg+xml")
    resp.headers["Cache-Control"] = "public, max-age=3600"
    return resp
