"""Point d'entrée WSGI pour la production (gunicorn / uWSGI / Passenger)."""
from app import create_app

app = create_app()
