"""Compte client : inscription, connexion, historique des commandes."""
from flask import Blueprint, flash, redirect, render_template, request, session, url_for

from . import services as sv
from .db import execute, now_iso, q
from .security import (EMAIL_RE, clean, clean_phone, customer_required, hash_password, rate_limit,
                       safe_next, verify_password)

bp = Blueprint("account", __name__, url_prefix="/compte")


def _login(customer):
    session.clear()  # nouvelle session : évite la fixation de session
    session.permanent = True
    session["customer_id"] = customer["id"]
    session["customer_name"] = customer["name"].split(" ")[0]


@bp.route("/connexion", methods=["GET", "POST"])
@rate_limit("login", 10, 600)
def login():
    error = ""
    if request.method == "POST":
        email = clean(request.form.get("email"), 120).lower()
        row = q("SELECT * FROM customers WHERE email = ?", (email,), one=True)
        if row and verify_password(row["password_hash"], request.form.get("password", "")):
            cart = session.get("cart")
            _login(row)
            if cart:
                session["cart"] = cart
            return redirect(safe_next(request.args.get("next"), url_for("account.home")))
        error = "E-mail ou mot de passe incorrect."
    return render_template("account/login.html", error=error)


@bp.route("/inscription", methods=["GET", "POST"])
@rate_limit("register", 10, 3600)
def register():
    errors, form = {}, {"name": "", "email": "", "phone": ""}
    if request.method == "POST":
        form = {"name": clean(request.form.get("name"), 100), "email": clean(request.form.get("email"), 120).lower(),
                "phone": clean_phone(request.form.get("phone", ""))}
        pw = request.form.get("password", "")
        if len(form["name"]) < 3:
            errors["name"] = "Indiquez vos nom et prénom."
        if not EMAIL_RE.match(form["email"]):
            errors["email"] = "Adresse e-mail invalide."
        elif q("SELECT 1 FROM customers WHERE email = ?", (form["email"],), one=True):
            errors["email"] = "Un compte existe déjà avec cet e-mail."
        if len(pw) < 8:
            errors["password"] = "8 caractères minimum."
        if not errors:
            cid = execute("INSERT INTO customers(name, email, phone, password_hash, created_at) VALUES (?,?,?,?,?)",
                          (form["name"], form["email"], form["phone"], hash_password(pw), now_iso()))
            cart = session.get("cart")
            _login(q("SELECT * FROM customers WHERE id = ?", (cid,), one=True))
            if cart:
                session["cart"] = cart
            flash("Bienvenue ! Votre compte est créé.", "success")
            return redirect(url_for("account.home"))
    return render_template("account/register.html", errors=errors, form=form)


@bp.route("/")
@customer_required
def home():
    me = q("SELECT * FROM customers WHERE id = ?", (session["customer_id"],), one=True)
    if not me:
        session.clear()
        return redirect(url_for("account.login"))
    orders = q("SELECT * FROM orders WHERE customer_id = ? ORDER BY id DESC", (me["id"],))
    return render_template("account/home.html", me=me, orders=orders)


@bp.route("/deconnexion", methods=["POST"])
def logout():
    session.clear()
    flash("Vous êtes déconnecté(e).", "info")
    return redirect(url_for("shop.home"))
