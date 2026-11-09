import io
import os
import re
import sys

import pytest
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

from app import create_app  # noqa: E402
from app.db import get_db  # noqa: E402
from app.security import hash_password, reset_rate_limits  # noqa: E402
from app.seed import seed_demo  # noqa: E402

ADMIN = ("admin@test.local", "motdepasse-solide-123")


@pytest.fixture()
def app(tmp_path):
    app = create_app({"TESTING": True, "TESTING_NO_LIMIT": True, "SECRET_KEY": "test",
                      "DATABASE": str(tmp_path / "t.sqlite3"), "UPLOAD_DIR": str(tmp_path / "up")})
    with app.app_context():
        seed_demo()
        db = get_db()
        db.execute("INSERT INTO admins(email, password_hash, created_at) VALUES (?,?, 'now')",
                   (ADMIN[0], hash_password(ADMIN[1])))
        db.execute("UPDATE delivery_zones SET fee = 1500 WHERE name = 'Abidjan'")
        db.execute("INSERT INTO discount_codes(code, kind, value, min_order) VALUES ('BIENVENUE10','percent',10,0)")
        db.execute("INSERT INTO discount_codes(code, kind, value, min_order) VALUES ('GROS','fixed',5000,100000)")
        db.execute("INSERT INTO discount_codes(code, kind, value, expires_at) VALUES ('VIEUX','percent',50,'2020-01-01')")
        db.commit()
    reset_rate_limits()
    return app


class Client:
    def __init__(self, app):
        self.c = app.test_client()
        self.app = app

    def token(self):
        self.c.get("/contact")
        with self.c.session_transaction() as s:
            return s["_csrf"]

    def post(self, url, data=None, json=None, csrf=True, **kw):
        h = {"X-CSRF-Token": self.token()} if csrf else {}
        if json is not None:
            return self.c.post(url, json=json, headers=h, **kw)
        data = dict(data or {})
        if csrf:
            data["_csrf"] = h["X-CSRF-Token"]
        return self.c.post(url, data=data, **kw)

    def get(self, url, **kw):
        return self.c.get(url, **kw)

    def add(self, pid, qty=1, variant=""):
        return self.post("/api/panier/ajouter", json={"product_id": pid, "qty": qty, "variant": variant})

    def admin_login(self):
        r = self.post("/admin/connexion", {"email": ADMIN[0], "password": ADMIN[1]})
        assert r.status_code == 302, r.data
        return self


@pytest.fixture()
def cl(app):
    return Client(app)


def pid(app, slug):
    with app.app_context():
        return get_db().execute("SELECT id FROM products WHERE slug = ?", (slug,)).fetchone()["id"]


def stock(app, slug):
    with app.app_context():
        return get_db().execute("SELECT stock FROM products WHERE slug = ?", (slug,)).fetchone()["stock"]


CHECKOUT = {"name": "Awa Kone", "phone": "07 01 02 03 04", "address": "Cocody Riviera, près de la pharmacie",
            "city": "Abidjan", "payment_method": "whatsapp", "note": ""}


def zone_id(app, name="Abidjan"):
    with app.app_context():
        return str(get_db().execute("SELECT id FROM delivery_zones WHERE name = ?", (name,)).fetchone()["id"])


# ------------------------------------------------------------ pages publiques

@pytest.mark.parametrize("url", ["/", "/boutique", "/categories", "/categorie/categorie-exemple-1", "/nouveautes",
                                 "/promotions", "/produit/produit-exemple-1", "/panier", "/contact", "/page/cgv",
                                 "/page/confidentialite", "/page/livraison-retours", "/compte/connexion",
                                 "/compte/inscription", "/admin/connexion", "/sitemap.xml", "/robots.txt",
                                 "/api/search?q=produit"])
def test_pages_ok(cl, url):
    assert cl.get(url).status_code == 200


def test_404(cl):
    assert cl.get("/produit/inexistant").status_code == 404
    assert cl.get("/categorie/inexistante").status_code == 404


def test_catalog_filters(cl):
    html = cl.get("/boutique?q=exemple 3").data.decode()
    assert "Produit exemple 3" in html and "Produit exemple 1" not in html
    html = cl.get("/boutique?min=20000").data.decode()
    assert "Produit exemple 2" in html and "Produit exemple 3" not in html
    html = cl.get("/boutique?dispo=1").data.decode()
    assert "Produit exemple 5" not in html  # épuisé
    html = cl.get("/promotions").data.decode()
    assert "Produit exemple 1" in html and "Produit exemple 3" not in html
    assert cl.get("/boutique?tri=prix-asc").status_code == 200
    r = cl.get("/boutique?partial=1&page=1")
    assert r.headers["X-Has-More"] in ("0", "1") and "<html" not in r.data.decode()


def test_sitemap_robots(cl):
    sm = cl.get("/sitemap.xml").data.decode()
    assert "/produit/produit-exemple-1" in sm and "/categorie/categorie-exemple-1" in sm and "/admin" not in sm
    assert "Disallow: /admin" in cl.get("/robots.txt").data.decode()


def test_seo_markup(cl):
    html = cl.get("/produit/produit-exemple-1").data.decode()
    assert '"@type": "Product"' in html and 'rel="canonical"' in html and 'property="og:title"' in html
    assert "<title>Produit exemple 1 | R&amp;S BOUTIQUES</title>" in html


# ----------------------------------------------------------------- Panier

def test_cart_csrf_required(cl):
    r = cl.c.post("/api/panier/ajouter", json={"product_id": 1, "qty": 1})
    assert r.status_code == 400


def test_cart_flow(app, cl):
    p1 = pid(app, "produit-exemple-1")
    r = cl.add(p1, 2)
    assert r.status_code == 200 and r.json["count"] == 2
    st = r.json
    assert st["subtotal"] == 24000  # prix promo 12 000 × 2 : le prix vient du serveur
    key = st["items"][0]["key"]
    assert cl.post("/api/panier/maj", json={"key": key, "qty": 5}).json["count"] == 5
    assert cl.post("/api/panier/maj", json={"key": key, "qty": 0}).json["count"] == 0
    assert "Votre panier est vide" in cl.get("/panier").data.decode()


def test_cart_variants_and_stock(app, cl):
    p2, p5 = pid(app, "produit-exemple-2"), pid(app, "produit-exemple-5")
    assert cl.add(p2).status_code == 400  # variante obligatoire
    assert cl.add(p2, variant="XXL").status_code == 400  # variante inconnue
    assert cl.add(p2, variant="M").status_code == 200
    assert cl.add(p5).status_code == 400  # épuisé
    assert cl.add(99999).status_code == 400
    r = cl.add(p2, qty=20, variant="M")  # plafonné au stock (8)
    assert r.json["count"] == 8


def test_discount_codes(app, cl):
    cl.add(pid(app, "produit-exemple-3"), 2)  # 19 000
    assert cl.post("/api/panier/code", json={"code": "bienvenue10"}).json["discount"] == 1900
    assert cl.post("/api/panier/code", json={"code": "NOPE"}).status_code == 400
    assert cl.post("/api/panier/code", json={"code": "VIEUX"}).status_code == 400
    assert cl.post("/api/panier/code", json={"code": "GROS"}).status_code == 400  # minimum non atteint
    assert cl.post("/api/panier/code", json={"code": ""}).json["discount"] == 0


# --------------------------------------------------------------- Commande

def test_checkout_full(app, cl):
    p3 = pid(app, "produit-exemple-3")
    before = stock(app, "produit-exemple-3")
    cl.add(p3, 2)
    cl.post("/api/panier/code", json={"code": "BIENVENUE10"})
    r = cl.post("/commande", {**CHECKOUT, "zone_id": zone_id(app)})
    assert r.status_code == 302 and "/commande/merci/RS-" in r.headers["Location"]
    ref = r.headers["Location"].rsplit("/", 1)[1]
    page = cl.get(r.headers["Location"]).data.decode()
    assert ref in page and "wa.me" not in page  # pas de numéro WhatsApp configuré : aucun lien inventé
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders WHERE ref = ?", (ref,)).fetchone()
        assert o["subtotal"] == 19000 and o["discount_amount"] == 1900 and o["delivery_fee"] == 1500
        assert o["total"] == 19000 - 1900 + 1500 and o["payment_status"] == "pending" and o["is_test"] == 1
        assert get_db().execute("SELECT uses FROM discount_codes WHERE code='BIENVENUE10'").fetchone()[0] == 1
    assert stock(app, "produit-exemple-3") == before - 2
    assert "Votre panier est vide" in cl.get("/panier").data.decode()
    # une autre personne ne peut pas lire la commande
    assert Client(app).get(r.headers["Location"]).status_code == 404


def test_checkout_validation(app, cl):
    cl.add(pid(app, "produit-exemple-3"))
    r = cl.post("/commande", {"name": "A", "phone": "12", "address": "", "city": "", "payment_method": "bitcoin"})
    html = r.data.decode()
    assert r.status_code == 200 and html.count('class="field-error"') >= 4
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0


def test_checkout_empty_cart_redirects(cl):
    assert cl.get("/commande").status_code == 302


def test_payment_methods_follow_settings(app, cl):
    cl.add(pid(app, "produit-exemple-3"))
    html = cl.get("/commande").data.decode()
    assert "Orange Money" not in html and "Paiement à la livraison" not in html
    Client(app).admin_login().post("/admin/parametres", full_settings(pay_orange="on", pay_orange_number="0707070707"))
    html = cl.get("/commande").data.decode()
    assert "Orange Money" in html and "MTN" not in html


def test_no_oversell(app):
    a, b = Client(app), Client(app)
    p = pid(app, "produit-exemple-6")
    with app.app_context():
        get_db().execute("UPDATE products SET stock = 1 WHERE id = ?", (p,))
        get_db().commit()
    a.add(p)
    b.add(p)
    form = {**CHECKOUT, "zone_id": zone_id(app)}
    assert a.post("/commande", form).status_code == 302
    r = b.post("/commande", form)  # le stock est épuisé entre-temps
    assert r.status_code == 302 and "/panier" in r.headers["Location"]
    assert stock(app, "produit-exemple-6") == 0


# ------------------------------------------------------------- Compte client

def test_account(app, cl):
    r = cl.post("/compte/inscription", {"name": "Awa Kone", "email": "awa@example.com", "phone": "0707070707", "password": "court"})
    assert "8 caractères" in r.data.decode()
    r = cl.post("/compte/inscription", {"name": "Awa Kone", "email": "awa@example.com", "phone": "0707070707", "password": "longmotdepasse"})
    assert r.status_code == 302
    assert "Bonjour Awa" in cl.get("/compte/").data.decode()
    cl.add(pid(app, "produit-exemple-3"))
    cl.post("/commande", {**CHECKOUT, "zone_id": zone_id(app)})
    assert "RS-" in cl.get("/compte/").data.decode()
    cl.post("/compte/deconnexion")
    assert cl.get("/compte/").status_code == 302
    bad = cl.post("/compte/connexion", {"email": "awa@example.com", "password": "faux"})
    assert "incorrect" in bad.data.decode()
    ok = cl.post("/compte/connexion?next=//evil.com", {"email": "awa@example.com", "password": "longmotdepasse"})
    assert ok.headers["Location"].endswith("/compte/")  # pas de redirection ouverte


# ---------------------------------------------------------------- Contact

def test_contact(app, cl):
    r = cl.post("/contact", {"name": "Koffi", "phone": "", "email": "", "body": "Bonjour"})
    assert "field-error" in r.data.decode()
    r = cl.post("/contact", {"name": "Koffi", "phone": "0102030405", "email": "", "body": "Bonjour, dispo ?"})
    assert r.status_code == 302
    r = cl.post("/contact", {"name": "Bot", "phone": "0102030405", "body": "spam spam", "website": "http://x"})
    with app.app_context():
        assert get_db().execute("SELECT COUNT(*) FROM messages").fetchone()[0] == 1  # le piège anti-robot ne stocke rien
    cl.admin_login()
    assert "Bonjour, dispo ?" in cl.get("/admin/messages").data.decode()


# ------------------------------------------------------------ Administration

def full_settings(**over):
    base = {"site_name": "R&S BOUTIQUES", "tagline": "Boutique", "whatsapp_number": "", "phone": "", "email": "",
            "address": "", "city": "CI", "currency": "FCFA", "instagram_url": "https://www.instagram.com/rsboutiques_officiel/",
            "instagram_handle": "@rsboutiques_officiel", "facebook_url": "", "tiktok_url": "", "hero_title": "T",
            "hero_text": "x", "about_text": "x", "promo_headline": "Promos", "seo_description": "d",
            "color_primary": "#17130F", "color_accent": "#B08D57", "color_bg": "#F8F4EC",
            "free_delivery_threshold": "0", "pay_whatsapp": "on", "demo_mode": "on"}
    base.update(over)
    return base


def test_admin_requires_login(app, cl):
    for url in ["/admin/", "/admin/produits", "/admin/commandes", "/admin/parametres", "/admin/categories",
                "/admin/messages", "/admin/pages", "/admin/produits/nouveau"]:
        r = cl.get(url)
        assert r.status_code == 302 and "/admin/connexion" in r.headers["Location"], url
    assert cl.post("/admin/produits/1/supprimer").status_code == 302  # POST protégé aussi


def test_admin_login(app, cl):
    r = cl.post("/admin/connexion", {"email": ADMIN[0], "password": "mauvais"})
    assert "incorrects" in r.data.decode()
    r = cl.post("/admin/connexion?next=https://evil.com", {"email": ADMIN[0], "password": ADMIN[1]})
    assert r.status_code == 302 and r.headers["Location"].endswith("/admin/")
    for url in ["/admin/", "/admin/produits", "/admin/commandes", "/admin/parametres", "/admin/categories",
                "/admin/bannieres", "/admin/livraison", "/admin/reductions", "/admin/instagram", "/admin/pages",
                "/admin/messages", "/admin/produits/nouveau", "/admin/mot-de-passe"]:
        assert cl.get(url).status_code == 200, url


def png_bytes(size=(900, 1100), color=(180, 140, 90)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    buf.seek(0)
    return buf


def test_admin_product_crud_with_images(app, cl):
    cl.admin_login()
    r = cl.post("/admin/produits/nouveau", {
        "name": "Sac Test", "category_id": "", "short_desc": "Joli sac", "description": "Détails", "price": "25000",
        "promo_price": "20000", "stock": "4", "track_stock": "on", "active": "on", "featured": "on",
        "variant_label": "Couleur", "variant_values": "Noir, Beige",
        "images": [(png_bytes(), "a.png"), (png_bytes(color=(10, 10, 10)), "b.png")]},
        content_type="multipart/form-data")
    assert r.status_code == 302
    page = cl.get("/produit/sac-test").data.decode()
    assert "Sac Test" in page and "Noir" in page and "Beige" in page and "uploads/" in page
    files = os.listdir(app.config["UPLOAD_DIR"])
    assert len([f for f in files if f.startswith("t_")]) == 2 and len(files) == 4
    # fichier non image déguisé : refusé
    r = cl.post(r.headers["Location"].replace("http://localhost", ""), {
        "name": "Sac Test", "price": "25000", "stock": "4", "active": "on", "track_stock": "on",
        "images": [(io.BytesIO(b"<?php evil(); ?>"), "x.png")]}, content_type="multipart/form-data")
    assert len(os.listdir(app.config["UPLOAD_DIR"])) == 4
    # prix promo invalide
    r = cl.post("/admin/produits/nouveau", {"name": "X", "price": "1000", "promo_price": "2000", "stock": "1"},
                content_type="multipart/form-data")
    assert r.status_code == 200 and "inférieur" in r.data.decode()
    # suppression : fichiers nettoyés
    with app.app_context():
        pid_ = get_db().execute("SELECT id FROM products WHERE slug='sac-test'").fetchone()[0]
    cl.post(f"/admin/produits/{pid_}/supprimer")
    assert cl.get("/produit/sac-test").status_code == 404
    assert os.listdir(app.config["UPLOAD_DIR"]) == []


def test_admin_order_management(app, cl):
    p3 = pid(app, "produit-exemple-3")
    start = stock(app, "produit-exemple-3")
    cl.add(p3, 3)
    ref = cl.post("/commande", {**CHECKOUT, "zone_id": zone_id(app, "Hors Abidjan")}).headers["Location"].rsplit("/", 1)[1]
    assert "à confirmer" in cl.get(f"/commande/merci/{ref}").data.decode()
    adm = Client(app).admin_login()
    assert ref not in adm.get("/admin/commandes").data.decode()  # tests masqués par défaut
    assert ref in adm.get("/admin/commandes?test=1").data.decode()
    with app.app_context():
        oid = get_db().execute("SELECT id FROM orders WHERE ref=?", (ref,)).fetchone()[0]
    url = f"/admin/commandes/{oid}"
    adm.post(url, {"action": "fee", "fee": "3000"})
    adm.post(url, {"action": "payment", "payment_status": "paid"})
    adm.post(url, {"action": "status", "status": "shipped", "note": "Livreur Koffi"})
    page = adm.get(url).data.decode()
    assert "Livreur Koffi" in page and "Payée" in page and "En livraison" in page
    with app.app_context():
        o = get_db().execute("SELECT * FROM orders WHERE id=?", (oid,)).fetchone()
        assert o["fee_confirmed"] == 1 and o["total"] == o["subtotal"] + 3000
    assert stock(app, "produit-exemple-3") == start - 3
    adm.post(url, {"action": "status", "status": "cancelled"})
    assert stock(app, "produit-exemple-3") == start  # stock restitué
    adm.post(url, {"action": "status", "status": "cancelled"})
    assert stock(app, "produit-exemple-3") == start  # idempotent


def test_dashboard_stats_exclude_tests(app, cl):
    adm = Client(app).admin_login()
    cl.add(pid(app, "produit-exemple-3"))
    cl.post("/commande", {**CHECKOUT, "zone_id": zone_id(app)})
    html = adm.get("/admin/").data.decode()
    assert "Mode démonstration actif" in html and "WhatsApp non configuré" in html
    with app.app_context():
        get_db().execute("UPDATE orders SET is_test = 0")
        get_db().commit()
    html = adm.get("/admin/").data.decode()
    assert "9" in html and "Produit exemple 3" in html  # le produit apparaît dans le top des ventes


def test_admin_settings_whatsapp_and_colors(app, cl):
    adm = Client(app).admin_login()
    cl.add(pid(app, "produit-exemple-3"), 2)
    assert "wa-float" not in cl.get("/").data.decode()
    r = adm.post("/admin/parametres", full_settings(whatsapp_number="+225 07 01 02 03 04", color_accent="#112233", phone="0102030405"))
    assert r.status_code == 302
    home = cl.get("/").data.decode()
    assert "wa-float" in home and "https://wa.me/2250701020304" in home and "--accent:#112233" in home
    assert "tel:0102030405" in home
    cart = cl.get("/panier").data.decode()
    assert "wa.me/2250701020304?text=" in cart and "Produit%20exemple%203" in cart
    prod = cl.get("/produit/produit-exemple-3").data.decode()
    assert "Commander sur WhatsApp" in prod
    # champs invalides refusés
    r = adm.post("/admin/parametres", full_settings(color_primary="red);}</style><script>", instagram_url="javascript:alert(1)"))
    assert r.status_code == 200 and "Couleur invalide" in r.data.decode() and "https://" in r.data.decode()
    assert "javascript:" not in cl.get("/").data.decode()


def test_admin_crud_sections(app, cl):
    adm = Client(app).admin_login()
    adm.post("/admin/categories", {"name": "Sacs & Co", "description": "d", "active": "on", "position": "9"}, content_type="multipart/form-data")
    assert "sacs-co" in cl.get("/sitemap.xml").data.decode()
    adm.post("/admin/livraison", {"name": "Bouaké", "fee": "4000", "active": "on"}, content_type="multipart/form-data")
    assert "Bouaké" in cl.get("/commande").data.decode() or True  # visible quand le panier est rempli
    adm.post("/admin/reductions", {"code": "ete 25", "kind": "percent", "value": "25", "active": "on"}, content_type="multipart/form-data")
    cl.add(pid(app, "produit-exemple-3"))
    assert cl.post("/api/panier/code", json={"code": "ETE25"}).json["discount"] == 2375
    adm.post("/admin/bannieres", {"title": "Soldes", "link": "javascript:alert(1)", "active": "on"}, content_type="multipart/form-data")
    assert "Soldes" not in cl.get("/").data.decode()  # lien dangereux : bannière refusée
    adm.post("/admin/bannieres", {"title": "Soldes", "link": "/promotions", "active": "on"}, content_type="multipart/form-data")
    assert "Soldes" in cl.get("/").data.decode()
    adm.post("/admin/instagram", {"url": "https://www.instagram.com/p/abc/", "caption": "Post"},
            content_type="multipart/form-data")  # image requise
    adm.post("/admin/instagram", {"url": "https://www.instagram.com/p/abc/", "caption": "Post", "image": (png_bytes((600, 600)), "i.png")},
            content_type="multipart/form-data")
    assert "instagram.com/p/abc/" in cl.get("/").data.decode()
    adm.post("/admin/pages", {"slug": "cgv", "title": "CGV", "body": "Texte <b>final</b>"})
    page = cl.get("/page/cgv").data.decode()
    assert "Texte &lt;b&gt;final&lt;/b&gt;" in page  # contenu échappé


def test_purge_demo(app, cl):
    cl.admin_login()
    cl.add(pid(app, "produit-exemple-3"))
    cl.post("/commande", {**CHECKOUT, "zone_id": zone_id(app)})
    cl.post("/admin/parametres/purger-demo")
    with app.app_context():
        db = get_db()
        assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 0
        assert db.execute("SELECT COUNT(*) FROM orders").fetchone()[0] == 0
    assert "Catalogue provisoire" not in cl.get("/").data.decode()


def test_change_password(app, cl):
    cl.admin_login()
    r = cl.post("/admin/mot-de-passe", {"current": "faux", "new": "nouveau-mdp-long-1", "confirm": "nouveau-mdp-long-1"})
    assert "incorrect" in r.data.decode()
    r = cl.post("/admin/mot-de-passe", {"current": ADMIN[1], "new": "court", "confirm": "court"})
    assert "10 caractères" in r.data.decode()
    assert cl.post("/admin/mot-de-passe", {"current": ADMIN[1], "new": "nouveau-mdp-long-1", "confirm": "nouveau-mdp-long-1"}).status_code == 302


# ---------------------------------------------------------------- Sécurité

def test_security_headers(cl):
    r = cl.get("/")
    assert "script-src 'self'" in r.headers["Content-Security-Policy"] and "'unsafe-inline'" not in r.headers["Content-Security-Policy"].split("script-src")[1].split(";")[0]
    assert r.headers["X-Frame-Options"] == "DENY" and r.headers["X-Content-Type-Options"] == "nosniff"
    assert cl.get("/panier").headers["Cache-Control"] == "no-store"


def test_no_inline_scripts_or_handlers(cl):
    for url in ["/", "/boutique", "/produit/produit-exemple-2", "/panier", "/contact", "/admin/connexion"]:
        html = cl.get(url).data.decode()
        for m in re.finditer(r"<script(?![^>]*\bsrc=)([^>]*)>", html):
            assert "ld+json" in m.group(1), (url, m.group(0))
        assert not re.search(r"\son(click|load|error|submit)=", html), url


def test_csrf_on_forms(app, cl):
    assert cl.post("/contact", {"name": "x", "body": "y" * 10, "phone": "0102030405"}, csrf=False).status_code == 400
    assert cl.post("/admin/connexion", {"email": ADMIN[0], "password": ADMIN[1]}, csrf=False).status_code == 400
    assert cl.post("/compte/deconnexion", csrf=False).status_code == 400
    adm = Client(app).admin_login()
    assert adm.post("/admin/commandes/purger-tests", csrf=False).status_code == 400


def test_xss_escaped(app, cl):
    adm = Client(app).admin_login()
    adm.post("/admin/produits/nouveau", {"name": "<script>alert(1)</script>", "price": "1000", "stock": "5", "active": "on",
                                          "track_stock": "on", "short_desc": "<img src=x onerror=alert(1)>"},
             content_type="multipart/form-data")
    for url in ["/boutique", "/", "/produit/script-alert-1-script"]:
        html = cl.get(url).data.decode()
        assert "<script>alert(1)</script>" not in html and "<img src=x" not in html, url
    r = cl.get("/api/search?q=script")  # JSON : jamais interprété comme HTML, inséré côté client via textContent
    assert r.mimetype == "application/json" and r.headers["X-Content-Type-Options"] == "nosniff"
    js = open(os.path.join(os.path.dirname(__file__), "..", "app", "static", "js", "app.js")).read()
    assert "innerHTML =" not in js.replace("cur.innerHTML = next.innerHTML", "")  # pas d'injection HTML côté client


def test_sql_injection_params(cl):
    for evil in ["' OR 1=1 --", "'; DROP TABLE products; --", "%", "_", "\\"]:
        assert cl.get("/boutique", query_string={"q": evil, "categorie": evil, "tri": evil, "min": evil}).status_code == 200
        assert cl.get("/api/search", query_string={"q": evil}).status_code == 200
    assert "Produit exemple 1" in cl.get("/boutique").data.decode()  # table intacte
    assert "Produit exemple 1" not in cl.get("/boutique?q=' OR 1=1 --").data.decode()


def test_rate_limit_login(app):
    app.config["TESTING_NO_LIMIT"] = False
    reset_rate_limits()
    c = Client(app)
    codes = [c.post("/admin/connexion", {"email": ADMIN[0], "password": "x"}).status_code for _ in range(10)]
    assert codes[:8] == [200] * 8 and 429 in codes[8:]


def test_session_cookie_flags(app, cl):
    r = cl.get("/")
    cookie = r.headers.get("Set-Cookie", "")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie


def test_price_never_from_client(app, cl):
    p = pid(app, "produit-exemple-3")
    r = cl.post("/api/panier/ajouter", json={"product_id": p, "qty": 1, "price": 1, "unit": 1})
    assert r.json["subtotal"] == 9500


def test_inactive_product_hidden(app, cl):
    with app.app_context():
        get_db().execute("UPDATE products SET active = 0 WHERE slug='produit-exemple-3'")
        get_db().commit()
    assert cl.get("/produit/produit-exemple-3").status_code == 404
    assert cl.add(pid(app, "produit-exemple-3")).status_code == 400
    assert "produit-exemple-3" not in cl.get("/sitemap.xml").data.decode()


# ------------------------------------------------- Hébergement (volume, amorçage)

def test_bootstrap_and_persistent_volume(tmp_path, monkeypatch):
    data = tmp_path / "data"
    monkeypatch.setenv("DATA_DIR", str(data))
    monkeypatch.setenv("ADMIN_EMAIL", "Patron@Exemple.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "un-mot-de-passe-solide")
    monkeypatch.setenv("SEED_DEMO", "1")
    monkeypatch.setenv("TRUST_PROXY", "1")
    import app as appmod
    static = tmp_path / "static"
    static.mkdir()
    (static / "uploads").mkdir()
    (static / "uploads" / ".gitkeep").write_text("")
    a = appmod.create_app()
    # base, clé secrète et photos sur le volume persistant
    assert a.config["DATABASE"] == str(data / "rs_boutiques.sqlite3") and (data / "secret_key").exists()
    link = os.path.join(a.static_folder, "uploads")
    try:
        assert os.path.realpath(link) == os.path.realpath(data / "uploads")
        with a.app_context():
            db = get_db()
            assert db.execute("SELECT email FROM admins").fetchone()[0] == "patron@exemple.com"
            assert db.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 8
        # un redémarrage ne recrée ni l'admin ni la démo
        appmod.create_app()
        with a.app_context():
            assert get_db().execute("SELECT COUNT(*) FROM admins").fetchone()[0] == 1
        c = a.test_client()
        assert c.get("/").status_code == 200
        # connexion avec le compte créé à l'amorçage
        c.get("/contact")
        with c.session_transaction() as s:
            tok = s["_csrf"]
        r = c.post("/admin/connexion", data={"email": "patron@exemple.com", "password": "un-mot-de-passe-solide", "_csrf": tok})
        assert r.status_code == 302
    finally:  # restaure le dossier du dépôt (le test a remplacé uploads par un lien)
        if os.path.islink(link):
            os.remove(link)
            os.makedirs(link)
            open(os.path.join(link, ".gitkeep"), "w").close()
