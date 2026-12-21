"""Données PROVISOIRES de démonstration.

Rien ici ne décrit la vraie offre de KAST : noms et prix sont fictifs,
marqués `placeholder = 1`, et supprimables en un clic depuis
Administration > Paramètres > « Supprimer les données provisoires ».
"""
import os

from werkzeug.datastructures import FileStorage

from .db import get_db, get_settings, now_iso, set_setting
from .security import save_image

IMG_DIR = os.path.join(os.path.dirname(__file__), "seed_images")

# Photos fournies par la boutique (dossier seed_images), au format 4:5.
# Les noms décrivent les photos ; les prix, stocks et tailles restent provisoires.
PRODUCT_PHOTOS = {
    "Sweat col rond": ['sweat-1', 'sweat-2', 'sweat-3'],
    "Ensemble dégradé": ['ensemble-degrade-1', 'ensemble-degrade-2', 'ensemble-degrade-3'],
    "Polo": ['polo-1', 'polo-2', 'polo-3'],
    "Tee-shirt manches longues": ['manches-longues-1', 'manches-longues-2'],
    "Débardeur": ['debardeur-1', 'debardeur-2'],
    "Sweat à capuche": ['sweat-capuche-1', 'sweat-capuche-2'],
    "Ensemble jogging": ['jogging-1', 'jogging-2', 'jogging-3'],
    "Casquette": ['casquette-1', 'casquette-2', 'casquette-3', 'casquette-4', 'casquette-5'],
    "Maillot": ['maillot-1', 'maillot-2', 'maillot-3'],
}
INSTAGRAM = [  # (photo, légende)
    ("boutique-1", "La boutique KAST"),
    ("jogging-1", "Ensemble jogging"),
    ("manches-longues-2", "Tee-shirts manches longues"),
    ("casquette-1", "Nos casquettes"),
    ("debardeur-1", "Nos débardeurs"),
    ("maillot-1", "Maillots"),
]


SLUGS = dict(zip(PRODUCT_PHOTOS, ['sweat-col-rond', 'ensemble-degrade', 'polo', 'tee-shirt-manches-longues', 'debardeur', 'sweat-a-capuche', 'ensemble-jogging', 'casquette', 'maillot']))


def seed_demo(force=False, with_media=False):
    db = get_db()
    if not force and db.execute("SELECT 1 FROM products LIMIT 1").fetchone():
        return False
    cats = [("Hauts", "hauts"),
            ("Ensembles", "ensembles"),
            ("Accessoires et maillots", "accessoires-maillots")]
    for i, (name, slug) in enumerate(cats):
        db.execute("INSERT OR IGNORE INTO categories(name, slug, description, position, placeholder) VALUES (?,?,?,?,1)",
                   (name, slug, "Catégorie provisoire — à remplacer depuis l'administration.", i))
    ids = [r["id"] for r in db.execute("SELECT id FROM categories WHERE placeholder = 1 ORDER BY id")]
    prods = [
        # nom, cat, prix, promo, stock, featured, new, variantes
        ("Sweat col rond", 0, 15000, 12000, 12, 1, 0, ""),
        ("Ensemble dégradé", 1, 22500, None, 8, 1, 1, "S,M,L"),
        ("Polo", 0, 9500, None, 20, 0, 1, ""),
        ("Tee-shirt manches longues", 0, 7500, None, 5, 1, 0, "Noir,Blanc"),
        ("Débardeur", 0, 5000, None, 10, 0, 0, ""),
        ("Sweat à capuche", 0, 18000, None, 15, 0, 1, ""),
        ("Ensemble jogging", 1, 27500, None, 6, 0, 1, "S,M,L,XL"),
        ("Casquette", 2, 7500, 6000, 30, 0, 0, ""),
        ("Maillot", 2, 12500, None, 10, 0, 1, ""),
    ]
    for name, ci, price, promo, stock, feat, new, variants in prods:
        slug = SLUGS[name]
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


def _remove_old_demo():
    """Une seule fois, sur une base déjà en service : retire les anciens exemples et leurs photos."""
    db = get_db()
    if get_settings().get("photos_kast") == "1":
        return
    old = db.execute("SELECT 1 FROM products WHERE placeholder = 1 AND name LIKE 'Produit exemple %'").fetchone()
    if old:
        db.execute("DELETE FROM products WHERE placeholder = 1 AND name LIKE 'Produit exemple %'")
        db.execute("DELETE FROM categories WHERE placeholder = 1 AND name LIKE 'Catégorie exemple %'")
        db.execute("DELETE FROM instagram_posts")
        set_setting("hero_image", "")
        db.commit()
        seed_demo(force=True)
    set_setting("photos_kast", "1")


def seed_media():
    """Ajoute les photos fournies par la boutique, sans jamais écraser l'existant (idempotent)."""
    db = get_db()
    _remove_old_demo()
    # photos des produits de démonstration qui n'en ont pas
    rows = db.execute("SELECT p.id, p.name FROM products p WHERE p.placeholder = 1 AND NOT EXISTS "
                      "(SELECT 1 FROM product_images WHERE product_id = p.id) ORDER BY p.id").fetchall()
    for r in rows:
        for i, photo in enumerate(PRODUCT_PHOTOS.get(r["name"], [])):
            path = _upload(photo)
            if path:
                db.execute("INSERT INTO product_images(product_id, path, position) VALUES (?,?,?)", (r["id"], path, i))
    s = get_settings()
    if not s.get("hero_image"):
        path = _upload("jogging-1")
        if path:
            set_setting("hero_image", path)
    if not db.execute("SELECT 1 FROM instagram_posts LIMIT 1").fetchone():
        for i, (photo, caption) in enumerate(INSTAGRAM):
            path = _upload(photo)
            if path:
                db.execute("INSERT INTO instagram_posts(image, url, caption, position) VALUES (?,?,?,?)",
                           (path, "", caption, i))
    db.commit()
