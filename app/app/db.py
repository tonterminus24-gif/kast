"""Accès base de données (SQLite) et paramètres du site.

Toutes les requêtes SQL sont paramétrées (aucune concaténation de valeurs
utilisateur) : protection contre les injections SQL.
"""
import sqlite3
from datetime import datetime, timezone

from flask import current_app, g

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL DEFAULT '');

CREATE TABLE IF NOT EXISTS admins (
  id INTEGER PRIMARY KEY, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS customers (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT UNIQUE NOT NULL,
  phone TEXT NOT NULL DEFAULT '', password_hash TEXT NOT NULL, created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS categories (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL,
  description TEXT NOT NULL DEFAULT '', image TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1,
  placeholder INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS products (
  id INTEGER PRIMARY KEY,
  category_id INTEGER REFERENCES categories(id) ON DELETE SET NULL,
  name TEXT NOT NULL, slug TEXT UNIQUE NOT NULL,
  short_desc TEXT NOT NULL DEFAULT '', description TEXT NOT NULL DEFAULT '',
  price INTEGER NOT NULL CHECK (price >= 0),
  promo_price INTEGER CHECK (promo_price IS NULL OR promo_price >= 0),
  stock INTEGER NOT NULL DEFAULT 0, track_stock INTEGER NOT NULL DEFAULT 1,
  featured INTEGER NOT NULL DEFAULT 0, is_new INTEGER NOT NULL DEFAULT 0,
  sold_count INTEGER NOT NULL DEFAULT 0, views INTEGER NOT NULL DEFAULT 0,
  variant_label TEXT NOT NULL DEFAULT '', variant_values TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1, placeholder INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_products_cat ON products(category_id);
CREATE INDEX IF NOT EXISTS idx_products_active ON products(active);

CREATE TABLE IF NOT EXISTS product_images (
  id INTEGER PRIMARY KEY,
  product_id INTEGER NOT NULL REFERENCES products(id) ON DELETE CASCADE,
  path TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS banners (
  id INTEGER PRIMARY KEY, title TEXT NOT NULL, subtitle TEXT NOT NULL DEFAULT '',
  image TEXT NOT NULL DEFAULT '', link TEXT NOT NULL DEFAULT '', cta TEXT NOT NULL DEFAULT '',
  position INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS discount_codes (
  id INTEGER PRIMARY KEY, code TEXT UNIQUE NOT NULL,
  kind TEXT NOT NULL CHECK (kind IN ('percent','fixed')), value INTEGER NOT NULL CHECK (value > 0),
  min_order INTEGER NOT NULL DEFAULT 0, max_uses INTEGER NOT NULL DEFAULT 0,
  uses INTEGER NOT NULL DEFAULT 0, expires_at TEXT NOT NULL DEFAULT '',
  active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS delivery_zones (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, fee INTEGER,
  position INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY, ref TEXT UNIQUE NOT NULL,
  customer_id INTEGER REFERENCES customers(id) ON DELETE SET NULL,
  name TEXT NOT NULL, phone TEXT NOT NULL, address TEXT NOT NULL, city TEXT NOT NULL,
  zone_name TEXT NOT NULL DEFAULT '', delivery_fee INTEGER NOT NULL DEFAULT 0,
  fee_confirmed INTEGER NOT NULL DEFAULT 1,
  subtotal INTEGER NOT NULL, discount_code TEXT NOT NULL DEFAULT '',
  discount_amount INTEGER NOT NULL DEFAULT 0, total INTEGER NOT NULL,
  payment_method TEXT NOT NULL, payment_status TEXT NOT NULL DEFAULT 'pending',
  status TEXT NOT NULL DEFAULT 'pending', note TEXT NOT NULL DEFAULT '',
  is_test INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_orders_created ON orders(created_at);

CREATE TABLE IF NOT EXISTS order_items (
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  product_id INTEGER REFERENCES products(id) ON DELETE SET NULL,
  name TEXT NOT NULL, variant TEXT NOT NULL DEFAULT '',
  unit_price INTEGER NOT NULL, qty INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS order_events (
  id INTEGER PRIMARY KEY,
  order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
  label TEXT NOT NULL, note TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS instagram_posts (
  id INTEGER PRIMARY KEY, image TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
  caption TEXT NOT NULL DEFAULT '', position INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS testimonials (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, city TEXT NOT NULL DEFAULT '',
  body TEXT NOT NULL, position INTEGER NOT NULL DEFAULT 0, active INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE IF NOT EXISTS pages (
  slug TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT NOT NULL DEFAULT '',
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS messages (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '',
  email TEXT NOT NULL DEFAULT '', body TEXT NOT NULL, handled INTEGER NOT NULL DEFAULT 0,
  created_at TEXT NOT NULL
);
"""

DEFAULT_SETTINGS = {
    "site_name": "KAST",
    "tagline": "Boutique en ligne",
    "logo": "",
    "whatsapp_number": "2250554268439",
    "phone": "",
    "email": "",
    "address": "Angré · Yopougon · Koumassi · Bingerville",
    "city": "Abidjan, Côte d'Ivoire",
    "opening_hours": "Du lundi au samedi, de 10h à 20h",
    "instagram_url": "",
    "instagram_handle": "",
    "facebook_url": "",
    "tiktok_url": "",
    "hero_title": "Le style KAST, livré chez vous",
    "hero_text": "Découvrez nos produits, commandez en ligne et faites-vous livrer. "
                 "Une question ? Écrivez-nous directement sur WhatsApp.",
    "hero_image": "",
    "about_text": "KAST est une boutique ivoirienne présente sur Instagram. "
                  "Retrouvez ici l'ensemble de nos produits et commandez simplement. "
                  "Nos boutiques (Angré, Yopougon, Koumassi, Bingerville) sont ouvertes du lundi au samedi, de 10h à 20h.",
    "promo_headline": "Nos offres du moment",
    "color_primary": "#15120F",
    "color_accent": "#CC0052",
    "color_bg": "#F5F0E8",
    "currency": "FCFA",
    "demo_mode": "1",
    "demo_seeded": "0",
    "free_delivery_threshold": "0",
    "pay_whatsapp": "1",
    "pay_cod": "0",
    "pay_orange": "0",
    "pay_orange_number": "",
    "pay_mtn": "0",
    "pay_mtn_number": "",
    "pay_wave": "0",
    "pay_wave_number": "",
    "seo_description": "KAST : boutique en ligne en Côte d'Ivoire. "
                       "Commandez vos produits et faites-vous livrer.",
}

DEFAULT_PAGES = {
    "cgv": ("Conditions générales de vente",
            "[TEXTE PROVISOIRE — à compléter et à faire valider par KAST]\n\n"
            "1. Objet\nLes présentes conditions régissent les ventes réalisées via ce site.\n\n"
            "2. Prix\nLes prix sont indiqués en francs CFA (FCFA). La boutique peut les modifier à tout moment ; "
            "le prix applicable est celui affiché lors de la commande.\n\n"
            "3. Commande\nLa commande est enregistrée après validation du formulaire. "
            "La boutique contacte le client pour confirmer la commande, le paiement et la livraison.\n\n"
            "4. Paiement\nLes modes de paiement proposés sont ceux affichés lors de la commande.\n\n"
            "5. Livraison et retours\nVoir la page « Livraison et retours »."),
    "confidentialite": ("Politique de confidentialité",
            "[TEXTE PROVISOIRE — à compléter et à faire valider par KAST]\n\n"
            "Données collectées : nom, téléphone, adresse de livraison, e-mail (compte client). "
            "Ces données servent uniquement à traiter les commandes et à contacter les clients.\n\n"
            "Elles ne sont ni vendues ni cédées à des tiers. Le client peut demander l'accès, "
            "la rectification ou la suppression de ses données en contactant la boutique."),
    "livraison-retours": ("Livraison et retours",
            "[TEXTE PROVISOIRE — à compléter par KAST]\n\n"
            "Livraison : les zones et frais de livraison sont indiqués lors de la commande. "
            "Les délais sont confirmés par la boutique.\n\n"
            "Retours : les conditions de retour et d'échange sont à définir par la boutique."),
    "a-propos": ("À propos", ""),
}


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_exc=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def q(sql, args=(), one=False):
    cur = get_db().execute(sql, args)
    rows = cur.fetchall()
    cur.close()
    if one:
        return rows[0] if rows else None
    return rows


def execute(sql, args=()):
    db = get_db()
    cur = db.execute(sql, args)
    db.commit()
    return cur.lastrowid


def get_settings():
    if "settings" not in g:
        data = dict(DEFAULT_SETTINGS)
        for row in q("SELECT key, value FROM settings"):
            data[row["key"]] = row["value"]
        g.settings = data
    return g.settings


def set_setting(key, value):
    execute(
        "INSERT INTO settings(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    g.pop("settings", None)


def init_db(app):
    """Crée les tables et les pages légales par défaut (idempotent)."""
    conn = sqlite3.connect(app.config["DATABASE"])
    conn.execute("PRAGMA journal_mode = WAL")
    conn.executescript(SCHEMA)
    for slug, (title, body) in DEFAULT_PAGES.items():
        conn.execute(
            "INSERT OR IGNORE INTO pages(slug, title, body, updated_at) VALUES(?,?,?,?)",
            (slug, title, body, now_iso()),
        )
    # Migration : anciennes couleurs par défaut -> nouvelle direction artistique
    # (une couleur choisie par la boutique n'est jamais touchée).
    for key, olds, new in (("color_primary", ("#17130F", "#111111", "#F2EBDD"), "#15120F"),
                           ("color_accent", ("#B08D57", "#FF4F1F", "#C9B27C", "#CF2A2E"), "#CC0052"),
                           ("color_bg", ("#F8F4EC", "#F3F2EE", "#0E0D0C"), "#F5F0E8")):
        for old in olds:
            conn.execute("UPDATE settings SET value = ? WHERE key = ? AND value = ?", (new, key, old))
    conn.execute("UPDATE settings SET value = ? WHERE key = 'hero_title' AND value = ?",
                 ("Le style KAST, livré chez vous", "Bienvenue chez KAST"))
    # Migration : ancien nom -> KAST dans une base déjà en service.
    for table, column in (("settings", "value"), ("pages", "body")):
        for old in ("R&S BOUTIQUES", "R&S Boutiques", "R-STORE", "R&S"):
            conn.execute(f"UPDATE {table} SET {column} = REPLACE({column}, ?, 'KAST')", (old,))
    conn.execute("UPDATE settings SET value = '' WHERE value IN (?, ?)",
                 ("https://www.instagram.com/rsboutiques_officiel/", "@rsboutiques_officiel"))
    # Numéro WhatsApp de la boutique, si aucun n'a encore été saisi.
    conn.execute("UPDATE settings SET value = '2250554268439' WHERE key = 'whatsapp_number' AND value = ''")
    conn.commit()
    conn.close()
