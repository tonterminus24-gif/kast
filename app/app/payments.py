"""Moyens de paiement.

Principe : AUCUNE confirmation de paiement n'est jamais simulée.
Une commande reste « paiement en attente » tant que l'administrateur
ne l'a pas marquée « payée » (ou qu'un prestataire officiel ne le confirme
via un webhook vérifié — à implémenter dans un `Provider`).

Aujourd'hui, les modes disponibles sont « manuels » : le client paie hors du
site (numéro Mobile Money de la boutique, livraison, WhatsApp) et la boutique
valide ensuite dans l'administration.

Pour brancher une API officielle (Orange Money, MTN MoMo, Wave, agrégateur…),
créez une sous-classe de `Provider`, renseignez les clés dans les variables
d'environnement (jamais dans le navigateur) et enregistrez-la dans PROVIDERS.
"""
from dataclasses import dataclass

from .db import get_settings


@dataclass(frozen=True)
class Method:
    code: str
    label: str
    setting_flag: str
    number_setting: str = ""
    help: str = ""


METHODS = [
    Method("whatsapp", "Confirmer le paiement avec la boutique (WhatsApp)", "pay_whatsapp",
           help="La boutique vous contacte pour convenir du paiement."),
    Method("cod", "Paiement à la livraison", "pay_cod",
           help="Vous réglez au livreur à la réception."),
    Method("orange", "Orange Money", "pay_orange", "pay_orange_number",
           help="Paiement manuel : vous envoyez le montant au numéro de la boutique."),
    Method("mtn", "MTN Mobile Money", "pay_mtn", "pay_mtn_number",
           help="Paiement manuel : vous envoyez le montant au numéro de la boutique."),
    Method("wave", "Wave", "pay_wave", "pay_wave_number",
           help="Paiement manuel : vous envoyez le montant au numéro de la boutique."),
]
BY_CODE = {m.code: m for m in METHODS}


def enabled_methods():
    s = get_settings()
    out = []
    for m in METHODS:
        if s.get(m.setting_flag) != "1":
            continue
        if m.number_setting and not s.get(m.number_setting):
            continue  # mobile money sans numéro configuré : non proposé
        out.append(m)
    return out


def payment_number(code):
    m = BY_CODE.get(code)
    return get_settings().get(m.number_setting, "") if m and m.number_setting else ""


class NotConfigured(Exception):
    pass


class Provider:
    """Interface d'un prestataire de paiement officiel (à implémenter)."""

    code = ""

    def create_payment(self, order):  # pragma: no cover - interface
        raise NotConfigured(f"Le prestataire {self.code!r} n'est pas configuré.")

    def verify_webhook(self, request):  # pragma: no cover - interface
        raise NotConfigured(f"Le prestataire {self.code!r} n'est pas configuré.")


PROVIDERS = {}  # ex. PROVIDERS["wave"] = WaveProvider()
