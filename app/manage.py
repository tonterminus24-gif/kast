#!/usr/bin/env python3
"""Commandes d'administration : python manage.py <commande>

  init            Crée la base (tables, pages légales) si besoin.
  seed-demo       Ajoute les données provisoires de démonstration.
  create-admin    Crée ou réinitialise un compte administrateur.
  run             Lance le serveur de développement.
"""
import argparse
import getpass
import secrets
import sys

from app import create_app
from app.db import get_db, now_iso
from app.security import EMAIL_RE, hash_password
from app.seed import seed_demo


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["init", "seed-demo", "create-admin", "run"])
    ap.add_argument("--email")
    ap.add_argument("--password", help="Mot de passe (sinon saisi ou généré).")
    ap.add_argument("--generate", action="store_true", help="Génère un mot de passe aléatoire.")
    ap.add_argument("--port", type=int, default=5000)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args()
    app = create_app()

    if args.command == "run":
        app.run(host=args.host, port=args.port, debug=False)
        return
    with app.app_context():
        if args.command == "init":
            print("Base initialisée :", app.config["DATABASE"])
        elif args.command == "seed-demo":
            print("Données provisoires ajoutées." if seed_demo(with_media=True) else "Des produits existent déjà : rien n'a été ajouté.")
        elif args.command == "create-admin":
            email = (args.email or input("E-mail administrateur : ")).strip().lower()
            if not EMAIL_RE.match(email):
                sys.exit("E-mail invalide.")
            pw = args.password
            generated = False
            if args.generate or not pw:
                pw = secrets.token_urlsafe(14) if args.generate else getpass.getpass("Mot de passe (10+ caractères) : ")
                generated = args.generate
            if len(pw) < 10:
                sys.exit("Mot de passe trop court (10 caractères minimum).")
            db = get_db()
            db.execute("INSERT INTO admins(email, password_hash, created_at) VALUES (?,?,?) "
                       "ON CONFLICT(email) DO UPDATE SET password_hash = excluded.password_hash",
                       (email, hash_password(pw), now_iso()))
            db.commit()
            print(f"Administrateur prêt : {email}")
            if generated:
                print(f"Mot de passe généré (à noter maintenant, non récupérable) : {pw}")


if __name__ == "__main__":
    main()
