# R&S BOUTIQUES — plateforme e-commerce

Boutique en ligne complète : vitrine, catalogue, panier, commandes, WhatsApp, comptes clients,
administration, SEO. Interface en français, prix en FCFA.

> **Stack réelle** : Python 3.11+ / Flask, SQLite, Pillow, HTML/CSS/JS natifs (sans dépendance front).
> Le cahier des charges recommandait Next.js / TypeScript / Tailwind / Framer Motion / PostgreSQL / Prisma.
> Ces paquets n'ont pas pu être installés dans l'environnement de développement (accès réseau aux
> dépôts de paquets désactivé), la plateforme a donc été construite et **testée de bout en bout** avec
> l'outillage disponible. Les animations sont en CSS/JS natif (équivalent léger de Framer Motion).
> Une migration vers la stack recommandée reste possible : la logique métier est isolée dans `app/services.py`.

## Données provisoires — important

Instagram n'a pas pu être lu automatiquement (accès automatisé refusé). **Aucune information commerciale
réelle n'a été inventée** :

| Élément | État |
|---|---|
| Produits, catégories, prix | « Exemple » — marqués *provisoires* |
| Photos / logo | Images générées « IMAGE PROVISOIRE » (à téléverser) |
| Couleurs | Palette neutre (noir / ivoire / or) à ajuster depuis le logo officiel |
| Numéro WhatsApp, téléphone, e-mail, adresse | **Vides** : les boutons WhatsApp sont masqués tant qu'il n'est pas saisi |
| Frais de livraison | « À confirmer » (zones Abidjan / Hors Abidjan, sans tarif) |
| Modes de paiement | Seul « Confirmer avec la boutique (WhatsApp) » est actif |
| CGV, confidentialité, livraison/retours | Modèles provisoires à faire valider |

Tout se modifie depuis l'administration, sans toucher au code. Quand les vrais produits sont saisis :
**Administration → Paramètres → « Supprimer les données provisoires »**.

## Installation (local)

```bash
cd rs-boutiques
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
python manage.py init                     # crée la base et les pages légales
python manage.py seed-demo                # (facultatif) données provisoires
python manage.py create-admin --email vous@exemple.com --generate   # affiche un mot de passe unique
python manage.py run                      # http://127.0.0.1:5000  — admin : /admin
```

Tests : `pip install pytest && python -m pytest tests -q` (52 tests).

## Utilisation de l'administration (`/admin`)

* **Produits** : ajout/modification/suppression, plusieurs photos (optimisées en WebP automatiquement),
  prix, prix promo, stock, variantes (taille, couleur…), mise en avant, badge « Nouveau », masquage.
* **Catégories, Bannières, Instagram** (visuels + liens des publications), **Codes de réduction**
  (% ou montant fixe, minimum, limite d'usage, expiration), **Livraison** (frais par zone ; vide = à confirmer).
* **Commandes** : liste, détail client, statut (en attente → confirmée → préparation → livraison → livrée /
  annulée), suivi de paiement, confirmation des frais de livraison, historique. L'annulation restitue le stock.
* **Paramètres** : contact, **numéro WhatsApp**, réseaux sociaux, textes d'accueil, logo, photo principale,
  couleurs, modes de paiement, seuil de livraison offerte, SEO.
* **Tableau de bord** : chiffre d'affaires, encaissé, commandes, en attente, produits les plus vendus,
  évolution sur 30 jours, stock faible. Les commandes de test sont exclues.
* **Pages légales** et **Messages** du formulaire de contact.

## WhatsApp

Numéro configurable (indicatif inclus, ex. `225XXXXXXXXXX`). Une fois saisi : bouton flottant, bouton
« Commander sur WhatsApp » sur chaque fiche (variante et quantité incluses), envoi du panier, et récapitulatif
prérempli après commande.

## Paiements

Aucun paiement n'est simulé ni prélevé. Modes disponibles : WhatsApp, paiement à la livraison, et
Orange Money / MTN MoMo / Wave en mode **manuel** (le client envoie le montant au numéro de la boutique ;
vous marquez la commande « payée » après vérification). Un mode Mobile Money n'est proposé que si son numéro
est renseigné. Pour une intégration automatique, implémentez `Provider` dans `app/payments.py` avec l'API
officielle du prestataire (clés dans des variables d'environnement, vérification de webhook côté serveur).

## Déploiement

1. Serveur Python 3.11+ (VPS, PythonAnywhere, Render, Railway, o2switch/cPanel « Setup Python App »…).
2. Variables d'environnement : voir `.env.example` (**`SECRET_KEY` obligatoire en production**, `FORCE_HTTPS=1`, `SITE_URL`).
3. `pip install -r requirements.txt`, puis `python manage.py init` et `create-admin`.
4. Lancer : `gunicorn wsgi:app --workers 2 --bind 0.0.0.0:8000` derrière Nginx/Caddy avec HTTPS.
5. **Persistance** : sauvegardez régulièrement `instance/rs_boutiques.sqlite3` et `app/static/uploads/`
   (ou utilisez `DATABASE_PATH` vers un disque persistant).
6. Nginx : servir `/static/` directement avec un cache long ; les URL des fichiers CSS/JS sont versionnées.
7. Soumettre `https://votre-domaine/sitemap.xml` à Google Search Console.

Limitation connue : SQLite suffit largement pour une boutique de cette taille (une seule instance).
Au-delà (plusieurs serveurs), migrer vers PostgreSQL ; les requêtes sont centralisées dans `db.py`,
`services.py`, `shop.py` et `admin.py`.

## Déploiement sur Railway (pas à pas)

1. Sur railway.com : **New Project → Deploy from GitHub repo** → choisissez `RSTORE` (autorisez GitHub si demandé).
2. Dans le service : **Settings → Volumes → Add Volume**, point de montage **`/data`**.
   *Sans volume, la base et les photos sont perdues à chaque redéploiement.*
3. **Variables** du service :

| Variable | Valeur |
|---|---|
| `DATA_DIR` | `/data` |
| `SECRET_KEY` | longue valeur aléatoire (`python -c "import secrets;print(secrets.token_hex(32))"`) |
| `FORCE_HTTPS` | `1` |
| `TRUST_PROXY` | `1` |
| `ADMIN_EMAIL` | votre e-mail administrateur |
| `ADMIN_PASSWORD` | mot de passe de 10 caractères minimum (**supprimez cette variable après le premier démarrage**) |
| `SEED_DEMO` | `1` pour une prévisualisation avec données provisoires (retirez-la ensuite) |
| `SITE_URL` | l'adresse publique, ex. `https://rstore.up.railway.app` |

4. **Settings → Networking → Generate Domain** pour obtenir l'adresse publique, puis mettez-la dans `SITE_URL`.
5. Ouvrez `/admin`, connectez-vous, renseignez WhatsApp, produits, logo, etc.
6. Le démarrage (`railway.json` / `Procfile`) lance `gunicorn` avec **1 worker** (SQLite + limitation de débit en mémoire).

Au premier démarrage, la base est créée sur `/data`, le compte administrateur est créé depuis
`ADMIN_EMAIL` / `ADMIN_PASSWORD` s'il n'en existe pas encore, et les photos téléversées sont stockées dans `/data/uploads`.

## Sécurité mise en place

Requêtes SQL paramétrées · validation serveur de tous les champs · jeton CSRF sur toute requête modifiante ·
Jinja avec échappement automatique + CSP stricte (`script-src 'self'`, aucun script inline) · mots de passe
hachés (scrypt) · session signée HttpOnly / SameSite / Secure · régénération de session à la connexion ·
limitation de débit (connexion, panier, recherche, commande, contact) · redirections internes uniquement ·
téléversements vérifiés par contenu réel puis ré-encodés (WebP) · prix et stock toujours recalculés côté serveur ·
décrément de stock atomique (pas de survente) · aucune clé exposée au navigateur.

## SEO et performances

Balises title/description/canonical/Open Graph, JSON-LD (Store, Product), `sitemap.xml`, `robots.txt`
(admin/panier exclus), URL propres, pages produits indexables, images lazy + dimensions + WebP, polices
`display=swap`, aucune bibliothèque JS externe, `prefers-reduced-motion` respecté.

## Structure

```
app/            __init__ (fabrique), db, services (métier), shop, account, admin, payments, security, seed
app/templates/  pages publiques et admin/
app/static/     css/ js/ uploads/
tests/          51 tests automatisés
manage.py       init · seed-demo · create-admin · run
wsgi.py         point d'entrée production
```
