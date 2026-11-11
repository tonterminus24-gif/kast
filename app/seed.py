"""Données PROVISOIRES de démonstration.

Rien ici ne décrit la vraie offre de R&S BOUTIQUES : noms et prix sont fictifs,
marqués `placeholder = 1`, et supprimables en un clic depuis
Administration > Paramètres > « Supprimer les données provisoires ».
"""
import os

from werkzeug.datastructures import FileStorage

from .db import get_db, get_settings, now_iso, set_setting
from .security import save_image

IMG_DIR = os.path.join(os.path.dirname(__file__), "seed_images")

# Photos fournies par la boutique (captures de son Instagram), nettoyées et recadrées en 4:5.
# Produit de démo n -> photo (les produits restent provisoires : noms et prix fictifs).
PRODUCT_PHOTOS = ["beige", "vert", "mauve", "leopard", "lilas", "rouge", "rouille", "jaune"]
INSTAGRAM = [  # (photo, légende) — légendes purement descriptives
    ("rose", "Campagne R-STORE ROSE"),
    ("ouverts", "Les boutiques R-STORE sont ouvertes du lundi au samedi, de 10h à 20h"),
    ("sacs", "Les sacs R-STORE"),
    ("groupe", "Tenues R-STORE"),
    ("tissu", "Tissu et ciseaux : l'atelier"),
    ("couture", "À la machine : la couture"),
]


def seed_demo(force=False, with_media=False):
    db = get_db()
    if not force and db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        return False
    cats = [("Catégorie exemple 1", "categorie-exemple-1"),
            ("Catégorie exemple 2", "categorie-exemple-2"),
            ("Catégorie exemple 3", "categorie-exemple-3")]
    for i, (name, slug) in enumerate(cats):
        db.execute("INSERT OR IGNORE INTO categories(name, slug, description, position, placeholder) VALUES (?,?,?,?,1)",
                   (name, slug, "Catégorie provisoire — à remplacer depuis l'administration.", i))
    ids = [r["id"] for r in db.execute("SELECT id FROM categories WHERE placeholder = 1 ORDER BY id")]
    prods = [
        # nom, cat, prix, promo, stock, featured, new, variantes
        ("Produit exemple 1", 0, 15000, 12000, 12, 1, 0, ""),
        ("Produit exemple 2", 0, 22500, None, 8, 1, 1, "S,M,L"),
        ("Produit exemple 3", 1, 9500, None, 20, 0, 1, ""),
        ("Produit exemple 4", 1, 31000, 26000, 5, 1, 0, "Noir,Beige"),
        ("Produit exemple 5", 2, 12500, None, 0, 0, 0, ""),
        ("Produit exemple 6", 2, 18000, None, 15, 0, 1, ""),
        ("Produit exemple 7", 0, 27500, None, 6, 0, 1, "38,39,40,41"),
        ("Produit exemple 8", 1, 7500, 6000, 30, 0, 0, ""),
    ]
    for name, ci, price, promo, stock, feat, new, variants in prods:
        slug = name.lower().replace(" ", "-")
        db.execute(
            "INSERT OR IGNORE INTO products(category_id, name, slug, short_desc, description, price, promo_price,"
            " stock, featured, is_new, variant_label, variant_values, placeholder, created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
            (ids[ci], name, slug, "Produit provisoire de démonstration.",
             "Description provisoire. Remplacez ce produit par un vrai article depuis l'administration "
             "(photos, prix, stock, variantes).", price, promo, stock, feat, new,
             "Option" if variants else "", variants, now_iso()))
    if not db.execute("SELECT 1 FROM delivery_zones LIMIT 1").fetchone():
        db.execute("INSERT INTO delivery_zones(name, fee, position) VALUES ('Abidjan', NULL, 0)")
        db.execute("INSERT INTO delivery_zones(name, fee, position) VALUES ('Hors Abidjan', NULL, 1)")
    db.commit()
    if with_media:
        seed_media()
    return True


def _upload(name):
    """Ré-encode une photo du dossier seed_images via save_image (validation + WebP)."""
    path = os.path.join(IMG_DIR, f"{name}.jpg")
    if not os.path.exists(path):
        return None
    with open(path, "rb") as fh:
        return save_image(FileStorage(stream=fh, filename=f"{name}.jpg"))


def seed_media():
    """Ajoute les photos fournies par la boutique, sans jamais écraser l'existant (idempotent)."""
    db = get_db()
    # photos des produits de démonstration qui n'en ont pas
    rows = db.execute("SELECT p.id, p.name FROM products p WHERE p.placeholder = 1 AND NOT EXISTS "
                      "(SELECT 1 FROM product_images WHERE product_id = p.id) ORDER BY p.id").fetchall()
    for r in rows:
        try:
            n = int(r["name"].rsplit(" ", 1)[1]) - 1
        except (ValueError, IndexError):
            continue
        if 0 <= n < len(PRODUCT_PHOTOS):
            path = _upload(PRODUCT_PHOTOS[n])
            if path:
                db.execute("INSERT INTO product_images(product_id, path, position) VALUES (?,?,0)", (r["id"], path))
    s = get_settings()
    if not s.get("hero_image"):
        path = _upload("sacs")
        if path:
            set_setting("hero_image", path)
    if not db.execute("SELECT 1 FROM instagram_posts LIMIT 1").fetchone():
        for i, (photo, caption) in enumerate(INSTAGRAM):
            path = _upload(photo)
            if path:
                db.execute("INSERT INTO instagram_posts(image, url, caption, position) VALUES (?,?,?,?)",
                           (path, "", caption, i))
    db.commit()
