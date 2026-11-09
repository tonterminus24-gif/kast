"""Données PROVISOIRES de démonstration.

Rien ici ne décrit la vraie offre de R&S BOUTIQUES : noms et prix sont fictifs,
marqués `placeholder = 1`, et supprimables en un clic depuis
Administration > Paramètres > « Supprimer les données provisoires ».
"""
from .db import get_db, now_iso


def seed_demo(force=False):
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
    db.execute("INSERT INTO delivery_zones(name, fee, position) VALUES ('Abidjan', NULL, 0)")
    db.execute("INSERT INTO delivery_zones(name, fee, position) VALUES ('Hors Abidjan', NULL, 1)")
    db.commit()
    return True
