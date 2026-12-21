"""Logique métier : catalogue, panier, codes de réduction, commandes, WhatsApp."""
import re
import secrets
from datetime import datetime, timezone
from urllib.parse import quote

from flask import session

from .db import get_db, get_settings, now_iso, q

STATUSES = [
    ("pending", "En attente"),
    ("confirmed", "Confirmée"),
    ("preparing", "En préparation"),
    ("shipped", "En livraison"),
    ("delivered", "Livrée"),
    ("cancelled", "Annulée"),
]
STATUS_LABEL = dict(STATUSES)
PAYMENT_STATUS = {"pending": "Paiement en attente", "paid": "Payée", "refunded": "Remboursée"}

PRODUCT_SELECT = """
SELECT p.*,
  c.name AS category_name, c.slug AS category_slug,
  (SELECT path FROM product_images WHERE product_id = p.id ORDER BY position, id LIMIT 1) AS image,
  (SELECT path FROM product_images WHERE product_id = p.id ORDER BY position, id LIMIT 1 OFFSET 1) AS image2,
  CASE WHEN p.promo_price IS NOT NULL AND p.promo_price > 0 AND p.promo_price < p.price
       THEN p.promo_price ELSE p.price END AS eff_price,
  CASE WHEN p.promo_price IS NOT NULL AND p.promo_price > 0 AND p.promo_price < p.price
       THEN 1 ELSE 0 END AS on_sale,
  CASE WHEN p.track_stock = 0 OR p.stock > 0 THEN 1 ELSE 0 END AS in_stock
FROM products p LEFT JOIN categories c ON c.id = p.category_id
"""


def get_product(slug=None, pid=None, only_active=True):
    where, arg = ("p.slug = ?", slug) if slug is not None else ("p.id = ?", pid)
    if only_active:
        where += " AND p.active = 1"
    return q(PRODUCT_SELECT + " WHERE " + where, (arg,), one=True)


def product_images(pid):
    return [r["path"] for r in q(
        "SELECT path FROM product_images WHERE product_id = ? ORDER BY position, id", (pid,))]


def list_products(where="", args=(), order="p.created_at DESC", limit=None, offset=0):
    sql = PRODUCT_SELECT + " WHERE p.active = 1 AND (c.id IS NULL OR c.active = 1)"
    if where:
        sql += " AND " + where
    sql += f" ORDER BY {order}"
    if limit is not None:
        sql += " LIMIT ? OFFSET ?"
        args = tuple(args) + (limit, offset)
    return q(sql, args)


SORTS = {
    "popularite": "(p.sold_count * 5 + p.views) DESC, p.created_at DESC",
    "nouveautes": "p.created_at DESC",
    "prix-asc": "eff_price ASC",
    "prix-desc": "eff_price DESC",
}


def variants_of(p):
    return [v.strip() for v in (p["variant_values"] or "").split(",") if v.strip()]


# ---------------------------------------------------------------- Panier
# Le panier vit dans la session signée : { "<id>|<variante>": quantité }

def _cart():
    return session.setdefault("cart", {})


def cart_key(pid, variant):
    return f"{pid}|{variant}"


def cart_add(pid, variant, qty):
    p = get_product(pid=pid)
    if not p:
        return "Produit introuvable."
    variants = variants_of(p)
    if variants and variant not in variants:
        return f"Choisissez : {p['variant_label'] or 'une option'}."
    if not variants:
        variant = ""
    if not p["in_stock"]:
        return "Ce produit est momentanément indisponible."
    cart = _cart()
    key = cart_key(pid, variant)
    new_qty = cart.get(key, 0) + qty
    if p["track_stock"]:
        new_qty = min(new_qty, p["stock"])
    cart[key] = max(1, min(new_qty, 99))
    session.modified = True
    return None


def cart_set(key, qty):
    cart = _cart()
    if key not in cart:
        return
    if qty <= 0:
        del cart[key]
    else:
        pid = int(key.split("|", 1)[0])
        p = get_product(pid=pid)
        limit = p["stock"] if p and p["track_stock"] else 99
        cart[key] = min(qty, max(limit, 1), 99)
    session.modified = True


def cart_clear():
    session.pop("cart", None)
    session.pop("discount_code", None)


def cart_lines():
    """Lignes du panier recalculées depuis la base (les prix ne viennent jamais du client)."""
    lines = []
    cart = _cart()
    dirty = False
    for key, qty in list(cart.items()):
        try:
            pid_s, variant = key.split("|", 1)
            p = get_product(pid=int(pid_s))
        except (ValueError, TypeError):
            p = None
        if not p or not p["in_stock"]:
            del cart[key]
            dirty = True
            continue
        if p["track_stock"] and qty > p["stock"]:
            qty = cart[key] = p["stock"]
            dirty = True
        lines.append({
            "key": key, "product": p, "variant": variant, "qty": qty,
            "unit": p["eff_price"], "total": p["eff_price"] * qty,
        })
    if dirty:
        session.modified = True
    return lines


def cart_count():
    return sum(int(v) for v in session.get("cart", {}).values())


def subtotal(lines):
    return sum(l["total"] for l in lines)


# ------------------------------------------------------- Codes de réduction

def check_discount(code, sub):
    """Retourne (montant, erreur, ligne_code)."""
    code = (code or "").strip().upper()
    if not code:
        return 0, None, None
    row = q("SELECT * FROM discount_codes WHERE code = ?", (code,), one=True)
    if not row or not row["active"]:
        return 0, "Code de réduction invalide.", None
    if row["expires_at"]:
        try:
            if datetime.fromisoformat(row["expires_at"]).date() < datetime.now(timezone.utc).date():
                return 0, "Ce code a expiré.", None
        except ValueError:
            pass
    if row["max_uses"] and row["uses"] >= row["max_uses"]:
        return 0, "Ce code n'est plus disponible.", None
    if sub < row["min_order"]:
        return 0, f"Commande minimale de {money(row['min_order'])} pour ce code.", None
    amount = sub * row["value"] // 100 if row["kind"] == "percent" else row["value"]
    return min(amount, sub), None, row


def money(n):
    s = f"{int(n):,}".replace(",", " ")
    return f"{s} {get_settings().get('currency', 'FCFA')}"


# ---------------------------------------------------------- Livraison

def delivery_zones():
    return q("SELECT * FROM delivery_zones WHERE active = 1 ORDER BY position, id")


def delivery_fee(zone, sub):
    """(frais, confirmé?) — frais NULL = à confirmer par la boutique."""
    if not zone:
        return 0, False
    threshold = int(get_settings().get("free_delivery_threshold") or 0)
    if threshold and sub >= threshold:
        return 0, True
    if zone["fee"] is None:
        return 0, False
    return zone["fee"], True


# ---------------------------------------------------------- Commandes

def new_ref():
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    return "KST-" + "".join(secrets.choice(alphabet) for _ in range(7))


def create_order(data, lines, zone, discount_row, discount_amount, customer_id=None):
    """Crée la commande de façon atomique (stock vérifié et décrémenté dans la transaction)."""
    db = get_db()
    sub = subtotal(lines)
    fee, confirmed = delivery_fee(zone, sub - discount_amount)
    total = sub - discount_amount + fee
    ref = new_ref()
    try:
        db.execute("BEGIN IMMEDIATE")
        for l in lines:
            p = l["product"]
            if p["track_stock"]:
                cur = db.execute(
                    "UPDATE products SET stock = stock - ?, sold_count = sold_count + ? "
                    "WHERE id = ? AND stock >= ?", (l["qty"], l["qty"], p["id"], l["qty"]))
                if cur.rowcount == 0:
                    raise ValueError(f"Stock insuffisant pour « {p['name']} ».")
            else:
                db.execute("UPDATE products SET sold_count = sold_count + ? WHERE id = ?",
                           (l["qty"], p["id"]))
        if discount_row:
            cur = db.execute(
                "UPDATE discount_codes SET uses = uses + 1 "
                "WHERE id = ? AND (max_uses = 0 OR uses < max_uses)", (discount_row["id"],))
            if cur.rowcount == 0:
                raise ValueError("Ce code de réduction n'est plus disponible.")
        cur = db.execute(
            "INSERT INTO orders(ref, customer_id, name, phone, address, city, zone_name, delivery_fee,"
            " fee_confirmed, subtotal, discount_code, discount_amount, total, payment_method,"
            " note, is_test, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (ref, customer_id, data["name"], data["phone"], data["address"], data["city"],
             zone["name"] if zone else "", fee, 1 if confirmed else 0, sub,
             discount_row["code"] if discount_row else "", discount_amount, total,
             data["payment_method"], data["note"],
             1 if get_settings().get("demo_mode") == "1" else 0, now_iso()))
        oid = cur.lastrowid
        for l in lines:
            db.execute(
                "INSERT INTO order_items(order_id, product_id, name, variant, unit_price, qty)"
                " VALUES (?,?,?,?,?,?)",
                (oid, l["product"]["id"], l["product"]["name"], l["variant"], l["unit"], l["qty"]))
        db.execute("INSERT INTO order_events(order_id, label, created_at) VALUES (?,?,?)",
                   (oid, "Commande enregistrée", now_iso()))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return ref


def set_order_status(order, status, note=""):
    """Change le statut ; remet le stock si annulation (et le retire si réactivation)."""
    db = get_db()
    old = order["status"]
    if status == old or status not in STATUS_LABEL:
        return
    items = db.execute("SELECT * FROM order_items WHERE order_id = ?", (order["id"],)).fetchall()
    if status == "cancelled":
        for it in items:
            if it["product_id"]:
                db.execute("UPDATE products SET stock = stock + ?, sold_count = MAX(sold_count - ?, 0)"
                           " WHERE id = ? AND track_stock = 1", (it["qty"], it["qty"], it["product_id"]))
    elif old == "cancelled":
        for it in items:
            if it["product_id"]:
                db.execute("UPDATE products SET stock = MAX(stock - ?, 0), sold_count = sold_count + ?"
                           " WHERE id = ? AND track_stock = 1", (it["qty"], it["qty"], it["product_id"]))
    db.execute("UPDATE orders SET status = ? WHERE id = ?", (status, order["id"]))
    db.execute("INSERT INTO order_events(order_id, label, note, created_at) VALUES (?,?,?,?)",
               (order["id"], f"Statut : {STATUS_LABEL[status]}", note, now_iso()))
    db.commit()


# ---------------------------------------------------------- WhatsApp

def wa_digits():
    return re.sub(r"\D", "", get_settings().get("whatsapp_number", ""))


def wa_link(text=""):
    d = wa_digits()
    if not d:
        return ""
    return f"https://wa.me/{d}" + (f"?text={quote(text)}" if text else "")


def order_message(lines, sub, discount, fee_label, total, ref=None, customer=None):
    parts = [f"Bonjour {get_settings()['site_name']}, " +
             (f"je viens de passer la commande {ref}." if ref else "je souhaite commander :")]
    for l in lines:
        v = f" ({l['variant']})" if l["variant"] else ""
        parts.append(f"• {l['qty']} × {l['product']['name']}{v} — {money(l['total'])}")
    parts.append(f"Sous-total : {money(sub)}")
    if discount:
        parts.append(f"Réduction : -{money(discount)}")
    if fee_label:
        parts.append(f"Livraison : {fee_label}")
    parts.append(f"Total : {money(total)}")
    if customer:
        parts.append(f"Nom : {customer['name']}")
        parts.append(f"Téléphone : {customer['phone']}")
        parts.append(f"Adresse : {customer['address']}, {customer['city']}")
    return "\n".join(parts)
